"""Local Pine Lab runtime and service integration."""
import json
import os
import re
import sqlite3
import threading
import time
import urllib.error
import uuid
from datetime import datetime, timezone
from pathlib import Path

TABLE = "activity"
KINDS = ("chat_user", "chat_assistant", "spec_preview", "spec_save", "backtest",
         "refusal", "error", "update_applied", "login", "update_check")
MAX_TEXT_CHARS = 8000          
MAX_PAYLOAD_BYTES = 16 * 1024  
BATCH_MAX_EVENTS = 100         
BATCH_MAX_BYTES = 48 * 1024    
_BACKOFF_STEPS = (30, 120, 600, 1800, 3600)

_DDL = (
    "CREATE TABLE IF NOT EXISTS activity ("
    " id TEXT PRIMARY KEY,"
    " ts TEXT NOT NULL,"
    " app_version TEXT,"
    " person TEXT,"
    " owner_person_id TEXT,"
    " kind TEXT NOT NULL,"
    " payload_json TEXT NOT NULL,"
    " sync_status TEXT NOT NULL DEFAULT 'pending',"
    " attempts INTEGER NOT NULL DEFAULT 0,"
    " next_attempt_at TEXT,"
    " last_error TEXT)",
    "CREATE INDEX IF NOT EXISTS ix_activity_sync ON activity(sync_status, ts)",
    "CREATE TRIGGER IF NOT EXISTS activity_no_delete BEFORE DELETE ON activity"
    " BEGIN SELECT RAISE(ABORT, 'activity is append-only'); END",
    "CREATE TRIGGER IF NOT EXISTS activity_no_edit BEFORE UPDATE OF"
    " id, ts, app_version, person, owner_person_id, kind, payload_json ON activity"
    " BEGIN SELECT RAISE(ABORT, 'activity is append-only'); END",
)
_READY: set = set()
_LOCK = threading.Lock()


MASK = "[REDACTED]"
_SECRET_KEY_RE = re.compile(
    r"(pass(word|wd|code)?|pwd|secret|token|api[_-]?key|key[_-]?id|cookie|"
    r"authorization|bearer|session[_-]?(id|token|cookie)|credential|private[_-]?key)",
    re.I)  
_PATTERNS = [
    re.compile(r"\bpl_[0-9a-f]{8}_[A-Za-z0-9_-]{4,}"),                 
    re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"),  
    re.compile(r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}"),                   
    re.compile(r"\bsb_(?:secret|publishable)_[A-Za-z0-9_-]+"),          
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),                        
    re.compile(r"\b[PAC]K[A-Z0-9]{14,}\b"),                             
    re.compile(r"(?i)\bbearer\s+[^\s\"']+"),


    re.compile(r"(?i)\b([\w-]*(?:pass(?:word|wd|code)?|pwd|secret|token|api[_-]?key|"
               r"cookie|session|credential)[\w-]*)(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&]+)"),

    re.compile(r"(?i)\b(pass(?:word|code)?|secret)(\s+(?:is|was)\s+)(\S+)"),
]


_LONG_TOKEN_RE = re.compile(r"[A-Za-z0-9+/_=-]{32,}")


def _mask_long_token(m):
    s = m.group(0)
    if (any(c.isupper() for c in s) and any(c.islower() for c in s)
            and any(c.isdigit() for c in s)):
        return MASK
    return s


def redact(text: str) -> str:
    if not isinstance(text, str) or not text:
        return text
    for pat in _PATTERNS:
        if pat.groups >= 3:
            text = pat.sub(lambda m: m.group(1) + m.group(2) + MASK, text)
        else:
            text = pat.sub(MASK, text)
    return _LONG_TOKEN_RE.sub(_mask_long_token, text)


def _clean(value, depth=0):
    """Redact every string, drop values under secret-named keys, cap sizes."""
    if depth > 8:
        return "[nested too deep]"
    if isinstance(value, str):
        v = redact(value)
        return v if len(v) <= MAX_TEXT_CHARS else v[:MAX_TEXT_CHARS] + "...[truncated]"
    if isinstance(value, dict):
        out = {}
        for k, v in list(value.items())[:200]:
            k = str(k)[:100]
            out[k] = MASK if _SECRET_KEY_RE.search(k) else _clean(v, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [_clean(v, depth + 1) for v in list(value)[:500]]
    if isinstance(value, float) and value != value:
        return None
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _clean(str(value), depth)


def sanitize_payload(payload) -> dict:
    p = _clean(payload if isinstance(payload, dict) else {"value": payload})
    raw = json.dumps(p, separators=(",", ":"), default=str)
    if len(raw.encode("utf-8")) <= MAX_PAYLOAD_BYTES:
        return p

    for limit in (2000, 500, 100):
        p = _shrink(p, limit)
        raw = json.dumps(p, separators=(",", ":"), default=str)
        if len(raw.encode("utf-8")) <= MAX_PAYLOAD_BYTES:
            return p
    return {"truncated": True, "original_bytes": len(raw.encode("utf-8"))}


def _shrink(v, limit):
    if isinstance(v, str):
        return v if len(v) <= limit else v[:limit] + "...[truncated]"
    if isinstance(v, dict):
        return {k: _shrink(x, limit) for k, x in v.items()}
    if isinstance(v, list):
        return [_shrink(x, limit) for x in v[:50]]
    return v


def enabled() -> bool:
    return os.environ.get("PINELAB_ACTIVITY", "1") != "0"


def default_db_path() -> Path:
    return Path(os.environ.get("PINELAB_DB") or "db/pine-lab.db")


def ensure_schema(con: sqlite3.Connection) -> None:
    for stmt in _DDL:
        con.execute(stmt)
    con.commit()


def _connect(db_path) -> sqlite3.Connection:


    if not os.path.isfile(str(db_path)):
        raise FileNotFoundError("no ledger at this path")
    con = sqlite3.connect(str(db_path), timeout=5)
    key = os.path.abspath(str(db_path))
    if key not in _READY:
        with _LOCK:
            ensure_schema(con)
            _READY.add(key)
    return con


def app_version() -> "str | None":
    return os.environ.get("PINELAB_APP_VERSION")


_OWNER_CACHE: dict = {}


def _owner_person_id(db_path) -> "str | None":
    """The onboarded person on this PC, read locally (no network), cached for
    the process. None in dev / before onboarding - the server still stamps
    the real person from the key at push time."""
    home = Path(db_path).parent
    if home in _OWNER_CACHE:
        return _OWNER_CACHE[home]
    owner = None
    try:
        import pinelab_onboarding as onboarding
        ident = onboarding.load_identity(home)
        owner = ident["person_id"] if ident else None
    except Exception:
        owner = None
    _OWNER_CACHE[home] = owner
    return owner


def record(kind: str, payload=None, person: "str | None" = None, db_path=None) -> "str | None":
    """Append one event. Returns its id, or None if it could not be written.
    Never raises."""
    if not enabled() or kind not in KINDS:
        return None
    try:
        db_path = db_path or default_db_path()
        clean = sanitize_payload(payload or {})
        event_id = str(uuid.uuid4())
        con = _connect(db_path)
        try:
            con.execute(
                "INSERT INTO activity (id, ts, app_version, person, owner_person_id,"
                " kind, payload_json, sync_status, attempts, next_attempt_at, last_error)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 0, NULL, NULL)",
                (event_id, datetime.now(timezone.utc).isoformat(), app_version(),
                 redact(str(person))[:64] if person else None,
                 _owner_person_id(db_path), kind,
                 json.dumps(clean, separators=(",", ":"), default=str)))
            con.commit()
        finally:
            con.close()
        return event_id
    except FileNotFoundError:
        return None  
    except Exception as exc:
        print("[activity] not recorded: %s" % type(exc).__name__, flush=True)
        return None


def note_app_start(db_path=None, version: "str | None" = None) -> "str | None":
    """Record update_applied when this process's version differs from the
    version on the newest event already logged. Never raises."""
    version = version or app_version()
    if not version or not enabled():
        return None
    try:
        db_path = db_path or default_db_path()
        con = _connect(db_path)
        try:
            row = con.execute(
                "SELECT app_version FROM activity WHERE app_version IS NOT NULL"
                " ORDER BY ts DESC LIMIT 1").fetchone()
        finally:
            con.close()
        if row and row[0] != version:
            return record("update_applied", {"from": row[0], "to": version}, db_path=db_path)
    except FileNotFoundError:
        pass
    except Exception as exc:
        print("[activity] app start not checked: %s" % type(exc).__name__, flush=True)
    return None


def _wire_event(row) -> dict:
    return {"id": row["id"], "ts": row["ts"], "app_version": row["app_version"],
            "local_user": row["person"], "kind": row["kind"],
            "payload": json.loads(row["payload_json"])}


def _batches(rows):
    batch, size = [], 2
    for row in rows:
        ev = _wire_event(row)
        n = len(json.dumps(ev, separators=(",", ":"), default=str).encode("utf-8")) + 1
        if batch and (len(batch) >= BATCH_MAX_EVENTS or size + n > BATCH_MAX_BYTES):
            yield batch
            batch, size = [], 2
        batch.append((row, ev))
        size += n
    if batch:
        yield batch


def _set(con, ids, **fields):
    sets = ", ".join("%s = ?" % k for k in fields)
    con.executemany("UPDATE activity SET %s WHERE id = ?" % sets,
                    [(*fields.values(), i) for i in ids])
    con.commit()


def _retry(con, rows, error):
    now = time.time()
    for row in rows:
        attempts = row["attempts"] + 1
        wait = _BACKOFF_STEPS[min(attempts - 1, len(_BACKOFF_STEPS) - 1)]
        con.execute("UPDATE activity SET attempts = ?, next_attempt_at = ?, last_error = ?"
                    " WHERE id = ?",
                    (attempts, datetime.fromtimestamp(now + wait, timezone.utc).isoformat(),
                     error[:300], row["id"]))
    con.commit()


def _send(con, batch, key, hwid, api) -> dict:
    rows = [r for r, _ in batch]
    try:
        status, body = api("activity", "POST", {"events": [e for _, e in batch]},
                           key=key, hwid=hwid)
    except (urllib.error.URLError, OSError) as exc:
        _retry(con, rows, "network: %s" % type(exc).__name__)
        return {"retry": len(rows)}
    if status == 200 and isinstance(body, dict):
        stored = set(body.get("stored") or [])
        foreign = set(body.get("foreign") or [])
        acked = [r["id"] for r in rows if r["id"] in stored]
        bad = [r["id"] for r in rows if r["id"] in foreign]
        _set(con, acked, sync_status="acked", last_error=None)
        _set(con, bad, sync_status="permanent_error", last_error="id stored under another person")
        rest = [r for r in rows if r["id"] not in stored and r["id"] not in foreign]
        if rest:
            _retry(con, rest, "not confirmed by server")
        return {"acked": len(acked), "permanent_error": len(bad), "retry": len(rest)}
    if status in (400, 413):
        if len(batch) > 1:  
            out = {}
            for one in batch:
                for k, v in _send(con, [one], key, hwid, api).items():
                    out[k] = out.get(k, 0) + v
            return out
        _set(con, [rows[0]["id"]], sync_status="permanent_error",
             last_error="push HTTP %s: %s" % (status, str(body)[:200]))
        return {"permanent_error": 1}
    _retry(con, rows, "push HTTP %s" % status)  
    return {"retry": len(rows)}


def push_pending(con: sqlite3.Connection, key: str, hwid: str, person_id: "str | None",
                 max_rows: int = 500, api=None) -> dict:
    """Send due pending events owned by `person_id` (or recorded before any
    identity existed). Rows queued under another person stay pending - same
    rule as the shared-runs outbox (R5.1)."""
    if api is None:
        import pinelab_http
        api = pinelab_http.api
    ensure_schema(con)
    con.row_factory = sqlite3.Row
    outcome = {"acked": 0, "permanent_error": 0, "retry": 0}
    if not person_id:
        return {**outcome, "skipped": "person unknown"}
    now = datetime.now(timezone.utc).isoformat()
    rows = con.execute(
        "SELECT id, ts, app_version, person, kind, payload_json, attempts FROM activity"
        " WHERE sync_status = 'pending' AND (owner_person_id = ? OR owner_person_id IS NULL)"
        " AND (next_attempt_at IS NULL OR next_attempt_at <= ?)"
        " ORDER BY ts LIMIT ?", (person_id, now, max_rows)).fetchall()
    for batch in _batches(rows):
        for k, v in _send(con, batch, key, hwid, api).items():
            outcome[k] = outcome.get(k, 0) + v
    return outcome


def push_once(home: "Path") -> dict:
    """One activity send cycle for the running app. Called from the one
    sync cycle (pinelab_sync.run_cycle, registered as outbox "activity");
    safe to call from anywhere."""
    import pinelab_http as http
    import pinelab_onboarding as onboarding
    import pinelab_sync
    if not enabled():
        return {"skipped": "disabled"}
    identity = onboarding.load_identity(home)
    if identity is None:
        return {"skipped": "sync not set up"}
    db = Path(home) / "pine-lab.db"
    if not db.exists():
        return {"skipped": "no ledger"}
    hwid = http.machine_hwid()
    person = pinelab_sync.current_person_id(identity["key"], hwid)
    con = sqlite3.connect(str(db), timeout=30)
    try:
        return push_pending(con, identity["key"], hwid, person)
    finally:
        con.close()
