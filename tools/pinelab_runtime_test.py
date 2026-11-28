                     
"""Gates for pinelab_runtime.py's round-2 review fixes:

  - ensure_codex(): a process-wide lock + a unique per-call temp file, so two
    concurrent provisioning calls (different local accounts, same process,
    per-launch codex resolver) can never share one `.download` file and hand
    back a path whose bytes do not match the hash just checked
    (fix-review-2.txt finding 2).
  - current_schema_version(): reads PRAGMA user_version via a READ-ONLY
    connection and never creates the ledger file as a side effect.
  - _assert_engine_is_candidate(): fails closed on a dead process, a nonce
    mismatch (stale engine already on the port), and a ledger-path mismatch;
    passes only when all three agree (fix-review-2.txt finding 4).

No real network, no real codex download, no real engine process - every
dependency is monkeypatched or faked. Never opens Example user's live ledger - every
home dir here is a fresh tempfile.mkdtemp().

Usage: py tools/pinelab_runtime_test.py
"""
import hashlib
import os
import pathlib
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import pinelab_runtime as rt              

FAILURES = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print("[%s] %s %s" % (status, name, detail))
    if not cond:
        FAILURES.append(name)
    return cond


def _scratch_home():
    return pathlib.Path(tempfile.mkdtemp(prefix="pinelab-runtime-test-"))


def test_current_schema_version_missing_ledger_is_zero():
    home = _scratch_home()
    check("current_schema_version: no ledger file -> 0",
          rt.current_schema_version(home) == 0)
    check("current_schema_version: read-only probe never creates the ledger",
          not (home / "pine-lab.db").exists())


def test_current_schema_version_is_read_only():
    import sqlite3
    home = _scratch_home()
    con = sqlite3.connect(str(home / "pine-lab.db"))
    con.execute("PRAGMA user_version = 3")
    con.commit()
    con.close()
    check("current_schema_version: reads back a value set elsewhere",
          rt.current_schema_version(home) == 3)
                                                                           
                                                                          
                                                                           
    before = os.path.getmtime(home / "pine-lab.db")
    rt.current_schema_version(home)
    after = os.path.getmtime(home / "pine-lab.db")
    check("current_schema_version: does not modify the ledger file",
          before == after)


def test_ensure_codex_concurrent_downloads_never_corrupt_each_other():
    """fix-review-2.txt finding 2, reproduced the same way the reviewer did
    (in-memory, two threads racing one home dir) but against the REAL
    ensure_codex() with the lock+unique-temp-file fix, instead of a bare
    re-implementation of the old function. Old behaviour (shared
    `dest.with_suffix(".download")`, no lock): one thread's re-hash of the
    shared temp file could observe bytes a second thread was mid-overwrite
    of, and a verified path could be returned whose bytes no longer matched
    the hash just checked."""
    home = _scratch_home()
    good = b"A" * (1024 * 1024 + 7)
    bad = b"B" * 19                                                           
    pinned = hashlib.sha256(good).hexdigest()
    real_pin = rt.CODEX_SHA256
    rt.CODEX_SHA256 = pinned
    started_first = threading.Event()
    finish_first = threading.Event()

    def slow_fetch(url, dest):
        data = good if threading.current_thread().name == "first" else bad
        with open(dest, "wb") as fh:
            fh.write(data[: len(data) // 2])
            started_first.set()
            if threading.current_thread().name == "second":
                                                                          
                                                                           
                                                                          
                time.sleep(0.05)
            fh.write(data[len(data) // 2:])
        if threading.current_thread().name == "second":
            finish_first.wait(2)

    results = {}

    def run(tag):
        threading.current_thread().name = tag
        results[tag] = rt.ensure_codex(home, downloader=slow_fetch)
        if tag == "first":
            finish_first.set()

    t1 = threading.Thread(target=run, args=("first",))
    t2 = threading.Thread(target=run, args=("second",))
    t1.start()
    started_first.wait(2)
    t2.start()
    t1.join(10)
    t2.join(10)

    rt.CODEX_SHA256 = real_pin
    dest = rt.codex_exe_path(home)
    one_succeeded = results.get("first") == dest or results.get("second") == dest
    check("ensure_codex: at least one concurrent call provisions the pinned exe",
          one_succeeded, results)
    if dest.exists():
        on_disk = hashlib.sha256(dest.read_bytes()).hexdigest()
        check("ensure_codex: the file actually on disk matches the pin "
              "(never the second caller's bad bytes)",
              on_disk == pinned, on_disk)
    leftover = list(dest.parent.glob("*.download"))
    check("ensure_codex: no leftover temp file after both calls finish",
          leftover == [], leftover)


class _FakeProc:
    def __init__(self, alive=True):
        self._alive = alive

    def poll(self):
        return None if self._alive else 1


class _FakeOpener:
    def __init__(self, payload=None, raises=None):
        self.payload = payload
        self.raises = raises

    def open(self, req, timeout=5):
        if self.raises:
            raise self.raises
        import io
        import json
        body = json.dumps(self.payload).encode("utf-8")

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n=None):
                return body
        return _Resp()


class _FakeMod:
    ENGINE_BASE = "http://127.0.0.1:0"
    ENGINE_MAX_RESPONSE = 1 << 20

    def __init__(self, payload=None, raises=None):
        self._ENGINE_OPENER = _FakeOpener(payload, raises)


def test_assert_engine_is_candidate_fails_closed():
    db = pathlib.Path("C:/pinelab-test-ledger.db")
    nonce = "the-real-nonce"

    dead = _FakeProc(alive=False)
    mod_ok = _FakeMod({"nonce": nonce, "db": str(db), "pid": 123})
    check("dead process is refused even with a matching nonce+db",
          rt._assert_engine_is_candidate(mod_ok, dead, nonce, db) is not None)

    alive = _FakeProc(alive=True)
    mod_stale = _FakeMod({"nonce": "a-DIFFERENT-nonce", "db": str(db), "pid": 123})
    check("a stale engine answering with the WRONG nonce is refused",
          rt._assert_engine_is_candidate(mod_stale, alive, nonce, db) is not None)

    mod_wrong_db = _FakeMod({"nonce": nonce, "db": "C:/some/other/ledger.db", "pid": 123})
    check("an engine on the right nonce but the WRONG ledger path is refused",
          rt._assert_engine_is_candidate(mod_wrong_db, alive, nonce, db) is not None)

    mod_unreachable = _FakeMod(raises=OSError("connection refused"))
    check("an unreachable engine-ready route is refused, not waved through",
          rt._assert_engine_is_candidate(mod_unreachable, alive, nonce, db) is not None)

    mod_good = _FakeMod({"nonce": nonce, "db": str(db), "pid": 123})
    check("alive + matching nonce + matching ledger path -> accepted",
          rt._assert_engine_is_candidate(mod_good, alive, nonce, db) is None)


if __name__ == "__main__":
    test_current_schema_version_missing_ledger_is_zero()
    test_current_schema_version_is_read_only()
    test_ensure_codex_concurrent_downloads_never_corrupt_each_other()
    test_assert_engine_is_candidate_fails_closed()
    print("\n%d FAIL" % len(FAILURES) if FAILURES else "\nall checks passed")
    sys.exit(1 if FAILURES else 0)
