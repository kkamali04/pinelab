"""run_history.py - one append-only record per executed backtest (release 5, W0).

`runs` is an UPSERT per config, so a re-run overwrites the previous result and
no trade list was ever kept server-side. These tables keep every run, in the
SAME SQLite file and the SAME transaction as the `runs` upsert (db.record_run
calls record() with its open connection), so a crash leaves both or neither
and the existing backup API carries them.

  run_history   one row per run. Immutable except `starred` and `payload`.
  run_blobs     (run_id, kind trades|plot|manifest) zlib bytes.
  bar_snapshots the exact bars a run executed on, keyed by bars_sha256 and
                shared by every run that used the same bars.
  run_history_meta  one-shot flags (legacy cutover).

`payload` is the single availability state of a run:
  full            trades blob + bar snapshot (+ plot/manifest blobs when W1
                  supplies them; their absence means "overlays unavailable")
  trades_only     trades blob; the chart payload was evicted, never stored, or
                  stripped from a backup export
  metrics_only    row only - the trade list was evicted or did not fit
  legacy_metrics  copied once from the old `runs` table; never had blobs

Two separate caps, checked BEFORE insert inside the writer's transaction:
chart payload (plot + manifest + bar_snapshots) and trades payload.
"""
import hashlib
import io
import json
import re
import zlib
from datetime import datetime, timezone

import engine
import overlays

CHART_CAP_BYTES = 500 * 1024 * 1024
TRADES_CAP_BYTES = 200 * 1024 * 1024
KEEP_PER_SYMBOL = 20
HOLDOUT_WINDOWS = ("TRAIN", "TEST", "W3")
CHART_KINDS = ("plot", "manifest")

_IMMUTABLE = ("id", "created_at", "actor", "symbol", "timeframe", "window", "kind",
              "strategy", "family", "exit_mode", "spec_json", "script_sha256",
              "bars_sha256", "engine_version", "compiler_version", "params_json",
              "stats_json", "buy_hold_pct", "trades", "is_holdout", "config_key",
              "status", "legacy_run_id")
_DDL = (
    "CREATE TABLE IF NOT EXISTS run_history ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, actor TEXT,"
    " symbol TEXT, timeframe TEXT, window TEXT,"
    " kind TEXT CHECK (kind IN ('builtin','spec')),"
    " strategy TEXT, family TEXT, exit_mode TEXT, spec_json TEXT,"
    " script_sha256 TEXT, bars_sha256 TEXT, engine_version TEXT,"
    " compiler_version TEXT, params_json TEXT, stats_json TEXT,"
    " buy_hold_pct REAL, trades INTEGER, is_holdout INTEGER NOT NULL DEFAULT 0,"
    " config_key TEXT,"
    " status TEXT NOT NULL DEFAULT 'ready' CHECK (status IN ('ready','failed')),"
    " payload TEXT NOT NULL CHECK (payload IN"
    "  ('full','trades_only','metrics_only','legacy_metrics')),"
    " starred INTEGER NOT NULL DEFAULT 0, legacy_run_id INTEGER)",
    "CREATE INDEX IF NOT EXISTS ix_run_history_symbol ON run_history(symbol, id)",
    "CREATE INDEX IF NOT EXISTS ix_run_history_config ON run_history(config_key, id)",
    "CREATE TABLE IF NOT EXISTS run_blobs ("
    " run_id INTEGER NOT NULL REFERENCES run_history(id),"
    " kind TEXT NOT NULL CHECK (kind IN ('trades','plot','manifest')),"
    " sha256 TEXT NOT NULL, data BLOB NOT NULL, PRIMARY KEY (run_id, kind))",
    "CREATE TABLE IF NOT EXISTS bar_snapshots ("
    " bars_sha256 TEXT PRIMARY KEY, fmt TEXT NOT NULL, data BLOB NOT NULL)",
    "CREATE TABLE IF NOT EXISTS run_history_meta (k TEXT PRIMARY KEY, v TEXT)",
    "CREATE TRIGGER IF NOT EXISTS run_history_immutable BEFORE UPDATE OF "
    + ", ".join(_IMMUTABLE) + " ON run_history"
    " BEGIN SELECT RAISE(ABORT, 'run_history is append-only'); END",
)


def is_holdout(symbol, window) -> int:
    """The sealed-holdout rule, reusing engine.is_sealed's name test."""
    return int(window in HOLDOUT_WINDOWS or engine.is_sealed(symbol))


def timeframe_of(data_key):
    """'5' from 'DEMO_5m_rth' / 'SAMPLE_5m'; None when the key names no frame."""
    m = re.search(r"_(\d+)m", data_key or "")
    return m.group(1) if m else None


def config_key(row: dict) -> str:
    """sha256 of the canonical execution config: everything that determines the
    result. Two runs with equal keys are the same execution (leaderboard dedup)."""
    fields = ("symbol", "timeframe", "window", "kind", "family", "script_sha256",
              "spec_sha256", "params", "engine_version", "compiler_version",
              "bars_sha256")
    canon = json.dumps({f: row.get(f) for f in fields}, sort_keys=True,
                       separators=(",", ":"), default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def ensure_schema(con) -> None:
    """Create the tables and run the one-time legacy cutover. Idempotent. Call
    on a connection that is inside a write transaction (or accept autocommit)."""
    for stmt in _DDL:
        con.execute(stmt)
    if con.execute("SELECT 1 FROM run_history_meta WHERE k='legacy_cutover'").fetchone():
        return
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runs'").fetchone():
        sealed = " OR ".join("upper(symbol) LIKE '%%%s'" % t for t in engine.SEALED_DATASETS)
        holdout_windows = ",".join("'%s'" % w for w in HOLDOUT_WINDOWS)
        con.execute(
            "INSERT INTO run_history (created_at, actor, symbol, timeframe, window,"
            " strategy, exit_mode, script_sha256, bars_sha256, engine_version, stats_json,"
            " buy_hold_pct, trades, is_holdout, payload, legacy_run_id)"
            " SELECT ts, actor, symbol, timeframe, window, strategy, exit_mode, script_sha256,"
            " bars_sha256, exec_generation,"
            " json_object('net_pnl',net_pnl,'net_pct',net_pct,'max_dd',max_dd,"
            "'max_dd_pct',max_dd_pct,'profit_factor',profit_factor,"
            "'win_rate_pct',win_rate_pct,'winners',winners,'total_trades',total_trades,"
            "'gross_profit',gross_profit,'gross_loss',gross_loss,"
            "'buy_hold_return',buy_hold_return,'sharpe_ratio',sharpe_ratio,"
            "'sortino_ratio',sortino_ratio,'max_runup',max_runup,"
            "'max_runup_pct',max_runup_pct,'commission_paid',commission_paid),"
            " buy_hold_return_pct, total_trades,"
            " CASE WHEN window IN (%s) OR %s THEN 1 ELSE 0 END,"
            " 'legacy_metrics', id FROM runs ORDER BY id" % (holdout_windows, sealed))
    con.execute("INSERT INTO run_history_meta (k, v) VALUES ('legacy_cutover', ?)",
                (datetime.now(timezone.utc).isoformat(),))


# --- payload accounting & eviction ----------------------------------------
def _used(con, chart: bool) -> int:
    if not chart:
        return con.execute("SELECT COALESCE(SUM(length(data)),0) FROM run_blobs"
                           " WHERE kind='trades'").fetchone()[0]
    return (con.execute("SELECT COALESCE(SUM(length(data)),0) FROM run_blobs"
                        " WHERE kind!='trades'").fetchone()[0]
            + con.execute("SELECT COALESCE(SUM(length(data)),0) FROM bar_snapshots").fetchone()[0])


def _reclaim_snapshots(con) -> None:
    """Snapshot refcount = runs with payload=full naming that bars_sha256."""
    con.execute("DELETE FROM bar_snapshots WHERE bars_sha256 NOT IN"
                " (SELECT bars_sha256 FROM run_history"
                "  WHERE payload='full' AND bars_sha256 IS NOT NULL)")


def _downgrade(con, run_id: int, to: str) -> None:
    """Drop blobs and set `payload` in one step. to = trades_only | metrics_only."""
    kinds = CHART_KINDS if to == "trades_only" else CHART_KINDS + ("trades",)
    con.execute("DELETE FROM run_blobs WHERE run_id=? AND kind IN (%s)"
                % ",".join("?" * len(kinds)), (run_id,) + kinds)
    con.execute("UPDATE run_history SET payload=? WHERE id=?", (to, run_id))
    _reclaim_snapshots(con)


def _make_room(con, chart: bool, need, cap: int, evicted: list) -> bool:
    """Evict oldest unstarred runs until need() fits under cap. All-or-nothing:
    if it cannot fit, every eviction is rolled back and False is returned."""
    if need() > cap:
        return False
    if _used(con, chart) + need() <= cap:
        return True
    victims = [r[0] for r in con.execute(
        "SELECT id FROM run_history WHERE starred=0 AND payload IN (%s) ORDER BY id"
        % ("'full'" if chart else "'full','trades_only'"))]
    con.execute("SAVEPOINT room")
    done = []
    for rid in victims:
        to = "trades_only" if chart else "metrics_only"
        _downgrade(con, rid, to)
        done.append({"run_id": rid, "to": to, "reason": "chart_cap" if chart else "trades_cap"})
        if _used(con, chart) + need() <= cap:
            con.execute("RELEASE room")
            evicted.extend(done)
            return True
    con.execute("ROLLBACK TO room")
    con.execute("RELEASE room")
    return False


def _gc_symbol(con, symbol, evicted: list, keep=None) -> None:
    """Keep the newest `keep` (default KEEP_PER_SYMBOL, read at call time) runs
    that hold a payload, plus starred."""
    keep = KEEP_PER_SYMBOL if keep is None else keep
    for (rid,) in con.execute(
            "SELECT id FROM run_history WHERE symbol=? AND starred=0"
            " AND payload IN ('full','trades_only') AND id NOT IN"
            " (SELECT id FROM run_history WHERE symbol=? AND"
            "  payload IN ('full','trades_only') ORDER BY id DESC LIMIT ?)",
            (symbol, symbol, keep)).fetchall():
        _downgrade(con, rid, "metrics_only")
        evicted.append({"run_id": rid, "to": "metrics_only", "reason": "per_symbol_keep"})


def record(con, run: dict, trades: bytes, bars=None, chart=None) -> dict:
    """Insert one run + its blobs. MUST be called inside the caller's open write
    transaction (db.record_run holds BEGIN IMMEDIATE); never commits.

    run    metadata dict (see _INSERT_FIELDS use below)
    trades raw JSON bytes of the trade lists
    bars   (raw bytes, fmt) of the exact bars executed, or None
    chart  {'plot': bytes, 'manifest': bytes} - W1's hook; optional

    Returns {'id', 'payload', 'note', 'evicted'}. note is a user-facing reason
    when the run was stored with less than it asked for - never silent."""
    chart = chart or {}
    evicted, note = [], None
    z = lambda b: zlib.compress(b)
    trades_z = z(trades)
    chart_z = {k: z(v) for k, v in chart.items()}
    bars_z = z(bars[0]) if bars else None
    sha = run.get("bars_sha256")

    def chart_need():
        have = con.execute("SELECT 1 FROM bar_snapshots WHERE bars_sha256=?", (sha,)).fetchone()
        return sum(map(len, chart_z.values())) + (0 if have or bars_z is None else len(bars_z))

    payload = "full" if bars_z is not None and sha else "trades_only"
    # Per-symbol keep FIRST, leaving one slot for this run: its victims are due
    # anyway, so the global caps below only reach into other symbols when this
    # symbol's own retention cannot make room (codex W0 review #1).
    # Provisional: undone below if this run ends up holding no payload, since
    # it then takes no retention slot (codex W0 review round 2).
    con.execute("SAVEPOINT keep_slot")
    n_ev = len(evicted)
    _gc_symbol(con, run["symbol"], evicted, keep=KEEP_PER_SYMBOL - 1)
    if not _make_room(con, False, lambda: len(trades_z), TRADES_CAP_BYTES, evicted):
        payload, note = "metrics_only", ("trade storage full - charts and trade lists "
                                         "not kept for this run")
        con.execute("ROLLBACK TO keep_slot")
        del evicted[n_ev:]
    con.execute("RELEASE keep_slot")
    if payload == "full" and not _make_room(con, True, chart_need, CHART_CAP_BYTES, evicted):
        payload, note = "trades_only", "chart storage full - unstar or delete runs to keep charts"

    cur = con.execute(
        "INSERT INTO run_history (created_at, actor, symbol, timeframe, window, kind,"
        " strategy, family, exit_mode, spec_json, script_sha256, bars_sha256,"
        " engine_version, compiler_version, params_json, stats_json, buy_hold_pct,"
        " trades, is_holdout, config_key, payload)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (datetime.now(timezone.utc).isoformat(), run.get("actor"), run["symbol"],
         run.get("timeframe"), run.get("window"), run.get("kind"), run.get("strategy"),
         run.get("family"), run.get("exit_mode"), run.get("spec_json"),
         run.get("script_sha256"), sha, run.get("engine_version"),
         run.get("compiler_version"), json.dumps(run.get("params"), sort_keys=True),
         json.dumps(run.get("stats"), default=str), run.get("buy_hold_pct"),
         run.get("trades"), is_holdout(run["symbol"], run.get("window")),
         config_key({**run, "bars_sha256": sha}), payload))
    rid = cur.lastrowid
    if payload != "metrics_only":
        _put_blob(con, rid, "trades", trades, trades_z)
    if payload == "full":
        for kind, raw in chart.items():
            _put_blob(con, rid, kind, raw, chart_z[kind])
        con.execute("INSERT OR IGNORE INTO bar_snapshots (bars_sha256, fmt, data)"
                    " VALUES (?,?,?)", (sha, bars[1], bars_z))
    _gc_symbol(con, run["symbol"], evicted)
    return {"id": rid, "payload": payload, "note": note, "evicted": evicted}


def _put_blob(con, run_id, kind, raw, zdata) -> None:
    con.execute("INSERT INTO run_blobs (run_id, kind, sha256, data) VALUES (?,?,?,?)",
                (run_id, kind, hashlib.sha256(raw).hexdigest(), zdata))


# --- readers (obey `payload`; W2 builds on these) --------------------------
def get_blob(con, run_id, kind):
    """Decompressed bytes of one blob, or None when this run does not hold it."""
    row = con.execute("SELECT data FROM run_blobs WHERE run_id=? AND kind=?",
                      (run_id, kind)).fetchone()
    return zlib.decompress(row[0]) if row else None


def get_bars(con, run_id):
    """(raw bytes, fmt) of the bars this run executed on, or None."""
    row = con.execute(
        "SELECT s.data, s.fmt FROM run_history h JOIN bar_snapshots s"
        " ON s.bars_sha256=h.bars_sha256 WHERE h.id=? AND h.payload='full'",
        (run_id,)).fetchone()
    return (zlib.decompress(row[0]), row[1]) if row else None


# --- W2: history, leaderboard, replay (read-only apart from `starred`) ------
# Runs are INSTALL-SHARED (plan decision): no reader filters by actor, so legacy
# NULL-actor and batch rows are listed too. What IS enforced everywhere, before any
# data leaves: the sealed holdout (is_holdout=1) is never listed, replayed or starred.
MIN_LB_TRADES = 30
PAGE_MAX = 200
MISSING = ("retained data for this run is missing (a storage cleanup removed it) - "
           "Run again creates a new run; it does not recover the original")
NO_CHART = ("chart not kept for this run (evicted by storage limits, or not in the "
            "backup) - Run again creates a new run; it does not recover the original chart")
_UNAVAILABLE = {
    "legacy_metrics": "metrics only (before 0.5) - this run never stored a chart or trades",
    "metrics_only": "metrics only - the trade list and chart were not kept for this run",
    "trades_only": NO_CHART,
}


def _stat(stats, *keys):
    """First finite number under any of keys (new runs and legacy rows name them differently)."""
    for k in keys:
        v = (stats or {}).get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf"):
            return v
    return None


def _metrics(r) -> dict:
    """One display row. Unknown fields are None (the UI shows an em dash). PF with
    wins and no losses is pf_inf, sorted after every finite PF."""
    s = json.loads(r["stats_json"]) if r["stats_json"] else {}
    gp, gl = _stat(s, "gross_profit"), _stat(s, "gross_loss")
    pf = _stat(s, "profit_factor")
    return {
        "id": r["id"], "created_at": r["created_at"], "symbol": r["symbol"],
        "family": r["family"], "bars_sha256": r["bars_sha256"],
        "engine_version": r["engine_version"], "compiler_version": r["compiler_version"],
        "timeframe": r["timeframe"], "window": r["window"], "kind": r["kind"],
        "strategy": r["strategy"], "trades": r["trades"], "payload": r["payload"],
        "starred": bool(r["starred"]), "is_holdout": bool(r["is_holdout"]),
        "net_pct": _stat(s, "net_profit_pct", "net_pct"), "pf": pf,
        "pf_inf": pf is None and bool(gp) and not gl,
        "win_pct": _stat(s, "win_rate_pct"), "max_dd_pct": _stat(s, "max_drawdown_pct", "max_dd_pct"),
        "buy_hold_pct": r["buy_hold_pct"], "legacy": r["payload"] == "legacy_metrics",
    }


def history(con, symbol, limit=50, offset=0) -> dict:
    """This caller's runs on one symbol, newest first, one page. The sealed
    holdout is never listed (counted in holdout_hidden so nothing vanishes silently)."""
    limit, offset = max(1, min(int(limit), PAGE_MAX)), max(0, int(offset))
    base = "FROM run_history WHERE symbol=? AND status='ready'"
    total = con.execute("SELECT COUNT(*) " + base + " AND is_holdout=0", (symbol,)).fetchone()[0]
    hidden = con.execute("SELECT COUNT(*) " + base + " AND is_holdout=1", (symbol,)).fetchone()[0]
    rows = con.execute("SELECT * " + base + " AND is_holdout=0 ORDER BY id DESC LIMIT ? OFFSET ?",
                       (symbol, limit, offset)).fetchall()
    return {"symbol": symbol, "total": total, "limit": limit, "offset": offset,
            "holdout_hidden": hidden, "runs": [_metrics(r) for r in rows]}


def leaderboard(con, timeframe, cohort=None) -> dict:
    """Latest READY execution per config_key, ranked within one cohort
    (symbol|window at this timeframe). The three mandatory filters are returned
    so the page can show them. Legacy rows have no config_key and never rank."""
    latest = ("SELECT * FROM run_history WHERE id IN (SELECT MAX(id) FROM run_history"
              " WHERE status='ready' AND config_key IS NOT NULL GROUP BY config_key)"
              " AND timeframe=? AND trades>=? AND is_holdout=0")
    rows = con.execute(latest, (timeframe, MIN_LB_TRADES)).fetchall()
    counts = {}
    for r in rows:
        counts[(r["symbol"], r["window"])] = counts.get((r["symbol"], r["window"]), 0) + 1
    cohorts = [{"cohort": "%s|%s" % k, "symbol": k[0], "window": k[1], "runs": n}
               for k, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    if cohort not in {c["cohort"] for c in cohorts}:
        cohort = cohorts[0]["cohort"] if cohorts else None
    sym, _, win = (cohort or "").partition("|")
    ranked = [_metrics(r) for r in rows if r["symbol"] == sym and (r["window"] or "") == win]
    # finite PF high to low, then PF "infinity" (no losing trade: a tiny sample), then unknown
    ranked.sort(key=lambda m: (m["pf"] is None and not m["pf_inf"], m["pf_inf"],
                               -(m["pf"] or 0), -(m["net_pct"] or 0), -m["id"]))
    for i, m in enumerate(ranked, 1):
        m["rank"] = i
    return {"filters": {"timeframe": timeframe, "min_trades": MIN_LB_TRADES, "holdout": "excluded"},
            "cohort": cohort, "cohorts": cohorts, "rows": ranked}


def set_star(con, run_id) -> "dict | None":
    """Toggle `starred` on a non-holdout run (the only column that ever changes)."""
    cur = con.execute("UPDATE run_history SET starred=1-starred WHERE id=? AND is_holdout=0", (run_id,))
    if not cur.rowcount:
        return None
    return {"id": run_id, "starred": bool(con.execute(
        "SELECT starred FROM run_history WHERE id=?", (run_id,)).fetchone()[0])}


def snapshot_bars(raw: bytes, fmt: str) -> list:
    """The run's own bars as chart candles, decoded from the stored snapshot."""
    if fmt == engine.READER_SNAPSHOT_FORMAT:
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory(prefix="pinelab-replay-input-") as td:
            path = Path(td) / "input.ohlcv"
            path.write_bytes(raw)
            return engine.reader_input_bars(path)[0]
    if fmt == "ohlcv":
        bars, why = engine.decode_ohlcv(raw)
        if bars is None:
            raise ValueError("stored bars unreadable: %s" % why)
        return bars
    return engine.parse_bars_csv(io.StringIO(raw.decode("utf-8"), newline=""))


def replay(con, run_id) -> "dict | None":
    """Everything needed to redraw a retained run, from stored bytes only - the
    engine process is never started and today's bars file is never read. Never
    regenerates an old run with today's engine. payload != full -> available False
    with the reason; trades are still returned when they were kept."""
    r = con.execute("SELECT * FROM run_history WHERE id=? AND is_holdout=0", (run_id,)).fetchone()
    if r is None:
        return None
    out = {"run": _metrics(r), "available": False, "reason": _UNAVAILABLE.get(r["payload"]),
           "result": None, "bars": None, "overlays": None, "buy_hold": None}
    raw = get_blob(con, run_id, "trades")
    if raw is None:
        # never available=False with no reason: if the payload promised a trade list, say it is gone
        out["reason"] = out["reason"] if r["payload"] in _UNAVAILABLE and r["payload"] != "trades_only" else MISSING
        return out
    t = json.loads(raw)
    out["result"] = {"symbol": r["symbol"], "trades": r["trades"], "stats": json.loads(r["stats_json"]),
                     "trade_list": t["trade_list"], "open_trade_list": t["open_trade_list"],
                     "params": json.loads(r["params_json"] or "null"), "run_id": run_id,
                     "data_feed": t.get("data_feed", "unknown"), "data_source": t.get("data_source")}
    if "execution" in t:
        out["result"]["execution"] = t["execution"]
    if "execution_contract" in t:
        # This is the original run's retained contract, never today's compiler.
        out["result"]["execution_contract"] = t["execution_contract"]
    for field in ("stats_units", "stats_exposure", "benchmark_questions"):
        if field in t:
            # Original metadata only. Old runs never acquire today's semantics.
            out["result"][field] = t[field]
    snap = get_bars(con, run_id)
    if r["payload"] != "full" or snap is None:
        out["reason"] = out["reason"] or MISSING
        return out
    bars = snapshot_bars(*snap)
    out["bars"], out["available"], out["reason"] = bars, True, None
    plot, manifest = get_blob(con, run_id, "plot"), get_blob(con, run_id, "manifest")
    if plot is not None and manifest is not None:
        out["overlays"] = overlays.payload(manifest, plot, t["trade_list"], t["open_trade_list"])
    else:
        out["overlay_note"] = "strategy overlays not available for built-in strategies yet"
    if bars and bars[0]["open"]:
        pct = (bars[-1]["close"] / bars[0]["open"] - 1) * 100
        eng = r["buy_hold_pct"]
        out["buy_hold"] = {"pct": pct, "engine_pct": eng,
                           "ok": eng is not None and abs(pct - eng) <= 0.01}
    return out
