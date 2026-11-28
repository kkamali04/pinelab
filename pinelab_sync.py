"""Local Pine Lab runtime and service integration."""
import hashlib
import json
import os
import sqlite3
import threading
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

import pinelab_http as http
import pinelab_onboarding as onboarding
import pinelab_runtime as runtime

OUTBOX_TABLE = "shared_runs_outbox"


_PAYLOAD_FIELDS = (
    "id", "symbol", "strategy", "timeframe", "window",
    "net_pnl", "net_pct", "max_dd", "max_dd_pct", "profit_factor",
    "win_rate_pct", "winners", "total_trades", "gross_profit", "gross_loss",
    "buy_hold_return", "buy_hold_return_pct", "sharpe_ratio", "sortino_ratio",
    "max_runup", "max_runup_pct", "commission_paid",
    "params", "engine_commit", "app_version", "script_sha256", "data_feed",
    "bars_sha256",
)


_SENDABLE_STATUSES = ("pending", "held_other_person")


OUTBOX_SCHEMA_VERSION = 1
_OUTBOX_COLUMN_NAMES = (
    "id", "owner_person_id", "payload_json", "payload_sha256", "enqueued_at",
    "attempts", "last_attempt_at", "next_attempt_at", "last_error", "status",
)
_OUTBOX_DDL = (
    "CREATE TABLE IF NOT EXISTS %s ("
    " id TEXT PRIMARY KEY,"
    " owner_person_id TEXT NOT NULL,"
    " payload_json TEXT NOT NULL,"
    " payload_sha256 TEXT NOT NULL,"
    " enqueued_at TEXT NOT NULL,"
    " attempts INTEGER NOT NULL DEFAULT 0,"
    " last_attempt_at TEXT,"
    " next_attempt_at TEXT,"
    " last_error TEXT,"
    " status TEXT NOT NULL DEFAULT 'pending'"
    ")" % OUTBOX_TABLE
)


def _db_file_path(con: sqlite3.Connection) -> "str | None":
    for row in con.execute("PRAGMA database_list").fetchall():
        if row[1] == "main" and row[2]:
            return row[2]
    return None  


def _backup_before_first_migration(con: sqlite3.Connection) -> None:
    """Local Pine Lab runtime and service integration."""
    path = _db_file_path(con)
    if not path:
        return
    db_path = Path(path)
    if not db_path.exists() or db_path.stat().st_size == 0:
        return
    backups_dir = db_path.parent / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    dest_path = backups_dir / ("%s.pre-outbox-migration-%s.db" % (
        db_path.stem, datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")))
    reader = sqlite3.connect(str(db_path))
    dest = sqlite3.connect(str(dest_path))
    try:
        reader.backup(dest)
        check = dest.execute("PRAGMA integrity_check").fetchone()
    finally:
        dest.close()
        reader.close()
    if not check or check[0] != "ok":
        dest_path.unlink(missing_ok=True)
        raise RuntimeError(
            "refusing to migrate the outbox schema: pre-migration backup of "
            "%s failed integrity_check (%r)" % (db_path, check))


def _validate_outbox_columns_or_raise(con: sqlite3.Connection) -> None:
    """Repair path (C5): a table that already exists at user_version 0 (an
    EARLIER version of this code created it but never stamped the version)
    is validated before being stamped - a shape this code does not
    recognise is a loud refusal, never a silent stamp."""
    present = {row[1] for row in con.execute("PRAGMA table_info(%s)" % OUTBOX_TABLE).fetchall()}
    missing = [c for c in _OUTBOX_COLUMN_NAMES if c not in present]
    if missing:
        raise RuntimeError(
            "refusing to stamp %s to schema version %d: the existing table "
            "is missing column(s) %r - this is not a shape this code "
            "recognises; fix the table by hand before retrying"
            % (OUTBOX_TABLE, OUTBOX_SCHEMA_VERSION, missing))


def _migrate_outbox_schema(con: sqlite3.Connection) -> None:
    existed = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (OUTBOX_TABLE,)).fetchone() is not None
    if not existed:
        _backup_before_first_migration(con)
    con.execute(_OUTBOX_DDL)  
    if existed:


        _validate_outbox_columns_or_raise(con)
    con.execute(
        "CREATE INDEX IF NOT EXISTS ix_%s_status ON %s(status)"
        % (OUTBOX_TABLE, OUTBOX_TABLE)
    )
    current = con.execute("PRAGMA user_version").fetchone()[0]
    if current >= OUTBOX_SCHEMA_VERSION:
        return
    con.execute("PRAGMA user_version = %d" % OUTBOX_SCHEMA_VERSION)


def ensure_outbox_schema(con: sqlite3.Connection) -> None:
    """Local Pine Lab runtime and service integration."""
    own_tx = not con.in_transaction
    if own_tx:
        prev_isolation = con.isolation_level
        con.isolation_level = None
        con.execute("BEGIN IMMEDIATE")
    try:
        _migrate_outbox_schema(con)
        if own_tx:
            con.commit()
    except Exception:
        if own_tx:
            con.rollback()
        raise
    finally:
        if own_tx:
            con.isolation_level = prev_isolation


def payload_sha256(payload: dict) -> str:
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def engine_commit_fingerprint():
    """Best-effort VCS commit of the installed pynecore engine, read from its
    own install metadata - never re-typed from pyproject.toml, which drifts
    (see that file's own 70-line warning about exactly this)."""
    try:
        import importlib.metadata as m
        text = m.distribution("pynesys-pynecore").read_text("direct_url.json")
        return (json.loads(text).get("vcs_info") or {}).get("commit_id")
    except Exception:
        return None


def enqueue_in_tx(con: sqlite3.Connection, run_row: dict, owner_person_id: str) -> str:
    """Write one pending outbox row and NEVER commit - the caller (db.py's
    record_run, round-2 review finding 2) is already inside its own
    transaction and this INSERT must land atomically with the `runs` INSERT
    it belongs to: killing the app between two separate commits used to
    leave a locally-saved run with no sync obligation at all. `enqueue()`
    below is the commit-it-yourself form kept for callers with their own
    connection (tests, enqueue_from_run)."""
    payload = {k: run_row.get(k) for k in _PAYLOAD_FIELDS}
    sha = payload_sha256(payload)
    now = datetime.now(timezone.utc).isoformat()
    ensure_outbox_schema(con)
    con.execute(
        "INSERT INTO %s"
        " (id, owner_person_id, payload_json, payload_sha256,"
        "  enqueued_at, attempts, last_attempt_at, next_attempt_at,"
        "  last_error, status)"
        " VALUES (:id, :owner, :payload, :sha, :now, 0, NULL, :now, NULL, 'pending')"
        % OUTBOX_TABLE,
        {"id": payload["id"], "owner": owner_person_id,
         "payload": json.dumps(payload, default=str), "sha": sha, "now": now},
    )
    return payload["id"]


def enqueue(con: sqlite3.Connection, run_row: dict, owner_person_id: str) -> str:
    """Write one pending outbox row AND commit. `owner_person_id` is captured
    NOW, not re-resolved at push time - a key swap between enqueue and push
    must never relabel an already-queued run (R5.1)."""
    row_id = enqueue_in_tx(con, run_row, owner_person_id)
    con.commit()
    return row_id


def build_run_row(symbol, params, result, script_sha256,
                   timeframe="5", window=None, strategy="saved specification") -> dict:
    """The outbox payload for one finished run - pure, no DB, no network, so
    db.py's record_run() can build it BEFORE deciding whether an identity
    exists to own it, inside its own already-open transaction."""
    stats = (result or {}).get("stats") or {}
    return {
        "id": __import__("uuid").uuid4().hex,
        "symbol": symbol, "strategy": strategy, "timeframe": timeframe,
        "window": window,
        "net_pnl": stats.get("net_profit"), "net_pct": stats.get("net_profit_pct"),
        "max_dd": stats.get("max_drawdown"), "max_dd_pct": stats.get("max_drawdown_pct"),
        "profit_factor": stats.get("profit_factor"),
        "win_rate_pct": stats.get("win_rate_pct"),
        "winners": stats.get("winning_trades"),
        "total_trades": (result or {}).get("trades", 0),
        "gross_profit": stats.get("gross_profit"), "gross_loss": stats.get("gross_loss"),
        "buy_hold_return": stats.get("buy_hold_return"),
        "buy_hold_return_pct": stats.get("buy_hold_return_pct"),
        "sharpe_ratio": stats.get("sharpe_ratio"), "sortino_ratio": stats.get("sortino_ratio"),
        "max_runup": stats.get("max_runup"), "max_runup_pct": stats.get("max_runup_pct"),
        "commission_paid": stats.get("commission_paid"),
        "params": params, "engine_commit": engine_commit_fingerprint(),
        "app_version": os.environ.get("PINELAB_APP_VERSION"),
        "script_sha256": script_sha256,


        "data_feed": (result or {}).get("data_feed", "iex"),
        "bars_sha256": (result or {}).get("bars_sha256"),
    }


def resolve_owner(key: "str | None" = None, owner_person_id: "str | None" = None,
                   home: "Path | None" = None) -> "tuple[str, str] | tuple[None, None]":
    """Local Pine Lab runtime and service integration."""
    home = home or runtime.data_dir()
    if key is None:


        identity = onboarding.load_identity_strict(home)
    else:
        identity = onboarding.load_identity(home)
    if key is None:


        if identity is None:
            return None, None
        return identity["key"], owner_person_id or identity["person_id"]
    if owner_person_id is not None:
        return key, owner_person_id
    if identity is not None and identity["key"] == key:
        return key, identity["person_id"]
    resolved = current_person_id(key, http.machine_hwid())
    if resolved is None:
        return None, None  
    return key, resolved


def enqueue_from_run(symbol, params, result, script_sha256,
                      timeframe="5", window=None, con_path=None,
                      owner_person_id=None, key=None, home=None) -> str | None:
    """Standalone caller form (own connection, own commit) - kept for tests
    and any future caller outside an already-open transaction. db.py's
    record_run() calls build_run_row()/resolve_owner()/enqueue_in_tx()
    directly instead, inside its OWN transaction (finding 2 / binding
    decision: ONE transaction for the run and its outbox row).

    Returns the outbox row id, or None if there is no identity to own this
    run - never raises, because a backtest that already committed locally
    must not fail on a sync concern."""
    home = home or runtime.data_dir()
    key, owner_person_id = resolve_owner(key, owner_person_id, home)
    if owner_person_id is None:
        return None
    run_row = build_run_row(symbol, params, result, script_sha256, timeframe, window)
    db_path = con_path or str(_default_ledger_path())
    con = sqlite3.connect(db_path, timeout=10)
    try:
        return enqueue(con, run_row, owner_person_id)
    finally:
        con.close()


def _default_ledger_path() -> Path:
    try:
        from engine import DB_PATH  
        return DB_PATH
    except Exception:
        return Path(os.environ.get("PINELAB_DB") or "db/pine-lab.db")


_PERSON_CACHE: dict[str, str] = {}


def current_person_id(key: str, hwid: str, use_cache: bool = True) -> str | None:
    if use_cache and key in _PERSON_CACHE:
        return _PERSON_CACHE[key]
    try:
        status, body = http.api("me", key=key, hwid=hwid)
    except (urllib.error.URLError, OSError):
        return None
    if status != 200:
        return None
    person_id = body.get("person_id")
    if person_id:
        _PERSON_CACHE[key] = person_id
    return person_id


_BACKOFF_STEPS = (5, 30, 120, 600, 1800, 3600)  


def _due(row, now):
    return not row["next_attempt_at"] or row["next_attempt_at"] <= now


def _mark(con, row_id, **fields):
    sets = ", ".join("%s = :%s" % (k, k) for k in fields)
    con.execute("UPDATE %s SET %s WHERE id = :id" % (OUTBOX_TABLE, sets),
                {**fields, "id": row_id})
    con.commit()


def _retry(con, row, error, now):
    import time
    attempts = row["attempts"] + 1
    wait = _BACKOFF_STEPS[min(attempts - 1, len(_BACKOFF_STEPS) - 1)]
    next_at = datetime.fromtimestamp(time.time() + wait, timezone.utc).isoformat()
    _mark(con, row["id"], attempts=attempts, last_error=error,
          last_attempt_at=now, next_attempt_at=next_at,
          status="pending")  


def push_pending(con, key, hwid, max_rows=50,
                  resolve_person=current_person_id, force=False) -> dict:
    ensure_outbox_schema(con)
    con.row_factory = sqlite3.Row
    now = datetime.now(timezone.utc).isoformat()


    now_person = resolve_person(key, hwid)
    placeholders = ",".join("?" * len(_SENDABLE_STATUSES))


    rows = con.execute(
        "SELECT id, owner_person_id, payload_json, payload_sha256,"
        " enqueued_at, attempts, last_attempt_at, next_attempt_at,"
        " last_error, status"
        " FROM %s WHERE status IN (%s)"
        " ORDER BY (owner_person_id = ?) DESC, next_attempt_at ASC"
        " LIMIT ?"
        % (OUTBOX_TABLE, placeholders),
        (*_SENDABLE_STATUSES, now_person, max_rows)).fetchall()
    outcome = {"acked": 0, "permanent_error": 0, "retry": 0, "waiting": 0, "held": 0,
               "failed": 0}   
    for row in rows:
        if not force and not _due(row, now):   
            outcome["retry"] += 1
            continue
        if now_person is None:
            outcome["waiting"] += 1
            continue
        if now_person != row["owner_person_id"]:
            _mark(con, row["id"], status="held_other_person",
                  last_error="queued under another person", last_attempt_at=now)
            outcome["held"] += 1
            continue


        payload = json.loads(row["payload_json"])
        payload["payload_sha256"] = row["payload_sha256"]
        try:
            status, body = http.api("runs", "POST", payload, key=key, hwid=hwid)
        except (urllib.error.URLError, OSError) as e:
            _retry(con, row, "network: %s" % e, now)
            outcome["retry"] += 1; outcome["failed"] += 1
            continue
        if status in (400, 413):
            _mark(con, row["id"], status="permanent_error",
                  last_error="push HTTP %s: %s" % (status, body),
                  last_attempt_at=now)
            outcome["permanent_error"] += 1
            continue
        if status in (401, 403):


            _retry(con, row, "auth paused (HTTP %s): %s" % (status, body), now)
            outcome["retry"] += 1; outcome["failed"] += 1
            continue
        if status != 200:
            _retry(con, row, "push HTTP %s" % status, now)
            outcome["retry"] += 1; outcome["failed"] += 1
            continue
        if (body.get("actor") == row["owner_person_id"]
                and body.get("payload_sha256") == row["payload_sha256"]):
            _mark(con, row["id"], status="acked", last_error=None, last_attempt_at=now)
            outcome["acked"] += 1
        else:
            _mark(con, row["id"], status="permanent_error",
                  last_error="id reused with a different payload (actor=%r "
                             "sha=%r)" % (body.get("actor"), body.get("payload_sha256")),
                  last_attempt_at=now)
            outcome["permanent_error"] += 1
    return outcome


def pending_outbox_count(home: "Path", person_id: str) -> int:
    """Local Pine Lab runtime and service integration."""
    db_path = Path(home) / "pine-lab.db"
    if not db_path.exists():
        return 0
    try:
        con = sqlite3.connect(
            "file:%s?mode=ro" % str(db_path).replace("\\", "/"), uri=True, timeout=5)
    except Exception:
        return 0
    try:
        exists = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (OUTBOX_TABLE,)).fetchone()
        if not exists:
            return 0
        placeholders = ",".join("?" * len(_SENDABLE_STATUSES))
        row = con.execute(
            "SELECT COUNT(*) FROM %s WHERE owner_person_id = ? AND status IN (%s)"
            % (OUTBOX_TABLE, placeholders),
            (person_id, *_SENDABLE_STATUSES)).fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return 0
    finally:
        con.close()


def sync_status(con) -> dict:
    ensure_outbox_schema(con)
    counts = dict(con.execute(
        "SELECT status, COUNT(*) FROM %s GROUP BY status" % OUTBOX_TABLE).fetchall())
    label = "ok"
    if counts.get("permanent_error"):
        label = "error"
    elif counts.get("held_other_person"):
        label = "queued under another person"
    elif counts.get("pending"):
        label = "waiting"
    return {"label": label, **{k: counts.get(k, 0) for k in
                                ("pending", "acked", "permanent_error", "held_other_person")}}


def outbox_has_due(home: "Path", force: bool = False) -> bool:
    """LOCAL ONLY (read-only connection, no network): is any outbox row
    waiting to be sent - and, unless `force`, past its backoff? This is
    what lets a cycle with nothing queued skip /me and /runs entirely."""
    db_path = Path(home) / "pine-lab.db"
    if not db_path.exists():
        return False
    try:
        con = sqlite3.connect(
            "file:%s?mode=ro" % str(db_path).replace("\\", "/"), uri=True, timeout=5)
    except sqlite3.Error:
        return False
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                           (OUTBOX_TABLE,)).fetchone():
            return False
        placeholders = ",".join("?" * len(_SENDABLE_STATUSES))
        sql = "SELECT 1 FROM %s WHERE status IN (%s)" % (OUTBOX_TABLE, placeholders)
        args = list(_SENDABLE_STATUSES)
        if not force:
            sql += " AND (next_attempt_at IS NULL OR next_attempt_at <= ?)"
            args.append(datetime.now(timezone.utc).isoformat())
        return con.execute(sql + " LIMIT 1", args).fetchone() is not None
    finally:
        con.close()


def push_once(home: "Path", force: bool = False) -> dict:
    """One send of this PC's outbox: nothing to do without a readable
    identity; otherwise push pending rows (force = ignore backoff)."""
    identity = onboarding.load_identity(home)
    if identity is None:
        return {"skipped": "sync not set up"}
    con = sqlite3.connect(str(Path(home) / "pine-lab.db"), timeout=30)
    try:
        out = push_pending(con, identity["key"], http.machine_hwid(), force=force)
        if out.get("waiting"):
            out["error"] = "network: could not confirm who this key belongs to"
        elif out.get("failed"):
            row = con.execute(
                "SELECT last_error FROM %s WHERE status = 'pending' AND last_error IS NOT NULL"
                " ORDER BY last_attempt_at DESC LIMIT 1" % OUTBOX_TABLE).fetchone()
            out["error"] = (row[0] if row else None) or "a run could not be sent"
        return out
    finally:
        con.close()


SYNC_STATE_FILE = "sync_state.json"
DEFAULT_SYNC_INTERVAL_S = 3 * 3600
CLOSE_BUDGET_S = 4.0     


_OUTBOXES: list = []
_CYCLE_LOCK = threading.Lock()
_SCHEDULER = None


def register_outbox(name: str, has_due, push) -> None:
    """Hook for another local queue (e.g. the `activity` log) to ride the
    same cycle instead of growing its own timer. `has_due(home, force)`
    must be read-only and make NO network call - it is how an idle cycle
    stays offline. `push(home, force)` sends one batch and returns a dict;
    a dict with an "error" key marks the cycle failed with that reason.
    Register at import time of a module the app AND the supervisor import
    (the close-time cycle runs in the supervisor). Same name = replaced."""
    _OUTBOXES[:] = [o for o in _OUTBOXES if o[0] != name] + [(name, has_due, push)]


register_outbox("shared_runs", outbox_has_due, push_once)


def _activity_has_due(home: "Path", force: bool = False) -> bool:
    """LOCAL ONLY: any pending `activity` event (past its backoff unless
    force)? pinelab_activity.push_once itself resolves /me first, so this
    check is what keeps an idle cycle off the network."""
    db_path = Path(home) / "pine-lab.db"
    if not db_path.exists():
        return False
    try:
        con = sqlite3.connect(
            "file:%s?mode=ro" % str(db_path).replace("\\", "/"), uri=True, timeout=5)
    except sqlite3.Error:
        return False
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='activity'"
                           ).fetchone():
            return False
        sql, args = "SELECT 1 FROM activity WHERE sync_status = 'pending'", []
        if not force:
            sql += " AND (next_attempt_at IS NULL OR next_attempt_at <= ?)"
            args.append(datetime.now(timezone.utc).isoformat())
        return con.execute(sql + " LIMIT 1", args).fetchone() is not None
    finally:
        con.close()


def _activity_push(home: "Path", force: bool = False) -> dict:
    import pinelab_activity
    out = pinelab_activity.push_once(home)
    if out.get("retry"):
        out["error"] = "network: %d activity event(s) not sent yet" % out["retry"]
    return out


register_outbox("activity", _activity_has_due, _activity_push)


def _write_sync_state(home: Path, state: dict) -> None:
    path = Path(home) / SYNC_STATE_FILE
    tmp = path.with_name(path.name + ".tmp-%d-%d" % (os.getpid(), threading.get_ident()))
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def run_cycle(home: "Path", reason: str = "scheduled", force: bool = False) -> dict:
    """One sync cycle. Never raises; one cycle at a time per process."""
    home = Path(home)
    if not _CYCLE_LOCK.acquire(blocking=False):
        return {"skipped": "a sync is already running"}
    try:
        import pinelab_backup
        results, errors = {}, []
        for name, has_due, push in list(_OUTBOXES):
            try:
                results[name] = push(home, force) if has_due(home, force) \
                    else {"skipped": "nothing queued"}
            except Exception as exc:
                results[name] = {"error": "%s failed (%s)" % (name, type(exc).__name__)}
            if results[name].get("error"):
                errors.append(results[name]["error"])
        try:
            results["backup"] = pinelab_backup.backup_once(home)
        except Exception as exc:
            results["backup"] = {"error": "backup failed (%s)" % type(exc).__name__}
        if results["backup"].get("error"):
            errors.append(results["backup"]["error"])
        now = datetime.now(timezone.utc).isoformat()
        state = _read_json(home / SYNC_STATE_FILE)
        state.update({"last_cycle_at": now, "last_reason": reason,
                      "last_error": errors[0] if errors else None})
        if not errors:
            state["last_ok_at"] = now
        try:
            _write_sync_state(home, state)
        except OSError:
            pass
        return results
    finally:
        _CYCLE_LOCK.release()


class _Scheduler:
    def __init__(self, home: Path, interval_s: float):
        self.home, self.interval_s = Path(home), interval_s
        self._wake, self._stop = threading.Event(), threading.Event()
        self._manual = False
        self._thread = threading.Thread(target=self._loop, name="pinelab-sync", daemon=True)

    def _loop(self):
        reason = "startup"
        while not self._stop.is_set():
            manual, self._manual = self._manual, False
            try:
                run_cycle(self.home, "manual" if manual else reason, force=manual)
            except Exception as exc:
                print("[sync] cycle failed: %s" % type(exc).__name__)
            reason = "scheduled"
            self._wake.wait(self.interval_s)
            self._wake.clear()

    def trigger(self):
        self._manual = True
        self._wake.set()

    def stop(self):
        self._stop.set()
        self._wake.set()


def start_scheduler(home: "Path", interval_s: "float | None" = None):
    """Start the one background sync thread (first cycle immediately)."""
    global _SCHEDULER
    if interval_s is None:
        interval_s = float(os.environ.get("PINELAB_SYNC_INTERVAL_S", DEFAULT_SYNC_INTERVAL_S))
    _SCHEDULER = _Scheduler(home, interval_s)
    _SCHEDULER._thread.start()
    return _SCHEDULER


def trigger_sync_now() -> bool:
    """"Sync now": wake the scheduler for a cycle that also skips push
    backoff. False if no scheduler runs in this process."""
    if _SCHEDULER is None:
        return False
    _SCHEDULER.trigger()
    return True


def run_close_cycle(home: "Path", budget_s: float = CLOSE_BUDGET_S) -> dict:
    """Best-effort cycle at app close, bounded: whatever is not done within
    budget_s is abandoned (the thread is a daemon) and simply goes out with
    the next cycle after restart - nothing is lost, rows stay queued."""
    out = {}

    def work():
        out.update(run_cycle(home, "close", force=True))

    t = threading.Thread(target=work, name="pinelab-sync-close", daemon=True)
    t.start()
    t.join(budget_s)
    return out if not t.is_alive() else {"timeout": True}


def _plain_reason(reason: str) -> str:
    r = (reason or "").lower()
    if r.startswith("network") or "connection" in r or "urlerror" in r or "timeout" in r:
        return "no internet connection"
    if "auth paused" in r or "401" in r:
        return "the person key was rejected"
    if "403" in r:
        return "this key is locked to another PC"
    if "quota full" in r:
        return "backup storage is full"
    return (reason or "unknown error")[:90]


def sync_summary(home: "Path") -> dict:
    """What the status line shows. Local reads only - never a network call.
    state: off | running | failed | pending | ok."""
    import pinelab_backup
    home = Path(home)
    redownload = pinelab_backup.pending_redownloads(home)
    base = {"redownload": redownload, "running": _CYCLE_LOCK.locked()}
    if onboarding.load_identity(home) is None:
        return {**base, "state": "off", "reason": "no person key on this PC"}
    sync = _read_json(home / SYNC_STATE_FILE)
    backup = _read_json(home / pinelab_backup.BACKUP_STATE_FILE)
    base["last_ok_at"] = sync.get("last_ok_at") or backup.get("last_backup_at")
    base["last_cycle_at"] = sync.get("last_cycle_at")
    if base["running"]:
        return {**base, "state": "running"}
    queued = permanent = 0
    outbox_error = None
    db_path = home / "pine-lab.db"
    if db_path.exists():
        try:
            con = sqlite3.connect(
                "file:%s?mode=ro" % str(db_path).replace("\\", "/"), uri=True, timeout=5)
            try:
                if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                               (OUTBOX_TABLE,)).fetchone():
                    for status, err, n in con.execute(
                            "SELECT status, MAX(last_error), COUNT(*) FROM %s"
                            " WHERE status IN ('pending', 'held_other_person', 'permanent_error')"
                            " GROUP BY status" % OUTBOX_TABLE):
                        if status == "permanent_error":
                            permanent = n
                        else:
                            queued += n
                            outbox_error = outbox_error or err
            finally:
                con.close()
        except sqlite3.Error:
            pass
    error = sync.get("last_error") or backup.get("last_error") or outbox_error
    if error:
        return {**base, "state": "failed", "reason": _plain_reason(error)}
    if permanent:
        return {**base, "state": "failed",
                "reason": "%d run(s) were refused by the server" % permanent}
    changed = (backup.get("last_backup_fingerprint")
               != pinelab_backup._local_generation_fingerprint(home, include_bars=False))
    if not pinelab_backup.restore_decision_made(home):
        return {**base, "state": "pending",
                "reason": "backup starts after the restore question at startup"}
    if queued or changed or not base["last_ok_at"]:
        return {**base, "state": "pending"}
    return {**base, "state": "ok"}
