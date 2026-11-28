"""Assert-based gate for pinelab_sync.py's outbox under the key-based
identity model (R5.1): idempotent push, retry with backoff, person-bound
ownership (held vs sent), and the ledger-migration additivity rule. No
network, no Postgres - pinelab_http.api() is monkeypatched. Run:

    py tools/pinelab_sync_test.py
"""
import os
import pathlib
import sqlite3
import sys
import tempfile
import urllib.error

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pinelab_sync as sync  # noqa: E402

PERSON_A = "11111111-1111-1111-1111-111111111111"
PERSON_B = "22222222-2222-2222-2222-222222222222"
KEY_A, KEY_A2, KEY_B = "pl_aaaaaaaa_secretA", "pl_aaaaaaaa_secretA2", "pl_bbbbbbbb_secretB"
HWID = "a" * 64


def _mem_con():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    sync.ensure_outbox_schema(con)
    return con


def _run_row(rid="r1"):
    return {"id": rid, "symbol": "NASDAQ:DEMO", "strategy": "saved specification",
            "timeframe": "5", "window": None, "net_pnl": 100.0, "net_pct": 1.0,
            "max_dd": -5.0, "max_dd_pct": -2.0, "profit_factor": 1.5,
            "win_rate_pct": 60.0, "winners": 3, "total_trades": 5,
            "gross_profit": 200.0, "gross_loss": -100.0, "buy_hold_return": 50.0,
            "buy_hold_return_pct": 0.5, "sharpe_ratio": 1.1, "sortino_ratio": 1.2,
            "max_runup": 10.0, "max_runup_pct": 0.1, "commission_paid": 1.0,
            "params": {"rsi_len": 14}, "engine_commit": "abc123",
            "app_version": "0.1.0", "script_sha256": "f" * 64,
            "data_feed": "alpaca", "bars_sha256": None}


class FakeFunction:
    """Stands in for the deployed Edge Function: key -> person_id, and an
    id -> {actor, payload_sha256} store mirroring shared_runs."""

    def __init__(self, key_to_person):
        self.key_to_person = dict(key_to_person)
        self.rows = {}
        self.calls = []
        self.fail_next = None  # exception instance, or None

    def api(self, route, method="GET", body=None, *, key, hwid, timeout=30):
        self.calls.append((route, key))
        if self.fail_next is not None and route == "runs":
            exc, self.fail_next = self.fail_next, None
            raise exc
        person = self.key_to_person.get(key)
        if person is None:
            return 401, {"error": "invalid credentials"}
        if route == "me":
            return 200, {"person_id": person, "name": "whoever"}
        if route == "runs" and method == "POST":
            rid = body["id"]
            if rid not in self.rows:
                self.rows[rid] = {
                    "actor": person,
                    "payload_sha256": sync.payload_sha256(
                        {k: body.get(k) for k in sync._PAYLOAD_FIELDS}),
                }
            return 200, dict(self.rows[rid])
        return 404, {"error": "not found"}


def _wire(fake):
    sync.http.api = fake.api
    sync._PERSON_CACHE.clear()


def resolve_live(key, hwid):
    """Bypass the module's cache so each test controls resolution exactly."""
    status, body = sync.http.api("me", key=key, hwid=hwid)
    return body.get("person_id") if status == 200 else None


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name, detail)
    return cond


RESULTS = []


def run(name, fn):
    try:
        fn()
        RESULTS.append(True)
    except AssertionError as e:
        RESULTS.append(False)
        print("FAIL", name, e)
        return
    print("PASS", name)


def test_build_run_row_sends_the_real_strategy_name():
    r = sync.build_run_row("AAPL", {}, {"stats": {}}, "s" * 64, strategy="user_ema_v2")
    assert r["strategy"] == "user_ema_v2", r["strategy"]
    assert sync.build_run_row("AAPL", {}, {"stats": {}}, "s" * 64)["strategy"] == "saved specification"


def test_ack_on_fresh_insert():
    con = _mem_con()
    fake = FakeFunction({KEY_A: PERSON_A})
    _wire(fake)
    sync.enqueue(con, _run_row("ack1"), PERSON_A)
    out = sync.push_pending(con, KEY_A, HWID, resolve_person=resolve_live)
    assert out["acked"] == 1, out
    row = con.execute("SELECT status FROM shared_runs_outbox WHERE id='ack1'").fetchone()
    assert row["status"] == "acked"


def test_duplicate_same_payload_acks():
    con = _mem_con()
    fake = FakeFunction({KEY_A: PERSON_A})
    _wire(fake)
    row = _run_row("dup1")
    sha = sync.payload_sha256({k: row.get(k) for k in sync._PAYLOAD_FIELDS})
    fake.rows["dup1"] = {"actor": PERSON_A, "payload_sha256": sha}
    sync.enqueue(con, row, PERSON_A)
    out = sync.push_pending(con, KEY_A, HWID, resolve_person=resolve_live)
    assert out["acked"] == 1, out


def test_duplicate_different_payload_is_permanent_error():
    con = _mem_con()
    fake = FakeFunction({KEY_A: PERSON_A})
    _wire(fake)
    fake.rows["dup2"] = {"actor": PERSON_A, "payload_sha256": "0" * 64}
    sync.enqueue(con, _run_row("dup2"), PERSON_A)
    out = sync.push_pending(con, KEY_A, HWID, resolve_person=resolve_live)
    assert out["permanent_error"] == 1, out
    row = con.execute(
        "SELECT status FROM shared_runs_outbox WHERE id='dup2'").fetchone()
    assert row["status"] == "permanent_error"  # kept, not deleted


def test_network_failure_retried_exactly_one_row():
    con = _mem_con()
    fake = FakeFunction({KEY_A: PERSON_A})
    _wire(fake)
    sync.enqueue(con, _run_row("net1"), PERSON_A)
    fake.fail_next = urllib.error.URLError("connection reset")
    out1 = sync.push_pending(con, KEY_A, HWID, resolve_person=resolve_live)
    assert out1["retry"] == 1 and out1["acked"] == 0, out1
    con.execute("UPDATE shared_runs_outbox SET next_attempt_at = '1970-01-01'")
    out2 = sync.push_pending(con, KEY_A, HWID, resolve_person=resolve_live)
    assert out2["acked"] == 1, out2
    n = con.execute("SELECT COUNT(*) c FROM shared_runs_outbox").fetchone()["c"]
    assert n == 1, "expected exactly one outbox row, got %d" % n


def test_wrong_person_holds_and_right_person_releases():
    con = _mem_con()
    fake = FakeFunction({KEY_A: PERSON_A, KEY_B: PERSON_B})
    _wire(fake)
    sync.enqueue(con, _run_row("hold1"), PERSON_A)
    # Currently loaded key resolves to person B - must HOLD, never call runs.
    out = sync.push_pending(con, KEY_B, HWID, resolve_person=resolve_live)
    assert out["held"] == 1 and out["acked"] == 0, out
    assert not any(c[0] == "runs" for c in fake.calls), fake.calls
    row = con.execute("SELECT status FROM shared_runs_outbox WHERE id='hold1'").fetchone()
    assert row["status"] == "held_other_person"
    # Person A's key loads again - the same row must send with no new state.
    out2 = sync.push_pending(con, KEY_A, HWID, resolve_person=resolve_live)
    assert out2["acked"] == 1, out2


def test_same_person_key_rotation_still_sends():
    con = _mem_con()
    fake = FakeFunction({KEY_A: PERSON_A, KEY_A2: PERSON_A})  # rotated key, same person
    _wire(fake)
    sync.enqueue(con, _run_row("rot1"), PERSON_A)
    out = sync.push_pending(con, KEY_A2, HWID, resolve_person=resolve_live)
    assert out["acked"] == 1 and out["held"] == 0, out


def test_revoked_key_on_push_is_recoverable_not_permanent():
    """finding 9: a 401/403 on the POST (e.g. the key was revoked between
    /me and the push) must stay 'pending', not 'permanent_error' - otherwise
    the row is excluded from _SENDABLE_STATUSES and a fresh key for the SAME
    person can never retry it (R5.1's same-person-rotation guarantee)."""
    con = _mem_con()
    fake = FakeFunction({KEY_A: PERSON_A})
    _wire(fake)
    fake.api = lambda route, method="GET", body=None, *, key, hwid, timeout=30: (
        (401, {"error": "invalid credentials"}) if route == "runs"
        else FakeFunction.api(fake, route, method, body, key=key, hwid=hwid))
    sync.http.api = fake.api
    sync.enqueue(con, _run_row("bad1"), PERSON_A)
    out = sync.push_pending(con, KEY_A, HWID, resolve_person=resolve_live)
    assert out["retry"] == 1 and out["permanent_error"] == 0, out
    row = con.execute("SELECT status FROM shared_runs_outbox WHERE id='bad1'").fetchone()
    assert row["status"] == "pending", row["status"]  # recoverable, still sendable

    # A fresh key for the SAME person (revocation lifted / key rotated) must
    # still be able to send it - restore the real handler (drop the instance
    # attribute shadowing the class method) and retry.
    del fake.api
    _wire(fake)
    con.execute("UPDATE shared_runs_outbox SET next_attempt_at = '1970-01-01'")
    out2 = sync.push_pending(con, KEY_A, HWID, resolve_person=resolve_live)
    assert out2["acked"] == 1, out2


def test_push_includes_payload_sha256_in_body():
    """finding 1: the function REQUIRES payload_sha256 in the POST body
    (supabase/functions/pinelab/index.ts); it was only ever a separate
    outbox column and never copied into the request, so every push 400'd."""
    con = _mem_con()
    fake = FakeFunction({KEY_A: PERSON_A})
    seen = {}
    real_api = fake.api

    def spy(route, method="GET", body=None, *, key, hwid, timeout=30):
        if route == "runs" and method == "POST":
            seen["body"] = body
        return real_api(route, method, body, key=key, hwid=hwid)
    sync.http.api = spy
    sync._PERSON_CACHE.clear()
    row = _run_row("sha1")
    sync.enqueue(con, row, PERSON_A)
    stored = con.execute(
        "SELECT payload_sha256 FROM shared_runs_outbox WHERE id='sha1'").fetchone()
    out = sync.push_pending(con, KEY_A, HWID, resolve_person=resolve_live)
    assert out["acked"] == 1, out
    assert "payload_sha256" in seen["body"], "payload_sha256 missing from POST body"
    assert seen["body"]["payload_sha256"] == stored["payload_sha256"]


def test_held_rows_do_not_starve_eligible_row():
    """finding 6: a LIMIT taken before ownership is known let a run of
    another-person's held rows fill the whole page every cycle. 50
    person-A rows enqueued first, then one person-B row - loaded with
    person B's key, that row must still send in the FIRST cycle."""
    con = _mem_con()
    fake = FakeFunction({KEY_A: PERSON_A, KEY_B: PERSON_B})
    _wire(fake)
    for i in range(50):
        sync.enqueue(con, _run_row("starve-a-%d" % i), PERSON_A)
    sync.enqueue(con, _run_row("starve-b"), PERSON_B)
    out = sync.push_pending(con, KEY_B, HWID, resolve_person=resolve_live, max_rows=50)
    assert out["acked"] == 1, out
    row = con.execute(
        "SELECT status FROM shared_runs_outbox WHERE id='starve-b'").fetchone()
    assert row["status"] == "acked", row["status"]


def test_ledger_migration_is_additive_only():
    """Gate: the outbox code must never SELECT * or use a positional INSERT
    on the ledger tables it touches (named columns only, per the plan)."""
    src = (ROOT / "pinelab_sync.py").read_text(encoding="utf-8")
    import re
    assert not re.search(r"select\s*\*", src, re.IGNORECASE), \
        "pinelab_sync.py must not SELECT * against the ledger"
    for m in re.finditer(r"INSERT INTO\s+\S+", src, re.IGNORECASE):
        nearby = src[m.start():m.start() + 400]
        assert "(" in nearby.split("VALUES")[0], \
            "positional INSERT found: %r" % nearby[:120]
    assert re.search(r"INSERT INTO", src, re.IGNORECASE), "control match failed"


def test_schema_migration_bumps_user_version_once():
    """Round-2 fix-review binding decision ("schema version"): the outbox
    migration sets PRAGMA user_version = OUTBOX_SCHEMA_VERSION in the SAME
    transaction that creates the table, the first time only - it must never
    reset or lower it on a later call (additive rule)."""
    con = sqlite3.connect(":memory:")
    before = con.execute("PRAGMA user_version").fetchone()[0]
    assert before == 0, before
    sync.ensure_outbox_schema(con)
    after_first = con.execute("PRAGMA user_version").fetchone()[0]
    assert after_first == sync.OUTBOX_SCHEMA_VERSION, after_first
    con.execute("PRAGMA user_version = 7")  # simulate a later migration
    sync.ensure_outbox_schema(con)  # table already exists - must not touch it
    after_second = con.execute("PRAGMA user_version").fetchone()[0]
    assert after_second == 7, "a no-op migration call must never rewrite user_version"


def test_pending_outbox_count_never_creates_anything():
    """C1 (r3-review-2.txt finding 1 / r3-review-3.txt finding 4): the
    advisory count must be READ-ONLY - no outbox table, no index, no
    user_version change, even when called against a real on-disk ledger
    that has never been migrated. A missing table is 0, not an error."""
    home = pathlib.Path(tempfile.mkdtemp(prefix="pinelab-c1-"))
    db_path = home / "pine-lab.db"
    con = sqlite3.connect(str(db_path))
    con.execute("CREATE TABLE runs(id INTEGER PRIMARY KEY)")  # a real, non-empty ledger
    con.commit()
    con.close()

    count = sync.pending_outbox_count(home, PERSON_A)
    assert count == 0, count

    con = sqlite3.connect(str(db_path))
    exists = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='shared_runs_outbox'"
    ).fetchone()
    version = con.execute("PRAGMA user_version").fetchone()[0]
    con.close()
    assert exists is None, "pending_outbox_count must never CREATE the outbox table"
    assert version == 0, "pending_outbox_count must never touch user_version"


def test_migration_backs_up_an_existing_nonempty_ledger_before_first_run():
    """C5: the FIRST time ensure_outbox_schema() ever runs against a real,
    non-empty ledger file, a pre-migration backup lands in home/backups/
    and passes integrity_check - before the outbox table exists."""
    home = pathlib.Path(tempfile.mkdtemp(prefix="pinelab-c5-backup-"))
    db_path = home / "pine-lab.db"
    con = sqlite3.connect(str(db_path))
    con.execute("CREATE TABLE runs(id INTEGER PRIMARY KEY)")
    con.execute("INSERT INTO runs(id) VALUES (1)")
    con.commit()

    sync.ensure_outbox_schema(con)
    con.close()

    backups = list((home / "backups").glob("*.db"))
    assert len(backups) == 1, backups
    check_con = sqlite3.connect(str(backups[0]))
    check = check_con.execute("PRAGMA integrity_check").fetchone()
    has_runs = check_con.execute(
        "SELECT 1 FROM sqlite_master WHERE name='runs'").fetchone()
    check_con.close()
    assert check[0] == "ok", check
    assert has_runs is not None, "backup must contain the pre-migration data"

    # A second, no-op call (table already exists at the target version) must
    # NEVER take a second backup.
    con = sqlite3.connect(str(db_path))
    sync.ensure_outbox_schema(con)
    con.close()
    assert len(list((home / "backups").glob("*.db"))) == 1


def test_repair_path_stamps_a_preexisting_version_zero_outbox():
    """C5 repair path: a table that already exists (created by an earlier,
    buggy version of this code that never stamped the version) at
    user_version 0 is validated via PRAGMA table_info and then stamped -
    not left at version 0 forever."""
    con = sqlite3.connect(":memory:")
    con.execute(sync._OUTBOX_DDL)  # table exists, user_version still 0
    con.commit()
    before = con.execute("PRAGMA user_version").fetchone()[0]
    assert before == 0, before

    sync.ensure_outbox_schema(con)
    after = con.execute("PRAGMA user_version").fetchone()[0]
    assert after == sync.OUTBOX_SCHEMA_VERSION, after


def test_repair_path_refuses_a_mismatched_existing_table():
    """C5: a table named shared_runs_outbox that does NOT have the columns
    this code expects must be refused loudly, never silently stamped."""
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE %s (id TEXT PRIMARY KEY)" % sync.OUTBOX_TABLE)
    con.commit()
    try:
        sync.ensure_outbox_schema(con)
        raise AssertionError("a mismatched existing table must raise, not be stamped")
    except RuntimeError:
        pass
    after = con.execute("PRAGMA user_version").fetchone()[0]
    assert after == 0, "a refused migration must never stamp the version anyway"


def test_explicit_key_resolves_owner_never_misattributes():
    """fix-review-3.txt finding 1 (P1): supplying a DIFFERENT person's key
    explicitly used to silently fall back to whichever identity this PC was
    onboarded with, attributing the run to the wrong person. A mismatched
    key must resolve its OWN owner via /me, never borrow the persisted
    one."""
    home = pathlib.Path(".")
    real_load_identity = sync.onboarding.load_identity
    real_load_identity_strict = sync.onboarding.load_identity_strict
    real_current_person_id = sync.current_person_id
    real_hwid = sync.http.machine_hwid
    try:
        sync.onboarding.load_identity = lambda h: {
            "key": KEY_A, "person_id": PERSON_A, "name": "A"}
        sync.onboarding.load_identity_strict = sync.onboarding.load_identity
        sync.current_person_id = lambda key, hwid, use_cache=True: {
            KEY_B: PERSON_B}.get(key)
        sync.http.machine_hwid = lambda: HWID

        key, owner = sync.resolve_owner(key=KEY_B, home=home)
        assert owner == PERSON_B, "mis-attributed KEY_B's run to %r" % owner

        key, owner = sync.resolve_owner(key=KEY_A, home=home)
        assert owner == PERSON_A, "persisted-key match should resolve locally: %r" % owner

        key, owner = sync.resolve_owner(home=home)  # no explicit key at all
        assert owner == PERSON_A, "no explicit key should trust the persisted identity"

        sync.current_person_id = lambda key, hwid, use_cache=True: None  # /me unreachable
        key, owner = sync.resolve_owner(key="pl_unknown_key", home=home)
        assert owner is None, "an unresolvable explicit key must refuse, never guess: %r" % owner
    finally:
        sync.onboarding.load_identity = real_load_identity
        sync.onboarding.load_identity_strict = real_load_identity_strict
        sync.current_person_id = real_current_person_id
        sync.http.machine_hwid = real_hwid


def test_enqueue_in_tx_never_commits():
    """Round-2 fix-review finding 2 (P1): the run INSERT and its outbox row
    must land in ONE transaction (viewer/api/db.py:record_run). Proven here
    at the sqlite level: enqueue_in_tx() must insert the row but leave it
    invisible to a second connection until the FIRST connection commits -
    proof that it never commits on its own."""
    import tempfile
    path = os.path.join(tempfile.mkdtemp(prefix="pinelab-tx-"), "t.db")
    con1 = sqlite3.connect(path)
    con1.execute("BEGIN IMMEDIATE")
    sync.enqueue_in_tx(con1, _run_row("tx1"), PERSON_A)
    con2 = sqlite3.connect(path, timeout=0.2)
    try:
        row = con2.execute(
            "SELECT 1 FROM shared_runs_outbox WHERE id='tx1'").fetchone()
        assert row is None, "row visible to another connection BEFORE commit"
    except sqlite3.OperationalError:
        pass  # database is locked - also proves the transaction is still open
    finally:
        con2.close()
    con1.commit()
    con3 = sqlite3.connect(path)
    row = con3.execute("SELECT 1 FROM shared_runs_outbox WHERE id='tx1'").fetchone()
    assert row is not None, "row missing after commit"
    con3.close()
    con1.close()


if __name__ == "__main__":
    run("test_ack_on_fresh_insert", test_ack_on_fresh_insert)
    run("test_duplicate_same_payload_acks", test_duplicate_same_payload_acks)
    run("test_duplicate_different_payload_is_permanent_error",
        test_duplicate_different_payload_is_permanent_error)
    run("test_network_failure_retried_exactly_one_row",
        test_network_failure_retried_exactly_one_row)
    run("test_wrong_person_holds_and_right_person_releases",
        test_wrong_person_holds_and_right_person_releases)
    run("test_same_person_key_rotation_still_sends",
        test_same_person_key_rotation_still_sends)
    run("test_revoked_key_on_push_is_recoverable_not_permanent",
        test_revoked_key_on_push_is_recoverable_not_permanent)
    run("test_push_includes_payload_sha256_in_body",
        test_push_includes_payload_sha256_in_body)
    run("test_held_rows_do_not_starve_eligible_row",
        test_held_rows_do_not_starve_eligible_row)
    run("test_ledger_migration_is_additive_only", test_ledger_migration_is_additive_only)
    run("test_schema_migration_bumps_user_version_once",
        test_schema_migration_bumps_user_version_once)
    run("test_pending_outbox_count_never_creates_anything",
        test_pending_outbox_count_never_creates_anything)
    run("test_migration_backs_up_an_existing_nonempty_ledger_before_first_run",
        test_migration_backs_up_an_existing_nonempty_ledger_before_first_run)
    run("test_repair_path_stamps_a_preexisting_version_zero_outbox",
        test_repair_path_stamps_a_preexisting_version_zero_outbox)
    run("test_repair_path_refuses_a_mismatched_existing_table",
        test_repair_path_refuses_a_mismatched_existing_table)
    run("test_explicit_key_resolves_owner_never_misattributes",
        test_explicit_key_resolves_owner_never_misattributes)
    run("test_enqueue_in_tx_never_commits", test_enqueue_in_tx_never_commits)
    run("test_build_run_row_sends_the_real_strategy_name",
        test_build_run_row_sends_the_real_strategy_name)
    ok = sum(RESULTS)
    print("\n%d PASS, %d FAIL" % (ok, len(RESULTS) - ok))
    sys.exit(0 if ok == len(RESULTS) else 1)
