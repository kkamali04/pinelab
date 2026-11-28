'Local strategy/run storage, provenance and append-only retained history.'
import hashlib
import io
import json
import logging
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import auth
import run_history
from engine import DB_PATH, DEFAULT_FAMILY, STRATEGY_TEMPLATE, EXEC_GENERATION
import strategy_registry


PHASE = "api-backtest"


APP_ENGINE = "pynecore"
APP_WINDOW = "ALL"


def strategy_label(family) -> str:
    """Prefer the canonical saved spec name; retain unknown stored identifiers."""
    try:
        return strategy_registry.load_spec(family)["name"]
    except strategy_registry.RegistryError:
        return str(family)


USER_PREFIX = "user:"
BATCH_PREFIX = "batch:"


def _connect():
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def combo_for(symbol: str, params: dict) -> str:
    return f"symbol={symbol};" + ";".join(f"{key}={params[key]}" for key in sorted(params))


def conflict_target(con) -> str:
    'conflict_target helper.'
    return "(phase, combo, actor)" if _key_separates_actors(con) else "(phase, combo)"


def _key_separates_actors(con) -> bool:
    """Does the `runs` UNIQUE key already include actor?

    Read from the LIVE schema rather than assumed, so this code behaves
    correctly both before and after ADR-002's migration without anyone
    remembering to change it.
    """
    try:
        sql = con.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='runs'"
        ).fetchone()
        if not sql:
            return False
        text = (sql[0] or "").replace(" ", "").lower()
        return "unique(phase,combo,actor)" in text
    except Exception:


        return False


class LedgerOwnershipError(RuntimeError):
    """Raised rather than overwrite a row belonging to another actor.

    A distinct type because the caller must be able to tell a deliberate
    refusal from a genuine fault. An earlier version of this docstring said the
    caller answers "409"; it does not. /backtest returns the computed result
    with history_logged=False and history_refused_reason="owned_by_another_actor",
    because the BACKTEST succeeded and only its persistence was declined.
    Promising a status code the handler never sends is the kind of comment that
    makes a reader trust a contract that is not there."""


class _AllActors:
    """Sentinel for "every actor", so a caller cannot reach the whole ledger by
    passing None, an empty string, or by forgetting the argument entirely."""

    def __repr__(self):
        return "ALL_ACTORS"


ALL_ACTORS = _AllActors()
_SCOPED = object()


def _gate_on() -> bool:
    """Is the API enforcing auth right now? Read from the same config the gate
    itself uses, so the two cannot disagree."""
    try:
        return bool(auth.config_status().get("key_material")) or             os.environ.get("PINELAB_AUTH_MODE", "").strip().lower() == "on"
    except Exception:
        return False


def actor() -> str:
    'actor helper.'
    identity = auth.current_identity()
    if identity is not None:
        return USER_PREFIX + identity.sub
    name = (os.environ.get("PINELAB_ACTOR") or os.environ.get("USERNAME")
            or os.environ.get("USER") or "unknown")
    return BATCH_PREFIX + name


def script_fingerprint(path=None):
    """Identify the strategy file that is about to run, by content.

    Hashed at CALL TIME and never cached: the point of the column is to record
    what actually ran, and a cache would keep reporting the version that was on
    disk when this process booted. An edited file is a different script.

    Matches tools/lab_db.py exactly - sha256 of the DECODED text, byte count
    measured after decoding - so the same file ingested by either path lands on
    one row instead of two. Returns None if the file cannot be read; a backtest
    is still worth recording without its provenance.
    """
    selected = path if path is not None else STRATEGY_TEMPLATE
    if selected is None:
        return None
    p = Path(selected)
    try:
        src = io.open(p, encoding="utf-8", errors="replace").read()
        mtime = datetime.fromtimestamp(
            os.path.getmtime(p), timezone.utc).isoformat(timespec="seconds")
    except OSError:
        return None
    return {
        "name": p.name,
        "path": str(p),
        "sha256": hashlib.sha256(src.encode("utf-8")).hexdigest(),
        "bytes": len(src.encode("utf-8")),
        "lines": src.count("\n") + 1,
        "mtime": mtime,
        "source": src,
    }


def _ensure_script(con, fp):
    """Make the join target exist. `scripts` is UNIQUE(sha256), so an unchanged
    file is a no-op and an edited one gets its own row."""
    con.execute(
        "INSERT OR IGNORE INTO scripts"
        "(name,path,sha256,bytes,lines,first_seen,mtime,source) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (fp["name"], fp["path"], fp["sha256"], fp["bytes"], fp["lines"],
         datetime.now(timezone.utc).isoformat(timespec="seconds"),
         fp["mtime"], fp["source"]),
    )


def _ensure_bars_sha256_column(con) -> None:
    '_ensure_bars_sha256_column helper.'
    try:
        con.execute("ALTER TABLE runs ADD COLUMN bars_sha256 TEXT")
    except sqlite3.OperationalError as e:
        if "duplicate column" not in str(e).lower():
            raise


def _record_history(con, symbol, params, result, family, who, script_sha, bars_sha,
                    timeframe, exit_mode, strategy, history):
    """The run_history row + blobs for this run, on the caller's open transaction."""
    bars_sha = bars_sha or result.get("bars_sha256")
    snap = result.get("_bars_snapshot")


    if not (snap and bars_sha and hashlib.sha256(snap[0]).hexdigest() == bars_sha):
        snap = None
    stats = result.get("stats") or {}
    spec = history.get("spec")
    trade_payload = {"trade_list": result.get("trade_list") or [],
                     "open_trade_list": result.get("open_trade_list") or []}


    for field in ("data_feed", "data_source", "execution", "execution_contract",
                  "stats_units", "stats_exposure", "benchmark_questions"):
        if field == "execution" and not (result.get("execution") or {}).get("input_sha256"):
            continue
        if field in result:
            trade_payload[field] = result[field]
    trades = json.dumps(trade_payload,
                        separators=(",", ":"), default=str).encode("utf-8")
    return run_history.record(con, {
        "actor": who, "symbol": symbol, "timeframe": timeframe, "window": APP_WINDOW,
        "kind": "spec" if spec else "builtin", "strategy": strategy, "family": family,
        "exit_mode": exit_mode, "spec_json": json.dumps(spec, sort_keys=True) if spec else None,
        "spec_sha256": history.get("spec_sha256"), "script_sha256": script_sha,
        "bars_sha256": bars_sha, "engine_version": EXEC_GENERATION,
        "compiler_version": history.get("compiler_version"),
        "params": {k: v for k, v in params.items() if not k.startswith("__")},
        "stats": stats, "buy_hold_pct": stats.get("buy_hold_return_pct"),
        "trades": result.get("trades", 0),
    }, trades, snap, history.get("chart"))


def exit_mode_of(family, params, spec=None):
    'exit_mode_of helper.'
    if spec:
        on = [k for k, v in sorted((spec.get("exits") or {}).items()) if v]
        return "spec: " + ("+".join(on) or "none")
    for k in ("exit_mode", "exit"):
        if isinstance((params or {}).get(k), str):
            return params[k]
    return "saved specification"


def record_run(symbol: str, params: dict, result: dict,
                bars_sha256: "str | None" = None,
                family: "str | None" = None,
                history: "dict | None" = None,
                script_path: "Path | None" = None) -> "str | None":
    """Best-effort log of an /backtest call into `runs`, including zero-trade
    attempts (as total_trades=0, metrics NULL) so /history shows what was tried.

    bars_sha256: the dataset fingerprint this run actually executed against
    (engine.py's result["bars_sha256"]), recorded in its own column so it
    survives for EVERY run, not only the ones whose combo key happens to
    carry it (see _ensure_bars_sha256_column above).

    family: the strategy that ran (default engine.DEFAULT_FAMILY). Written to the
    scanner's filter columns (strategy, engine, window, exit_mode, timeframe).

    history: optional extras for the run_history record written in this same
    transaction - {'spec': spec dict (spec strategies), 'spec_sha256',
    'compiler_version', 'chart': {'plot': bytes, 'manifest': bytes} (W1's hook),
    'out': dict that receives {'id','payload','note','evicted'}}."""
    stats = result.get("stats") or {}
    family = family or DEFAULT_FAMILY
    history = history if history is not None else {}
    timeframe = run_history.timeframe_of((result.get("execution") or {}).get("data_key"))
    exit_mode = exit_mode_of(family, params, history.get("spec"))
    strategy = strategy_label(family)
    con = _connect()
    who = actor()
    combo = combo_for(symbol, params)
    fp = script_fingerprint(script_path)
    sha = fp["sha256"] if fp else None


    _ensure_bars_sha256_column(con)
    try:


        con.isolation_level = None
        con.execute("BEGIN IMMEDIATE")
        run_history.ensure_schema(con)
        if fp:
            _ensure_script(con, fp)


        if not _key_separates_actors(con):
            owner_row = con.execute(
                "SELECT actor FROM runs WHERE phase=? AND combo=?",
                (PHASE, combo)).fetchone()
        else:
            owner_row = None


        if owner_row is not None and owner_row["actor"] != who:
            raise LedgerOwnershipError(
                "this configuration is already recorded by %r and the ledger "
                "key does not yet separate users, so writing would destroy "
                "their result. Apply db/migrate_actor_key.py to let both "
                "exist." % (owner_row["actor"],))

        prev = con.execute(
            "SELECT * FROM runs WHERE phase=? AND combo=? AND actor=?",
            (PHASE, combo, who)).fetchone()
        prev_pf = prev["profit_factor"] if prev else None
        prev_actor = prev["actor"] if prev else None


        prev_trades = prev["total_trades"] if prev else None
        prev_row_json = json.dumps(dict(prev), default=str) if prev else None
        con.execute(
            "INSERT INTO run_events(ts,actor,source,phase,combo,symbol,engine,"
            "profit_factor,total_trades,net_pnl,max_dd_pct,win_rate_pct,winners,"


            "gross_profit,gross_loss,buy_hold_return,buy_hold_return_pct,"
            "prev_pf,prev_actor,prev_total_trades,"
            "prev_row_json) "


            "VALUES(?,?,'viewer',?,?,?,'pynecore',?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (datetime.now(timezone.utc).isoformat(), who, PHASE, combo, symbol,
             stats.get("profit_factor"), result.get("trades", 0),
             stats.get("net_profit"), stats.get("max_drawdown_pct"),
             stats.get("win_rate_pct"), stats.get("winning_trades"),
             stats.get("gross_profit"), stats.get("gross_loss"),
             stats.get("buy_hold_return"), stats.get("buy_hold_return_pct"),
             prev_pf, prev_actor, prev_trades, prev_row_json))
        con.execute(


            ("""INSERT INTO runs
                 (phase, combo, exit_mode, symbol, timeframe,
                  net_pnl, net_pct, max_dd, max_dd_pct, profit_factor,
                  win_rate_pct, winners, total_trades, gross_profit, gross_loss,
                  ts, actor,
                  buy_hold_return, buy_hold_return_pct,
                  sharpe_ratio, sortino_ratio,
                  max_runup, max_runup_pct, commission_paid, script_sha256,
                  exec_generation, bars_sha256,
                  strategy, engine, "window")
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT{_conflict} DO UPDATE SET
                 net_pnl=excluded.net_pnl, net_pct=excluded.net_pct,
                 max_dd=excluded.max_dd, max_dd_pct=excluded.max_dd_pct,
                 profit_factor=excluded.profit_factor, win_rate_pct=excluded.win_rate_pct,
                 winners=excluded.winners, total_trades=excluded.total_trades,
                 gross_profit=excluded.gross_profit, gross_loss=excluded.gross_loss,
                 ts=excluded.ts, actor=excluded.actor,
                 buy_hold_return=excluded.buy_hold_return,
                 buy_hold_return_pct=excluded.buy_hold_return_pct,
                 sharpe_ratio=excluded.sharpe_ratio,
                 sortino_ratio=excluded.sortino_ratio,
                 max_runup=excluded.max_runup,
                 max_runup_pct=excluded.max_runup_pct,
                 commission_paid=excluded.commission_paid,
                 script_sha256=excluded.script_sha256,
                 -- 🔴 AND THE UPDATE RESTAMPS IT, because the INSERT alone
                 -- fixes almost nothing. This clause refreshes 19 columns
                 -- including ts, so a row first written before the generation
                 -- split shows a ts of TODAY while still carrying the stamp it
                 -- was backfilled with - and stays filtered out forever, no
                 -- matter how many times it is re-run. Measured on the live
                 -- ledger: 68 of the 71 api-backtest rows are in that state.
                 -- Insert-only would have left 96% of them invisible.
                 -- Restamping is right on the merits too: every metric above
                 -- is being replaced by this run's numbers, so the generation
                 -- label must follow the data it describes.
                 exec_generation=excluded.exec_generation,
                 -- Restamped for the same reason: a re-run of an existing
                 -- combo on newer bars must not keep reporting the OLD
                 -- dataset's fingerprint under a row that now holds new
                 -- numbers.
                 bars_sha256=excluded.bars_sha256,
                 -- The scanner's filter columns, refreshed with the data they
                 -- describe: a row first written with NULLs (79 of 86 live
                 -- api-backtest rows) is repaired the next time it is re-run.
                 strategy=excluded.strategy, engine=excluded.engine,
                 "window"=excluded."window", exit_mode=COALESCE(excluded.exit_mode, exit_mode),
                 timeframe=excluded.timeframe"""
             ).replace("{_conflict}", conflict_target(con)),
            (
                PHASE, combo, exit_mode, symbol, timeframe,
                stats.get("net_profit"), stats.get("net_profit_pct"),
                stats.get("max_drawdown"), stats.get("max_drawdown_pct"),
                stats.get("profit_factor"), stats.get("win_rate_pct"),
                stats.get("winning_trades"), result.get("trades", 0),
                stats.get("gross_profit"), stats.get("gross_loss"),
                datetime.now(timezone.utc).isoformat(), who,


                stats.get("buy_hold_return"), stats.get("buy_hold_return_pct"),
                stats.get("sharpe_ratio"),
                stats.get("sortino_ratio"), stats.get("max_runup"),
                stats.get("max_runup_pct"), stats.get("commission_paid"), sha,


                EXEC_GENERATION,
                bars_sha256,
                strategy, APP_ENGINE, APP_WINDOW,
            ),
        )
        history["out"] = _record_history(
            con, symbol, params, result, family, who, sha, bars_sha256, timeframe,
            exit_mode, strategy, history)


        root = str(DB_PATH.parent.parent)
        if root not in sys.path:
            sys.path.append(root)
        import pinelab_sync
        _owner = pinelab_sync.resolve_owner()[1]
        sync_id = None
        if _owner is not None:
            _row = pinelab_sync.build_run_row(
                symbol, params, result, sha, window=params.get("window"),
                strategy=strategy)
            sync_id = pinelab_sync.enqueue_in_tx(con, _row, _owner)
        else:
            logging.getLogger("pinelab.sync").info(
                "shared-runs sync: no identity on this PC - run recorded "
                "locally only")
        con.execute("COMMIT")
        return sync_id
    except Exception:


        if con.in_transaction:
            try:
                con.execute("ROLLBACK")
            except Exception as rb:
                raise RuntimeError(
                    "record_run failed AND its rollback failed: %s" % rb
                ) from None
        raise
    finally:
        con.close()


def current_generation(con):
    """The single exec_generation this API will serve, or raise.

    🔴 NOT "the newest by ts". The OBSOLETE generation carries the newest
    timestamps (max 2026-09-19) while every current row has ts NULL, so a
    recency rule picks exactly the wrong one. Row count and insertion order
    both point the other way, and they must agree.
    """


    pinned = os.environ.get("PINELAB_GENERATION")
    if pinned:


        known = {r[0] for r in con.execute(
            "SELECT DISTINCT exec_generation FROM runs "
            "WHERE exec_generation IS NOT NULL")}
        if pinned not in known:
            raise RuntimeError(
                "PINELAB_GENERATION=%r matches no row in this ledger; "
                "refusing to serve an empty ranking that looks like 'no "
                "results'. Known: %s" % (pinned, sorted(known)))
        return pinned

    by_rows = con.execute(
        "SELECT exec_generation, COUNT(*) c FROM runs "
        "WHERE exec_generation IS NOT NULL "
        "GROUP BY exec_generation ORDER BY c DESC LIMIT 1").fetchone()
    by_id = con.execute(
        "SELECT exec_generation FROM runs WHERE exec_generation IS NOT NULL "
        "ORDER BY id DESC LIMIT 1").fetchone()
    if by_rows is None or by_id is None:
        raise RuntimeError("no rows carry an exec_generation; refusing to "
                           "serve a ranking that could mix generations")
    if by_rows[0] != by_id[0]:
        raise RuntimeError(
            "generation is ambiguous: most rows are %r but the newest row is "
            "%r. Refusing to pick one silently." % (by_rows[0], by_id[0]))
    return by_rows[0]


def generation_info(generation=None, *, scope=_SCOPED):
    """What generation a /history call will use, and what else exists.

    🔴 WHY THIS EXISTS. The endpoint filters to one generation and used to say
    NOTHING about it, so a user whose runs live in an older generation got []
    - indistinguishable from "you have no runs". A filter the caller cannot
    see is a filter the caller cannot work around.

    Resolution is delegated to current_generation(), not reimplemented, so
    the pin and the two refusals apply identically here.
    """


    who = _resolve_actor(scope)
    con = _connect()
    try:
        if who is ALL_ACTORS:
            rows = con.execute(
                "SELECT DISTINCT exec_generation FROM runs "
                "WHERE exec_generation IS NOT NULL "
                "AND (window IS NULL OR window <> 'W3')")
        else:
            rows = con.execute(
                "SELECT DISTINCT exec_generation FROM runs "
                "WHERE exec_generation IS NOT NULL AND actor = ? "
                "AND (window IS NULL OR window <> 'W3')", (who,))
        present = sorted(r[0] for r in rows)


        served = EXEC_GENERATION
        available = [g for g in present if g == served]
        archived = [g for g in present if g != served]


        if generation is not None and generation in archived:
            raise ValueError(
                "generation %r is ARCHIVED and is not served by this product. "
                "It still exists in the ledger and in the frozen archive under "
                "db/archive/, and tools/ in this repo can read it. The served "
                "generation is %r." % (generation, served))
        if generation is not None and generation not in available:
            raise ValueError("unknown generation %r; served: %s"
                             % (generation, available))
        used = generation if generation is not None else current_generation(con)
        return {"used": used, "available": available, "archived": archived,
                "ordering": "ledger id, descending (insertion order; the "
                            "current generation has no timestamps)",
                "excluded": ["W3 (sealed holdout)"]}
    finally:
        con.close()


def history(symbol: str, limit: int = 50, *, generation=None,
            scope=_SCOPED) -> list[dict]:
    'history helper.'


    if scope is not _SCOPED and scope is not ALL_ACTORS:
        raise ValueError("history(scope=...) accepts only ALL_ACTORS; an "
                         "actor cannot be chosen by the caller")


    if generation is not None and generation != EXEC_GENERATION:
        generation_info(generation, scope=scope)
        raise ValueError(
            "history(generation=%r) refused: this product serves only %r."
            % (generation, EXEC_GENERATION))

    who = _resolve_actor(scope)

    con = _connect()
    try:
        return _history_rows(con, symbol, limit, generation, who)
    finally:
        con.close()


def _resolve_actor(scope):
    """ALL_ACTORS, or the verified caller. Shared so generation discovery is
    scoped the same way the rows are - see generation_info()."""
    if scope is ALL_ACTORS:
        return ALL_ACTORS
    else:


        ident = auth.current_identity()
        if ident is None and _gate_on():
            raise PermissionError(
                "no verified identity bound to this request; refusing to "
                "resolve an owner rather than falling back to the batch label")
        return ident.label if ident is not None else actor()


def _history_rows(con, symbol, limit, generation, who):


    if generation is not None:


        if who is ALL_ACTORS:
            q = con.execute("SELECT DISTINCT exec_generation FROM runs "
                            "WHERE exec_generation IS NOT NULL "
                            "AND (window IS NULL OR window <> 'W3')")
        else:
            q = con.execute("SELECT DISTINCT exec_generation FROM runs "
                            "WHERE exec_generation IS NOT NULL AND actor = ? "
                            "AND (window IS NULL OR window <> 'W3')", (who,))
        known = {r[0] for r in q}
        if generation not in known:
            raise ValueError(
                "unknown generation %r; known: %s"
                % (generation, sorted(known)))
        gen = generation
    else:
        gen = current_generation(con)
    if who is ALL_ACTORS:
        rows = con.execute(
            "SELECT * FROM runs WHERE symbol = ? AND exec_generation = ? "
            "AND (window IS NULL OR window <> 'W3') "
            "ORDER BY id DESC LIMIT ?",
            (symbol, gen, limit),
        ).fetchall()
    else:
        rows = con.execute(
            "SELECT * FROM runs WHERE symbol = ? AND actor = ? "
            "AND exec_generation = ? AND (window IS NULL OR window <> 'W3') "
            "ORDER BY id DESC LIMIT ?",
            (symbol, who, gen, limit),
        ).fetchall()
    return [dict(r) for r in rows]
