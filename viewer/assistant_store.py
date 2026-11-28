"""Local SQLite Assistant history. Never placed below the served viewer tree.

The owner is a hash of the verified session subject, not a browser-supplied id.
Each write opens its own short transaction; model and engine calls hold no DB lock.
"""
import hashlib
import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

ID = re.compile(r"^[0-9a-f]{32}$")
_SECRET_KEY = re.compile(r"(?:authorization|password|secret|access_token|refresh_token|api_key|private_key|device_code|user_code|auth_json|credential|client_secret)", re.I)
_SECRET_TEXT = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]+|\bsk-[A-Za-z0-9_-]{16,}")


def clean(value, depth=0):
    """Redact credential fields BEFORE they enter either the prompt or the log."""
    if depth > 35:
        raise ValueError("Assistant data is nested too deeply")
    if isinstance(value, dict):
        return {str(k): "[redacted]" if _SECRET_KEY.search(str(k)) else clean(v, depth + 1)
                for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v, depth + 1) for v in value]
    if isinstance(value, str):
        return _SECRET_TEXT.sub("[redacted]", value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    raise ValueError("Assistant data must be JSON")


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class Store:
    def __init__(self, profile):
        self.path = Path(profile).resolve() / "assistant.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
                    created_at REAL NOT NULL, updated_at REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS conversation_owner ON conversations(owner,updated_at);
                CREATE TABLE IF NOT EXISTS turns (
                    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id),
                    status TEXT NOT NULL, question TEXT NOT NULL, context_json TEXT NOT NULL,
                    answer TEXT, error TEXT, run_ids_json TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL, updated_at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    turn_id TEXT NOT NULL REFERENCES turns(id), step INTEGER NOT NULL,
                    type TEXT NOT NULL, payload_json TEXT NOT NULL, created_at REAL NOT NULL);
                CREATE INDEX IF NOT EXISTS event_turn ON events(turn_id,id);
            """)
            # Additive migration: retain every old chat, turn and event.
            if "archived" not in {r[1] for r in con.execute("PRAGMA table_info(conversations)")}:
                con.execute("ALTER TABLE conversations ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
            con.execute("PRAGMA user_version=2")
        # A viewer process restart cannot resume a model/HTTP request honestly.
        with self.connect() as con:
            con.execute("UPDATE turns SET status='interrupted',error=?,updated_at=? "
                        "WHERE status IN ('running','cancelling')",
                        ("The viewer restarted. Earlier completed tool receipts remain; an in-flight engine request may have finished independently.", time.time()))

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.path, timeout=15)
        try:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA foreign_keys=ON")
            with con:
                yield con
        finally:
            con.close()

    @staticmethod
    def owner(sub):
        return hashlib.sha256(sub.encode("utf-8")).hexdigest()

    def create(self, sub, title="New conversation"):
        now, cid = time.time(), uuid.uuid4().hex
        title = str(title or "New conversation").strip()[:160] or "New conversation"
        with self.connect() as con:
            con.execute("INSERT INTO conversations (id,owner,title,created_at,updated_at) VALUES (?,?,?,?,?)",
                        (cid, self.owner(sub), clean(title), now, now))
        return self.conversation(sub, cid)

    def conversation(self, sub, cid):
        if not isinstance(cid, str) or not ID.fullmatch(cid):
            raise KeyError("conversation not found")
        with self.connect() as con:
            row = con.execute("SELECT id,title,created_at,updated_at,archived FROM conversations "
                              "WHERE id=? AND owner=?", (cid, self.owner(sub))).fetchone()
        if not row:
            raise KeyError("conversation not found")
        return dict(row)

    def list(self, sub, query="", archived=False, limit=50, offset=0):
        if not isinstance(query, str) or len(query) > 200:
            raise ValueError("search must be text up to 200 characters")
        if type(archived) is not bool or type(limit) is not int or not 1 <= limit <= 200 or type(offset) is not int or not 0 <= offset <= 100000:
            raise ValueError("invalid conversation list bounds")
        # Literal substring search; user '%'/'_' never become SQL wildcards.
        term = "%" + query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        with self.connect() as con:
            return [dict(r) for r in con.execute(
                "SELECT c.id,c.title,c.created_at,c.updated_at,c.archived,"
                "(SELECT count(*) FROM turns t WHERE t.conversation_id=c.id) AS turn_count "
                "FROM conversations c WHERE c.owner=? AND c.archived=? AND "
                "(c.title LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM turns t WHERE t.conversation_id=c.id "
                "AND (t.question LIKE ? ESCAPE '\\' OR t.answer LIKE ? ESCAPE '\\'))) "
                "ORDER BY c.updated_at DESC,c.id DESC LIMIT ? OFFSET ?",
                (self.owner(sub), int(archived), term, term, term, limit, offset))]

    def manage(self, sub, cid, changes):
        self.conversation(sub, cid)
        if not isinstance(changes, dict) or not changes or set(changes) - {"title", "archived"}:
            raise ValueError("provide title and/or archived only")
        if "title" in changes and (not isinstance(changes["title"], str) or not changes["title"].strip() or len(changes["title"]) > 160):
            raise ValueError("title must be nonempty text up to 160 characters")
        if "archived" in changes and type(changes["archived"]) is not bool:
            raise ValueError("archived must be true or false")
        with self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            if "archived" in changes and con.execute(
                "SELECT 1 FROM turns WHERE conversation_id=? AND status IN ('running','cancelling')", (cid,)
            ).fetchone():
                raise ValueError("Stop or finish the active turn before archiving or restoring")
            fields, values = [], []
            if "title" in changes:
                fields.append("title=?")
                values.append(clean(changes["title"].strip()))
            if "archived" in changes:
                fields.append("archived=?")
                values.append(int(changes["archived"]))
            con.execute("UPDATE conversations SET " + ",".join(fields) + ",updated_at=? WHERE id=? AND owner=?",
                        (*values, time.time(), cid, self.owner(sub)))
        return self.conversation(sub, cid)

    def start(self, sub, cid, question, context):
        self.conversation(sub, cid)
        now, tid = time.time(), uuid.uuid4().hex
        with self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT archived FROM conversations WHERE id=? AND owner=?", (cid, self.owner(sub))).fetchone()[0]:
                raise ValueError("Restore this archived conversation before sending a message")
            if con.execute("SELECT 1 FROM turns WHERE conversation_id=? "
                           "AND status IN ('running','cancelling')", (cid,)).fetchone():
                raise ValueError("This conversation already has a running turn")
            con.execute("INSERT INTO turns (id,conversation_id,status,question,context_json,created_at,updated_at) "
                        "VALUES (?,?,'running',?,?,?,?)", (tid, cid, clean(question), dumps(clean(context)), now, now))
            con.execute("UPDATE conversations SET updated_at=?,title=CASE WHEN title='New conversation' "
                        "THEN ? ELSE title END WHERE id=?", (now, clean(question)[:160], cid))
        return tid

    @staticmethod
    def _turn(row):
        item = dict(row)
        item["context"] = json.loads(item.pop("context_json"))
        item["run_ids"] = json.loads(item.pop("run_ids_json"))
        return item

    def turn(self, sub, tid):
        if not isinstance(tid, str) or not ID.fullmatch(tid):
            raise KeyError("turn not found")
        with self.connect() as con:
            row = con.execute("SELECT t.* FROM turns t JOIN conversations c ON c.id=t.conversation_id "
                              "WHERE t.id=? AND c.owner=?", (tid, self.owner(sub))).fetchone()
        if not row:
            raise KeyError("turn not found")
        return self._turn(row)

    def update(self, tid, status, answer=None, error=None, run_ids=None):
        now = time.time()
        with self.connect() as con:
            con.execute("UPDATE turns SET status=?,answer=COALESCE(?,answer),error=?,"
                        "run_ids_json=COALESCE(?,run_ids_json),updated_at=? WHERE id=?",
                        (status, clean(answer), clean(error), dumps(run_ids) if run_ids is not None else None, now, tid))
            con.execute("UPDATE conversations SET updated_at=? WHERE id="
                        "(SELECT conversation_id FROM turns WHERE id=?)", (now, tid))

    def event(self, tid, kind, payload, step=0):
        with self.connect() as con:
            cur = con.execute("INSERT INTO events (turn_id,step,type,payload_json,created_at) VALUES (?,?,?,?,?)",
                              (tid, step, kind, dumps(clean(payload)), time.time()))
            return cur.lastrowid

    def events(self, sub, tid, after=0):
        self.turn(sub, tid)
        with self.connect() as con:
            rows = con.execute("SELECT * FROM events WHERE turn_id=? AND id>? ORDER BY id", (tid, after)).fetchall()
        return [{**{k: r[k] for k in ("id", "turn_id", "step", "type", "created_at")},
                 "payload": json.loads(r["payload_json"])} for r in rows]

    def export(self, sub, cid):
        conversation = self.conversation(sub, cid)
        with self.connect() as con:
            turns = [self._turn(r) for r in con.execute(
                "SELECT * FROM turns WHERE conversation_id=? ORDER BY created_at,id", (cid,))]
        events = [e for t in turns for e in self.events(sub, t["id"])]
        return {"format": "pine-lab-assistant-v1", "conversation": conversation, "turns": turns, "events": events}

    def history(self, sub, cid):
        """Recent server-held completed conversation, bounded before prompting."""
        self.conversation(sub, cid)
        with self.connect() as con:
            turns = [self._turn(r) for r in con.execute(
                "SELECT * FROM turns WHERE conversation_id=? AND status NOT IN ('running','cancelling') "
                "ORDER BY created_at DESC,id DESC LIMIT 12", (cid,))]
        out, chars = [], 0
        for turn in turns:
            rows = [{"role": "user", "text": turn["question"][:4000]}]
            if turn["answer"]:
                rows.append({"role": "assistant", "text": turn["answer"][:4000]})
            cost = sum(len(r["text"]) for r in rows)
            if len(out) + len(rows) > 12 or chars + cost > 12000:
                break
            out = rows + out
            chars += cost
        return out

    def recent_workflows(self, sub, cid):
        """Server-owned run discovery for follow-ups even when prose omitted IDs."""
        self.conversation(sub, cid)
        with self.connect() as con:
            rows = con.execute("SELECT id,status,question,run_ids_json FROM turns WHERE conversation_id=? "
                               "AND status NOT IN ('running','cancelling') ORDER BY created_at DESC LIMIT 6", (cid,)).fetchall()
        return [{"turn_id": r["id"], "status": r["status"], "question": r["question"][:500],
                 "retained_run_ids": json.loads(r["run_ids_json"])} for r in reversed(rows)]
