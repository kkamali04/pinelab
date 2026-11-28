"""Real SQLite migration and loopback HTTP history management; zero model calls."""
from contextlib import ExitStack, closing
import http.client
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "viewer"), str(ROOT / "viewer" / "api")]
from assistant_store import Store

checks = 0


def check(name, condition):
    global checks
    assert condition, name
    checks += 1
    print("PASS " + name)


def main():
    with tempfile.TemporaryDirectory(prefix="pinelab-history-") as temporary:
        home = Path(temporary)
        cid, tid = "a" * 32, "b" * 32
        # Exact v1 schema with a retained turn/event, before archive existed.
        with closing(sqlite3.connect(home / "assistant.sqlite3")) as con, con:
            con.executescript("""
                CREATE TABLE conversations(id TEXT PRIMARY KEY,owner TEXT NOT NULL,title TEXT NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL);
                CREATE TABLE turns(id TEXT PRIMARY KEY,conversation_id TEXT NOT NULL REFERENCES conversations(id),status TEXT NOT NULL,question TEXT NOT NULL,context_json TEXT NOT NULL,answer TEXT,error TEXT,run_ids_json TEXT NOT NULL DEFAULT '[]',created_at REAL NOT NULL,updated_at REAL NOT NULL);
                CREATE TABLE events(id INTEGER PRIMARY KEY AUTOINCREMENT,turn_id TEXT NOT NULL REFERENCES turns(id),step INTEGER NOT NULL,type TEXT NOT NULL,payload_json TEXT NOT NULL,created_at REAL NOT NULL);
                PRAGMA user_version=1;
            """)
            con.execute("INSERT INTO conversations VALUES (?,?,?,?,?)", (cid, Store.owner("local-profile"), "Old research", 1, 2))
            con.execute("INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?,?)", (tid, cid, "completed", "literal 50%_\\ risk", "{}", "retained answer needle", None, "[7]", 1, 2))
            con.execute("INSERT INTO events(turn_id,step,type,payload_json,created_at) VALUES (?,?,?,?,?)", (tid, 1, "tool_result", '{"run_id":7}', 2))
        store = Store(home)
        original = store.export("local-profile", cid)
        check("v1 chat migrated without losing evidence", original["conversation"]["archived"] == 0 and original["turns"][0]["run_ids"] == [7] and len(original["events"]) == 1)
        with store.connect() as con:
            check("schema version advanced", con.execute("PRAGMA user_version").fetchone()[0] == 2)
        check("search matches stored answer", store.list("local-profile", "answer needle")[0]["id"] == cid)
        check("search matches literal percent underscore and slash", len(store.list("local-profile", "50%_\\")) == 1 and not store.list("local-profile", "50%X"))
        check("ownership scopes search", not store.list("another-user", "needle"))
        try:
            store.manage("another-user", cid, {"archived": True})
            raise AssertionError("foreign chat changed")
        except KeyError:
            check("ownership scopes mutations", True)
        for changes in ({}, {"owner": "other"}, {"title": " "}, {"title": "x" * 161}, {"archived": 1}):
            try:
                store.manage("local-profile", cid, changes)
                raise AssertionError("invalid mutation accepted")
            except ValueError:
                check("invalid metadata refused " + str(list(changes)), True)

        keep = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "TEMP", "TMP", "LANG", "NUMBER_OF_PROCESSORS"}
        env = {k: v for k, v in os.environ.items() if k.upper() in keep}
        env.update({"PINELAB_LOCAL_MODE": "1", "PINELAB_ENV": "test", "PORT": "0", "PINELAB_BIND": "127.0.0.1", "PINELAB_HOME": str(home), "PINELAB_CODEX_HOMES": str(home / "codex"), "PINELAB_ACCOUNTS_DB": str(home / "accounts.db"), "PINELAB_DB": str(home / "runs.db"), "PINELAB_ACTIVITY": "0", "HOME": str(home), "USERPROFILE": str(home), "LOCALAPPDATA": str(home / "local"), "APPDATA": str(home / "roaming")})
        with mock.patch.dict(os.environ, env, clear=True), ExitStack() as patches:
            import server
            patches.enter_context(mock.patch.object(server.assistant_codex, "_run", side_effect=AssertionError("No model process allowed")))
            patches.enter_context(mock.patch.object(server.Handler, "log_message", return_value=None))
            patches.enter_context(mock.patch.object(server, "log_activity", return_value=None))
            httpd = server._Server(("127.0.0.1", 0), server.Handler)
            server.PORT = httpd.server_address[1]
            origin = f"http://127.0.0.1:{server.PORT}"
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            def request(path, data=None, origin_value=origin):
                connection = http.client.HTTPConnection("127.0.0.1", server.PORT, timeout=5)
                headers = {"Content-Type": "application/json"}
                if origin_value is not None:
                    headers["Origin"] = origin_value
                try:
                    connection.request("GET" if data is None else "POST", "/api/assistant/" + path, body=None if data is None else json.dumps(data), headers=headers)
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    connection.close()
            try:
                path = "conversations/" + cid
                check("real session can search existing chats", request("conversations?q=needle")[1]["conversations"][0]["id"] == cid)
                check("foreign Origin cannot rename", request(path, {"title": "intrusion"}, "https://example.invalid")[0] == 403)
                check("missing Origin cannot archive", request(path, {"archived": True}, None)[0] == 403)
                check("rename accepted through real HTTP", request(path, {"title": "Reviewed research"})[1]["conversation"]["title"] == "Reviewed research")
                check("archive accepted through real HTTP", request(path, {"archived": True})[1]["conversation"]["archived"] == 1)
                check("archived omitted from active collection", not request("conversations")[1]["conversations"])
                check("archived search discovers original answer", request("conversations?archived=1&q=needle")[1]["conversations"][0]["id"] == cid)
                exported = request(path + "/export")[1]
                check("archive preserves exact turns and events", exported["turns"] == original["turns"] and exported["events"] == original["events"])
                try:
                    store.start("local-profile", cid, "No dispatch", {})
                    raise AssertionError("archived turn accepted")
                except ValueError:
                    check("archived chats reject new turns", True)
                check("restore works through real HTTP", request(path, {"archived": False})[1]["conversation"]["archived"] == 0)
                check("unknown conversation returns 404", request("conversations/" + "c" * 32, {"archived": True})[0] == 404)
                for query in ("limit=0", "offset=-1", "archived=true", "q=x&q=y", "unknown=1"):
                    check("invalid list bounds refused " + query, request("conversations?" + query)[0] == 400)
                active = store.start("local-profile", cid, "active test", {})
                check("active chat cannot be archived", request(path, {"archived": True})[0] == 400)
                store.update(active, "cancelled")
                check("completed chat can be archived", request(path, {"archived": True})[0] == 200)
                reopened = Store(home)
                check("renamed archived state survives restart", reopened.conversation("local-profile", cid)["archived"] == 1 and reopened.conversation("local-profile", cid)["title"] == "Reviewed research")
                with reopened.connect() as con:
                    check("SQLite integrity after migration and edits", con.execute("PRAGMA quick_check").fetchone()[0] == "ok" and not con.execute("PRAGMA foreign_key_check").fetchall())
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join(timeout=5)
    print(f"History management: {checks} checks passed; zero model calls")


if __name__ == "__main__":
    main()
