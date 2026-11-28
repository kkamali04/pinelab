#!/usr/bin/env python3
"""
Local chart viewer server — a self-hosted replacement for the TradingView
parts this project actually uses (candles + trade markers + backtest stats).

Local HTTP chart server. Optional model and market providers require user configuration.

Run:
    python server.py
Then open:
    http://localhost:8787/

Data sources (read-only, never modified):
    Bars:    configured local profile bars directory
    Trades:  configured local profile trades directory
    Runs DB: <repo>\\db\\pine-lab.db  (table: runs)
"""

import base64
import csv
import gzip
import hashlib
import hmac
import html
import io
import ipaddress
import json
import math
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import struct
import statistics
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class _Server(ThreadingHTTPServer):
    'Threaded local HTTP server with a bounded socket timeout and listen backlog.'
    request_queue_size = 128
    daemon_threads = True

import urllib.request
from urllib.parse import urlparse, parse_qs, urlencode
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), 'tools'))
from lab_console import enable_utf8  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import assistant_codex  # noqa: E402  (assistant panel: per-user ChatGPT sign-in + codex)

# ---------------------------------------------------------------------------
# Paths — everything is read-only from here.
# ---------------------------------------------------------------------------
VIEWER_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(VIEWER_DIR)
# Env-overridable so this can run in a container; the defaults are the local
# development tree, so an unset environment behaves as it did before.
BARS_DIR = os.environ.get("PINELAB_BARS_DIR") or os.path.join(PROJECT_DIR, "db", "bars")
TRADES_DIR = os.environ.get("PINELAB_TRADES_DIR") or os.path.join(PROJECT_DIR, "db", "trades")
# The engine's own data directory - same env var engine.py reads (set into
# this process's environ by pinelab_runtime.run_mode() BEFORE this module is
# exec'd), so add-symbol writes to EXACTLY where engine.list_symbols() looks.
ENGINE_DATA_DIR = os.path.join(
    os.environ.get("PINELAB_WORKDIR") or os.path.join(PROJECT_DIR, "bot", "workdir"),
    "data")
# The ledger, relative to this file unless told otherwise. PINELAB_DB exists so
# the test runner can serve a checkout of the STAGED tree - which has no db/,
# because the database is gitignored - while still reading the real ledger.
DB_PATH = os.environ.get("PINELAB_DB") or os.path.normpath(
    os.path.join(VIEWER_DIR, "..", "db", "pine-lab.db"))


def log_activity(kind, payload, person=None):
    'Append a redacted, size-capped activity event to the configured local ledger. Logging failures never break requests.'
    try:
        root = os.path.dirname(VIEWER_DIR)
        if root not in sys.path:
            sys.path.append(root)
        import pinelab_activity
        pinelab_activity.record(kind, payload, person=person, db_path=DB_PATH)
    except Exception:
        pass


def _activity_error_text(payload):
    """A short, human message out of an engine/assistant error body."""
    if isinstance(payload, dict):
        for k in ("error", "detail", "message"):
            v = payload.get(k)
            if isinstance(v, dict):
                v = v.get("error") or v.get("reason") or json.dumps(v)[:300]
            if v:
                return str(v)[:500]
    return str(payload)[:500]


def engine_activity(name, req_body, payload, status):
    """(kind, payload) to log for one proxied engine POST, or None."""
    route = "engine/" + name
    if status >= 500 or status < 200:
        return "error", {"route": route, "status": status,
                         "message": _activity_error_text(payload)}
    if status >= 400:
        return "refusal", {"route": route, "status": status,
                           "message": _activity_error_text(payload)}
    try:
        req = json.loads(req_body.decode("utf-8")) if req_body else {}
    except (ValueError, UnicodeDecodeError, RecursionError):
        req = {}
    req = req if isinstance(req, dict) else {}
    out = payload if isinstance(payload, dict) else {}
    if name == "strategy-preview":
        return "spec_preview", {"spec": out.get("spec") or req.get("spec"),
                                "spec_sha256": out.get("spec_sha256")}
    if name == "strategy-save":
        family = out.get("family") or ""
        m = re.search(r"_v(\d+)$", family)
        return "spec_save", {"family": family, "version": int(m.group(1)) if m else None,
                             "spec_sha256": out.get("spec_sha256")}
    if name == "backtest":
        stats = out.get("stats") or {}
        family = req.get("family") or "default"
        m = re.search(r"_v(\d+)$", family)
        params = out.get("params") if isinstance(out.get("params"), dict) else {}
        # The engine runs over all cached bars; the window that matters is
        # first-to-last trade, read off the trade list's own time column.
        tl = [r for r in (out.get("trade_list") or []) if isinstance(r, dict)]

        def _when(row):
            return next((v for k, v in row.items() if re.search("date|time", str(k), re.I)), None)
        window = ("%s .. %s" % (_when(tl[0]), _when(tl[-1]))) if tl else None
        return "backtest", {
            "family": family, "version": int(m.group(1)) if m else None,
            "symbol": out.get("symbol") or req.get("symbol"),
            "window": window,
            "params": req.get("params") if isinstance(req.get("params"), dict) else params,
            "trades": out.get("trades"), "net": stats.get("net_profit"),
            "net_pct": stats.get("net_profit_pct"),
            "profit_factor": stats.get("profit_factor"),
            "run_id": out.get("run_id"), "history_logged": out.get("history_logged"),
            # what replay storage kept for this run and every older run it evicted
            "run_history": out.get("run_history")}
    return None


SYMBOL_RE = re.compile(r"^[A-Z0-9]{1,10}$")
STRATEGY_RE = re.compile(r"^[a-zA-Z0-9_]{1,40}$")


PORT = int(os.environ.get("PORT", "8787"))

# --- Scanner (leaderboard) constants ---------------------------------------
# The bar a config has to clear to count as "working". Not a stat we derive
# from the data - it's the project's own pass/fail line, so it's a constant.
PF_BAR = 2.0
# A window "clears the bar" when at least half its qualifying configs hit PF_BAR.
# Used only for the TRAIN/TEST consistency flag, not for the main share column.
PASS_SHARE = 0.5
DEFAULT_MIN_TRADES = 20


# ---------------------------------------------------------------------------
# Add-symbol: one background job at a time, fetching with the CALLER's OWN
# Alpaca key (pinelab_runtime.spawn_fetch_symbol) and converting with
# bot/make_rth.py's own convert() - no second fetcher, no second converter.
# Set once by pinelab_runtime.run_mode() via configure_add_symbol(), right
# after this module is loaded (see pinelab_runtime._import_viewer_server);
# both stay None for a bare `python server.py` dev run, which is reported as
# "not available outside the packaged app" rather than crashing.
# ---------------------------------------------------------------------------
_ADD_SYMBOL_HOME = None
_ADD_SYMBOL_RUNTIME = None
_ADD_SYMBOL_LOCK = threading.Lock()
_ADD_SYMBOL_STATE_LOCK = threading.Lock()
_ADD_SYMBOL_STATE = {"symbol": None, "status": "idle", "message": "", "error": None}


def configure_add_symbol(home, runtime_module):
    global _ADD_SYMBOL_HOME, _ADD_SYMBOL_RUNTIME
    _ADD_SYMBOL_HOME = home
    _ADD_SYMBOL_RUNTIME = runtime_module
    # STARTUP recovery (codex, fix5-answers.md PART 3 item 2): this is the
    # one-time hook pinelab_runtime.run_mode() calls right after loading
    # this module, so it is the earliest point that can resolve an
    # activation journal left behind by a process that crashed with nobody
    # ever retrying that exact symbol again. See _recover_pending_activation
    # for why blind "clear leftover .prev" was the actual bug.
    recover_all_pending_activations()


def _activation_journal_path(symbol):
    return os.path.join(BARS_DIR, ".staging", "%s.activation.json" % symbol)


def _write_journal(path, record):
    """Durable write-before-action: the journal for a step is on disk
    BEFORE that step's os.replace runs, via the same atomic-rename pattern
    the moves themselves use, so a crash can never leave a half-written
    journal - a reader sees the complete previous version or the complete
    new one, never a truncation."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(record, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _recover_side(live_path, prev_path, had_prev):
    """Restore ONE side (chart or engine) of an interrupted activation.

    `.prev`'s mere PRESENCE ON DISK - not the journal's last-written state -
    is the ground truth for whether this side still needs recovering: a
    crash can land between writing the journal and performing the move it
    describes, in either order, so a side whose move never happened and a
    side whose move already completed can both show either outcome. Only
    two facts are trustworthy regardless of exactly where the crash landed:
    if the previous-generation copy survived, it is the known-good state to
    return to; if there never WAS a previous generation for this side
    (had_prev False) and something is sitting at `live_path` anyway, that
    can only be an unverified partial landing of the new generation, never
    a file worth trusting."""
    if os.path.exists(prev_path):
        os.replace(prev_path, live_path)
    elif not had_prev and os.path.exists(live_path):
        os.remove(live_path)


def _recover_pending_activation(symbol):
    """Resolve an interrupted activation for `symbol` BEFORE any new work
    touches its files. Called both at server startup for every journal on
    disk (recover_all_pending_activations, for a symbol nobody ever retries)
    and at the very top of _run_add_symbol_job for THIS symbol
    (next-attempt recovery) - in both cases strictly before any cleanup.

    🔴 WHY THIS EXISTS (codex, fix5-answers.md PART 3 item 2, a NEW P1 on
    the previous fix). That version moved BOTH live files aside with no
    journal and no rollback covering the moves themselves, then
    UNCONDITIONALLY DELETED any leftover `.prev` at the top of the next
    attempt, on the theory that a `.prev` from an earlier crash was just
    clutter. It is not: if attempt 1's engine-side swap failed, chart's
    `.prev` was the ONLY surviving copy of the previous chart generation
    (chart_live had already been consumed by the forward swap, and the
    exception handler's own rollback is what used to put it back - but
    that handler never ran for the failure this finding reproduced: the
    process can die between the two moves with no exception at all for
    Python to catch). Deleting `.prev` unconditionally, then having the
    RETRY's own forward swap also fail, left neither a previous nor a new
    chart file anywhere - while the status message still claimed "kept the
    previous data".

    The journal's `state` field is trusted for exactly ONE decision: has a
    FULLY LANDED activation already been confirmed committed, in which case
    `.prev` is leftover cleanup, not a rescue copy that must be restored.
    Every other state defers to _recover_side's disk-truth rule.
    """
    path = _activation_journal_path(symbol)
    try:
        with open(path, encoding="utf-8") as fh:
            record = json.load(fh)
    except FileNotFoundError:
        return
    except (OSError, ValueError) as exc:
        # _write_journal only ever lands a complete file (atomic replace),
        # so an unreadable journal means real storage corruption, not an
        # interrupted write. Guessing this symbol's paths from scratch
        # risks "recovering" into the WRONG file; leaving it for a human is
        # safer than a wrong automatic move.
        print("[activation] could not read journal for %s: %s - left in "
              "place, not auto-recovered" % (symbol, exc), file=sys.stderr)
        return
    if record.get("state") != "committed":
        _recover_side(record["chart_live"], record["chart_prev"],
                      record["chart_had_prev"])
        _recover_side(record["engine_live"], record["engine_prev"],
                      record["engine_had_prev"])
    # Committed or just-recovered, the .prev copies have no further job -
    # idempotent either way (recover_side already consumed them via
    # os.replace when it ran).
    for p in (record.get("chart_prev"), record.get("engine_prev")):
        if p and os.path.exists(p):
            os.remove(p)
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def recover_all_pending_activations():
    """Startup sweep: resolve every activation journal left on disk, for
    whichever symbols they name - see _recover_pending_activation."""
    staging = os.path.join(BARS_DIR, ".staging")
    try:
        names = os.listdir(staging)
    except OSError:
        return
    for fn in names:
        if fn.endswith(".activation.json"):
            _recover_pending_activation(fn[: -len(".activation.json")])


def _set_add_symbol_state(symbol, status, message, error=None):
    with _ADD_SYMBOL_STATE_LOCK:
        _ADD_SYMBOL_STATE.update(symbol=symbol, status=status, message=message, error=error)


ADD_SYMBOL_UNAVAILABLE = ("Adding new symbols needs the Pine Lab desktop app. This "
                          "version can chart the symbols already downloaded.")


def add_symbol_available():
    """False on a bare `python server.py` run, where configure_add_symbol()
    was never called - the job could only fail, so nothing should offer it."""
    return _ADD_SYMBOL_HOME is not None and _ADD_SYMBOL_RUNTIME is not None


def add_symbol_status(symbol=None):
    """The current (only) job's state. A `symbol` that does not match it gets
    "unknown", not the other job's state - a caller polling before its own
    POST, or after the registry moved on, must never read someone else's
    "Ready" as its own."""
    with _ADD_SYMBOL_STATE_LOCK:
        state = dict(_ADD_SYMBOL_STATE)
    if symbol and state.get("symbol") != symbol:
        return {"symbol": symbol, "status": "unknown", "message": "", "error": None}
    return state


def _run_add_symbol_job(symbol):
    try:
        home, runtime = _ADD_SYMBOL_HOME, _ADD_SYMBOL_RUNTIME
        if home is None or runtime is None:
            _set_add_symbol_state(symbol, "error", "", ADD_SYMBOL_UNAVAILABLE)
            return
        # NEXT-ATTEMPT recovery, before ANYTHING else touches this symbol's
        # files - see _recover_pending_activation. Startup already covers a
        # symbol nobody retries; this covers the one being retried right now.
        _recover_pending_activation(symbol)
        stage_bars = os.path.join(BARS_DIR, ".staging")
        proc = runtime.spawn_fetch_symbol(home, symbol, stage_bars)
        try:
            out, _err = proc.communicate(timeout=120)
        except subprocess.TimeoutExpired:
            runtime.kill_job_contained(proc, None)
            _set_add_symbol_state(symbol, "error", "", "Alpaca did not answer in time")
            return
        last_line = (out or "").strip().splitlines()[-1:] or [""]
        last_line = last_line[0]
        if not last_line.startswith("FETCH_OK"):
            code = (last_line.split() + ["", ""])[1]
            msg = {
                "no_credentials": "Add your Alpaca key in setup",
                "alpaca_rejected": "Alpaca rejected the key",
                "no_data": "Alpaca has no data for %s" % symbol,
            }.get(code, "Could not fetch %s" % symbol)
            _set_add_symbol_state(symbol, "error", "", msg)
            return

        _set_add_symbol_state(symbol, "running", "Preparing %s..." % symbol)
        staged_csv = os.path.join(stage_bars, "%s_5m.csv" % symbol)
        stage_data = os.path.join(ENGINE_DATA_DIR, ".staging")
        try:
            bot_dir = os.path.join(PROJECT_DIR, "bot")
            if bot_dir not in sys.path:
                sys.path.insert(0, bot_dir)
            import make_rth  # noqa: E402 - needs bot/ on sys.path, just above
            converted = make_rth.convert(symbol, src_dir=stage_bars, dst_dir=stage_data)
        except Exception as exc:
            _set_add_symbol_state(symbol, "error", "",
                                  "Could not prepare %s: %s" % (symbol, exc))
            return
        if not converted or not os.path.isfile(staged_csv):
            _set_add_symbol_state(symbol, "error", "", "Could not prepare %s" % symbol)
            return

        # ACTIVATE TOGETHER, ONLY NOW THAT BOTH SUCCEEDED. Each os.replace is
        # individually atomic on the same volume, which .staging and its
        # parent always are here - but a SEQUENCE of atomic renames is not
        # one atomic activation, and neither is wrapping only the LAST two
        # renames in a try/except (fix5-answers.md PART 3 item 2): if this
        # process dies between the two move-aside renames below, or between
        # a move-aside and the matching swap-in, there is no exception for
        # Python to catch at all, so a handler that only starts after both
        # moves-aside already happened can never run.
        #
        # Fixed with a durable JOURNAL (_write_journal) recorded BEFORE each
        # move, not after: a crash at any point leaves evidence of exactly
        # which step was being attempted, and _recover_pending_activation -
        # run on the NEXT attempt and at server startup, before any cleanup
        # - uses that evidence (plus the disk itself, never the journal
        # alone) to restore the previous generation on EITHER side rather
        # than trusting whichever side happens to look intact. The previous
        # generation is retained until a "committed" journal entry proves
        # BOTH swaps landed - "previous files kept until commit".
        os.makedirs(BARS_DIR, exist_ok=True)
        os.makedirs(ENGINE_DATA_DIR, exist_ok=True)
        chart_live = os.path.join(BARS_DIR, "%s_5m.csv" % symbol)
        engine_live = os.path.join(ENGINE_DATA_DIR, os.path.basename(converted))
        chart_prev = chart_live + ".prev"
        engine_prev = engine_live + ".prev"
        journal_path = _activation_journal_path(symbol)
        chart_had_prev = os.path.exists(chart_live)
        engine_had_prev = os.path.exists(engine_live)
        journal = {
            "symbol": symbol, "chart_live": chart_live, "engine_live": engine_live,
            "chart_prev": chart_prev, "engine_prev": engine_prev,
            "chart_had_prev": chart_had_prev, "engine_had_prev": engine_had_prev,
            "state": "pending",
        }
        try:
            _write_journal(journal_path, journal)          # BEFORE any move
            if chart_had_prev:
                os.replace(chart_live, chart_prev)
            if engine_had_prev:
                os.replace(engine_live, engine_prev)
            os.replace(staged_csv, chart_live)
            os.replace(converted, engine_live)
            # Both swaps landed - record the commit BEFORE cleanup, so a
            # crash between this write and deleting .prev below is resolved
            # by trusting the commit, never by rolling a complete
            # activation back.
            journal["state"] = "committed"
            _write_journal(journal_path, journal)
        except Exception:
            # Partial activation is worse than none - a chart on the NEW
            # generation with an engine still on the OLD one (or vice
            # versa) would silently disagree about what "today's bars"
            # means. Roll back BOTH sides with the same disk-truth logic
            # _recover_pending_activation uses on a cold restart, so there
            # is exactly one recovery rule in this file, not two.
            _recover_side(chart_live, chart_prev, chart_had_prev)
            _recover_side(engine_live, engine_prev, engine_had_prev)
            try:
                os.remove(journal_path)
            except FileNotFoundError:
                pass
            _set_add_symbol_state(symbol, "error", "",
                                  "Could not activate %s - kept the previous data" % symbol)
            return
        for landed in (chart_prev, engine_prev):
            if os.path.exists(landed):
                os.remove(landed)
        try:
            os.remove(journal_path)
        except FileNotFoundError:
            pass
        _set_add_symbol_state(symbol, "ready", "Ready")


    except Exception as exc:
        _set_add_symbol_state(symbol, "error", "", "%s: %s" % (type(exc).__name__, exc))
    finally:
        _ADD_SYMBOL_LOCK.release()


def start_add_symbol_job(symbol):
    """(True, None) on start; (False, reason) if a job is already running -
    refused outright rather than queued, so /api/symbols/status is never
    ambiguous about which job it is reporting on."""
    if not _ADD_SYMBOL_LOCK.acquire(blocking=False):
        with _ADD_SYMBOL_STATE_LOCK:
            running = _ADD_SYMBOL_STATE.get("symbol")
        return False, "already adding %s - wait for it to finish" % (running or "a symbol")
    _set_add_symbol_state(symbol, "running", "Downloading %s..." % symbol)
    threading.Thread(target=_run_add_symbol_job, args=(symbol,), daemon=True).start()
    return True, None


def refresh_symbol_if_stale(symbol):
    """Fire-and-forget background refresh when the newest cached bar is
    older than the last completed 5-minute bar. bot/data.py's fetch() always
    pulls the full range (no incremental append), so a "refresh" is the same
    job as add-symbol, re-run - never a second code path. Never blocks the
    caller (a chart open) and never queues behind a running add-symbol job;
    if one is already in flight for ANY symbol, this silently does nothing
    rather than fighting it for the lock.
    """
    if _ADD_SYMBOL_HOME is None or _ADD_SYMBOL_RUNTIME is None:
        return
    path = os.path.join(BARS_DIR, "%s_5m.csv" % symbol)
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return
    # A completed 5-minute bar is at least 5 minutes + a little slack old;
    # anything newer could still be forming, so an age under that is never
    # "stale" no matter how the chart's last bar lines up.
    if time.time() - mtime < 6 * 60:
        return
    start_add_symbol_job(symbol)   # best-effort; a 409 (busy) is fine to ignore


def list_symbols():
    """Symbols available from the bars folder, derived from filenames on disk."""
    if not os.path.isdir(BARS_DIR):
        return []
    out = []
    for fn in os.listdir(BARS_DIR):
        m = re.match(r"^([A-Z0-9]+)_5m\.csv$", fn)
        if m:
            out.append(m.group(1))
    return sorted(out)


def dataset_provenance():
    if not LOCAL_MODE:
        return {}
    out = {}
    for symbol in list_symbols():
        path = os.path.join(ENGINE_DATA_DIR, f"{symbol}_5m_rth.source.json")
        try:
            with open(path, encoding="utf-8") as f:
                record = json.load(f)
            out[symbol] = {"source": record["source"], "synthetic": bool(record["synthetic"])}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def list_strategies(symbol):
    """Strategy names available for a symbol, derived from trade-log filenames."""
    if not os.path.isdir(TRADES_DIR):
        return []
    out = []
    prefix = f"{symbol}_"
    suffix = "_trades.csv"
    for fn in os.listdir(TRADES_DIR):
        if fn.startswith(prefix) and fn.endswith(suffix):
            out.append(fn[len(prefix):-len(suffix)])
    return sorted(out)


def load_bars(symbol):
    """
    Read <SYMBOL>_5m.csv, filter to session == "regular", return a list of
    dicts shaped for lightweight-charts: {time (unix seconds), open, high, low, close, volume}.
    """
    path = os.path.join(BARS_DIR, f"{symbol}_5m.csv")
    if not os.path.isfile(path):
        return None, f"Bars file not found: {path}"

    bars = []
    try:
        with open(path, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            required = {"timestamp_utc", "open", "high", "low", "close", "volume", "session"}
            if not required.issubset(set(reader.fieldnames or [])):
                return None, (
                    f"Bars file {os.path.basename(path)} is missing expected columns. "
                    f"Found: {reader.fieldnames}"
                )
            for row in reader:
                if row.get("session") != "regular":
                    continue
                # timestamp_utc looks like 2025-02-13T16:45:00+00:00
                ts = row["timestamp_utc"]
                try:
                    from datetime import datetime
                    dt = datetime.fromisoformat(ts)
                    unix_ts = int(dt.timestamp())
                except Exception:
                    continue
                try:
                    bars.append({
                        "time": unix_ts,
                        "open": float(row["open"]),
                        "high": float(row["high"]),
                        "low": float(row["low"]),
                        "close": float(row["close"]),
                        "volume": float(row["volume"]),
                    })
                except (ValueError, TypeError):
                    continue
    except Exception as e:
        return None, f"Error reading {path}: {e}"

    if not bars:
        return None, (
            f"{os.path.basename(path)} has no rows with session=='regular'. "
            f"File exists but produced 0 usable bars."
        )

    bars.sort(key=lambda b: b["time"])
    return bars, None


def load_trades(symbol, strategy):
    """
    Read <SYMBOL>_<strategy>_trades.csv, return list of trade markers:
    {time, price, type ('entry'|'exit'), signal, trade_no}.
    """
    path = os.path.join(TRADES_DIR, f"{symbol}_{strategy}_trades.csv")
    if not os.path.isfile(path):
        return None, f"Trades file not found: {path}"

    markers = []
    try:
        with open(path, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            required = {"Trade #", "Type", "Signal", "Date/Time", "Price USD"}
            if not required.issubset(set(reader.fieldnames or [])):
                return None, (
                    f"Trades file {os.path.basename(path)} is missing expected columns. "
                    f"Found: {reader.fieldnames}"
                )
            for row in reader:
                dt_str = row.get("Date/Time", "")
                try:
                    from datetime import datetime
                    # e.g. 2025-02-21T15:00:00+0000
                    dt = datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%S%z")
                    unix_ts = int(dt.timestamp())
                except Exception:
                    try:
                        dt = datetime.fromisoformat(dt_str)
                        unix_ts = int(dt.timestamp())
                    except Exception:
                        continue
                type_raw = (row.get("Type") or "").strip().lower()
                is_entry = "entry" in type_raw
                is_long = "long" in type_raw
                try:
                    raw = row.get("Price USD")
                    price = float(raw) if raw not in (None, "") else None  # never a fabricated $0
                except (ValueError, TypeError):
                    price = None
                markers.append({
                    "time": unix_ts,
                    "price": price,
                    "type": "entry" if is_entry else "exit",
                    "side": "long" if is_long else "short",
                    "signal": row.get("Signal", ""),
                    "trade_no": row.get("Trade #", ""),
                })
    except Exception as e:
        return None, f"Error reading {path}: {e}"

    if not markers:
        return None, f"{os.path.basename(path)} exists but produced 0 usable trade rows."

    markers.sort(key=lambda m: m["time"])
    return markers, None


def last_quote(symbol):
    """
    Last close and session change for one symbol, WITHOUT parsing the whole file.

    A watchlist of ten symbols cannot call /api/bars ten times - each response is
    the full history, megabytes apiece, to extract two numbers. This reads the
    tail of the CSV only: seek to the last 64 KB, keep the regular-session rows,
    and take the last bar plus the last bar of the previous calendar day.
    """
    path = os.path.join(BARS_DIR, f"{symbol}_5m.csv")
    if not os.path.isfile(path):
        return None
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            f.seek(max(0, size - 65536))
            chunk = f.read().decode("utf-8", "replace")
        # Read the REAL header rather than assuming a column order. The first
        # attempt hardcoded close=4 / session=6 from a docstring and returned an
        # empty list, because the file also carries a timestamp_et column and the
        # true positions are 5 and 7.
        with open(path, "r", encoding="utf-8") as hf:
            header = hf.readline().strip().split(",")
        try:
            i_ts = header.index("timestamp_utc")
            i_close = header.index("close")
            i_sess = header.index("session")
        except ValueError:
            return None
        need = max(i_ts, i_close, i_sess) + 1
        rows = []
        for ln in chunk.splitlines():
            p = ln.split(",")
            if len(p) < need or p[i_sess].strip() != "regular":
                continue
            try:
                rows.append((p[i_ts], float(p[i_close])))
            except ValueError:
                continue
        if not rows:
            return None
        last_ts, last_close = rows[-1]
        today = last_ts[:10]
        prev = None
        for ts, close in reversed(rows):
            if ts[:10] != today:
                prev = close
                break
        chg = (last_close - prev) if prev else None
        return {
            "symbol": symbol,
            "last": round(last_close, 2),
            "change": round(chg, 2) if chg is not None else None,
            "change_pct": round(100 * chg / prev, 2) if (chg is not None and prev) else None,
            "asof": last_ts,
        }
    except Exception:
        return None


class SymbolInfoUnavailable(RuntimeError):
    """The curated ledger could not be read. NOT the same as holding no rows."""


def symbol_info():
    'symbol -> {exchange, status, note, pf, trades, exit_mode, direction}.'
    if not os.path.isfile(DB_PATH):
        raise SymbolInfoUnavailable("ledger file is not present")
    out = {}
    try:
        con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=5)
        try:
            rows = con.execute(
                "SELECT symbol, status, note, profit_factor, total_trades, "
                "exit_mode, direction, updated FROM symbol_configs")
            for raw, status, note, pf, trades, exit_mode, direction, updated in rows:
                if not raw:
                    continue
                # A BARE TICKER IS NOT ITS OWN EXCHANGE. partition(":") on "MRVL"
                # returns ("MRVL", "", "") - the old fallback then used raw as the
                # ticker AND kept "MRVL" as the venue, inventing an exchange called
                # MRVL. Every row happens to carry a prefix today, so it never
                # fired; it would have the moment one did not.
                if ":" in raw:
                    venue, _, tick = raw.partition(":")
                    venue, tick = venue.strip().upper(), tick.strip().upper()
                    if not tick:          # "NASDAQ:" is malformed, not a symbol
                        continue
                else:
                    venue, tick = None, raw.strip().upper()
                if not tick:
                    continue
                rec = {
                    "exchange": venue or None,
                    "status": (status or "").strip() or None,
                    "note": (note or "").strip() or None,
                    # The profit factor NEVER travels without its trade count.
                    "pf": pf, "trades": trades,
                    "exit_mode": exit_mode, "direction": direction,
                    # The date the assessment was recorded, so the client can say
                    # how old it is instead of presenting it as timeless.
                    "updated": (updated or "").strip() or None,
                }
                if tick in out and out[tick] != rec:
                    # Two curated rows disagreeing about one ticker is a
                    # contradiction to surface, not one to resolve by picking.
                    out[tick] = {"conflict": True}
                else:
                    out.setdefault(tick, rec)
        finally:
            con.close()
    except sqlite3.Error as exc:
        # RETURNING {} HERE WAS THE BUG. An empty map travels to the client as a
        # successful lookup that found nothing, so a missing or broken ledger
        # rendered as "none recorded" - a REJECTED symbol silently losing its
        # warning. An empty map now means exactly one thing: the query ran and
        # matched no rows.
        raise SymbolInfoUnavailable(str(exc)) from exc
    return out


# Declared serialization precision for generic RSI and MACD responses.
# Twelve decimal places retain a finite rounding error; they are not lossless.
RSI_DECIMALS = 12


ENGINE_BASE = (os.environ.get("PINELAB_ENGINE_URL") or "http://127.0.0.1:8810").rstrip("/")


ENGINE_ACCESS_TOKEN = os.environ.get("PINELAB_ENGINE_ACCESS_TOKEN", "").strip()
ENGINE_ACCESS_TOKEN_HEADER = "X-PineLab-Engine-Token"


def bars_digest(bars):
    'A digest of the ORDERED (time, close) inputs, over their EXACT bytes.'
    h1, h2 = 0x811c9dc5, 0x01000193
    for b in bars:
        blob = struct.pack("<q", int(b["time"])) + struct.pack("<d", float(b["close"]))
        for byte in blob:
            h1 = ((h1 ^ byte) * 0x01000193) & 0xFFFFFFFF
            h2 = ((h2 ^ byte) * 0x01000193) & 0xFFFFFFFF
    return f"{h1:08x}{h2:08x}"


def indicator_bars(symbol):
    """Read indicator bars through the authenticated engine proxy, then local CSV.
    
    Return the actual source so the chart can reject a different input series."""


    try:
        data, status = proxy_engine("bars", "symbol=" + symbol, timeout=8)
        if status != 200:
            raise ValueError("engine answered %s" % status)
        rows = data if isinstance(data, list) else (
            data.get("bars") if isinstance(data, dict) else None)
        if rows:
            bars = [{"time": b["time"], "open": b["open"], "high": b["high"],
                     "low": b["low"], "close": b["close"],
                     "volume": b.get("volume", 0)} for b in rows]
            return bars, "engine", None
    except Exception:
        # Falling back is legitimate - pretending it did not happen is not. The
        # source travels with the payload either way.
        pass
    bars, err = load_bars(symbol)
    if err:
        return None, None, err
    return bars, "full history - NOT the tested window", None


def indicator_series(symbol, kind, length=14, fast=12, slow=26, signal=9,
                     bars=None, bar_source=None):
    """Compute RSI or MACD over the supplied chart bars, or fetched regular-session closes.
    
    RSI uses Wilder smoothing. MACD uses SMA-seeded EMAs and the engine arithmetic
    order. The response declares serialized precision and the input-series digest.
    No strategy-specific parity claim is made by these generic indicator endpoints."""
    err = None
    if bars is None:
        bars, bar_source, err = indicator_bars(symbol)
    if err or not bars:
        return None, err or "no bars"
    closes = [b["close"] for b in bars]
    times = [b["time"] for b in bars]

    if kind == "rsi":
        n = max(2, int(length))
        if len(closes) <= n:
            return None, "not enough bars"
        gains, losses = [], []
        for i in range(1, len(closes)):
            d = closes[i] - closes[i - 1]
            gains.append(max(d, 0.0))
            losses.append(max(-d, 0.0))
        # Wilder: seed with a simple average, then smooth by (n-1)/n.
        ag = sum(gains[:n]) / n
        al = sum(losses[:n]) / n
        out = []
        for i in range(n, len(gains)):
            ag = (ag * (n - 1) + gains[i]) / n
            al = (al * (n - 1) + losses[i]) / n
            rsi = 100.0 if al == 0 else 100.0 - (100.0 / (1.0 + ag / al))
            out.append({"time": times[i + 1], "value": round(rsi, RSI_DECIMALS)})
        # Declare precision so consumers can use a stated rounding bound.
        return {"series": out, "kind": "rsi", "length": n,
                "decimals": RSI_DECIMALS,
                # WHICH FILE THIS WAS COMPUTED FROM. The client compares it with
                # the file the candles came from and refuses to draw the pane if
                # they differ - a pane over different bars than the chart is not
                # a pane of that chart.
                "bar_source": bar_source, "bars": len(bars),
                # The dataset this was computed from, not merely which file it
                # came from. The client refuses to draw unless this equals the
                # digest of the bars the CANDLES were drawn from.
                "bars_digest": bars_digest(bars),
                "method": "Wilder smoothing (Pine ta.rsi definition)"}, None

    if kind == "macd":
        # SMA seed, stable EMA arithmetic, and warm-up until both series exist.
        def ema(vals, span):
            """PyneCore's ta.ema: sma seed, `prev + alpha*(src - prev)` step.

            Returns a list aligned to `vals` with None before the seed bar, so
            the absence is carried rather than filled in.
            """
            span = int(span)
            if span < 1 or len(vals) < span:
                return [None] * len(vals)
            k = 2.0 / (span + 1.0)
            out = [None] * len(vals)
            prev = sum(vals[:span]) / span
            out[span - 1] = prev
            for i in range(span, len(vals)):
                prev = prev + k * (vals[i] - prev)
                out[i] = prev
            return out

        f_i, s_i, g_i = int(fast), int(slow), int(signal)
        ef, es = ema(closes, f_i), ema(closes, s_i)
        # macd exists only where BOTH emas do.
        macd = [None if (a is None or b is None) else a - b for a, b in zip(ef, es)]
        # The signal ema runs over the macd series with its na prefix removed -
        # its seed is the sma of the first `signal` REAL macd values, which is
        # what ta.ema does when it skips na bars.
        real = [(i, v) for i, v in enumerate(macd) if v is not None]
        sig = [None] * len(macd)
        if real:
            sig_vals = ema([v for _, v in real], g_i)
            for (i, _), sv in zip(real, sig_vals):
                sig[i] = sv
        out = []
        for i in range(len(times)):
            if macd[i] is None:
                continue                      # the engine reports nothing here
            point = {"time": times[i], "macd": round(macd[i], RSI_DECIMALS)}
            if sig[i] is not None:
                point["signal"] = round(sig[i], RSI_DECIMALS)
                point["hist"] = round(macd[i] - sig[i], RSI_DECIMALS)
            out.append(point)
        # Same declared contract as the RSI branch: the parameters that produced
        # the series and the precision it is serialised at. A consumer that has to
        # infer either is one bad inference away from a confident wrong answer.
        return {"series": out, "kind": "macd",
                "fast": int(fast), "slow": int(slow), "signal": int(signal),
                "decimals": RSI_DECIMALS,
                "bar_source": bar_source, "bars": len(bars),
                "bars_digest": bars_digest(bars),
                "method": f"EMA {fast}/{slow}, signal {signal}"}, None

    return None, f"unknown indicator: {kind}"

def load_best_run(symbol):
    """Read the highest-profit-factor local ledger configuration with at least 40 trades.
    
    Prefer engine-generated rows; report fallback status if only other rows exist.
    This descriptive ledger lookup does not establish predictive performance."""
    if not os.path.isfile(DB_PATH):
        return None, f"Database not found: {DB_PATH}"
    SELECT = """
            SELECT combo, phase, exit_mode, timeframe, profit_factor, total_trades,
                   gross_profit, gross_loss, net_pnl, net_pct, max_dd, max_dd_pct,
                   win_rate_pct, winners, ts, engine
            FROM runs
            WHERE symbol = ? AND total_trades >= 40 {extra}{scope}
            ORDER BY profit_factor DESC
            LIMIT 1
            """
    scope_sql, scope_args = scope_clause()
    SELECT = SELECT.replace("{scope}", scope_sql)
    try:


        con = sqlite3.connect(
            "file:%s?mode=ro" % str(DB_PATH).replace("\\", "/"),
            uri=True)
        con.row_factory = sqlite3.Row
        cur = con.cursor()
        cur.execute(SELECT.format(extra="AND engine = 'pynecore'"),
                    (symbol,) + scope_args)
        row = cur.fetchone()
        if row is None:


            cur.execute(SELECT.format(extra=""), (symbol,) + scope_args)
            row = cur.fetchone()
        con.close()
        if row is None:
            return None, (
                f"No rows in `runs` for symbol='{symbol}' with total_trades >= 40. "
                f"Check that the symbol is stored plain (e.g. 'DEMO') not prefixed."
            )
        return dict(row), None
    except Exception as e:
        return None, f"Error querying {DB_PATH}: {e}"


def _scanner_db():
    """Read-only connection - a sweep may be appending to pine-lab.db right now
    and this page must never take a write lock on it."""
    return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=10)


def scanner_filters():
    """Distinct strategy/engine/window values actually present in `runs` -
    the scanner's dropdowns are built from real data, not a guess."""
    con = _scanner_db()
    try:
        cur = con.cursor()
        _sc, _sa = scope_clause()
        vals = lambda col: [r[0] for r in cur.execute(
            f"SELECT DISTINCT {col} FROM runs WHERE {col} IS NOT NULL{_sc} "
            f"ORDER BY 1", _sa)]
        return vals("strategy"), vals("engine"), vals("window")
    finally:
        con.close()


def _window_stat(rows_by_key, symbol, window):
    """PF_BAR pass-rate for one symbol within one window (TRAIN or TEST), or
    None if this symbol has no qualifying rows in that window."""
    pfs = rows_by_key.get((symbol, window))
    if not pfs:
        return None
    share = sum(1 for pf in pfs if pf >= PF_BAR) / len(pfs)
    return {"configs": len(pfs), "share_ge2": round(share, 3), "passes": share >= PASS_SHARE}


def scanner_rows(strategy, engine, window, min_trades):
    """One row per symbol: distribution stats for (strategy, engine, window),
    plus a TRAIN/TEST consistency check that ignores the window filter above -
    consistency is the whole point and must never be filtered away by it."""
    con = _scanner_db()
    try:
        cur = con.cursor()
        _sc, _sa = scope_clause()
        main_rows = cur.execute(
            """SELECT symbol, profit_factor, total_trades FROM runs
               WHERE strategy = ? AND engine = ? AND window = ?
                 AND total_trades >= ? AND profit_factor IS NOT NULL""" + _sc,
            (strategy, engine, window, min_trades) + _sa,
        ).fetchall()
        tt_rows = cur.execute(
            """SELECT symbol, window, profit_factor FROM runs
               WHERE strategy = ? AND engine = ? AND window IN ('TRAIN', 'TEST')
                 AND total_trades >= ? AND profit_factor IS NOT NULL""" + _sc,
            (strategy, engine, min_trades) + _sa,
        ).fetchall()
    finally:
        con.close()

    by_symbol = {}
    for symbol, pf, trades in main_rows:
        by_symbol.setdefault(symbol, {"pfs": [], "trades": []})
        by_symbol[symbol]["pfs"].append(pf)
        by_symbol[symbol]["trades"].append(trades)

    by_symbol_window = {}
    for symbol, win, pf in tt_rows:
        by_symbol_window.setdefault((symbol, win), []).append(pf)

    out = []
    for symbol, d in by_symbol.items():
        pfs, trades = d["pfs"], d["trades"]
        clears = sum(1 for pf in pfs if pf >= PF_BAR)
        train = _window_stat(by_symbol_window, symbol, "TRAIN")
        test = _window_stat(by_symbol_window, symbol, "TEST")
        if train is None or test is None:
            consistency = "N/A"
        elif train["passes"] and test["passes"]:
            consistency = "BOTH"
        elif train["passes"]:
            consistency = "TRAIN-ONLY"
        elif test["passes"]:
            consistency = "TEST-ONLY"
        else:
            consistency = "NEITHER"
        out.append({
            "symbol": symbol,
            "configs": len(pfs),
            "median_pf": round(statistics.median(pfs), 3),
            "best_pf": round(max(pfs), 3),
            "share_ge2": round(clears / len(pfs), 3),
            "median_trades": statistics.median(trades),
            "train": train,
            "test": test,
            "consistency": consistency,
        })
    out.sort(key=lambda r: (-r["share_ge2"], -r["best_pf"]))
    return out


# Accept either name. PINELAB_JWT_SECRET is what the container will set;
# SUPABASE_JWT_SECRET is what the Supabase dashboard calls it, and a copy-paste
# of the dashboard name should not silently produce an unauthenticated server.
JWT_SECRET = (os.environ.get("PINELAB_JWT_SECRET")
              or os.environ.get("SUPABASE_JWT_SECRET") or "")
# The ONLY algorithm accepted. `alg: none` and an RS256 header signed with the
# public key are the two classic JWT forgeries; both are rejected here by
# comparing the header's alg against this constant before any HMAC is computed.
AUTH_ALG = "HS256"
# Supabase puts "authenticated" in aud for a signed-in user.
JWT_AUD = os.environ.get("PINELAB_JWT_AUD", "authenticated")


REQUIRE_AAL2 = os.environ.get("PINELAB_REQUIRE_AAL2", "1") != "0"


TWO_FACTOR = os.environ.get("PINELAB_2FA", "1") != "0"
# Loopback unless told otherwise. Behind the Cloudflare tunnel this becomes
# 0.0.0.0, and that is exactly the case where a missing secret must be fatal.
BIND_HOST = os.environ.get("PINELAB_BIND", "127.0.0.1")
SESSION_COOKIE = "pl_session"
LOCAL_MODE = os.environ.get("PINELAB_LOCAL_MODE") == "1"
TAILSCALE_HOST = os.environ.get("PINELAB_TAILSCALE_HOST", "") if LOCAL_MODE else ""
TAILSCALE_USER = os.environ.get("PINELAB_TAILSCALE_USER", "") if LOCAL_MODE else ""
_LOCAL_IMPORT_LOCK = threading.Lock()


LEDGER_SCOPE = (os.environ.get("PINELAB_LEDGER_SCOPE") or "shared").strip().lower()
if LEDGER_SCOPE not in ("shared", "owner", "strict"):
    sys.exit("FATAL: PINELAB_LEDGER_SCOPE must be shared, owner or strict "
             "(got %r). Refusing to guess which one you meant." % LEDGER_SCOPE)


def _parse_actor_map(raw):
    """sub=ledgerActor pairs. The Supabase subject and the historical ledger
    name are different strings and NOTHING in the database connects them."""
    out = {}
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            sys.exit("FATAL: PINELAB_ACTOR_MAP entry %r is not sub=actor" % part)
        sub, actor = part.split("=", 1)
        sub, actor = sub.strip(), actor.strip()
        if not sub or not actor:
            sys.exit("FATAL: PINELAB_ACTOR_MAP entry %r has an empty subject "
                     "or actor" % part)
        if sub in out:
            # Two entries for one subject means the last one silently wins,
            # and which one that is depends on string order nobody reads.
            sys.exit("FATAL: PINELAB_ACTOR_MAP names subject %r twice" % sub)
        out[sub] = actor
    return out


ACTOR_MAP = _parse_actor_map(os.environ.get("PINELAB_ACTOR_MAP"))

# One thread per request under ThreadingHTTPServer, so a thread-local carries
# the resolved identity to the query helpers without threading it through
# every signature. A request with nothing bound gets None, which the helpers
# treat as "no scoping" only in shared mode.
_REQ = threading.local()


def set_request_actor(sub):
    _REQ.actor = ACTOR_MAP.get(sub, ("user:%s" % sub) if sub else None)
    _REQ.sub = sub


def current_ledger_actor():
    return getattr(_REQ, "actor", None)


def scope_clause(alias=""):
    """(sql, params) restricting a `runs` query to the caller's rows.

    shared -> no restriction, by design and by default.
    owner  -> restricted to the mapped actor; an unmapped subject falls back
              to its own user:<sub>, which is correct for a NEW user.
    strict -> owner, and an unmapped subject gets a clause that matches
              NOTHING rather than silently widening.
    """
    if LEDGER_SCOPE == "shared":
        return "", ()
    col = (alias + "." if alias else "") + "actor"
    who = current_ledger_actor()
    if who is None:
        # 🔴 NO IDENTITY IN A RESTRICTED MODE MEANS NO ROWS, in owner as well
        # as strict. The first version returned an UNRESTRICTED clause for
        # owner - so any path reaching a ledger query without a bound subject
        # (auth disabled, a public route, a helper called from elsewhere) got
        # the whole table back while the operator believed scoping was on.
        # "Restricted" that silently widens is the fail-open shape again.
        return " AND 1 = 0", ()
    return " AND %s = ?" % col, (who,)


# Public values the login page needs. The ANON key is designed to be public
# (it is shipped in every Supabase browser app); the SERVICE key is not and is
# never read by this file. If you are about to put a service key in either of
# these variables, stop.
SUPABASE_URL = (os.environ.get("PINELAB_SUPABASE_URL") or "").rstrip("/")
SUPABASE_ANON_KEY = os.environ.get("PINELAB_SUPABASE_ANON_KEY") or ""

# Served without a session, because they ARE the front door. /api/login is
# here for the same reason /login.html is: requiring a session to create a
# session is a door that only opens from inside.
PUBLIC_PATHS = ("/login.html", "/auth.js", "/api/session", "/favicon.ico",
                "/api/login", "/api/logout")
# Unauthenticated requests for these get the login PAGE (200 + login.html), not
# a 401: they are the URLs a human types or bookmarks.
APP_HTML_PATHS = ("/", "/index.html", "/scanner.html")


STATE_CHANGING_METHODS = ("POST", "PUT", "DELETE", "PATCH")


def auth_enabled():
    """True when requests are actually gated.

    One function so the startup banner and the request path can never disagree
    about whether the gate is on - a banner that says ENFORCED over a server
    that is not is worse than no banner.
    """
    if os.environ.get("PINELAB_AUTH_MODE") == "off":
        return False
    return bool(JWT_SECRET)


def _b64url_decode(seg):
    pad = "=" * (-len(seg) % 4)
    return base64.urlsafe_b64decode(seg + pad)


def verify_session_token(token):
    """Return (claims, None) for a good token, (None, reason) for anything else.

    Every rejection carries a MACHINE-READABLE reason because the failures are
    not interchangeable: "your second factor is missing" needs a different
    screen from "your session expired", and both differ from "this token is
    forged".
    """
    if not JWT_SECRET:
        return None, "no_secret"
    if not token or token.count(".") != 2:
        return None, "malformed"
    h_b64, p_b64, s_b64 = token.split(".")
    try:
        header = json.loads(_b64url_decode(h_b64))
        payload = json.loads(_b64url_decode(p_b64))
        sig = _b64url_decode(s_b64)
    except Exception:
        return None, "malformed"
    if not isinstance(header, dict) or not isinstance(payload, dict):
        return None, "malformed"
    # Checked BEFORE the HMAC, so an `alg: none` token never reaches a
    # comparison it could win by supplying an empty signature.
    if header.get("alg") != AUTH_ALG:
        return None, "bad_alg"
    expected = hmac.new(JWT_SECRET.encode("utf-8"),
                        (h_b64 + "." + p_b64).encode("ascii"),
                        hashlib.sha256).digest()
    if not hmac.compare_digest(expected, sig):
        return None, "bad_signature"
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)):
        return None, "no_exp"
    if time.time() >= exp:
        return None, "expired"
    if JWT_AUD and payload.get("aud") != JWT_AUD:
        return None, "bad_aud"
    if not payload.get("sub"):
        return None, "no_sub"
    if REQUIRE_AAL2 and payload.get("aal") != "aal2":
        return None, "mfa_required"
    return payload, None


# --------------------------------------------------------------------------
# LOCAL TWO-FACTOR LOGIN
#
# The login PAGE already existed and already asks for a password and then a
# six-digit code. What did not exist was anything to serve those two calls
# without Supabase, and Supabase credentials have been unanswered for 24 ticks.
#
# 🔴 THIS MINTS THE COOKIE THE EXISTING GATE ALREADY VERIFIES. It does not add
# a second verification path: `verify_session_token` above is unchanged, and a
# token from here passes it or the login is broken. The decision about whether
# BOTH factors were really presented lives in tools/lab_totp.py, reviewed to
# VERDICT: APPROVED over five rounds, and is not copied here.
#
# 🔴 THE ADMISSION BUDGET IS THIS ROUTE'S FIRST OBLIGATION, named by that
# review: the per-account throttle inside the issuer bounds GUESSING, not WORK.
# Every admitted request pays for scrypt on purpose - skipping it for unknown
# identities is an account-existence oracle - so an unauthenticated caller can
# buy CPU with made-up names unless something at the boundary says no. Two
# controls, both cheap and both BEFORE any hashing:
#   1. a per-IP attempt budget, so one source cannot flood with fresh names
#   2. a hard cap on CONCURRENT hashing, refusing with 503 rather than queueing
LOGIN_ENABLED = os.environ.get("PINELAB_LOCAL_LOGIN", "1") != "0"
LOGIN_ACCOUNTS_DB = os.environ.get("PINELAB_ACCOUNTS_DB") or ""
LOGIN_STATE_DB = os.environ.get("PINELAB_LOGIN_STATE_DB") or ""


LOGIN_TTL = int(os.environ.get("PINELAB_SESSION_TTL") or 7 * 86400)
SESSION_TTL_CHOICES = (3600, 86400, 7 * 86400, 30 * 86400)
# Per IP, and deliberately looser than the per-account budget: two people
# behind one address must not lock each other out, while a single source still
# cannot run a dictionary through the door.
LOGIN_IP_LIMIT = int(os.environ.get("PINELAB_LOGIN_IP_LIMIT") or 20)
def canon_ip(text):
    """An address in ONE canonical spelling, or None if it is not an address.

    🔴 EXACT STRING COMPARISON WAS BRITTLE IN A WAY THAT FAILS OPEN ON
    AVAILABILITY. A peer arriving as `::ffff:10.0.0.7` does not equal the
    configured `10.0.0.7`, so the proxy would not be recognised, every caller
    would share its budget again, and the lockout this fix exists to stop would
    come straight back - silently, because nothing errors. Dual-stack listeners
    hand out v4-mapped addresses routinely.

    Returning None for anything that is not an address is deliberate: a hop
    like `10.0.0.9:51823`, or a hostname, or junk, must NOT be quietly skipped
    past into an attacker-controlled prefix.
    """
    try:
        addr = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    if addr.version == 6 and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return str(addr)


def _load_trusted_proxies():
    """Addresses whose X-Forwarded-For this deployment will believe.

    UNSET BY DEFAULT, which reproduces the old behaviour exactly: with no proxy
    named, _client_ip() returns the socket peer and no header is ever read.

    A CIDR or a hostname is REFUSED AT STARTUP rather than silently matching
    nothing. Silently matching nothing is the same outage as not configuring it
    at all, and an operator who wrote a netmask believes they configured it.
    """
    raw = [p.strip() for p in
           (os.environ.get("PINELAB_TRUSTED_PROXY") or "").split(",")
           if p.strip()]
    out = set()
    for entry in raw:
        canon = canon_ip(entry)
        if canon is None:
            sys.exit(
                "FATAL: PINELAB_TRUSTED_PROXY entry %r is not a plain IP "
                "address. A CIDR range or hostname is not supported here - it "
                "would match nothing and silently restore the shared-budget "
                "lockout. Name each proxy address explicitly." % entry)
        out.add(canon)
    return frozenset(out)


TRUSTED_PROXIES = _load_trusted_proxies()
# How many requests may be hashing AT ONCE. scrypt at n=2**14 is ~16 MB and
# tens of milliseconds; unbounded concurrency turns that into the outage.
LOGIN_SLOTS = threading.BoundedSemaphore(
    int(os.environ.get("PINELAB_LOGIN_CONCURRENCY") or 2))
_LOGIN_LOCK = threading.Lock()
_LOGIN = {}


LOGIN_SCOPE = (os.environ.get("PINELAB_LOGIN_SCOPE")
               or "account+address").strip()
_LOGIN_SCOPES = ("account", "account+address")
if LOGIN_SCOPE not in _LOGIN_SCOPES:
    sys.exit("FATAL: PINELAB_LOGIN_SCOPE=%r is not one of %s. Refusing to "
             "guess which rate-limit policy was meant."
             % (LOGIN_SCOPE, list(_LOGIN_SCOPES)))

# 🔴 HASHED, NOT JOINED. A joined key needs a separator; a separator needs a
# rule for identities that contain it; and the first version's rule was to fall
# back to the identity-only budget - SILENTLY restoring the very lockout this
# exists to stop, on exactly the account an attacker could choose to provoke it
# on. Hashing removes the question: no separator, so no pair can collide with
# another, and no crafted identity reaches someone else's key. The digest is
# hex, so it can never contain the NUL that SqliteThrottle uses to fence its
# namespace (decision #356).
_SCOPE_TAG = "ai:"


def login_throttle_key(identity, client_ip):
    'Whose account budget this attempt spends.'
    if LOGIN_SCOPE == "account":
        return None
    return _SCOPE_TAG + hashlib.sha256(
        identity.encode("utf-8") + b"\x00" + client_ip.encode("utf-8")
    ).hexdigest()


_LOGIN_LOG_UNSAFE = re.compile(r"[^A-Za-z0-9._@+:-]")


def scrub_for_log(value, limit=64):
    """Make an attacker-supplied string safe to put on a log LINE.

    🔴 THE IDENTITY COMES STRAIGHT OUT OF THE REQUEST BODY - up to 320
    characters of anything - and goes into a line-oriented file. A newline in
    it FORGES A WHOLE LOG LINE (CWE-117): somebody could submit an identity
    containing a line break and write their own "LOGIN outcome=ok" entry
    underneath their failure. Everything outside a conservative allowlist
    becomes '?', so the line count stays honest and one attempt is always
    exactly one line.

    A truncated value is marked with '~' rather than silently shortened - a
    log that quietly drops the end of a string can make two different
    identities look like the same one.
    """
    if not isinstance(value, str) or not value:
        # "(none)" rather than "-", because "-" IS A LEGAL IDENTITY and the two
        # would otherwise be indistinguishable. Brackets cannot survive the
        # allowlist, so this marker can never be forged by a real value.
        return "(none)"
    safe = _LOGIN_LOG_UNSAFE.sub("?", value[:limit])
    if safe == value:
        return safe
    # 🔴 A MANGLED VALUE IS AMBIGUOUS WITHOUT THIS. "alice/bob", "alice bob"
    # and "alice?bob" all scrub to the same text, and two 65-character
    # identities differing only in the last byte truncate to the same 64. The
    # marker says information was LOST; it does not say WHICH value was lost.
    # A short digest of the FULL submitted string restores that, so two
    # different attempts can never be read as one.
    return (safe + ("~" if len(value) > limit else "") + "#"
            + hashlib.sha256(value.encode("utf-8", "replace")).hexdigest()[:8])


# The access log builds its stamp from BaseHTTPRequestHandler.monthname, a
# hardcoded table, so it is locale-INDEPENDENT. strftime("%b") is not, and two
# producers writing different month names into one file is a defect waiting on
# a non-English locale. Same table, same format, one file.
_LOGIN_MONTHS = (None, "Jan", "Feb", "Mar", "Apr", "May", "Jun",
                 "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _login_stamp():
    t = time.localtime()
    return "%02d/%3s/%04d %02d:%02d:%02d" % (t.tm_mday, _LOGIN_MONTHS[t.tm_mon],
                                             t.tm_year, t.tm_hour, t.tm_min, t.tm_sec)


def log_login_event(outcome, identity, ip, detail="", verified=False):
    'One line per login attempt, with a NAME on it.'
    sys.stderr.write("%s LOGIN outcome=%s %s=%s ip=%s%s\n" % (
        _login_stamp(),
        scrub_for_log(outcome, 32),
        "subject" if verified else "submitted",
        scrub_for_log(identity),
        scrub_for_log(ip, 45),
        (" detail=" + scrub_for_log(detail, 48)) if detail else ""))


def login_available():
    """True when /api/login can actually mint a session.

    One function, like auth_enabled(), so the banner and the route cannot
    disagree. No secret means no cookie the gate would accept, so the honest
    answer is "off" rather than a 500 at the moment someone tries to sign in.
    """
    return bool(LOGIN_ENABLED and JWT_SECRET)


class _NoCodeReplayCheck(object):
    'The high-water store for PASSWORD-ONLY mode (PINELAB_2FA=0): no-op.'

    def consume(self, actor, counter):
        return True


def login_issuer():
    """The shared Issuer, built once. Never logs a secret."""
    with _LOGIN_LOCK:
        if not _LOGIN:
            import lab_accounts
            import lab_totp
            accounts = lab_accounts.SqliteAccountStore(
                LOGIN_ACCOUNTS_DB or lab_accounts.DEFAULT_DB)
            state = LOGIN_STATE_DB or os.path.join(
                os.path.dirname(accounts.path), "pine-lab-login-state.db")
            _LOGIN["issuer"] = lab_totp.Issuer(
                None, None, accounts,
                (lab_totp.SqliteHighWater(state) if TWO_FACTOR
                 else _NoCodeReplayCheck()),
                lab_totp.SqliteThrottle(state, namespace="user"),
                signer=lab_totp.Hs256Signer(JWT_SECRET))


            _LOGIN["ip"] = lab_totp.SqliteThrottle(state, limit=LOGIN_IP_LIMIT,
                                                   namespace="ip")
            _LOGIN["accounts"] = accounts
    return _LOGIN["issuer"], _LOGIN["ip"]


def session_cookie_header(token, ttl=None):
    """The Set-Cookie line for a freshly minted session.

    🔴 HttpOnly so script cannot read it, SameSite=Strict so another site
    cannot ride it, and Secure whenever this is not bound to loopback - which
    is exactly the tunnel case where the cookie crosses a network.
    """
    parts = ["%s=%s" % (SESSION_COOKIE, token), "Path=/", "HttpOnly",
             "SameSite=Strict", "Max-Age=%d" % (ttl or LOGIN_TTL)]
    # 🔴 SECURE BY DEFAULT, AND *NOT* DERIVED FROM THE BIND ADDRESS. The first
    # version added Secure only when BIND_HOST was not loopback - which gets it
    # exactly backwards for the deployment this is for: a public HTTPS tunnel
    # terminates TLS and forwards to 127.0.0.1, so the cookie crossing the
    # public internet would have been the one WITHOUT Secure. The backend's
    # bind address says nothing about the browser's transport. Dropping it is
    # now a deliberate development choice that has to be typed out.
    if os.environ.get("PINELAB_COOKIE_INSECURE") != "1":
        parts.append("Secure")
    return "; ".join(parts)


# --------------------------------------------------------------------------
# LOCAL SETTINGS + APP STATUS (release 3). Settings live in home/settings.json,
# the file pinelab_backup already backs up through its field allowlist
# (_SETTINGS_ALLOWED_FIELDS) - not a new store. home is the packaged app's
# data dir (configure_add_symbol), or PINELAB_HOME for a scratch stack; a bare
# dev run has neither, and then settings are read-only defaults.
# --------------------------------------------------------------------------
_SETTINGS_LOCK = threading.Lock()


def _app_home():
    home = _ADD_SYMBOL_HOME or os.environ.get("PINELAB_HOME")
    return str(home) if home else None


def read_settings():
    home = _app_home()
    if not home:
        return {}
    try:
        with open(os.path.join(home, "settings.json"), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_settings(changes):
    """Merge `changes` into settings.json atomically. False when there is no
    home to write to (bare dev run)."""
    home = _app_home()
    if not home:
        return False
    with _SETTINGS_LOCK:
        data = read_settings()
        data.update(changes)
        path = os.path.join(home, "settings.json")
        tmp = path + ".tmp-%d" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, sort_keys=True)
        os.replace(tmp, path)
    return True


def session_ttl():
    """Seconds a NEW login lasts: the user's choice if valid, else LOGIN_TTL."""
    v = read_settings().get("session_ttl")
    return v if v in SESSION_TTL_CHOICES and not isinstance(v, bool) else LOGIN_TTL


def app_status():
    '{"current": {version, release_no}, "staged": {version, release_no} | None}.'
    if PROJECT_DIR not in sys.path:
        sys.path.insert(0, PROJECT_DIR)
    import pinelab_runtime
    current = {"version": pinelab_runtime.APP_VERSION, "release_no": None}
    home = _app_home()
    if not home:
        return {"current": current, "staged": None}
    import pinelab_supervisor as sup
    try:
        state = sup.read_state(home)
    except Exception:
        return {"current": current, "staged": None}
    active = state.get("active") or {}
    if isinstance(active.get("version"), str):
        current = {"version": active["version"],
                   "release_no": active.get("release_no")}
    floor = max(state.get("max_accepted_release", 0),
                active.get("release_no") or 0)
    staged = None
    for rel, p in sorted(sup._list_staged_dirs(home), reverse=True):
        if rel <= floor:
            break
        try:
            with open(p, "r", encoding="utf-8") as f:
                ver = json.load(f).get("version")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(ver, str) and sup._VERSION_RE.match(ver):
            staged = {"version": ver, "release_no": rel}
            break
    return {"current": current, "staged": staged}


ENGINE_MAX_RESPONSE = 32 << 20


ALLOW_OPEN_TAILNET = os.environ.get("PINELAB_ALLOW_OPEN_TAILNET") == "1"


PROXY_EVIDENCE_PREFIXES = (("x-forwarded-", "X-Forwarded-*"),
                           ("tailscale-user-", "Tailscale-User-*"))
PROXY_EVIDENCE_EXACT = (("x-real-ip", "X-Real-IP"),
                        ("forwarded", "Forwarded"))

ENGINE_KEY_PEM = os.environ.get("PINELAB_ENGINE_KEY_PEM", "").strip()
ENGINE_KEY_KID = os.environ.get("PINELAB_ENGINE_KEY_KID", "").strip()


ENGINE_JWT_ISS = os.environ.get("PINELAB_ENGINE_JWT_ISS", "").strip()
# The engine's audience default is "authenticated"; keep them equal by default.
ENGINE_JWT_AUD = os.environ.get("PINELAB_ENGINE_JWT_AUD", "").strip() or JWT_AUD
# 🔴 SHORT, BECAUSE A BEARER IS REPLAYABLE FOR ITS WHOLE WINDOW.
# This is minted and forwarded immediately; the engine authenticates at request
# ADMISSION, so the token does not need to stay valid for the length of the
# response. 300s was chosen against proxy_engine's 120s socket timeout, which
# review correctly pointed out is the wrong quantity to size it against. 90s
# covers admission plus the engine's own 30s leeway with room for clock skew,
# ACCEPTANCE WINDOW IS 90+30 = ~120s, down from 300+30 = ~330s - a 64%
# reduction, not the 70% an earlier version of this comment claimed by
# comparing the TTLs and forgetting the leeway applies to both.
ENGINE_TOKEN_TTL = 90
# 🔴 THERE IS DELIBERATELY NO SERVICE SUBJECT.
# A boot-time credential was built here and then removed: the engine cannot
# restrict a token to one route, so a credential minted for a startup ledger
# check would have been accepted on every protected operation while claiming
# an assurance level no second factor had earned. The boot check reports
# UNVERIFIED against a gated engine instead. If a service identity is ever
# wanted it needs an engine-side authorization boundary FIRST - a service
# audience that ordinary routes reject - not a subject string here.

_ENGINE_SIGNER = None


def engine_auth_ready():
    """True when this process can mint a token the engine will accept.

    One function, like auth_enabled() and login_available(), so the boot banner
    and the request path cannot disagree about whether engine auth is on.
    """
    return bool(ENGINE_KEY_PEM and ENGINE_KEY_KID)


def _engine_private_pem():
    'The PEM itself, accepting either spelling.'
    raw = ENGINE_KEY_PEM
    if raw.startswith("-----BEGIN"):
        return raw.encode("ascii")
    import base64
    return base64.b64decode(raw)


def engine_signer():
    """One cached ES256 signer. Never an Issuer - see the note above."""
    global _ENGINE_SIGNER
    if _ENGINE_SIGNER is None:
        with _LOGIN_LOCK:
            if _ENGINE_SIGNER is None:
                # Imported here, not at module scope, the same way
                # login_issuer() does it - lab_totp lives in tools/ and the
                # path is arranged before first use, not at import time.
                import lab_totp
                _ENGINE_SIGNER = lab_totp.Es256Signer(
                    _engine_private_pem(), ENGINE_KEY_KID)
    return _ENGINE_SIGNER


def mint_engine_token(sub, ttl=ENGINE_TOKEN_TTL):
    'Refuses on a falsy sub rather than minting an anonymous token. A missing subject is a bug in the caller, not a guest.'
    if not sub:
        raise ValueError("refusing to mint an engine token with no subject")
    if not engine_auth_ready():
        raise RuntimeError("engine auth is not configured")
    now = int(time.time())


    claims = {"sub": sub, "aud": ENGINE_JWT_AUD, "aal": "aal2",
              "amr": ["pwd", "otp"],
              # iat is backdated the same 5 seconds Issuer.issue uses, so a
              # small clock skew between the two containers cannot make a
              # freshly minted token look future-dated.
              "iat": now - 5, "exp": now + ttl}
    if ENGINE_JWT_ISS:
        claims["iss"] = ENGINE_JWT_ISS
    return engine_signer().sign(claims)


def _engine_auth_header(req, sub=None):
    """Attach every credential this process holds for the engine, or
    attach nothing and say why in the caller.

    Returns True when the ES256 identity bearer was set (unchanged
    contract - callers that only cared about that keep working). The M1
    access token (if configured) is attached independently of it, on its
    own header, so a packaged exe with no Supabase identity configured at
    all - engine_auth_ready() False - still sends its per-launch token.
    Deliberately does NOT raise when either is unconfigured: an ungated
    engine is a legitimate local setup, and a viewer that refused to run
    against one would be unusable in development.
    """
    if ENGINE_ACCESS_TOKEN:
        req.add_header(ENGINE_ACCESS_TOKEN_HEADER, ENGINE_ACCESS_TOKEN)
    if not engine_auth_ready():
        return False
    who = sub if sub is not None else getattr(_REQ, "sub", None)
    req.add_header("Authorization", "Bearer " + mint_engine_token(who))
    return True


class _NoEngineRedirect(urllib.request.HTTPRedirectHandler):
    'Refuse every redirect from the engine.'

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# No ProxyHandler entries: the engine is loopback, and an ambient HTTP_PROXY
# in the environment would otherwise put a third party inside this hop.
_ENGINE_OPENER = urllib.request.build_opener(
    _NoEngineRedirect, urllib.request.ProxyHandler({}))


ENGINE_PROXY_PREFIX = "/api/engine/"


BACKTEST_MAX_INFLIGHT = int(os.environ.get("PINELAB_BACKTEST_MAX_INFLIGHT") or 3)
_BT_INFLIGHT = {}
_BT_LOCK = threading.Lock()


def backtest_admit(key):
    with _BT_LOCK:
        if _BT_INFLIGHT.get(key, 0) >= BACKTEST_MAX_INFLIGHT:
            return False
        _BT_INFLIGHT[key] = _BT_INFLIGHT.get(key, 0) + 1
        return True


def backtest_release(key):
    with _BT_LOCK:
        n = _BT_INFLIGHT.get(key, 0) - 1
        if n > 0:
            _BT_INFLIGHT[key] = n
        else:
            _BT_INFLIGHT.pop(key, None)
# Only these engine routes are reachable through the viewer. An open proxy
# would hand the whole engine API to anyone the viewer lets in, including
# routes the viewer's gate knows nothing about.
ENGINE_PROXY_ALLOW = {"symbols", "bars", "backtest", "families",
                      "strategy-preview", "strategy-save", "strategy-list",
                      "strategy-get"}


# W2: the run-history routes are served at their own /api paths (not /api/engine/...)
# and forwarded to the engine, which owns the ledger. /api/scanner is untouched.
RUN_API = {"/api/history": "run-history", "/api/leaderboard": "leaderboard"}
RUN_API_ID = re.compile(r"^/api/runs/(\d+)/(replay|star)$")
RUN_ENGINE_NAME = re.compile(r"^(run-history|leaderboard|runs/\d+/(replay|star))$")


def run_api_name(path):
    """The engine route behind a /api run-history path, or None."""
    m = RUN_API_ID.match(path)
    return RUN_API.get(path) or ("runs/%s/%s" % m.groups() if m else None)


def _engine_error_hint(code):
    """What an engine status actually MEANS, for whoever is reading the screen.

    🔴 THIS EXISTS BECAUSE ONE SENTENCE WAS USED FOR EVERY CODE. A 401 - which
    is what every proxied route returns once the engine's auth gate is on -
    rendered as "the multi-strategy route is not live yet", pointing the
    operator at a missing feature instead of a refused credential.

    🔴 OBSERVATIONS, NOT CONCLUSIONS. A first draft said a 401 meant "it is
    reachable and the route exists, but the credential was not accepted". That
    is more than the status carries, and this project's own engine disproves
    it: `viewer/api/main.py` applies `Depends(auth.identity_dependency)` at APP
    level with no exemption list, so the gate answers BEFORE routing and a 401
    is returned for a path that does not exist either. Each line below reports
    what came back and where to look - it never asserts a cause this process
    cannot see.
    """
    if code == 401:
        return ("Upstream returned 401. Check viewer-to-engine"
                " authentication: the viewer sends an Authorization header"
                " only when PINELAB_ENGINE_KEY_PEM and"
                " PINELAB_ENGINE_KEY_KID are set, and the engine verifies an"
                " ES256 JWT whose kid it can find in its JWKS. See"
                " deploy/auth-secrets.md. This"
                " does not tell you whether the route exists.")
    if code == 403:
        return ("Upstream denied access. The request reached the engine and"
                " was refused; the status does not say why.")
    if code == 404:
        return ("Upstream reported the requested resource was not found, so"
                " there is nothing to pick from.")
    if code == 413:
        return "Upstream rejected the request as too large."
    if 500 <= code:
        return ("Upstream reported a server or gateway error. This may be the"
                " engine or something between - check the engine's own log.")
    return "Upstream rejected the request (HTTP %d)." % code


def proxy_engine(sub_path, query, method="GET", body=None, timeout=120):
    'Forward one allowlisted engine call using engine-specific authentication. Refuse redirects, cap response size, and never forward browser session credentials. Backtest callers allow the engine conversion deadline.'
    import urllib.error
    name = sub_path.strip("/")
    if name not in ENGINE_PROXY_ALLOW and not RUN_ENGINE_NAME.match(name):
        return ({"error": "not a proxied engine route: %r" % name}, 404)
    url = ENGINE_BASE + "/" + name + (("?" + query) if query else "")
    req = urllib.request.Request(url, method=method)

    _engine_auth_header(req)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with _ENGINE_OPENER.open(req, data=body, timeout=timeout) as r:
            raw = r.read(ENGINE_MAX_RESPONSE + 1)
            if len(raw) > ENGINE_MAX_RESPONSE:
                return ({"error": "engine response too large"}, 502)
            return (json.loads(raw.decode("utf-8")) if raw else {}, r.status)
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(ENGINE_MAX_RESPONSE + 1)
            if len(raw) > ENGINE_MAX_RESPONSE:
                return ({"error": "engine error body too large"}, 502)
            return (json.loads(raw.decode("utf-8")), exc.code)
        except Exception:
            return ({"error": "engine answered HTTP %d" % exc.code}, exc.code)
    except Exception as exc:
        return ({"error": "engine at %s is unreachable (%s)"
                          % (ENGINE_BASE, exc.__class__.__name__)}, 502)


def cookie_value(cookie_header, name):
    """One cookie out of a Cookie: header, without importing http.cookies.

    Split on ';' then on the FIRST '=' only - a JWT contains no '=' but a
    base64 value could, and splitting on every '=' truncated it.
    """
    if not cookie_header:
        return ""
    for part in cookie_header.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k.strip() == name:
            return v.strip()
    return ""


def assistant_run_families(strategies):
    """Only explicit saved-spec ids from the engine's authoritative catalog."""
    ids = {str(s.get("id", "")) for s in strategies.get("strategies", [])}
    return {i for i in ids if i.startswith("user_") and assistant_codex._FAMILY_RE.fullmatch(i)}


def engine_strategies():
    """The strategy families the ENGINE says it can run, proxied.

    Read at runtime and never hardcoded: another agent is making the engine able
    to run more than one strategy, and a list baked in here would be a second
    source of truth that goes stale the moment theirs changes.

    Returns (payload, http_status). A failure is reported as a failure - the
    caller renders the message on screen. An empty dropdown that looks
    deliberate is how the Scanner page shipped blank.
    """
    import urllib.error


    payload, status = _engine_strategy_list(ENGINE_BASE + "/strategies")
    if status == 200 or payload.get("upstream") != 404:
        return payload, status
    primary = payload.get("error")
    payload, status = _engine_strategy_list(ENGINE_BASE + "/families")
    if status != 200 and primary:
        # Both failed: report BOTH, because "/families also failed" without
        # the original 404 loses the reason we looked there at all.
        payload = dict(payload)
        payload["error"] = "%s (and /strategies: %s)" % (
            payload.get("error", "unknown"), primary)
    return payload, status


def _humanize_family_id(sid):
    """Create a readable fallback label from a saved strategy id."""
    words = str(sid).replace("-", "_").split("_")
    return " ".join(w.capitalize() for w in words if w) or str(sid)


def _engine_strategy_list(url):
    """Ask ONE engine URL for a strategy list. (payload, status)."""
    import urllib.error
    req = urllib.request.Request(url)


    _engine_auth_header(req)
    try:
        with _ENGINE_OPENER.open(req, timeout=5) as r:
            raw_body = r.read(ENGINE_MAX_RESPONSE + 1)
            if len(raw_body) > ENGINE_MAX_RESPONSE:
                return ({"error": "engine response too large",
                         "strategies": []}, 502)
            body = json.loads(raw_body.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # `upstream` carries the ENGINE's status so the caller can tell a
        # missing route (404 - try another path) from a refusal (401) or a
        # fault (500), which must not be retried elsewhere.
        #
        # 🔴 AND THE MESSAGE HAS TO SAY THE SAME THING THE CODE DOES. Every
        # status used to render as "the multi-strategy route is not live yet",
        # so a 401 - the state EVERY route is in once the engine's auth gate is
        # on - read as a feature that had never been built. That is a wrong
        # turn at the very first symptom, and the comment directly above
        # already claimed the distinction the text was throwing away.
        return ({"error": f"engine {url} answered HTTP {exc.code}. "
                          f"{_engine_error_hint(exc.code)}",
                 "upstream": exc.code, "strategies": []}, 502)
    except Exception as exc:
        return ({"error": f"engine at {ENGINE_BASE} is unreachable "
                          f"({exc.__class__.__name__}).", "strategies": []}, 502)
    # Accept either key so this does not break on the other agent's naming.
    raw = body.get("strategies")
    if raw is None:
        raw = body.get("families")
    out = []
    # Saved families may be keyed by id or returned as a list.
    if isinstance(raw, dict):
        for sid, spec in raw.items():
            label = _humanize_family_id(sid)
            if isinstance(spec, dict):
                label = str(spec.get("label") or spec.get("name")
                            or _humanize_family_id(sid))
            out.append({"id": str(sid), "label": label})
        out.sort(key=lambda d: d["id"])
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                out.append({"id": item, "label": _humanize_family_id(item)})
            elif isinstance(item, dict):
                sid = item.get("id") or item.get("name") or item.get("key")
                if sid:
                    out.append({"id": str(sid),
                                "label": str(item.get("label")
                                             or _humanize_family_id(sid))})
    else:
        return ({"error": f"engine {url} answered 200 but with no strategy list "
                          f"(keys: {sorted(body)[:6]}).", "strategies": []}, 502)
    if not out:
        # An empty list is reported as a failure, never as a deliberate-looking
        # empty dropdown - that is how the Scanner page shipped blank.
        return ({"error": f"engine {url} answered 200 but listed zero "
                          f"strategies.", "strategies": []}, 502)
    return ({"strategies": out, "source": url,
             "default": body.get("default"),
             "community_mode": bool(body.get("community_mode"))}, 200)


ASSISTANT_PREFIX = "/api/assistant/"
ASSISTANT_ROUTES = {
    ("POST", "/api/assistant/login/start"): "login/start",
    ("GET", "/api/assistant/login/status"): "login/status",
    ("POST", "/api/assistant/login/cancel"): "login/cancel",
    ("POST", "/api/assistant/logout"): "logout",
    ("POST", "/api/assistant/chat"): "chat",
}

_ASSISTANT_CONVERSATION = re.compile(r"^/api/assistant/conversations/([0-9a-f]{32})(/export)?$")
_ASSISTANT_TURN = re.compile(r"^/api/assistant/turns/([0-9a-f]{32})(/cancel)?$")
_ASSISTANT_HARNESSES = {}
_ASSISTANT_HARNESS_LOCK = threading.Lock()


def assistant_route(method, path):
    known = ASSISTANT_ROUTES.get((method, path))
    if known:
        return known
    if path == "/api/assistant/conversations" and method in ("GET", "POST"):
        return "workflow/conversations"
    if path == "/api/assistant/turns/start" and method == "POST":
        return "workflow/start"
    match = _ASSISTANT_CONVERSATION.fullmatch(path)
    if match and (method == "GET" or (method == "POST" and not match[2])):
        return "workflow/conversation"
    match = _ASSISTANT_TURN.fullmatch(path)
    if match and ((method == "GET" and not match[2]) or (method == "POST" and match[2])):
        return "workflow/turn"
    return None


def assistant_harness():
    """One store/worker registry per profile, outside the served static tree."""
    from assistant_harness import Harness
    profile = os.path.abspath(_app_home() or os.path.dirname(assistant_codex.HOMES_ROOT))
    with _ASSISTANT_HARNESS_LOCK:
        if profile not in _ASSISTANT_HARNESSES:
            def engine_call(name, method, args, timeout):
                # Match the manual /api/engine/backtest admission key exactly.
                key = getattr(_REQ, "sub", None) or "assistant"
                admitted = name != "backtest" or backtest_admit(key)
                if not admitted:
                    return {"error": "Your backtest concurrency limit is reached"}, 429
                try:
                    query = urlencode(args) if method == "GET" else ""
                    body = json.dumps(args, allow_nan=False).encode("utf-8") if method == "POST" else None
                    return proxy_engine(name, query, method=method, body=body, timeout=timeout)
                finally:
                    if name == "backtest":
                        backtest_release(key)
            _ASSISTANT_HARNESSES[profile] = Harness(profile, engine_call, actor_bind=set_request_actor)
        return _ASSISTANT_HARNESSES[profile]


def assistant_workflow_request(sub, method, path, body=b"", query=""):
    """Authenticated handler's JSON-only durable-history/workflow dispatcher."""
    from assistant_store import clean
    harness = assistant_harness()
    data = {}
    if method == "POST" and body:
        def pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError("duplicate JSON field")
                result[key] = value
            return result
        data = json.loads(body.decode("utf-8"), object_pairs_hook=pairs,
                          parse_constant=lambda value: (_ for _ in ()).throw(ValueError("non-finite JSON")))
        if not isinstance(data, dict):
            raise ValueError("send a JSON object")
    if path == "/api/assistant/conversations":
        if method == "GET":
            params = parse_qs(query, keep_blank_values=True)
            if set(params) - {"q", "archived", "limit", "offset"} or any(len(v) != 1 for v in params.values()):
                raise ValueError("expected q, archived, limit and offset only")
            archive = params.get("archived", ["0"])[0]
            limit, offset = params.get("limit", ["50"])[0], params.get("offset", ["0"])[0]
            if archive not in ("0", "1") or not limit.isascii() or not limit.isdigit() or not offset.isascii() or not offset.isdigit() or max(len(limit), len(offset)) > 6:
                raise ValueError("invalid conversation list bounds")
            return {"conversations": harness.store.list(sub, params.get("q", [""])[0], archive == "1", int(limit), int(offset))}, 200
        if set(data) - {"title"} or ("title" in data and (not isinstance(data["title"], str) or len(data["title"]) > 160)):
            raise ValueError("title must be text up to 160 characters")
        return {"conversation": harness.store.create(sub, clean(data.get("title")))}, 201
    match = _ASSISTANT_CONVERSATION.fullmatch(path)
    if match:
        if method == "POST":
            return {"conversation": harness.store.manage(sub, match[1], data)}, 200
        return harness.store.export(sub, match[1]), 200
    if path == "/api/assistant/turns/start":
        if set(data) - {"conversation_id", "question", "context"}:
            raise ValueError("expected conversation_id, question and context only")
        cid = data.get("conversation_id")
        if cid is not None:
            harness.store.conversation(sub, cid)
        return harness.start(sub, data.get("question"), data.get("context"), cid), 202
    match = _ASSISTANT_TURN.fullmatch(path)
    if match:
        if method == "POST":
            if data:
                raise ValueError("cancel takes an empty object")
            return harness.cancel(sub, match[1]), 200
        params = parse_qs(query)
        value = (params.get("after_event") or ["0"])[0]
        if not value.isdigit() or len(value) > 18:
            raise ValueError("after_event must be a nonnegative event id")
        return harness.status(sub, match[1], int(value)), 200
    raise KeyError("not found")


class Handler(BaseHTTPRequestHandler):
    # 🔴 WITHOUT THIS A CLIENT HOLDS A THREAD FOR FREE. socketserver only
    # calls settimeout() when this is set, and it was unset: declaring
    # Content-Length: 10, sending 2 bytes and never closing left rfile.read()
    # blocked indefinitely, one thread per connection under
    # ThreadingHTTPServer. It bounds each socket operation, not the request -
    # the engine call itself does no socket work on this side, so a long
    # backtest is unaffected. BaseHTTPRequestHandler already handles the
    # resulting socket.timeout by closing the connection.
    #
    # NOT COVERED, and stated rather than glossed: this bounds each socket
    # OPERATION, not the request. A client that declares 1 MB and sends one
    # byte every 50 seconds never trips it and holds a thread for as long as
    # it likes. Closing that needs an absolute deadline across reads, which
    # this server does not have. It is a residual weakness, not a regression -
    # before this line there was no bound at all.
    timeout = 60


    write_timeout = 600

    def end_headers(self):
        """Switch from the read budget to the write budget.

        Called by every response path immediately before the body is written,
        so this is the one place that covers them all. protocol_version is
        HTTP/1.0 here, so the connection closes after each response and the
        looser budget cannot carry into the next request's header read.
        """
        try:
            self.connection.settimeout(self.write_timeout)
        except OSError:
            pass
        BaseHTTPRequestHandler.end_headers(self)

    def log_message(self, fmt, *args):
        'One request, one line, WITH THE TIME ON IT.'
        sys.stderr.write("%s %s - %s\n" % (self.log_date_time_string(),
                                           self.address_string(), fmt % args))

    # Below this, gzip costs more than it saves: the deflate header plus a
    # frame nobody splits anyway. Above it, see the numbers on _write.
    GZIP_MIN = 1400

    def _accepts_gzip(self):
        """True only if the client OFFERED gzip.

        🔴 q=0 IS A REFUSAL, NOT AN OFFER. `Accept-Encoding: gzip;q=0` is how
        a client says "not gzip", and a substring test for "gzip" reads it as
        consent. The same applies to `*;q=0`. Parsed rather than searched.
        """
        for part in (self.headers.get("Accept-Encoding") or "").split(","):
            name, _, params = part.strip().lower().partition(";")
            if name.strip() not in ("gzip", "*"):
                continue
            q = 1.0
            for p in params.split(";"):
                k, _, v = p.partition("=")
                if k.strip() == "q":
                    try:
                        q = float(v.strip())
                    except ValueError:
                        q = 0.0
            if q > 0:
                return True
        return False

    def _write(self, body, content_type, status=200, extra_headers=(),
               etag_seed=None):
        'The ONE place a response body is encoded, framed and dated.'
        gz = self._accepts_gzip() and len(body) >= self.GZIP_MIN
        etag = None
        if etag_seed is not None:
            etag = '"%s%s"' % (etag_seed, "-gzip" if gz else "")
            inm = self.headers.get("If-None-Match", "")
            if inm and etag in [t.strip() for t in inm.split(",")]:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache, must-revalidate")
                self.send_header("Vary", "Accept-Encoding")
                for name, value in extra_headers or ():
                    self.send_header(name, value)
                self.end_headers()
                return
        if gz:
            # mtime=0: the same body must be the same bytes on every call, or
            # a byte-comparison of two identical responses would disagree.
            body = gzip.compress(body, 6, mtime=0)
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        if etag is not None:
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache, must-revalidate")
        else:


            self.send_header("Cache-Control", "no-store")
        for name, value in extra_headers or ():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload, status=200, extra_headers=(),
                   revalidate=False):
        '`extra_headers` exists so the login route can set a cookie WITHOUT a second JSON sender. A copy of this would be a second place to forget a Content-Length.'
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        seed = None
        # A validator belongs only on a GET that succeeded. A POST response is
        # not reusable, and a 4xx body is not what the client asked for.
        if revalidate and status == 200 and self.command == "GET":
            seed = hashlib.sha256(body).hexdigest()[:32]
        self._write(body, "application/json", status, extra_headers, seed)

    def _send_file(self, path, content_type):
        'Serve a static asset, and make the browser REVALIDATE it.'
        try:
            with open(path, "rb") as f:
                body = f.read()
        except FileNotFoundError:
            self.send_error(404, f"Not found: {path}")
            return
        # The ETag, the 304 and the gzip negotiation all live in _write now,
        # so a static asset and an API payload cannot disagree about any of
        # them. The seed stays the hash of the file's own bytes.
        self._write(body, content_type, 200, (),
                    hashlib.sha256(body).hexdigest()[:32])

    def _session(self):
        """(claims, reason) for this request's cookie. Never raises."""
        if LOCAL_MODE:
            # The same OS profile can also be reached by its explicitly
            # configured Serve user. The transport guard checks every request.
            transport = self._local_transport()
            if transport:
                return {"sub": "local-profile", "email": TAILSCALE_USER if transport == "tailscale-serve" else "Local profile", "aal": "aal1"}, None
            return None, "local_only"
        claims, reason = verify_session_token(
            cookie_value(self.headers.get("Cookie"), SESSION_COOKIE))
        # 🔴 REVOCATION ON PASSWORD CHANGE. Sessions now last up to 30 days,
        # so a token must die when its account's password changes. A token
        # minted by the LOCAL issuer (amr exactly ["pwd","otp"]; Supabase's
        # amr is a list of objects) carries `pwv`, a fingerprint of the
        # password record it was minted against; set_password/reissue write a
        # fresh salt, so the fingerprint moves and every older token -
        # including pre-pwv tokens - is refused. A deleted account too.
        if claims is not None and claims.get("amr") == ["pwd", "otp"] \
                and login_available():
            try:
                import lab_totp
                login_issuer()
                acct = _LOGIN["accounts"].get(claims.get("email") or "")
                if acct is None or not hmac.compare_digest(
                        str(claims.get("pwv") or ""), lab_totp.pw_version(acct)):
                    return None, "revoked"
            except Exception:
                return None, "revoked"
        return claims, reason

    def _proxy_evidence(self):
        'A fixed FAMILY LABEL for the first proxy header seen, or None.'
        for name in self.headers.keys():
            low = name.lower()
            for prefix, label in PROXY_EVIDENCE_PREFIXES:
                if low.startswith(prefix):
                    return label
            for exact, label in PROXY_EVIDENCE_EXACT:
                if low == exact:
                    return label
        return None

    def _refuse_proxied_while_open(self, path, header):
        """403, in the shape the caller can actually read.

        An XHR gets JSON. A browser asking for the app gets HTML, because the
        person holding the phone has to understand what to do and a wall of
        JSON tells them nothing.

        `header` is a FAMILY LABEL from PROXY_EVIDENCE_PREFIXES/_EXACT - a
        constant this file wrote. It is escaped on the way out regardless, so
        that a later edit which reintroduces caller-controlled text cannot
        become markup. Belt and braces, because the braces are one call.
        """


        self.close_connection = True
        why = ("This server is running with its login disabled, which is only "
               "safe when nothing but this machine can reach it. Your request "
               "arrived through a proxy (%s), so that is not true right now."
               % header)
        fix = ("Set PINELAB_JWT_SECRET and sign in, or - if this exposure is "
               "intended - restart with PINELAB_ALLOW_OPEN_TAILNET=1.")
        if path in APP_HTML_PATHS:
            safe = html.escape(str(header), quote=True)
            body = (
                "<!doctype html><meta charset=utf-8>"
                "<meta name=viewport content='width=device-width,initial-scale=1'>"
                "<title>Pine Lab - refused</title>"
                "<style>body{font:16px/1.5 -apple-system,system-ui,sans-serif;"
                "background:#1e1e1e;color:#dbdbdb;margin:0;padding:24px}"
                "h1{font-size:19px;margin:0 0 12px}code{background:#2f2f2f;"
                "padding:2px 6px;border-radius:4px;font-size:14px}"
                "p{max-width:34em}</style>"
                "<h1>Refused, on purpose</h1><p>%s</p><p>%s</p>"
            ) % (why.replace(str(header), safe),
                 fix.replace("PINELAB_JWT_SECRET",
                                  "<code>PINELAB_JWT_SECRET</code>")
                 .replace("PINELAB_ALLOW_OPEN_TAILNET=1",
                          "<code>PINELAB_ALLOW_OPEN_TAILNET=1</code>"))
            raw = body.encode("utf-8")
            self.send_response(403)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)
        else:
            self._send_json({"error": "refused: reached over a proxy while "
                                      "the login gate is off",
                             "proxy_header": header, "fix": fix}, 403)

    def _expected_origins(self):
        'Local origins for the bound port, plus configured public ones.'
        configured = [o.strip() for o in
                      (os.environ.get("PINELAB_PUBLIC_ORIGIN") or "").split(",") if o.strip()]
        expected = configured + ["http://127.0.0.1:%d" % PORT, "http://localhost:%d" % PORT]
        if not configured:
            expected.append("http://" + (self.headers.get("Host") or ""))
        return expected

    def _origin_is_allowed(self):
        """Whole-Origin comparison - never netloc-only, never fallback on a
        MISSING Origin. Browsers always send one on a cross-origin
        state-changing request, so absence is either not a browser or a
        browser being helped; both are refused the same way."""
        origin = self.headers.get("Origin") or ""
        return bool(origin) and origin in self._expected_origins()

    def _host_is_allowed(self):
        """Host allowlist (M2): 127.0.0.1/localhost at the bound port, or a
        configured public host. Independent of the Origin check above - a
        request cannot pass by setting Origin and Host to the same
        attacker-chosen value, because this compares Host against the
        deployment's OWN known hosts, never against whatever the request
        itself claims its Origin to be."""
        host = (self.headers.get("Host") or "").strip().lower()
        local = ("127.0.0.1:%d" % PORT, "localhost:%d" % PORT,
                 "127.0.0.1", "localhost")
        if host in local:
            return True
        configured_hosts = set()
        for o in (os.environ.get("PINELAB_PUBLIC_ORIGIN") or "").split(","):
            o = o.strip()
            if o:
                configured_hosts.add(o.split("://", 1)[-1].lower())
        return bool(host) and host in configured_hosts

    def _one_header(self, name):
        values = self.headers.get_all(name) or []
        return values[0] if len(values) == 1 else None

    def _local_transport(self):
        """Direct loopback, or an explicit authenticated Tailscale Serve hop.

        Serve must strip/inject its identity headers and connect to this
        loopback listener. Local programs already share this OS profile's
        authority. Forwarded IPs are never used as proof of identity.
        """
        if BIND_HOST != "127.0.0.1" or self.client_address[0] not in ("127.0.0.1", "::1"):
            return None
        site = self.headers.get_all("Sec-Fetch-Site") or []
        if len(site) > 1 or (site and site[0] not in ("none", "same-origin", "same-site")):
            return None
        if len(self.headers.get_all("Origin") or []) > 1:
            return None
        # No underscore spellings can impersonate a proxy trust header.
        # Funnel has no authenticated user identity and is always refused.
        for name in self.headers.keys():
            canonical = name.lower().replace("_", "-")
            if canonical == "tailscale-funnel-request":
                return None
            if "_" in name and (canonical.startswith(("tailscale-user-", "x-forwarded-"))
                                 or canonical in ("x-real-ip", "forwarded")):
                return None
        host = self._one_header("Host")
        local_origins = (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")
        if host in (f"127.0.0.1:{PORT}", f"localhost:{PORT}") and self._proxy_evidence() is None:
            if self.command in STATE_CHANGING_METHODS and self._one_header("Origin") not in local_origins:
                return None
            return "loopback"
        if not TAILSCALE_HOST or not TAILSCALE_USER or host != TAILSCALE_HOST:
            return None
        if (self._one_header("X-Forwarded-Host") != TAILSCALE_HOST
                or self._one_header("X-Forwarded-Proto") != "https"
                or self._one_header("Tailscale-User-Login") != TAILSCALE_USER):
            return None
        known = {"x-forwarded-host", "x-forwarded-proto", "x-forwarded-for",
                 "tailscale-user-login", "tailscale-user-name", "tailscale-user-profile-pic"}
        for name in self.headers.keys():
            low = name.lower()
            if (low.startswith(("x-forwarded-", "tailscale-user-"))
                    or low in ("forwarded", "x-real-ip")):
                if low not in known or len(self.headers.get_all(name) or []) != 1:
                    return None
        if self.command in STATE_CHANGING_METHODS and self._one_header("Origin") != f"https://{TAILSCALE_HOST}":
            return None
        return "tailscale-serve"

    def _local_request(self):
        return self._local_transport() is not None

    def _gate(self, path):
        """The session gate. Returns True if the request may proceed.

        🔴 ONE COPY, CALLED BY EVERY METHOD. This logic used to live inline in
        do_GET, and do_GET was the only method that existed - which is exactly
        why adding do_POST for the engine proxy is the moment it could have
        gone wrong. Codex named this hazard two ticks ago: "another method
        could bypass do_GET's gate". A second method calling a COPY of the
        gate would drift; a second method calling THIS cannot.
        """
        # Bind the caller BEFORE any route runs, so a query helper deeper in
        # the call stack cannot read a stale identity from the previous
        # request on this thread.
        set_request_actor(None)
        local_transport = None
        if LOCAL_MODE:
            local_transport = self._local_transport()
            if not local_transport:
                self.close_connection = True
                self._send_json({"error": "Local profile refused this transport, identity or origin"}, 403)
                return False
            set_request_actor("local-profile")


        if (not auth_enabled() and not ALLOW_OPEN_TAILNET
                and local_transport != "tailscale-serve"):
            header = self._proxy_evidence()
            if header is not None:
                self._refuse_proxied_while_open(path, header)
                return False


        if self.command in STATE_CHANGING_METHODS:
            if not self._host_is_allowed():
                self._send_json({"error": "refused: unrecognised Host"}, 403)
                return False
            if not self._origin_is_allowed():
                self._send_json({"error": "refused: missing or foreign Origin"}, 403)
                return False

        if auth_enabled() and path not in PUBLIC_PATHS:
            claims, reason = self._session()
            if claims is not None:
                set_request_actor(claims.get("sub"))
            if claims is None:
                if path in APP_HTML_PATHS:
                    self._send_file(os.path.join(VIEWER_DIR, "login.html"),
                                    "text/html; charset=utf-8")
                    return False
                self._send_json({"error": "not authenticated", "reason": reason,
                                 "login": "/login.html"}, 401)
                return False
        return True

    def _read_body(self, limit=1 << 20):
        'Read a bounded request body after validating Content-Length and rejecting unsupported framing.'


        if self.headers.get_all("Transfer-Encoding") is not None:
            # 🔴 CLOSE, because the body was never read. On a keep-alive
            # connection the bytes we declined to consume would be parsed as
            # the START OF THE NEXT REQUEST - two hops disagreeing about where
            # one request ends is the whole shape of request smuggling.
            self.close_connection = True
            self._send_json({"error": "transfer-encoding not supported"}, 411)
            return None, "sent"
        raw_len = self.headers.get_all("Content-Length") or []
        if len(raw_len) != 1:
            self.close_connection = True
            self._send_json({"error": "content-length required"}, 411)
            return None, "sent"


        digits = str(raw_len[0]).strip(" \t")
        if not re.fullmatch(r"0|[1-9][0-9]{0,6}", digits):
            self.close_connection = True
            self._send_json({"error": "malformed content-length"}, 400)
            return None, "sent"
        length = int(digits)
        if length > limit:
            self.close_connection = True
            self._send_json({"error": "request body too large"}, 413)
            return None, "sent"
        # An exact read, then an exact CHECK. A client that declares 10 bytes,
        # sends 2 and half-closes makes read() return 2 at EOF - and the proxy
        # would have re-framed those 2 bytes as a complete request.
        body = self.rfile.read(length) if length else b""
        if len(body) != length:
            self.close_connection = True
            self._send_json({"error": "incomplete request body"}, 400)
            return None, "sent"
        return body, None

    def _client_ip(self):
        'The address this connection came from.'
        raw_peer = (self.client_address or ("?",))[0]
        peer = canon_ip(raw_peer) or raw_peer
        if not TRUSTED_PROXIES or peer not in TRUSTED_PROXIES:
            return peer
        fwd = self.headers.get("X-Forwarded-For") or ""
        for hop in reversed([h.strip() for h in fwd.split(",") if h.strip()]):
            canon = canon_ip(hop)
            if canon is None:
                # 🔴 STOP, do not skip. Walking PAST a malformed entry would
                # land on whatever the client prepended before it, which is
                # exactly the value an attacker controls. A proxy that emits
                # `addr:port`, or any junk, costs attribution - never safety.
                return peer
            if canon not in TRUSTED_PROXIES:
                return canon
        # Every hop is a trusted proxy, or the header is absent: the peer is
        # the most specific thing actually known. Never fall back to a
        # client-supplied value.
        return peer

    def _send_login_locked(self, wait):
        """429 for a spent attempt budget, with how long until it re-opens -
        as a header (Retry-After) and in the body for the sign-in page."""
        secs = max(1, int((wait or 0) + 0.999))
        self._send_json({"error": "too many attempts", "retry_after": secs}, 429,
                        [("Retry-After", str(secs))])

    def _do_login(self):
        """POST /api/login: both factors in, a session cookie out.

        🔴 IT NEVER SAYS WHICH FACTOR FAILED. The issuer refuses to grade them
        separately - a caller able to tell "wrong password" from "wrong code"
        from "no such account" can enumerate accounts and confirm a stolen
        password without ever holding the phone.
        """
        if not login_available():
            log_login_event("unavailable", None, self._client_ip())
            self._send_json({"error": "local login is not configured"}, 503)
            return
        body, sent = self._read_body(limit=4096)
        if sent:
            # An eighth exit, and it used to be silent: _read_body has already
            # answered (an oversized or unreadable body), so without this the
            # attempt left a status code and no event at all.
            log_login_event("malformed", None, self._client_ip(), "body-read")
            return
        try:
            data = json.loads(body.decode("utf-8")) if body else {}
        except (ValueError, UnicodeDecodeError, RecursionError):


            log_login_event("malformed", None, self._client_ip(), "body")
            self._send_json({"error": "invalid credentials"}, 401)
            return
        if not isinstance(data, dict):
            log_login_event("malformed", None, self._client_ip(), "not-an-object")
            self._send_json({"error": "invalid credentials"}, 401)
            return
        identity = data.get("identity") or data.get("email")
        password, code = data.get("password"), data.get("code")
        if not isinstance(identity, str) or len(identity) > 320:
            log_login_event("malformed", identity, self._client_ip(), "identity")
            self._send_json({"error": "invalid credentials"}, 401)
            return

        issuer, ip_budget = login_issuer()
        if not TWO_FACTOR and isinstance(identity, str):
            import lab_totp
            acct = issuer._store.get(identity)
            code = (lab_totp._code_for(acct.secret, int(time.time() // lab_totp.STEP))
                    if acct else "")
        # 1. PER-IP ADMISSION, before anything expensive. Keyed by the socket's
        #    own address, never a header.
        ip_handle = ip_budget.admit(self._client_ip(), time.time())
        if ip_handle is None:
            # 🔴 THE LOCKOUT OF DECISION #458, FIRING - and read this line
            # carefully, because it is easy to over-read. It records what the
            # DENIED requester typed. It does NOT say who exhausted the
            # budget: that budget is shared, so somebody can drain it under
            # any name they like and the next honest attempt logs its own.
            # What it gives you is the TIME the lockout was hit and the
            # sequence of names hitting it - which is what distinguishes a
            # real denial from a forgotten password.
            log_login_event("rate_limited_ip", identity, self._client_ip())
            self._send_login_locked(ip_budget.retry_after(self._client_ip(), time.time()))
            return
        # 2. CONCURRENCY CAP. Non-blocking on purpose: queueing here is how a
        #    flood turns into every thread waiting on scrypt at once.
        if not LOGIN_SLOTS.acquire(blocking=False):
            log_login_event("busy", identity, self._client_ip())
            self._send_json({"error": "busy"}, 503)
            return
        # ONE number for both the JWT exp and the cookie Max-Age, read once.
        ttl = session_ttl()
        try:
            token = issuer.issue(identity, password, code, aud=JWT_AUD,
                                 ttl=ttl,
                                 throttle_key=login_throttle_key(
                                     identity, self._client_ip()))
        finally:
            LOGIN_SLOTS.release()
        if not token:


            wait = issuer.locked_for(identity, throttle_key=login_throttle_key(
                identity, self._client_ip()))
            if wait > 0:
                log_login_event("locked", identity, self._client_ip())
                self._send_login_locked(wait)
                return
            log_login_event("rejected", identity, self._client_ip())
            self._send_json({"error": "invalid credentials"}, 401)
            return
        ip_budget.release(self._client_ip(), ip_handle)
        # 🔴 PROVE IT BEFORE HANDING IT OUT. The cookie is only useful if the
        # gate accepts it, and the gate is right there. A token this server
        # would itself reject must never leave the building - that turns a
        # configuration mistake into a login loop nobody can debug from the
        # outside.
        claims, reason = verify_session_token(token)
        if claims is None:
            log_login_event("issued_but_unverifiable", identity,
                            self._client_ip(), reason)
            self._send_json({"error": "issued session failed verification",
                             "reason": reason}, 500)
            return
        log_login_event("ok", claims.get("email") or identity,
                        self._client_ip(), verified=True)
        log_activity("login", {}, claims.get("sub") or identity)
        self._send_json({"ok": True, "email": claims.get("email"),
                         "expires_in": ttl},
                        200, [("Set-Cookie", session_cookie_header(token, ttl))])

    def _add_symbol(self):
        'Starts a BACKGROUND job (one at a time, module-level lock below) and answers immediately; the UI polls GET /api/symbols/status. Never blocks this request thread on a multi-second Alpaca fetch.'
        body, sent = self._read_body(limit=4096)
        if sent:
            return
        try:
            data = json.loads(body.decode("utf-8")) if body else {}
        except (ValueError, UnicodeDecodeError, RecursionError):
            self._send_json({"error": "invalid request body"}, 400)
            return
        symbol = str((data or {}).get("symbol") or "").strip().upper()
        if not SYMBOL_RE.match(symbol):
            self._send_json({"error": "invalid symbol"}, 400)
            return
        if not add_symbol_available():
            # Refused up front with a flag the UI keys on (no Retry), instead
            # of starting a job whose only possible outcome is this error.
            self._send_json({"error": ADD_SYMBOL_UNAVAILABLE, "unavailable": True}, 503)
            return
        started, err = start_add_symbol_job(symbol)
        if not started:
            self._send_json({"error": err}, 409)
            return
        self._send_json({"status": "started", "symbol": symbol}, 202)

    def _symbol_status(self):
        """GET /api/symbols/status[?symbol=X]: the UI's poll target while
        add-symbol runs. With no `symbol`, reports whatever job is current -
        there is at most one (ADD_SYMBOL_LOCK), so that is never ambiguous."""
        qs = parse_qs(urlparse(self.path).query)
        want = (qs.get("symbol") or [""])[0].strip().upper()
        self._send_json(add_symbol_status(want or None))

    def _set_alpaca_key(self):
        """POST /api/alpaca-key {"key": "...", "secret": "..."}: the in-app
        form for entering an Alpaca key, so a person who skipped onboarding's
        console prompt (or needs to fix a bad key) is not stuck re-running
        setup. Writes through the SAME DPAPI helper onboarding uses
        (runtime.write_secret) - one place these secrets are ever written -
        and never echoes the key back, in the response or in a log line.
        """
        body, sent = self._read_body(limit=4096)
        if sent:
            return
        try:
            data = json.loads(body.decode("utf-8")) if body else {}
        except (ValueError, UnicodeDecodeError, RecursionError):
            self._send_json({"error": "invalid request body"}, 400)
            return
        key = str((data or {}).get("key") or "").strip()
        secret = str((data or {}).get("secret") or "").strip()
        if not key or not secret:
            self._send_json({"error": "key and secret are both required"}, 400)
            return
        home, runtime = _ADD_SYMBOL_HOME, _ADD_SYMBOL_RUNTIME
        if home is None or runtime is None:
            self._send_json({"error": "not available outside the packaged app"}, 503)
            return
        runtime.write_secret(home, "alpaca_key", key)
        runtime.write_secret(home, "alpaca_secret", secret)
        self._send_json({"ok": True})

    def _set_settings(self):
        """POST /api/settings {"session_ttl": <one of SESSION_TTL_CHOICES>}.
        Only known fields, only allowed values; applies to the NEXT login."""
        body, sent = self._read_body(limit=4096)
        if sent:
            return
        try:
            data = json.loads(body.decode("utf-8")) if body else None
        except (ValueError, UnicodeDecodeError, RecursionError):
            data = None
        ttl = data.get("session_ttl") if isinstance(data, dict) else None
        if ttl not in SESSION_TTL_CHOICES or isinstance(ttl, bool) \
                or set(data) != {"session_ttl"}:
            self._send_json({"error": "session_ttl must be one of %s"
                             % list(SESSION_TTL_CHOICES)}, 400)
            return
        try:
            ok = write_settings({"session_ttl": ttl})
        except OSError as exc:
            self._send_json({"error": "could not save settings: %s"
                             % type(exc).__name__}, 500)
            return
        if not ok:
            self._send_json({"error": "not available outside the packaged app"}, 503)
            return
        self._send_json({"ok": True, "session_ttl": ttl})

    def _replica_update(self):
        'Handle replica update.'
        home = _ADD_SYMBOL_HOME
        if home is None:
            self._send_json({"error": "not available outside the packaged app"}, 503)
            return
        try:
            import pinelab_backup
            pinelab_backup.mark_replica_restore_pending(home)
        except Exception as exc:
            self._send_json({"error": "could not mark replica restore: %s" % exc}, 500)
            return
        self._send_json({"ok": True, "message": "Restoring from the main PC - "
                          "PineLab will close now; reopen it to finish."})

        def _exit_soon():
            os._exit(0)
        threading.Timer(1.0, _exit_soon).start()

    def _sync_status(self):
        """GET /api/sync-status - the header's sync line. Local reads only
        (pinelab_sync.sync_summary never touches the network), so polling it
        is free. {"available": false} outside the packaged app."""
        home = _ADD_SYMBOL_HOME
        if home is None:
            self._send_json({"available": False})
            return
        try:
            import pinelab_sync
            self._send_json({"available": True, **pinelab_sync.sync_summary(home)})
        except Exception as exc:
            self._send_json({"available": True, "state": "failed",
                             "reason": "status unreadable (%s)" % type(exc).__name__})

    def _sync_now(self):
        'Handle sync now.'
        claims, _reason = self._session()
        if not claims:
            self._send_json({"error": "not authenticated"}, 401)
            return
        try:
            import pinelab_sync
            started = pinelab_sync.trigger_sync_now()
        except Exception:
            started = False
        if not started:
            self._send_json({"error": "sync is not running in this app"}, 503)
            return
        self._send_json({"ok": True}, 202)

    def _replica_status(self):
        'Handle replica status.'
        home = _ADD_SYMBOL_HOME
        if home is None:
            self._send_json({"available": False})
            return
        try:
            import pinelab_http as http
            import pinelab_onboarding as onboarding
            identity = onboarding.load_identity(home)
            if identity is None:
                self._send_json({"available": False})
                return
            status, body = http.api("me", key=identity["key"], hwid=http.machine_hwid())
            if status != 200:
                self._send_json({"available": False})
                return
            self._send_json({"available": True, "primary": bool(body.get("primary"))})
        except Exception:
            self._send_json({"available": False})

    def _assistant(self, path):
        'Require a verified session for Assistant authentication, durable history and model workflows, then dispatch bounded JSON requests.'
        started = time.monotonic()
        claims, reason = self._session()
        sub = claims.get("sub") if claims else None
        route = assistant_route(self.command, path)

        def reply(payload, status=200):
            assistant_codex.log_event(route or "unknown", sub, status, started)
            self._send_json(payload, status)

        if not sub:
            reply({"error": "not authenticated", "reason": reason or "no_sub",
                   "login": "/login.html"}, 401)
            return
        if route is None:
            reply({"error": "not found"}, 404)
            return
        body = b""
        if self.command == "POST":
            body, sent = self._read_body(
                limit=(512 << 10) if route in ("chat", "workflow/start") else 4096)
            if sent:
                assistant_codex.log_event(route, sub, "body-refused", started)
                return
        A = assistant_codex
        try:
            if route.startswith("workflow/"):
                payload, status = assistant_workflow_request(sub, self.command, path, body,
                                                              urlparse(self.path).query)
                reply(payload, status)
            elif route == "login/start":
                reply(A.login_start(sub))
            elif route == "login/status":
                reply(A.login_status(sub))
            elif route == "login/cancel":
                # Conditional: {"login_id": <from login/start>} cancels THAT
                # sign-in only; 409 when it is no longer the current one.
                try:
                    data = json.loads(body.decode("utf-8")) if body else None
                except (ValueError, UnicodeDecodeError, RecursionError):
                    data = None
                reply(A.login_cancel(sub, data.get("login_id")
                                     if isinstance(data, dict) else None))
            elif route == "logout":
                reply(A.logout(sub))
            else:
                try:
                    data = json.loads(body.decode("utf-8")) if body else None
                except (ValueError, UnicodeDecodeError, RecursionError):
                    data = None
                if not isinstance(data, dict):
                    reply({"error": "send a JSON object with a question"}, 400)
                    return
                question = data.get("question")
                if not isinstance(question, str) or not question.strip():
                    reply({"error": "question is required"}, 400)
                    return
                if len(question) > A.MAX_QUESTION_CHARS:
                    reply({"error": "question is longer than %d characters"
                           % A.MAX_QUESTION_CHARS}, 413)
                    return


                raw_context = data.get("context")
                ctx = dict(raw_context) if isinstance(raw_context, dict) else {}
                ctx["conversation"] = A.validate_conversation(data.get("conversation"))
                if "draft_strategy_spec" in ctx:
                    ctx["draft_strategy_spec"] = A.validate_draft(ctx["draft_strategy_spec"])
                runnable = {"families": set(), "symbols": set(list_symbols())}
                try:
                    strategies, status = engine_strategies()
                    if status == 200:
                        ctx["existing_strategies"] = [
                            s["id"] for s in strategies.get("strategies", [])
                            if s.get("id", "").startswith("user_")]
                        runnable["families"] = assistant_run_families(strategies)
                except Exception:
                    pass  # best-effort context enrichment; never fails the chat
                context = json.dumps(ctx, separators=(",", ":"), ensure_ascii=False)
                if len(context.encode("utf-8")) > A.MAX_CONTEXT_BYTES:
                    reply({"error": "run data is larger than %d KB"
                           % (A.MAX_CONTEXT_BYTES // 1024)}, 413)
                    return
                from assistant_store import clean
                # Legacy /chat remains compatible, but now has the same durable
                # prompt/reply record. The new UI uses /turns/start for app tools.
                question = clean(question)
                context = json.dumps(clean(ctx), separators=(",", ":"), ensure_ascii=False)
                store = assistant_harness().store
                cid = data.get("conversation_id") or store.create(sub)["id"]
                tid = store.start(sub, cid, question, clean(ctx))
                step = [0]
                def observe(kind, payload):
                    if kind == "model_input":
                        step[0] += 1
                    store.event(tid, kind, payload, step[0])
                log_activity("chat_user", {"text": question}, sub)
                try:
                    answer = A.chat(sub, question, context, runnable, observer=observe)
                except Exception as exc:
                    message = exc.message if isinstance(exc, A.AssistantError) else type(exc).__name__
                    store.event(tid, "error", {"error": message}, step[0])
                    store.update(tid, "failed", error=message)
                    raise
                store.event(tid, "legacy_result", answer, step[0])
                store.update(tid, "completed", answer=answer.get("answer"))
                answer = {**answer, "conversation_id": cid, "turn_id": tid}
                log_activity("chat_assistant", {
                    "text": answer.get("answer") if isinstance(answer, dict) else None}, sub)
                reply(answer)
        except KeyError:
            reply({"error": "Assistant history item not found"}, 404)
        except (ValueError, TypeError, UnicodeDecodeError, RecursionError) as exc:
            reply({"error": "Invalid Assistant request: " + str(exc)[:240]}, 400)
        except A.AssistantError as exc:
            if route == "chat":
                log_activity("refusal", {"route": "assistant/chat", "status": exc.status,
                                         "message": exc.message}, sub)
            reply({"error": exc.message}, exc.status)
        except Exception as exc:
            # The type only: an exception message from a codex child could carry
            # anything, and this log line must not.
            assistant_codex.log_event(route, sub, "500:" + type(exc).__name__, started)
            log_activity("error", {"route": "assistant/" + str(route), "status": 500,
                                   "message": type(exc).__name__}, sub)
            self._send_json({"error": "assistant failed"}, 500)

    def _indicator_post(self):
        'RSI/MACD over the bars the CHART drew, posted as [[time, close], ...].'
        body, sent = self._read_body(limit=1 << 23)
        if sent:
            return
        try:
            req = json.loads(body.decode("utf-8"))
            symbol = str(req.get("symbol") or "").upper()
            kind = str(req.get("kind") or "rsi").lower()
            source = str(req.get("source") or "")[:120]
            rows = req.get("bars")
            if not SYMBOL_RE.match(symbol):
                raise ValueError("invalid symbol")
            if kind not in ("rsi", "macd"):
                raise ValueError("kind must be rsi or macd")
            if not source:
                raise ValueError("source required: which file the chart's bars came from")
            if not isinstance(rows, list) or not rows or len(rows) > 400000:
                raise ValueError("bars must be a non-empty list of [time, close]")
            bars, prev = [], None
            for r in rows:
                t, c = int(r[0]), float(r[1])


                if not -(1 << 63) <= t < (1 << 63):
                    raise ValueError("bar times must fit in a 64-bit integer")
                if not math.isfinite(c) or (prev is not None and t <= prev):
                    raise ValueError("bars must be finite and strictly increasing in time")
                bars.append({"time": t, "close": c})
                prev = t
            ints = [int(req.get(k, d)) for k, d in
                    (("length", 14), ("fast", 12), ("slow", 26), ("signal", 9))]
            if not all(1 <= v <= 1000 for v in ints):
                raise ValueError("lengths must be 1..1000")
        except OverflowError:
            # K4: int(1e309) - JSON reads 1e309 as float inf - raises
            # OverflowError, which nothing caught, so the request died with no
            # reply at all. A non-finite number is a bad request like any other.
            self._send_json({"error": "numbers must be finite"}, 400)
            return
        except (ValueError, TypeError, IndexError, KeyError, AttributeError) as exc:
            self._send_json({"error": str(exc)}, 400)
            return
        data, ierr = indicator_series(symbol, kind, *ints, bars=bars, bar_source=source)
        if ierr:
            self._send_json({"error": ierr}, 422)
            return
        self._send_json(data)

    def do_POST(self):
        """POST serves the engine proxy and the login route, gated identically.

        The backtest call is a POST, so without this the UI cannot reach the
        engine same-origin and a remote user cannot backtest at all.
        """
        parsed = urlparse(self.path)
        path = parsed.path
        if not self._gate(path):
            return
        if path == "/api/local-import":
            if not LOCAL_MODE:
                self._send_json({"error": "CSV import requires the local profile"}, 404)
                return
            body, sent = self._read_body(limit=10 << 20)
            if sent:
                return
            try:
                import io
                from pinelab_local import read_csv_stream, write_dataset
                data = json.loads(body)
                symbol = data.get("symbol") if isinstance(data, dict) else None
                text = data.get("csv") if isinstance(data, dict) else None
                if not isinstance(symbol, str) or not isinstance(text, str) or symbol == "DEMO":
                    raise ValueError("Choose a symbol other than DEMO and a CSV file")
                rows = read_csv_stream(io.StringIO(text.lstrip("\ufeff")))
                with _LOCAL_IMPORT_LOCK:
                    write_dataset(Path(_app_home()), symbol, rows)
                self._send_json({"symbol": symbol, "bars": len(rows)}, 201)
            except (ValueError, TypeError, KeyError, UnicodeDecodeError) as exc:
                self._send_json({"error": str(exc)}, 400)
            except OSError:
                self._send_json({"error": "Could not save CSV in this local profile"}, 500)
            return
        if path == "/api/login":
            self._do_login()
            return
        if path == "/api/symbols/add":
            self._add_symbol()
            return
        if path == "/api/alpaca-key":
            self._set_alpaca_key()
            return
        if path == "/api/replica-update":
            self._replica_update()
            return
        if path == "/api/sync-now":
            self._sync_now()
            return
        if path == "/api/settings":
            self._set_settings()
            return
        if path == "/api/logout":


            expired = "; ".join([
                "%s=" % SESSION_COOKIE, "Path=/", "HttpOnly",
                "SameSite=Strict", "Max-Age=0"]
                + ([] if os.environ.get("PINELAB_COOKIE_INSECURE") == "1"
                   else ["Secure"]))
            self._send_json({"ok": True}, 200, [("Set-Cookie", expired)])
            return
        if path.startswith(ASSISTANT_PREFIX):
            self._assistant(path)
            return
        if path == "/api/indicator":
            self._indicator_post()
            return
        if RUN_API_ID.match(path) and path.endswith("/star"):
            self._send_json(*proxy_engine(run_api_name(path), "", method="POST"))
            return
        if path.startswith(ENGINE_PROXY_PREFIX):


            body, sent = self._read_body(limit=1 << 20)
            if sent:
                return
            name = path[len(ENGINE_PROXY_PREFIX):].strip("/")
            # /backtest's first run on a symbol with no cached .ohlcv yet
            # (every add-symbol'd ticker) can legitimately take up to the
            # engine's own 900s conversion budget - see proxy_engine's
            # docstring for the outage this fixed.
            timeout = 910 if name == "backtest" else 120
            slot = None
            if name == "backtest":
                claims, _ = self._session()
                slot = (claims.get("sub") if claims else None) or self.client_address[0]
                if not backtest_admit(slot):
                    self._send_json({"error": "%d backtests are already running for you - wait for "
                                     "one to finish." % BACKTEST_MAX_INFLIGHT}, 429)
                    return
            try:
                payload, status = proxy_engine(
                    name, parsed.query, method="POST", body=body, timeout=timeout)
            finally:
                if slot is not None:
                    backtest_release(slot)
            event = engine_activity(name, body, payload, status)
            if event:
                claims, _ = self._session()
                log_activity(event[0], event[1], claims.get("sub") if claims else None)
            self._send_json(payload, status)
            return
        self._send_json({"error": "not found"}, 404)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        # --- session gate ------------------------------------------------
        # Placed before every route below, so a route added later is gated by
        # default. The three outcomes are deliberately different:
        #   public path  -> served
        #   app HTML     -> the LOGIN PAGE, 200, at the URL they typed
        #   anything else-> 401 with a reason, never a redirect an XHR would
        #                   follow into an HTML body it then tries to parse.
        if not self._gate(path):
            return

        if path.startswith(ASSISTANT_PREFIX):
            self._assistant(path)
            return

        if run_api_name(path):
            self._send_json(*proxy_engine(run_api_name(path), parsed.query))
            return

        if path.startswith(ENGINE_PROXY_PREFIX):
            name = path[len(ENGINE_PROXY_PREFIX):].strip("/")
            # 🔴 THIS - NOT /api/bars - IS THE ROUTE THE UI ACTUALLY LOADS
            # (see the comment lower down), so the staleness check below
            # used to live only on /api/bars - the FAILURE FALLBACK
            # (app.js:4389), not the normal path. A healthy engine meant a
            # chart opened here could stay stale forever: nothing ever
            # called refresh_symbol_if_stale() for it. Same check, same
            # fire-and-forget background job as /api/bars - never a second
            # refresh path.
            if name == "bars":
                symbol = (qs.get("symbol") or [""])[0].upper()
                if SYMBOL_RE.match(symbol):
                    refresh_symbol_if_stale(symbol)
            payload, status = proxy_engine(name, parsed.query)
            if status >= 500:
                claims, _ = self._session()
                log_activity("error", {"route": "engine/" + name, "status": status,
                                       "message": _activity_error_text(payload)},
                             claims.get("sub") if claims else None)


            if name == "bars" and status == 200 and isinstance(payload, list):
                raw = (qs.get("limit") or [""])[0]
                if raw:
                    try:
                        want = int(raw)
                    except ValueError:
                        self._send_json(
                            {"error": "limit must be an integer"}, 400)
                        return
                    if want < 1:
                        self._send_json({"error": "limit must be >= 1"}, 400)
                        return
                    # A bare array has nowhere to carry `total`/`truncated`,
                    # and inventing an envelope here would change the engine's
                    # response SHAPE for every existing caller. The slice is
                    # applied; the fact that it is a slice is the caller's own
                    # `limit` to remember.
                    payload = payload[-want:]
            elif (name == "bars" and status == 200
                    and isinstance(payload, dict)
                    and isinstance(payload.get("bars"), list)):
                raw = (qs.get("limit") or [""])[0]
                if raw:
                    try:
                        want = int(raw)
                    except ValueError:
                        self._send_json(
                            {"error": "limit must be an integer"}, 400)
                        return
                    if want < 1:
                        self._send_json({"error": "limit must be >= 1"}, 400)
                        return
                    total = len(payload["bars"])
                    payload["bars"] = payload["bars"][-want:]
                    # Same contract as /api/bars: a caller must be able to TELL
                    # it received a slice. `count` alone cannot say that.
                    payload["count"] = len(payload["bars"])
                    payload["total"] = total
                    payload["truncated"] = len(payload["bars"]) < total


            self._send_json(payload, status, revalidate=(name == "bars"))
            return

        if path == "/login.html":
            self._send_file(os.path.join(VIEWER_DIR, "login.html"),
                            "text/html; charset=utf-8")
            return
        if path == "/favicon.ico":


            self._send_file(os.path.join(VIEWER_DIR, "favicon.ico"), "image/x-icon")
            return
        if path == "/auth.js":
            self._send_file(os.path.join(VIEWER_DIR, "auth.js"),
                            "application/javascript; charset=utf-8")
            return

        if path == "/api/session":
            # Public BY DESIGN: the login page has to be able to ask "am I
            # already signed in?" without a session. It returns no secret - the
            # anon key it hands back is the publishable one, and the service key
            # is never read by this process.
            claims, reason = self._session()
            self._send_json({
                "auth_enabled": auth_enabled(),
                "authenticated": bool(claims),
                "reason": reason,
                "email": (claims or {}).get("email"),
                "sub": (claims or {}).get("sub"),
                "aal": (claims or {}).get("aal"),
                "require_aal2": REQUIRE_AAL2 and not LOCAL_MODE,
                "two_factor": TWO_FACTOR,
                "supabase_url": SUPABASE_URL,
                "supabase_anon_key": SUPABASE_ANON_KEY,
                # 🔴 THE PAGE MUST NOT INFER THIS FROM THE ABSENCE OF SUPABASE.
                # Before this field existed, login.html read "no supabase_url"
                # as "nobody can sign in" and rendered a dead end - while
                # /api/login was working and had 17 passing checks against it.
                # "No Supabase" and "no way in at all" are different facts and
                # the server is the only thing that knows which one is true.
                "local_login": login_available(),
                "local_mode": LOCAL_MODE,
                "local_transport": self._local_transport() if LOCAL_MODE else None,
                "remote_access": "tailscale-serve" if LOCAL_MODE and TAILSCALE_HOST else "disabled",
                "local_launcher_pid": int(os.environ.get("PINELAB_LOCAL_LAUNCHER_PID") or 0) if LOCAL_MODE else None,
                "cookie": SESSION_COOKIE,
            })
            return

        # Both behind the session gate (not in PUBLIC_PATHS).
        if path == "/api/settings":
            self._send_json({"session_ttl": session_ttl(),
                             "session_ttl_choices": list(SESSION_TTL_CHOICES),
                             "writable": _app_home() is not None})
            return
        if path == "/api/app-status":
            try:
                self._send_json(app_status())
            except Exception as exc:
                self._send_json({"error": "app status unavailable: %s"
                                 % type(exc).__name__}, 500)
            return

        if path == "/api/strategies-available":
            payload, status = engine_strategies()
            self._send_json(payload, status)
            return

        # --- static files ---
        if path == "/" or path == "/index.html":
            self._send_file(os.path.join(VIEWER_DIR, "index.html"), "text/html; charset=utf-8")
            return
        if path == "/sessions.js":
            self._send_file(os.path.join(VIEWER_DIR, "sessions.js"),
                            "application/javascript; charset=utf-8")
            return

        if path == "/indicators.js":
            self._send_file(os.path.join(VIEWER_DIR, "indicators.js"),
                            "application/javascript; charset=utf-8")
            return

        if path == "/report.js":
            self._send_file(os.path.join(VIEWER_DIR, "report.js"),
                            "application/javascript; charset=utf-8")
            return


        if path in ("/drawings.js", "/grid.js", "/objecttree.js", "/performance.js",
                     "/notes.js", "/theme.js",


                     "/session-shading.js", "/assistant_workflows.js"):
            self._send_file(os.path.join(VIEWER_DIR, path.lstrip("/")),
                            "application/javascript; charset=utf-8")
            return

        if path == "/app.js":
            self._send_file(os.path.join(VIEWER_DIR, "app.js"), "application/javascript; charset=utf-8")
            return
        if path == "/scanner.html":
            self._send_file(os.path.join(VIEWER_DIR, "scanner.html"), "text/html; charset=utf-8")
            return
        if path == "/scanner.js":
            self._send_file(os.path.join(VIEWER_DIR, "scanner.js"), "application/javascript; charset=utf-8")
            return
        if path == "/vendor/lightweight-charts.standalone.production.js":
            self._send_file(
                os.path.join(VIEWER_DIR, "vendor", "lightweight-charts.standalone.production.js"),
                "application/javascript; charset=utf-8",
            )
            return

        # --- API ---
        if path == "/api/indicator":
            symbol = (qs.get("symbol") or [""])[0].upper()
            if not SYMBOL_RE.match(symbol):
                self._send_json({"error": "invalid symbol"}, 400)
                return
            kind = (qs.get("kind") or ["rsi"])[0].lower()
            if kind not in ("rsi", "macd"):
                self._send_json({"error": "kind must be rsi or macd"}, 400)
                return
            try:
                length = int((qs.get("length") or [14])[0])
            except ValueError:
                length = 14
            data, ierr = indicator_series(symbol, kind, length)
            if ierr:
                self._send_json({"error": ierr}, 404)
                return
            self._send_json(data)
            return

        if path == "/api/quotes":
            raw = (qs.get("symbols") or [""])[0]
            syms = [x.strip().upper() for x in raw.split(",") if x.strip()][:40]
            bad = [x for x in syms if not SYMBOL_RE.match(x)]
            if bad:
                self._send_json({"error": f"invalid symbol(s): {bad[:3]}"}, 400)
                return
            out = [q for q in (last_quote(x) for x in syms) if q]
            self._send_json({"quotes": out})
            return

        if path == "/api/symbolinfo":
            try:
                info = symbol_info()
            except SymbolInfoUnavailable as exc:
                # A lookup that could not run must not be answerable with 200.
                self._send_json({"error": f"symbolinfo unavailable: {exc}"}, 503)
                return
            self._send_json({"info": info})
            return

        if path == "/api/symbols":


            self._send_json({"symbols": list_symbols(),
                             "provenance": dataset_provenance(),
                             "add_available": add_symbol_available()})
            return

        if path == "/api/symbols/status":
            self._symbol_status()
            return

        if path == "/api/replica-status":
            self._replica_status()
            return

        if path == "/api/sync-status":
            self._sync_status()
            return

        if path == "/api/strategies":
            symbol = (qs.get("symbol") or [""])[0].upper()
            if not SYMBOL_RE.match(symbol):
                self._send_json({"error": "invalid symbol"}, 400)
                return
            self._send_json({"strategies": list_strategies(symbol)})
            return

        if path == "/api/bars":
            symbol = (qs.get("symbol") or [""])[0].upper()
            if not SYMBOL_RE.match(symbol):
                self._send_json({"error": "invalid symbol"}, 400)
                return
            # Opening a symbol is the signal to check freshness - never
            # blocking: this kicks a background job (if one isn't already
            # running) and serves the bars already on disk either way.
            refresh_symbol_if_stale(symbol)
            bars, err = load_bars(symbol)
            if err:
                self._send_json({"error": err}, 404)
                return


            total = len(bars)
            raw = (qs.get("limit") or [""])[0]
            if raw:
                try:
                    want = int(raw)
                except ValueError:
                    self._send_json({"error": "limit must be an integer"}, 400)
                    return
                if want < 1:
                    self._send_json({"error": "limit must be >= 1"}, 400)
                    return
                bars = bars[-want:]
            # 🔴 THE ONE ROUTE THAT EARNS A VALIDATOR. load_bars() re-reads
            # <SYMBOL>_5m.csv on every call and caches nothing, so the body is
            # a pure function of that file: if the CSV changes the hash
            # changes and a 304 becomes impossible. That is what makes this
            # safe where /api/stats would not be. It saves the 12.7 MB - or
            # the 422 KB slice - on every reopen, which is the request that
            # made this app unusable on mobile data.
            self._send_json({"bars": bars, "count": len(bars),
                             # Both numbers, always, so a caller can TELL it
                             # received a slice. "count" alone cannot say
                             # whether more exists, and a chart that silently
                             # shows part of the history is the shape of a
                             # wrong conclusion.
                             "total": total, "truncated": len(bars) < total},
                            revalidate=True)
            return

        if path == "/api/trades":
            symbol = (qs.get("symbol") or [""])[0].upper()
            strategy = (qs.get("strategy") or [""])[0]
            if not SYMBOL_RE.match(symbol):
                self._send_json({"error": "invalid symbol"}, 400)
                return
            if not STRATEGY_RE.match(strategy):
                self._send_json({"error": "invalid strategy"}, 400)
                return
            trades, err = load_trades(symbol, strategy)
            if err:
                self._send_json({"error": err}, 404)
                return
            self._send_json({"trades": trades, "count": len(trades)})
            return

        if path == "/api/stats":
            symbol = (qs.get("symbol") or [""])[0].upper()
            if not SYMBOL_RE.match(symbol):
                self._send_json({"error": "invalid symbol"}, 400)
                return
            run, err = load_best_run(symbol)
            if err:


                status = 200 if err.startswith("No rows in `runs`") else 404
                self._send_json({"run": None, "error": err}, status)
                return
            # Who produced this row, and how many times has this exact config
            # been overwritten? `runs` keeps only the latest value by design, so
            # without run_events neither question has an answer. This matters the
            # moment two people share the database: a number that silently
            # changed owner is worse than a number that is missing.
            try:
                # _scanner_db() already exists and is READ-ONLY, which is
                # exactly right here: a sweep may be writing to this database
                # and an audit read must never take a write lock on it.
                con = _scanner_db()


                last = con.execute(
                    "SELECT actor, ts FROM run_events WHERE phase=? AND combo=? "
                    "ORDER BY id DESC LIMIT 1",
                    (run.get("phase"), run.get("combo"))).fetchone()
                cnt = con.execute(
                    "SELECT COUNT(*) FROM run_events WHERE phase=? AND combo=?",
                    (run.get("phase"), run.get("combo"))).fetchone()
                con.close()
                run["event_count"] = cnt[0] if cnt else 0
                run["last_written_at"] = last["ts"] if last else None
                run["last_written_by"] = (last["actor"] if last else None) or run.get("actor")
            except Exception as e:
                # "0 events" and "could not read the history" are DIFFERENT facts.
                # Collapsing them makes a broken audit look like an untracked row,
                # which is the failure this whole table exists to prevent.
                run["event_count"] = None
                run["history_error"] = str(e)[:120]
            self._send_json({"run": run})
            return

        if path == "/api/scanner":
            strategies, engines, windows = scanner_filters()
            if not (strategies and engines and windows):
                self._send_json({"error": "runs table has no strategy/engine/window data"}, 404)
                return
            strategy = (qs.get("strategy") or [strategies[0]])[0]


            engine = (qs.get("engine") or [
                "pynecore" if "pynecore" in engines else engines[0]])[0]
            window = (qs.get("window") or ["ALL" if "ALL" in windows else windows[0]])[0]
            try:
                min_trades = int((qs.get("min_trades") or [DEFAULT_MIN_TRADES])[0])
            except ValueError:
                self._send_json({"error": "min_trades must be an integer"}, 400)
                return
            if strategy not in strategies or engine not in engines or window not in windows:
                self._send_json({"error": "unknown strategy/engine/window value"}, 400)
                return
            if min_trades < 0:
                self._send_json({"error": "min_trades must be >= 0"}, 400)
                return
            self._send_json({
                "filters": {
                    "strategies": strategies, "engines": engines, "windows": windows,
                    "strategy": strategy, "engine": engine, "window": window,
                    "min_trades": min_trades, "pf_bar": PF_BAR, "pass_share": PASS_SHARE,
                },
                "rows": scanner_rows(strategy, engine, window, min_trades),
            })
            return

        self.send_error(404, f"Unknown route: {path}")


def assert_same_ledger():
    """Refuse to serve a ledger the engine is not writing to.

    server.py has always honoured PINELAB_DB; engine.py used to hardcode its
    own. Pointing one at a new database moved what the UI READ without moving
    what the engine WROTE, with no error at any layer. This is the only place
    that can catch it, because the two paths are only comparable at runtime.

    Three outcomes, and the split between them is the whole design:

      engine UNREACHABLE  -> warn and serve. A dead engine is already loud:
                             every backtest fails visibly in the UI.
      engine REACHABLE but cannot answer (404, bad payload) -> FATAL. It is up,
                             it is serving, and it will not say which ledger it
                             writes. That is indistinguishable from divergence.
      engine ANSWERS a different path -> FATAL. The silent case itself.
    """
    import urllib.error
    import urllib.request

    mine = os.path.realpath(DB_PATH)
    try:
        # Same restricted opener as every other engine call: a redirect here
        # would make an out-of-boundary request at startup, and an unbounded
        # read would let the engine decide this process's memory ceiling.
        # 🔴 THE BOOT CHECK NO LONGER MINTS ANYTHING, AND THAT IS THE FIX.
        #
        # The engine puts its identity dependency on the FastAPI APP, so with
        # its gate on EVERY path is gated - /ledger included, no exempt health
        # route - and this call carried no Authorization header. The viewer
        # would sys.exit at startup: the deploy dies before any user exists.
        #
        # The first fix minted a 60s token for a service subject
        # "service:viewer-boot". Adversarial review called that a shipping
        # blocker and was right: the engine has no way to restrict a
        # credential to one route, so a token minted for a STARTUP LEDGER
        # CHECK would have been accepted on every protected operation. It
        # claimed aal2 for an identity that completed no second factor, and
        # renaming its amr to "service" made the description honest without
        # changing anything about what it could do.
        #
        # So the credential is gone, and a 401/403 reports UNVERIFIED on the
        # path this function already had for an unreachable engine.
        #
        # 🔴 AND THE REASONING FOR THAT IS NARROWER THAN I FIRST WROTE. I said
        # a 401 means "gated, not divergent". Review corrected it: a refusal
        # says the REQUEST was refused, nothing more. An engine can require
        # authentication AND be writing a different ledger at the same time -
        # the two are not alternatives. So this does not establish the ledgers
        # match; it establishes only that nothing here can tell, which is why
        # the banner says a mismatch would go uncaught.
        boot_req = urllib.request.Request(ENGINE_BASE + "/ledger")
        # M1: the engine's Host/token gate (viewer/api/main.py) covers
        # EVERY route including /ledger, with no exempt health path - so
        # this boot check needs the same per-launch access token every
        # other engine call now carries, or it degrades to the
        # already-handled "UNVERIFIED, gated" branch below on every single
        # packaged-app boot instead of only when genuinely ungated.
        if ENGINE_ACCESS_TOKEN:
            boot_req.add_header(ENGINE_ACCESS_TOKEN_HEADER, ENGINE_ACCESS_TOKEN)
        with _ENGINE_OPENER.open(boot_req, timeout=5) as r:
            payload = r.read(ENGINE_MAX_RESPONSE + 1).decode("utf-8")
    # HTTPError SUBCLASSES URLError, so it must be caught first or a 404 from a
    # perfectly healthy engine is misread as "engine down" and waved through.
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            # Gated, not divergent. A startup check that cannot authenticate
            # has learned nothing about the ledger, and saying so is honest.
            # Buying a green boot banner with a token that could call anything
            # is the trade this refuses to make.
            print(f"Ledger:     UNVERIFIED - engine at {ENGINE_BASE} requires "
                  f"authentication (HTTP {exc.code}) and this check has no "
                  "user. Serving anyway; a MISMATCHED ledger would not be "
                  "caught here.")
            return
        sys.exit(f"FATAL: engine at {ENGINE_BASE} is up but would not report its ledger "
                 f"(HTTP {exc.code}). Refusing to serve a ledger nobody has confirmed. "
                 "Update the engine, or stop it to serve read-only.")
    except urllib.error.URLError as exc:
        # No HTTP conversation happened - connection refused, DNS, timeout.
        print(f"Ledger:     UNVERIFIED - engine at {ENGINE_BASE} unreachable "
              f"({exc.__class__.__name__}). Serving anyway; backtests will fail visibly.")
        return
    try:
        theirs = os.path.realpath(json.loads(payload)["db"])
    except Exception as exc:
        sys.exit(f"FATAL: engine /ledger returned something unusable "
                 f"({exc.__class__.__name__}). Refusing to serve.")
    if os.path.normcase(mine) != os.path.normcase(theirs):
        sys.exit(f"FATAL: split ledger. server.py reads {mine} but the engine writes "
                 f"{theirs}. Set PINELAB_DB identically for both processes.")
    print(f"Ledger:     AGREES with the engine ({mine})")


_TAILNET_NETS = (
    ipaddress.ip_network("100.64.0.0/10"),        # Tailscale's CGNAT range
    ipaddress.ip_network("fd7a:115c:a1e0::/48"),  # its IPv6 ULA prefix
)


def _tailscale_json(args, timeout=8):
    """(obj, answered). `answered` False means UNKNOWN, never "no".

    Every path that cannot produce a trustworthy dict returns False, because
    the one thing this must never do is manufacture proof of privacy:
      - no binary, a launch failure, a hang, a non-zero exit;
      - EMPTY stdout, which json.loads("" or "{}") would have turned into {}
        and reported as "nothing publishes this port" (v1 did exactly that);
      - output that will not parse, or parses to a non-dict - json "null"
        raised AttributeError OUTSIDE v1's ValueError handler, at boot.
    """
    exe = shutil.which("tailscale")
    if not exe:
        return None, False
    try:
        done = subprocess.run([exe] + list(args), stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=timeout)
    except Exception:
        return None, False
    if done.returncode != 0:
        return None, False
    raw = done.stdout.decode("utf-8", "replace").strip()
    if not raw:
        return None, False
    try:
        obj = json.loads(raw)
    except ValueError:
        return None, False
    return (obj, True) if isinstance(obj, dict) else (None, False)


def host_tailnet_addresses():
    """Tailnet-shaped addresses on this host. A SUSPICION, not proof.

    Kept only as the fallback for when the tailscale CLI cannot answer. It
    resolves the hostname rather than enumerating interfaces, so it can miss
    an address entirely - which is precisely why a negative from this function
    is never treated as evidence of privacy.
    """
    found = []
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None)
    except Exception:
        return found
    for info in infos:
        raw = str(info[4][0]).split("%")[0]
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if any(ip in net for net in _TAILNET_NETS) and raw not in found:
            found.append(raw)
    return found


def tailnet_state():
    """(addresses, answered) - is this host on a tailnet?

    Asks tailscaled, which knows, instead of sniffing for CGNAT space, which
    guesses. BackendState != "Running" means the node is logged out or down,
    and that IS a real answer: nothing is being served.
    """
    obj, ok = _tailscale_json(["status", "--json"])
    if ok:
        if obj.get("BackendState") != "Running":
            return [], True
        ips = [str(i) for i in ((obj.get("Self") or {}).get("TailscaleIPs") or [])]
        return ips, True
    return host_tailnet_addresses(), False


def _url_targets_port(target, port):
    'Does this proxy target point at `port`? Parsed, never substring-matched.'
    text = str(target or "").strip()
    if not text:
        return False
    if "//" not in text:
        text = "//" + text
    try:
        return urlparse(text).port == port
    except ValueError:
        return False


def _frontend_port(host_key):
    """The FRONTEND port out of a "host:port" serve key ("" -> 443)."""
    _, _, tail = str(host_key).rpartition(":")
    try:
        return int(tail)
    except ValueError:
        return 443


def tailscale_publications(port):
    """(publications, funnelled, answered) for the backend on `port`.

    Each publication names the FRONTEND the world connects to - with its real
    scheme, read from TCP[port] - not the backend. v1 printed the backend port
    in its repair command, which would have left the second of this host's TWO
    frontends publishing the app after the operator followed the instructions.
    """
    obj, ok = _tailscale_json(["serve", "status", "--json"])
    if not ok:
        return [], False, False

    tcp = obj.get("TCP") or {}
    if not isinstance(tcp, dict):
        return [], False, False

    def scheme_of(fport):
        entry = tcp.get(str(fport))
        if isinstance(entry, dict) and entry.get("HTTP") and not entry.get("HTTPS"):
            return "http"
        return "https"

    pubs = []
    web = obj.get("Web") or {}
    if isinstance(web, dict):
        for host_key, entry in web.items():
            handlers = (entry or {}).get("Handlers")
            if not isinstance(handlers, dict):
                continue
            for path, handler in handlers.items():
                if not _url_targets_port((handler or {}).get("Proxy"), port):
                    continue
                fport = _frontend_port(host_key)
                scheme = scheme_of(fport)
                host_only = str(host_key).rpartition(":")[0] or str(host_key)
                pubs.append({
                    "url": "%s://%s:%d%s" % (scheme, host_only, fport, path),
                    "off": "tailscale serve --%s=%d off" % (scheme, fport),
                    "frontend": fport,
                })

    for fport_key, entry in tcp.items():
        if not isinstance(entry, dict):
            continue
        if not _url_targets_port(entry.get("TCPForward"), port):
            continue
        try:
            fport = int(fport_key)
        except ValueError:
            continue
        pubs.append({
            "url": "tcp://<this node>:%d" % fport,
            "off": "tailscale serve --tcp=%d off" % fport,
            "frontend": fport,
        })

    # Publication shapes this parser does not understand. Saying "nothing
    # publishes it" while an unread section might is the fabricated-proof bug
    # all over again, so an unknown shape downgrades the whole answer.
    for unread in ("Foreground", "Services"):
        value = obj.get(unread)
        if isinstance(value, dict) and value:
            return pubs, False, False

    funnel_cfg = obj.get("AllowFunnel")
    ports = {p["frontend"] for p in pubs}
    funnelled = False
    if isinstance(funnel_cfg, dict):
        for host_key, on in funnel_cfg.items():
            if on and _frontend_port(host_key) in ports:
                funnelled = True

    pubs.sort(key=lambda p: (p["frontend"], p["url"]))
    return pubs, funnelled, True


def assert_auth_is_safe_for_this_bind():
    """A server nobody else can reach may run open. One anyone can reach may not.

    This is the fail-CLOSED half of the gate. The dangerous configuration is not
    "no secret" - it is "no secret, and listening on an address the tunnel can
    forward". Refusing to boot is the only outcome that cannot be missed in a
    log, and it is checked against the address actually being bound rather than
    an intention recorded somewhere else.
    """
    if LOCAL_MODE:
        if BIND_HOST != "127.0.0.1" or auth_enabled():
            sys.exit("Local profile requires a direct loopback bind and separate local mode.")
        if TAILSCALE_HOST or TAILSCALE_USER:
            sys.path.insert(0, PROJECT_DIR)
            from pinelab_local import validate_tailscale_options
            try:
                validate_tailscale_options(TAILSCALE_HOST, TAILSCALE_USER)
            except ValueError as exc:
                sys.exit("Invalid local Serve configuration: " + str(exc))
            print("Profile:    local OS user; authenticated Serve enabled for one configured host/user")
        else:
            print("Profile:    local OS user; direct loopback only; remote access disabled")
        return
    loopback = BIND_HOST in ("127.0.0.1", "::1", "localhost")
    if auth_enabled():
        print(f"Auth:       ENFORCED (HS256 cookie {SESSION_COOKIE}, "
              f"aal2 {'required' if REQUIRE_AAL2 else 'not required'})")


        if not os.environ.get("PINELAB_PUBLIC_ORIGIN"):
            print("Sign-out:   ⚠️  PINELAB_PUBLIC_ORIGIN is UNSET. Login, "
                  "logout and every other state-changing route will REFUSE "
                  "any browser arriving over https")
            print("            (behind a TLS tunnel that is every browser). "
                  "Set it to the URL people type.")
        return
    if not loopback:
        sys.exit(
            f"FATAL: refusing to listen on {BIND_HOST}:{PORT} with the session gate OFF.\n"
            "  Set PINELAB_JWT_SECRET (the Supabase project's JWT secret) before binding\n"
            "  anything but loopback. PINELAB_AUTH_MODE=off is loopback-only, by design.")

    # 🔴 LOOPBACK IS NOT PRIVACY WHEN SOMETHING PROXIES INTO IT. Everything
    # above reasons about the address this process binds; a reverse proxy is
    # invisible to that, and `tailscale serve` is exactly one.
    #
    # The serve question is asked FIRST and unconditionally. v1 asked "is there
    # a tailnet address?" first and returned early when the answer was no,
    # which meant one resolver hiccup printed a privacy claim over a live
    # publication.
    pubs, funnelled, answered = tailscale_publications(PORT)
    addresses, addresses_known = tailnet_state()
    allowed = ALLOW_OPEN_TAILNET

    def _refuse(reason, override_applies=True):
        lines = [
            "FATAL: refusing to serve on port %d with the session gate OFF, because"
            % PORT,
            "  %s" % reason,
            "",
            "  Binding 127.0.0.1 does NOT make this private. A reverse proxy can",
            "  terminate elsewhere and connect INTO loopback, so a request that",
            "  never touches this machine's LAN still reads every route with no",
            "  login at all. Measured from a second node: /api/session returned",
            "  200 with auth_enabled:false, and the /api/engine proxy carried a",
            "  backtest through to the engine - the ledger WRITE path, not just",
            "  the read path.",
            "",
            "  Pick one:",
            "    1. Configure an account (docs/SETUP.md), THEN set",
            "       PINELAB_JWT_SECRET. Setting the secret with no account",
            "       enrolled locks out everyone, including you.",
        ]
        if pubs:
            lines.append("    2. Remove the mapping(s) - there %s %d, and removing"
                         % ("is" if len(pubs) == 1 else "are", len(pubs)))
            lines.append("       one does not remove the others:")
            for pub in pubs:
                lines.append("         %-46s  %s" % (pub["url"], pub["off"]))
        else:
            lines.append("    2. Confirm nothing publishes this port:")
            lines.append("         tailscale serve status --json")
            lines.append("       (the plain `tailscale serve status` omits entries)")
        if override_applies:
            lines.append("    3. Accept it knowingly: PINELAB_ALLOW_OPEN_TAILNET=1")
        else:
            lines.append("    3. PINELAB_ALLOW_OPEN_TAILNET does NOT apply here - it")
            lines.append("       says 'tailnet', and this is the public internet.")
        sys.exit("\n".join(lines) + "\n")

    # A funnelled port is the public internet, which no variable named
    # ALLOW_OPEN_TAILNET can consent to on the operator's behalf.
    if funnelled:
        _refuse("tailscale FUNNEL exposes this port to the PUBLIC INTERNET:\n  "
                + "\n  ".join("    " + p["url"] for p in pubs),
                override_applies=False)

    if pubs and not allowed:
        _refuse("tailscale serve publishes this port:\n"
                + "\n".join("    %s" % p["url"] for p in pubs))

    if pubs and allowed:
        print("Auth:       *** OFF AND PUBLISHED TO THE TAILNET *** - "
              "PINELAB_ALLOW_OPEN_TAILNET=1")
        for pub in pubs:
            print("            %s serves this port WITHOUT A LOGIN" % pub["url"])
        return

    if not answered:
        # The CLI could not be asked. That is UNKNOWN, and unknown is not a
        # licence to assume privacy - the fail-open pattern this project has
        # been burned by. If there is no sign of a tailnet either, say so
        # plainly and carry on; if there is, refuse.
        if addresses:
            hint = ("this host has a tailnet-shaped address (%s) and the tailscale\n"
                    "  CLI could not be run to say whether the port is published.\n"
                    "  Not being able to prove it is private is not the same as it\n"
                    "  being private." % ", ".join(addresses))
            if not allowed:
                _refuse(hint)
            print("Auth:       *** OFF, EXPOSURE UNKNOWN *** - "
                  "PINELAB_ALLOW_OPEN_TAILNET=1")
            print("            tailnet-shaped address %s present; the tailscale CLI"
                  % ", ".join(addresses))
            print("            could not be asked whether anything publishes port %d."
                  % PORT)
            return
        print("Auth:       *** OFF *** - no PINELAB_JWT_SECRET, and the tailscale "
              "CLI could")
        print("            not be asked about port %d. No tailnet-shaped address "
              "found here." % PORT)
        _print_forwarding_caveat()
        return

    # The CLI answered and no entry publishes this port. Real evidence - about
    # NOW. serve config is runtime-mutable and this process will not notice a
    # mapping added a second from now, so the banner says "currently" rather
    # than repeating the flat claim "loopback-only" that started all of this.
    where = (", ".join(addresses) if addresses else "none")
    print("Auth:       *** OFF *** - no PINELAB_JWT_SECRET. No tailscale serve "
          "entry")
    print("            currently publishes port %d (tailnet address: %s)."
          % (PORT, where))
    print("            ⚠️  That can change without restarting this process.")
    _print_forwarding_caveat()


def _print_forwarding_caveat():
    'v1 printed "so loopback is loopback". It checks Tailscale and nothing else, and this very host has a LogMeIn Hamachi adapter up at 25.1.45.44 - outside 100.64.0.0/10 and entirely invisible to these checks.'
    print("            Only Tailscale was checked: netsh portproxy, Docker "
          "publishing,")
    print("            SSH tunnels and other overlays are NOT ruled out.")


def print_ledger_scope():
    if LEDGER_SCOPE == "shared":
        print("Ledger:     SHARED - every authenticated user sees EVERY user's "
              "rows. Set PINELAB_LEDGER_SCOPE=owner to scope by actor.")
    else:
        print("Ledger:     %s - rows scoped by actor; %d subject(s) mapped"
              % (LEDGER_SCOPE.upper(), len(ACTOR_MAP)))


def main():


    enable_utf8(line_buffering=True)
    # A test-only hook that swaps the codex binary for every user: refuse to
    # boot with it outside a test run rather than quietly honour or ignore it.
    refusal = assistant_codex.test_hook_refusal()
    if refusal:
        print("REFUSING TO START: " + refusal, file=sys.stderr, flush=True)
        sys.exit(2)
    assert_auth_is_safe_for_this_bind()
    print_ledger_scope()
    server = _Server((BIND_HOST, PORT), Handler)
    print(f"Pine-lab chart viewer running at http://localhost:{PORT}/")
    print(f"Bars dir:   {BARS_DIR} ({'OK' if os.path.isdir(BARS_DIR) else 'MISSING'})")
    print(f"Trades dir: {TRADES_DIR} ({'OK' if os.path.isdir(TRADES_DIR) else 'MISSING'})")
    print(f"DB:         {DB_PATH} ({'OK' if os.path.isfile(DB_PATH) else 'MISSING'})")
    assert_same_ledger()
    print("Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
