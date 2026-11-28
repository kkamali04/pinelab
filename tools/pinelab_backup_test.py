'Synthetic backup, restore and interruption regressions using disposable state and mocked network operations.'
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pinelab_backup as backup              

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS " if cond else "FAIL ") + name, detail, flush=True)


def _home():
    return Path(tempfile.mkdtemp(prefix="pinelab-backup-test-"))


def _seed_journal(home, n, step, attempt_id=None):
    """attempt_id defaults to str(n) - matches every EXISTING test's own
    pre-restore fixture layout (pre-restore/<n>/...) exactly, since
    resume_or_rollback_pending_restore() now reads n/attempt_id from the
    journal's JSON content, not from the directory name. Round-2-review
    tests that need a DISTINCT attempt_id (finding #5: a retry must never
    see an earlier attempt's predecessor) pass one explicitly."""
    attempt_id = attempt_id or str(n)
    (home / backup.RESTORE_DIR / attempt_id).mkdir(parents=True, exist_ok=True)
    (home / backup.RESTORE_DIR / attempt_id / backup.JOURNAL_FILE).write_text(
        json.dumps({"n": n, "attempt_id": attempt_id, "step": step}), encoding="utf-8")
    return attempt_id


def test_nothing_pending_returns_none():
    home = _home()
    try:
        result = backup.resume_or_rollback_pending_restore(home)
        check("nothing_pending_returns_none", result is None, result)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_early_steps_never_touch_existing_data(step):
    """staging_download / verifying / rebuilding_bars: nothing destructive
    has happened yet at these steps - the ONLY correct recovery is to
    discard the staging dir and leave whatever is already at
    home/pine-lab.db completely alone."""
    home = _home()
    try:
        original = b"ORIGINAL-LEDGER-BYTES-" + step.encode()
        (home / "pine-lab.db").write_bytes(original)
        _seed_journal(home, 7, step)
        result = backup.resume_or_rollback_pending_restore(home)
        check("early_step_%s_reports_rolled_back_before_any_move" % step,
              result is not None and result["recovered"] == "rolled_back_before_any_move",
              result)
        check("early_step_%s_staging_dir_removed" % step,
              not (home / backup.RESTORE_DIR / "7").exists())
        check("early_step_%s_original_ledger_untouched" % step,
              (home / "pine-lab.db").read_bytes() == original)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_late_step_rolls_back_to_pre_restore(step):
    """restoring_ledger / activating: the destructive os.replace MAY have
    already run. A pre-restore copy exists (there WAS prior data) -> must
    roll back to it, never trust whatever bytes happen to be at
    pine-lab.db now (which could be a half-written file, or the fully
    restored-but-uncommitted one)."""
    home = _home()
    try:
        original = b"PRE-RESTORE-ORIGINAL-" + step.encode()
        possibly_new = b"POSSIBLY-NEW-OR-HALF-WRITTEN-" + step.encode()
        (home / backup.PRE_RESTORE_DIR / "9").mkdir(parents=True, exist_ok=True)
        (home / backup.PRE_RESTORE_DIR / "9" / "pine-lab.db").write_bytes(original)
        (home / "pine-lab.db").write_bytes(possibly_new)
        (home / "pine-lab.db-wal").write_bytes(b"stray-wal")
        (home / "pine-lab.db-shm").write_bytes(b"stray-shm")
        _seed_journal(home, 9, step)
        result = backup.resume_or_rollback_pending_restore(home)
        check("late_step_%s_reports_rolled_back_to_pre_restore" % step,
              result is not None and result["recovered"] == "rolled_back_to_pre_restore",
              result)
        check("late_step_%s_original_data_restored" % step,
              (home / "pine-lab.db").read_bytes() == original)
        check("late_step_%s_stray_wal_shm_removed" % step,
              not (home / "pine-lab.db-wal").exists() and not (home / "pine-lab.db-shm").exists())
                                                                          
                                                                            
                                                                         
        check("late_step_%s_staging_dir_removed" % step,
              not (home / backup.RESTORE_DIR / "9").exists())
        result2 = backup.resume_or_rollback_pending_restore(home)
        check("late_step_%s_idempotent_second_call" % step, result2 is None, result2)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_late_step_no_prior_data_marks_done():
    """A genuinely fresh install (no pre-restore copy, because there was
    nothing to protect) crashing at a late step is safe to consider
    finished - whatever files it staged are either fully in place or the
    process never got far enough to write any of them; there is no
    PRIOR data at risk to roll back to."""
    home = _home()
    try:
        _seed_journal(home, 3, "activating")
        result = backup.resume_or_rollback_pending_restore(home)
        check("fresh_install_no_pre_restore_marks_done",
              result is not None and result["recovered"] == "marked_done_no_prior_data_at_risk",
              result)
        check("fresh_install_staging_dir_removed",
              not (home / backup.RESTORE_DIR / "3").exists())
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_already_done_journal_is_not_pending():
    home = _home()
    try:
        _seed_journal(home, 2, "done")
        result = backup.resume_or_rollback_pending_restore(home)
        check("done_journal_is_not_reported_as_pending", result is None, result)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_most_recent_pending_restore_wins():
    """Two stale restore attempts on disk (e.g. a failed one followed by a
    retried one that also crashed) - only the highest `n` is acted on."""
    home = _home()
    try:
        original = b"ORIGINAL-MULTI"
        (home / "pine-lab.db").write_bytes(original)
        _seed_journal(home, 4, "verifying")
        _seed_journal(home, 5, "staging_download")
        result = backup.resume_or_rollback_pending_restore(home)
        check("highest_n_restore_attempt_is_the_one_resumed",
              result is not None and result["n"] == 5, result)
        check("older_attempts_staging_dir_left_for_its_own_resume_pass",
              (home / backup.RESTORE_DIR / "4").exists())
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_hostile_manifest_symbol_cannot_escape_home():
    'test hostile manifest symbol cannot escape home. Uses isolated synthetic state.'
    home = _home()
    escape_target = home.parent / "pinelab-backup-test-escaped-marker"
    try:
        calls = []

        def fake_download(key, hwid, sha256, size):
            calls.append((key, hwid, sha256, size))
            return b"x" * size

        orig_download = backup._download_and_verify
        orig_api = backup.http.api
        backup._download_and_verify = fake_download
        backup.http.api = lambda *a, **k: (200, {})
        try:
            manifest = {"manifest_sha256": "a" * 64, "entries": [
                {"type": "bars_month", "symbol": "../../../../escaped",
                 "month": "2024-01", "sha256": "b" * 64, "size": 4},
            ]}
            raised = None
            try:
                backup.perform_restore(home, "testkey", "testhwid", 1, manifest)
            except RuntimeError as exc:
                raised = exc
            check("hostile_symbol_refused_before_any_download",
                  raised is not None and "invalid symbol" in str(raised), raised)
            check("no_download_was_even_attempted", calls == [], calls)
            check("nothing_written_outside_home", not escape_target.exists())
        finally:
            backup._download_and_verify = orig_download
            backup.http.api = orig_api
    finally:
        shutil.rmtree(home, ignore_errors=True)
        if escape_target.exists():
            escape_target.unlink()


def test_hostile_manifest_month_cannot_escape_home():
    home = _home()
    try:
        backup.http.api = lambda *a, **k: (200, {})
        manifest = {"manifest_sha256": "a" * 64, "entries": [
            {"type": "bars_month", "symbol": "AAPL",
             "month": "../../escaped", "sha256": "b" * 64, "size": 4},
        ]}
        raised = None
        try:
            backup.perform_restore(home, "testkey", "testhwid", 1, manifest)
        except RuntimeError as exc:
            raised = exc
        check("hostile_month_refused_before_any_download",
              raised is not None and "invalid month" in str(raised), raised)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_validators_accept_real_shapes_and_reject_traversal():
    check("plain_symbol_accepted", backup._validate_symbol("AAPL") == "AAPL")
    check("dotted_symbol_accepted", backup._validate_symbol("BRK.A") == "BRK.A")
    for bad in ("../../etc", "AAPL/../x", "", "aapl", "A" * 6, "AAPL.AB"):
        ok = True
        try:
            backup._validate_symbol(bad)
        except RuntimeError:
            ok = False
        check("symbol_rejected: %r" % bad, not ok, bad)

    check("real_month_accepted", backup._validate_month("2024-01") == "2024-01")
    for bad in ("2024-13", "2024-00", "../../x", "2024-1", "20241"):
        ok = True
        try:
            backup._validate_month(bad)
        except RuntimeError:
            ok = False
        check("month_rejected: %r" % bad, not ok, bad)


def test_safe_join_refuses_escape_independent_of_the_regex():
    """The second, independent layer Q7 asks for: even a name the regex
    never sees (this function takes an arbitrary string) must not resolve
    outside `base`."""
    home = _home()
    try:
        base = home / "bars"
        base.mkdir()
        ok_path = backup._safe_join(base, "AAPL_5m.csv")
        check("safe_join_allows_a_normal_name", ok_path == (base / "AAPL_5m.csv").resolve())
        for hostile in ("../../../../escaped", "..\\..\\escaped", "/etc/passwd"):
            raised = None
            try:
                backup._safe_join(base, hostile)
            except RuntimeError as exc:
                raised = exc
            check("safe_join_refuses: %r" % hostile, raised is not None, hostile)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_late_step_rolls_back_bars_settings_strategies_too(step):
    """PART 4 finding #4: rollback used to restore ONLY the ledger. A crash
    between symbols (or between bars/settings/strategies) left permanently
    mixed generations for everything else. Every displaced file must come
    back to its exact predecessor."""
    home = _home()
    try:
        n = 11
        pre = home / backup.PRE_RESTORE_DIR / str(n)
        (pre / "bars").mkdir(parents=True, exist_ok=True)
        (pre / "strategies").mkdir(parents=True, exist_ok=True)
        (pre / "bars" / "AAPL_5m.csv").write_bytes(b"PRE-RESTORE-BARS")
        (pre / "settings.json").write_bytes(b'{"theme":"PRE"}')
        (pre / "strategies" / "user_x_v1.json").write_bytes(b"PRE-RESTORE-STRATEGY")

        (home / "bars").mkdir(parents=True, exist_ok=True)
        (home / "strategies").mkdir(parents=True, exist_ok=True)
        (home / "bars" / "AAPL_5m.csv").write_bytes(b"POSSIBLY-NEW-OR-HALF-WRITTEN")
        (home / "settings.json").write_bytes(b'{"theme":"NEW"}')
        (home / "strategies" / "user_x_v1.json").write_bytes(b"POSSIBLY-NEW-STRATEGY")

        _seed_journal(home, n, step)
        result = backup.resume_or_rollback_pending_restore(home)
        check("rollback_%s_reports_rolled_back_to_pre_restore" % step,
              result is not None and result["recovered"] == "rolled_back_to_pre_restore", result)
        check("rollback_%s_bars_restored_to_predecessor" % step,
              (home / "bars" / "AAPL_5m.csv").read_bytes() == b"PRE-RESTORE-BARS")
        check("rollback_%s_settings_restored_to_predecessor" % step,
              (home / "settings.json").read_bytes() == b'{"theme":"PRE"}')
        check("rollback_%s_strategy_restored_to_predecessor" % step,
              (home / "strategies" / "user_x_v1.json").read_bytes() == b"PRE-RESTORE-STRATEGY")
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_backup_once_refuses_without_restore_decision():
    """PART 3 P1 #2 / PART 4 P1 #3: backup_once() must never publish before
    this home has either restored or explicitly chosen to start empty -
    checked and must return BEFORE any network call is even attempted."""
    home = _home()
    try:
        orig_identity = backup.onboarding.load_identity
        orig_api = backup.http.api

        def boom(*a, **k):
            raise AssertionError("http.api must not be called before a restore decision exists")

        backup.onboarding.load_identity = lambda h: {"key": "k", "person_id": "p", "name": "n"}
        backup.http.api = boom
        try:
            check("no_decision_made_yet", not backup.restore_decision_made(home))
            result = backup.backup_once(home)
            check("backup_once_refuses_without_decision",
                  result == {"skipped": "no restore decision yet"}, result)

            backup._record_restore_decision(home, "start_empty")
            check("decision_now_recorded", backup.restore_decision_made(home))
                                                                         
                                                                       
            _make_ledger(home, runs=3)
                                                                         
                                                                    
                                     
            raised = None
            try:
                backup.backup_once(home)
            except AssertionError as exc:
                raised = exc
            check("gate_cleared_after_decision_recorded", raised is not None, raised)
        finally:
            backup.onboarding.load_identity = orig_identity
            backup.http.api = orig_api
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_upload_and_verify_reuses_verified_hashes_first():
    """PART 4 finding #1 (round 2 review): "reuse verified hashes first so
    unchanged parts never request a URL" - an object already verified
    from a prior cycle must short-circuit on the FIRST /mydata/verify call
    and never touch /mydata/upload-url or PUT at all."""
    sha = "c" * 64
    data = b"ledger-part-bytes"
    orig_api = backup.http.api
    orig_upload = backup.http.upload_signed
    try:
        verify_calls = []
        backup.http.upload_signed = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("PUT must never be attempted for an already-verified object"))

        def api(route, method="GET", body=None, **k):
            if route == "mydata/verify":
                verify_calls.append(1)
                return 200, {"verified": True}
            raise AssertionError("upload-url must never be requested: %r" % route)

        backup.http.api = api
        result = backup.upload_and_verify("k", "h", sha, data)
        check("already_verified_short_circuits", result == {"verified": True}, result)
        check("already_verified_never_requests_upload_url", len(verify_calls) == 1, verify_calls)
    finally:
        backup.http.api = orig_api
        backup.http.upload_signed = orig_upload


def test_upload_and_verify_new_object_falls_through_and_handles_409():
    """A genuinely new sha256 (verify 404 first) falls through to the
    normal upload-url + PUT + verify path. A 409 at EITHER remaining step
    (the gatekeeper mapping an existing-object conflict that way, once
    fixed) means the bytes are already there - success, never a failure -
    and PUT must never be attempted once upload-url itself says 409."""
    sha = "d" * 64
    data = b"new-object-bytes"
    orig_api = backup.http.api
    orig_upload = backup.http.upload_signed
    try:
                                                                      
        calls1 = {"verify": 0}
        put_calls = []

        def api1(route, method="GET", body=None, **k):
            if route == "mydata/verify":
                calls1["verify"] += 1
                return (404, {"error": "object not found"}) if calls1["verify"] == 1 \
                    else (200, {"verified": True})
            if route == "mydata/upload-url":
                return 409, {"error": "exists"}
            raise AssertionError("unexpected route %r" % route)

        backup.http.api = api1
        backup.http.upload_signed = lambda *a, **k: put_calls.append(1) or 999
        result = backup.upload_and_verify("k", "h", sha, data)
        check("new_object_checks_verify_first", calls1["verify"] >= 1, calls1)
        check("upload_url_409_skips_put", put_calls == [], put_calls)
        check("upload_url_409_still_succeeds", result == {"verified": True}, result)

                                                                      
        calls2 = {"verify": 0}

        def api2(route, method="GET", body=None, **k):
            if route == "mydata/verify":
                calls2["verify"] += 1
                return (404, {}) if calls2["verify"] == 1 else (200, {"verified": True})
            if route == "mydata/upload-url":
                return 200, {"url": "https://x"}
            raise AssertionError("unexpected route %r" % route)

        backup.http.api = api2
        backup.http.upload_signed = lambda *a, **k: 409
        result2 = backup.upload_and_verify("k", "h", sha, data)
        check("put_409_still_succeeds", result2 == {"verified": True}, result2)

                                                      
        calls3 = {"verify": 0}

        def api3(route, method="GET", body=None, **k):
            if route == "mydata/verify":
                calls3["verify"] += 1
                return 404, {}
            if route == "mydata/upload-url":
                return 200, {"url": "https://x"}
            raise AssertionError("unexpected route %r" % route)

        backup.http.api = api3
        backup.http.upload_signed = lambda *a, **k: 500
        result3 = backup.upload_and_verify("k", "h", sha, data)
        check("real_put_failure_still_fails", result3 is None, result3)
    finally:
        backup.http.api = orig_api
        backup.http.upload_signed = orig_upload


def test_offer_restore_never_auto_records_start_empty():
    """PART 3 #1 / PART 4 finding #2 (round 2 review): start_empty is
    recorded ONLY on an explicit, DEDICATED yes - never because the ledger
    already has runs, a 404 (nothing remote), EOF, an invalid answer, or
    simply declining the restore offer."""
    import io
    import sqlite3

    manifest = {"n": 1, "manifest_sha256": "a" * 64,
                "manifest": {"entries": [
                    {"type": "bars_month", "symbol": "AAPL", "month": "2024-01",
                     "sha256": "b" * 64, "size": 4},
                ]}}

    orig_identity = backup.onboarding.load_identity
    orig_api = backup.http.api
    orig_stdin = sys.stdin
    try:
        backup.onboarding.load_identity = lambda h: {"key": "k", "person_id": "p", "name": "n"}

                                                                   
                                                            
        home_a = _home()
        try:
            con = sqlite3.connect(str(home_a / "pine-lab.db"))
            con.execute("CREATE TABLE runs (id INTEGER)")
            con.execute("INSERT INTO runs VALUES (1)")
            con.commit()
            con.close()
            backup.http.api = lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("must not reach the network with a non-empty ledger"))
            sys.stdin = io.StringIO("")                         
            backup.offer_restore_if_needed(home_a, auto_yes=None)
            check("nonempty_ledger_eof_leaves_decision_unresolved",
                  not backup.restore_decision_made(home_a))
        finally:
            shutil.rmtree(home_a, ignore_errors=True)

                                                                        
                                               
        home_b = _home()
        try:
            backup.http.api = lambda *a, **k: (404, {"error": "no backup yet"})
            sys.stdin = io.StringIO("")
            backup.offer_restore_if_needed(home_b, auto_yes=None)
            check("no_remote_manifest_eof_leaves_decision_unresolved",
                  not backup.restore_decision_made(home_b))
        finally:
            shutil.rmtree(home_b, ignore_errors=True)

                                                                        
                                                                
        home_c = _home()
        try:
            backup.http.api = lambda *a, **k: (200, manifest)
            sys.stdin = io.StringIO("garbage\nalso garbage\n")
            backup.offer_restore_if_needed(home_c, auto_yes=None)
            check("invalid_answers_leave_decision_unresolved",
                  not backup.restore_decision_made(home_c))
        finally:
            shutil.rmtree(home_c, ignore_errors=True)

                                                                         
                                                                      
                                                
        home_d = _home()
        try:
            backup.http.api = lambda *a, **k: (200, manifest)
            sys.stdin = io.StringIO("n\ny\n")
            backup.offer_restore_if_needed(home_d, auto_yes=None)
            check("explicit_decline_then_explicit_yes_records_start_empty",
                  backup.restore_decision_made(home_d))
            decision = backup._load_json(home_d / backup.RESTORE_DECISION_FILE)
            check("recorded_decision_is_start_empty",
                  decision is not None and decision.get("decision") == "start_empty", decision)
        finally:
            shutil.rmtree(home_d, ignore_errors=True)
    finally:
        backup.onboarding.load_identity = orig_identity
        backup.http.api = orig_api
        sys.stdin = orig_stdin


def test_replica_marker_survives_transient_failure():
    """PART 4 P2: a transient failure must never silently consume the
    replica-update request - the marker stays until a restore actually
    succeeds, or an explicit cancel (not implemented here) removes it."""
    home = _home()
    try:
        backup.mark_replica_restore_pending(home)
        marker = home / backup.REPLICA_PENDING_FILE
        check("marker_written", marker.exists())

        orig_identity = backup.onboarding.load_identity
        orig_api = backup.http.api
        backup.onboarding.load_identity = lambda h: {"key": "k", "person_id": "p", "name": "n"}
        backup.http.api = lambda *a, **k: (_ for _ in ()).throw(OSError("network down"))
        try:
            result = backup.apply_pending_replica_restore(home)
            check("transient_failure_does_not_crash", result is None, result)
            check("marker_survives_transient_failure", marker.exists())
        finally:
            backup.onboarding.load_identity = orig_identity
            backup.http.api = orig_api
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_settings_allowlist_drops_unknown_fields():
    check("allowlisted_field_kept",
          backup._filter_settings({"theme": "dark"}) == {"theme": "dark"})
    check("unknown_field_dropped",
          backup._filter_settings({"theme": "dark", "api_secret": "x"}) == {"theme": "dark"})
    check("non_dict_input_becomes_empty", backup._filter_settings("not a dict") == {})


def test_restore_converts_bars_into_engine_dir_and_clears_stale_cache():
    """PART 4 finding #1: restored bars must reach the engine via the SAME
    bot/make_rth.py convert() add-symbol uses, and any pre-restore .ohlcv
    cache for that symbol must be dropped - PyneCore must reconvert from
    the restored CSV rather than serve a stale cache."""
    home = _home()
    try:
        header = b"timestamp_utc,timestamp_et,open,high,low,close,volume,session\n"
        row = b"2024-01-02T14:30:00+00:00,2024-01-02T09:30:00-05:00,1,2,0.5,1.5,100,regular\n"
        bars_bytes = header + row
        sha = backup._sha256_bytes(bars_bytes)

        def fake_download(key, hwid, sha256, size):
            return bars_bytes

        fake_convert_calls = []

        class _FakeMakeRth:
            @staticmethod
            def convert(sym, src_dir=None, dst_dir=None):
                fake_convert_calls.append((sym, src_dir, dst_dir))
                os.makedirs(dst_dir, exist_ok=True)
                out = os.path.join(dst_dir, "%s_5m_rth.csv" % sym)
                with open(out, "w", encoding="utf-8") as fh:
                    fh.write("time,open,high,low,close,volume\n")
                return out

        engine_dir = home / "bot-workdir" / "data"
        engine_dir.mkdir(parents=True, exist_ok=True)
        stale_cache = engine_dir / "AAPL_5m_rth.ohlcv"
        stale_cache.write_bytes(b"stale-cache-bytes")

        orig_download = backup._download_and_verify
        orig_api = backup.http.api
        had_make_rth = "make_rth" in sys.modules
        orig_make_rth = sys.modules.get("make_rth")
        backup._download_and_verify = fake_download
        backup.http.api = lambda *a, **k: (200, {})
        sys.modules["make_rth"] = _FakeMakeRth
        try:
            manifest = {"manifest_sha256": "a" * 64, "entries": [
                {"type": "bars_month", "symbol": "AAPL", "month": "2024-01",
                 "sha256": sha, "size": len(bars_bytes)},
            ]}
            result = backup.perform_restore(home, "testkey", "testhwid", 1, manifest)
            check("restore_reports_symbol", result["symbols"] == ["AAPL"], result)
            check("bars_csv_written",
                  (home / "bars" / "AAPL_5m.csv").read_bytes() == bars_bytes)
            check("make_rth_convert_called_for_restored_symbol",
                  bool(fake_convert_calls) and fake_convert_calls[0][0] == "AAPL",
                  fake_convert_calls)
            check("engine_csv_written", (engine_dir / "AAPL_5m_rth.csv").is_file())
            check("stale_ohlcv_cache_removed", not stale_cache.exists())
        finally:
            backup._download_and_verify = orig_download
            backup.http.api = orig_api
            if had_make_rth:
                sys.modules["make_rth"] = orig_make_rth
            else:
                sys.modules.pop("make_rth", None)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_rollback_rebuilds_engine_data_from_rolled_back_bars():
    """PART 4 finding #3 (round 2 review): a rollback used to restore the
    raw bars CSV but leave engine data on the generation it just
    discarded - charts would show old bars while backtests still ran on
    the new ones. Engine data must be rebuilt from whatever bars end up
    LIVE after the rollback."""
    home = _home()
    try:
        n = 21
        attempt_id = _seed_journal(home, n, "activating")
        pre = home / backup.PRE_RESTORE_DIR / attempt_id
        (pre / "bars").mkdir(parents=True, exist_ok=True)
        pre_bars_bytes = (b"timestamp_utc,timestamp_et,open,high,low,close,volume,session\n"
                          b"2024-01-02T14:30:00+00:00,2024-01-02T09:30:00-05:00,1,2,0.5,1.5,100,regular\n")
        (pre / "bars" / "AAPL_5m.csv").write_bytes(pre_bars_bytes)

        (home / "bars").mkdir(parents=True, exist_ok=True)
        (home / "bars" / "AAPL_5m.csv").write_bytes(b"NEW-GENERATION-BARS-BEING-DISCARDED")

        engine_dir = home / "bot-workdir" / "data"
        engine_dir.mkdir(parents=True, exist_ok=True)
        (engine_dir / "AAPL_5m_rth.csv").write_text(
            "STALE-NEW-GENERATION-ENGINE-DATA", encoding="utf-8")

        fake_convert_calls = []

        class _FakeMakeRth:
            @staticmethod
            def convert(sym, src_dir=None, dst_dir=None):
                fake_convert_calls.append((sym, src_dir))
                src_bytes = (Path(src_dir) / ("%s_5m.csv" % sym)).read_bytes()
                check("convert_reads_the_rolled_back_bars_not_the_discarded_ones",
                      src_bytes == pre_bars_bytes, src_bytes)
                os.makedirs(dst_dir, exist_ok=True)
                out = os.path.join(dst_dir, "%s_5m_rth.csv" % sym)
                with open(out, "w", encoding="utf-8") as fh:
                    fh.write("REBUILT-FROM-ROLLED-BACK-BARS")
                return out

        had_make_rth = "make_rth" in sys.modules
        orig_make_rth = sys.modules.get("make_rth")
        sys.modules["make_rth"] = _FakeMakeRth
        try:
            result = backup.resume_or_rollback_pending_restore(home)
            check("rollback_rebuilds_engine_reports_rolled_back",
                  result is not None and result["recovered"] == "rolled_back_to_pre_restore", result)
            check("engine_convert_called_for_rolled_back_symbol",
                  bool(fake_convert_calls) and fake_convert_calls[0][0] == "AAPL", fake_convert_calls)
            check("engine_data_rebuilt_not_left_stale",
                  (engine_dir / "AAPL_5m_rth.csv").read_text(encoding="utf-8") ==
                  "REBUILT-FROM-ROLLED-BACK-BARS")
        finally:
            if had_make_rth:
                sys.modules["make_rth"] = orig_make_rth
            else:
                sys.modules.pop("make_rth", None)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_preserve_predecessor_detects_corruption_and_refuses():
    """_preserve_predecessor's own hash verification (PART 4 finding #4):
    if the temp copy does not match the source - simulated by corrupting
    the verification digest without needing a real disk fault - it must
    raise and never rename anything into the trusted predecessor name."""
    home = _home()
    try:
        src = home / "source.bin"
        src.write_bytes(b"GOOD-BYTES")
        dest = home / "pre" / "source.bin"

        calls = {"n": 0}
        real_sha256 = __import__("hashlib").sha256

        class _Mismatching:
            def __init__(self, data=b""):
                calls["n"] += 1
                self._call = calls["n"]
                self._real = real_sha256(data)

            def update(self, b):
                self._real.update(b)

            def hexdigest(self):
                h = self._real.hexdigest()
                return h if self._call == 1 else ("0" * 64)

        orig_sha256 = backup.hashlib.sha256
        backup.hashlib.sha256 = lambda *a, **k: _Mismatching(*a, **k)
        try:
            raised = None
            try:
                backup._preserve_predecessor(src, dest)
            except RuntimeError as exc:
                raised = exc
            check("corrupted_predecessor_copy_refused", raised is not None, raised)
            check("no_partial_predecessor_left_at_final_name", not dest.exists())
        finally:
            backup.hashlib.sha256 = orig_sha256
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_interrupted_predecessor_copy_never_touches_live_files():
    """PART 4 finding #4/#5 (round 2 review): predecessor preparation is
    a SEPARATE phase that completes in full before any live file is
    touched. A failed predecessor copy (simulated here) raises before
    activation even starts - the still-intact original is never swapped
    for anything, let alone a truncated predecessor."""
    home = _home()
    try:
        (home / "bars").mkdir(parents=True, exist_ok=True)
        original_bars = (b"timestamp_utc,timestamp_et,open,high,low,close,volume,session\n"
                          b"2024-01-02T14:30:00+00:00,2024-01-02T09:30:00-05:00,1,2,0.5,1.5,100,regular\n")
        (home / "bars" / "AAPL_5m.csv").write_bytes(original_bars)
        new_data = original_bars + (
            b"2024-01-02T14:35:00+00:00,2024-01-02T09:35:00-05:00,1,2,0.5,1.5,100,regular\n")

        def fake_download(key, hwid, sha256, size):
            return new_data

        orig_download = backup._download_and_verify
        orig_preserve = backup._preserve_predecessor
        orig_api = backup.http.api

        def failing_preserve(src, dest):
            raise RuntimeError("simulated disk-full/crash mid predecessor-copy")

        backup._download_and_verify = fake_download
        backup._preserve_predecessor = failing_preserve
        backup.http.api = lambda *a, **k: (200, {})
        try:
            sha = backup._sha256_bytes(new_data)
            manifest = {"manifest_sha256": "a" * 64, "entries": [
                {"type": "bars_month", "symbol": "AAPL", "month": "2024-01",
                 "sha256": sha, "size": len(new_data)},
            ]}
            raised = None
            try:
                backup.perform_restore(home, "testkey", "testhwid", 1, manifest)
            except RuntimeError as exc:
                raised = exc
            check("prepare_phase_failure_propagates",
                  raised is not None and "simulated" in str(raised), raised)
            check("original_bars_file_never_touched",
                  (home / "bars" / "AAPL_5m.csv").read_bytes() == original_bars)
        finally:
            backup._download_and_verify = orig_download
            backup._preserve_predecessor = orig_preserve
            backup.http.api = orig_api
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_retry_never_uses_earlier_attempts_stale_predecessor():
    """PART 4 finding #5 (round 2 review): attempt 1 is already resolved
    (journal "done"). Attempt 2 (same manifest n) crashes before ever
    reaching its OWN ledger predecessor step. Its rollback must NOT reach
    for attempt 1's leftover ledger snapshot under a DIFFERENT attempt_id
    - the live ledger (which may hold runs saved between the two
    attempts) must be left alone."""
    home = _home()
    try:
        n = 30
        attempt1 = "%d-attempt1aaaa" % n
        (home / backup.PRE_RESTORE_DIR / attempt1).mkdir(parents=True, exist_ok=True)
        (home / backup.PRE_RESTORE_DIR / attempt1 / "pine-lab.db").write_bytes(
            b"ATTEMPT-1-STALE-LEDGER-SNAPSHOT")
        (home / backup.RESTORE_DIR / attempt1).mkdir(parents=True, exist_ok=True)
        (home / backup.RESTORE_DIR / attempt1 / backup.JOURNAL_FILE).write_text(
            json.dumps({"n": n, "attempt_id": attempt1, "step": "done"}), encoding="utf-8")

        current_ledger = b"CURRENT-LEDGER-WITH-NEW-RUNS-SAVED-AFTER-ATTEMPT-1"
        (home / "pine-lab.db").write_bytes(current_ledger)

        attempt2 = _seed_journal(home, n, "restoring_ledger", attempt_id="%d-attempt2bbbb" % n)
        (home / backup.PRE_RESTORE_DIR / attempt2 / "bars").mkdir(parents=True, exist_ok=True)
        (home / "bars").mkdir(parents=True, exist_ok=True)
        (home / backup.PRE_RESTORE_DIR / attempt2 / "bars" / "AAPL_5m.csv").write_bytes(
            b"ATTEMPT-2-BARS-PREDECESSOR")
        (home / "bars" / "AAPL_5m.csv").write_bytes(b"ATTEMPT-2-NEW-BARS")

        result = backup.resume_or_rollback_pending_restore(home)
        check("attempt2_rollback_reports_rolled_back",
              result is not None and result["recovered"] == "rolled_back_to_pre_restore", result)
        check("attempt2_bars_rolled_back_to_its_own_predecessor",
              (home / "bars" / "AAPL_5m.csv").read_bytes() == b"ATTEMPT-2-BARS-PREDECESSOR")
        check("ledger_never_touched_by_attempt1s_stale_snapshot",
              (home / "pine-lab.db").read_bytes() == current_ledger)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_replica_marker_bound_to_local_generation_requires_reconfirm():
    """PART 4 finding #6 (round 2 review): a retained marker must be bound
    to the local generation it was requested against. If local data
    changed since (a new run saved), the OLD request must NOT be
    auto-applied - re-confirmation (clicking Update again) is required."""
    import sqlite3

    home = _home()
    try:
        con = sqlite3.connect(str(home / "pine-lab.db"))
        con.execute("CREATE TABLE runs (id INTEGER)")
        con.commit()
        con.close()

        backup.mark_replica_restore_pending(home)
        marker_path = home / backup.REPLICA_PENDING_FILE
        check("marker_written_with_a_generation_fingerprint",
              backup._load_json(marker_path).get("local_generation") is not None)

        con = sqlite3.connect(str(home / "pine-lab.db"))
        con.execute("INSERT INTO runs VALUES (1)")
        con.commit()
        con.close()

        orig_identity = backup.onboarding.load_identity
        orig_api = backup.http.api
        backup.onboarding.load_identity = lambda h: (_ for _ in ()).throw(
            AssertionError("must never even check identity once the generation mismatches"))
        backup.http.api = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("must never reach the network once the generation mismatches"))
        try:
            result = backup.apply_pending_replica_restore(home)
            check("stale_marker_refused_not_auto_applied", result is None, result)
            check("stale_marker_cleared_requires_a_fresh_click", not marker_path.exists())
        finally:
            backup.onboarding.load_identity = orig_identity
            backup.http.api = orig_api
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_replica_marker_detects_bars_only_change():
    """PART 4 finding #6 (round 3 review): the fingerprint used to cover
    ONLY the ledger. A symbol refresh changes bars without touching the
    ledger (viewer/server.py's refresh_symbol_if_stale) - a retained
    marker still matched on ledger alone and would auto-restore stale
    remote bars over that fresh local refresh. The fingerprint must React
    to a bars-only change, with the ledger untouched."""
    home = _home()
    try:
        (home / "bars").mkdir(parents=True, exist_ok=True)
        (home / "bars" / "AAPL_5m.csv").write_bytes(b"ORIGINAL-BARS-CONTENT")

        backup.mark_replica_restore_pending(home)
        marker_path = home / backup.REPLICA_PENDING_FILE
        before = backup._load_json(marker_path).get("local_generation")
        check("marker_fingerprint_includes_bars", any("bars/" in e[0] for e in before), before)

                                                                       
                                        
        (home / "bars" / "AAPL_5m.csv").write_bytes(b"REFRESHED-BARS-CONTENT-DIFFERENT-SIZE")

        orig_identity = backup.onboarding.load_identity
        orig_api = backup.http.api
        backup.onboarding.load_identity = lambda h: (_ for _ in ()).throw(
            AssertionError("must never even check identity once the generation mismatches"))
        backup.http.api = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("must never reach the network once the generation mismatches"))
        try:
            result = backup.apply_pending_replica_restore(home)
            check("bars_only_change_refused_not_auto_applied", result is None, result)
            check("bars_only_change_marker_cleared", not marker_path.exists())
        finally:
            backup.onboarding.load_identity = orig_identity
            backup.http.api = orig_api
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_decision_does_not_suppress_recovery_of_newly_empty_ledger():
    """PART 4 NEW P1 (round 3 review): a decision recorded when the ledger
    had data must NOT suppress offer_restore_if_needed()'s own lookup if
    the ledger later goes missing/empty (disk issue, deleted AppData, a
    freshly re-created empty db). The old decision must never be treated
    as still-valid consent for that NEW, empty state - the lookup/offer
    must re-run, and a real remote restore must be reachable again."""
    home = _home()
    try:
        import sqlite3

        con = sqlite3.connect(str(home / "pine-lab.db"))
        con.execute("CREATE TABLE runs (id INTEGER)")
        con.execute("INSERT INTO runs VALUES (1)")
        con.commit()
        con.close()

                                                                          
        backup._record_restore_decision(home, "restored")
        decision = backup._load_json(home / backup.RESTORE_DECISION_FILE)
        check("decision_recorded_with_data_present",
              decision.get("ledger_empty_at_decision") is False, decision)

                                                                     
                                                   
        (home / "pine-lab.db").unlink()
        con = sqlite3.connect(str(home / "pine-lab.db"))
        con.execute("CREATE TABLE runs (id INTEGER)")
        con.commit()
        con.close()
        check("ledger_is_now_empty", backup._local_ledger_is_empty(home))

        manifest = {"n": 7, "manifest_sha256": "a" * 64,
                    "manifest": {"entries": [
                        {"type": "bars_month", "symbol": "AAPL", "month": "2024-01",
                         "sha256": "b" * 64, "size": 4},
                    ]}}
        orig_identity = backup.onboarding.load_identity
        orig_api = backup.http.api
        orig_perform = backup.perform_restore
        backup.onboarding.load_identity = lambda h: {"key": "k", "person_id": "p", "name": "n"}
        backup.http.api = lambda *a, **k: (200, manifest)
        restore_calls = []
        backup.perform_restore = lambda *a, **k: (restore_calls.append(a) or
                                                    {"restored": True, "n": 7, "symbols": ["AAPL"],
                                                     "ledger_restored": False, "strategies_restored": []})
        try:
            backup.offer_restore_if_needed(home, auto_yes=True)
            check("stale_decision_did_not_suppress_the_lookup", restore_calls, restore_calls)
        finally:
            backup.onboarding.load_identity = orig_identity
            backup.http.api = orig_api
            backup.perform_restore = orig_perform
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_decision_made_while_empty_is_not_re_triggered_every_startup():
    """The opposite case must stay quiet: a "start_empty" decision made
    while the ledger was ALREADY empty (the normal state before the first
    backtest) must not force a network lookup on every single startup
    just because the ledger is still empty - that is expected, not a
    regression."""
    home = _home()
    try:
        backup._record_restore_decision(home, "start_empty")
        decision = backup._load_json(home / backup.RESTORE_DECISION_FILE)
        check("decision_recorded_while_already_empty",
              decision.get("ledger_empty_at_decision") is True, decision)

        orig_identity = backup.onboarding.load_identity
        orig_api = backup.http.api
        backup.onboarding.load_identity = lambda h: (_ for _ in ()).throw(
            AssertionError("must not re-check identity/network for the normal pre-first-run state"))
        backup.http.api = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("must not reach the network for the normal pre-first-run state"))
        try:
            backup.offer_restore_if_needed(home, auto_yes=None)
            check("still_empty_ledger_never_re_triggers_lookup", True)
        finally:
            backup.onboarding.load_identity = orig_identity
            backup.http.api = orig_api
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_backup_once_refuses_to_publish_empty_ledger_over_populated_remote():
    """PART 4 NEW P1 (round 3 review): even if some other path got past
    the restore-decision gate, backup_once() must independently refuse to
    publish a local empty-ledger snapshot over a remote manifest that
    already has a populated ledger entry - a hard backstop regardless of
    how the empty-ledger state was reached."""
    home = _home()
    try:
        backup._record_restore_decision(home, "start_empty")                  
                                                                        
                                                                       
        _make_ledger(home, runs=0)
        check("ledger_is_empty_zero_runs", backup._local_ledger_is_empty(home))

        orig_identity = backup.onboarding.load_identity
        orig_api = backup.http.api
        backup.onboarding.load_identity = lambda h: {"key": "k", "person_id": "p", "name": "n"}
        backup.http.api = lambda *a, **k: (200, {
            "n": 3, "manifest": {"entries": [
                {"type": "ledger", "format": "sqlite-snapshot-v1", "schema_version": 0,
                 "snapshot_sha256": "c" * 64, "snapshot_size": 100, "parts": []},
            ]},
        })
        try:
            result = backup.backup_once(home, force=True)
            check("refuses_to_publish_over_populated_remote_ledger",
                  result == {"skipped": "local ledger is empty but the remote backup has "
                                         "a populated ledger - refusing to publish over it"},
                  result)
        finally:
            backup.onboarding.load_identity = orig_identity
            backup.http.api = orig_api
    finally:
        shutil.rmtree(home, ignore_errors=True)


                                                                             
                                                                       
                                                                        
                                                                    
                                                                   
                                                                        
                                                            
                                  
                                                                             
import contextlib              
import hashlib              
import sqlite3              
import threading              
import time              

import pinelab_sync as sync              

BARS_HEADER = b"timestamp_utc,timestamp_et,open,high,low,close,volume,session\r\n"


def _make_ledger(home, runs=200):
    """A real ledger from db/schema.sql with `runs` realistic rows."""
    backup.runtime.ensure_ledger(home / "pine-lab.db")
    con = sqlite3.connect(str(home / "pine-lab.db"))
    try:
        for i in range(runs):
            con.execute(
                "INSERT INTO runs (phase, combo, symbol, net_pnl, net_pct, max_dd,"
                " profit_factor, win_rate_pct, total_trades, ts, strategy, window)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("viewer", "user_beta_v1 #%d len=%d ob=%d os=%d" % (i, i % 30, 60 + i % 20, 40 - i % 20),
                 "NASDAQ:DEMO", 1234.5 + i, 3.2, -456.7, 1.7, 55.0, 120 + i,
                 "2026-10-09T12:%02d:00Z" % (i % 60), "saved specification", "2024-01..2026-10"))
        con.commit()
    finally:
        con.close()


class FakeServer:
    def __init__(self):
        self.objects, self.verified, self.head = {}, set(), None
        self.calls, self.uploaded = [], 0

    def api(self, route, method="GET", body=None, key=None, hwid=None, timeout=30):
        self.calls.append((method, route))
        if route == "mydata/manifest" and method == "GET":
            if not self.head:
                return 404, {"error": "no manifest"}
            n, entries = self.head
            return 200, {"n": n, "manifest_sha256": "f" * 64, "manifest": {"entries": entries}}
        if route == "mydata/manifest" and method == "POST":
            parent = self.head[0] if self.head else 0
            if body["expected_parent"] != parent:
                return 409, {"error": "stale parent"}
            for e in body["entries"]:
                shas = [p["sha256"] for p in e["parts"]] if e["type"] == "ledger" else [e["sha256"]]
                if not all(s in self.verified for s in shas):
                    return 400, {"error": "unverified object referenced"}
                if e["type"] == "ledger" and (
                        e["format"] != "sqlite-snapshot-v1"
                        or sum(p["size"] for p in e["parts"]) != e["snapshot_size"]):
                    return 400, {"error": "ledger part totals do not match snapshot_size"}
            self.head = (parent + 1, json.loads(json.dumps(body["entries"])))
            return 200, {"n": parent + 1, "manifest_sha256": "e" * 64}
        if route == "mydata/verify":
            sha = body["sha256"]
            data = self.objects.get(sha)
            if data is not None and hashlib.sha256(data).hexdigest() == sha:
                self.verified.add(sha)
                return 200, {"sha256": sha, "size": len(data), "verified": True}
            return 404, {"error": "object not found"}
        if route == "mydata/upload-url":
            return 200, {"url": "fake://" + body["sha256"]}
        if route.startswith("mydata/url?sha256="):
            return 200, {"url": "fake://" + route.split("=", 1)[1]}
        if route == "mydata/lease":
            return 200, {}
        if route == "me":
            return 200, {"person_id": "p", "primary": True}
        if route == "runs" and method == "POST":
            return 200, {"actor": "p", "payload_sha256": body["payload_sha256"]}
        if route == "activity" and method == "POST":
            return 200, {"stored": [e["id"] for e in body["events"]], "foreign": []}
        raise AssertionError("unexpected route %s %s" % (method, route))

    def upload_signed(self, url, data, timeout=120):
        self.objects[url[len("fake://"):]] = bytes(data)
        self.uploaded += len(data)
        return 200

    def fetch_signed(self, url, timeout=120):
        return self.objects[url[len("fake://"):]]


@contextlib.contextmanager
def _patched(server):
    """Point every network seam (shared pinelab_http module) at `server`."""
    saved = (backup.http.api, backup.http.upload_signed, backup.http.fetch_signed,
             backup.http.machine_hwid, backup.onboarding.load_identity)
    backup.http.api = server.api
    backup.http.upload_signed = server.upload_signed
    backup.http.fetch_signed = server.fetch_signed
    backup.http.machine_hwid = lambda: "test-hwid"
    backup.onboarding.load_identity = lambda h: {"key": "k", "person_id": "p", "name": "n"}
    sync._PERSON_CACHE.clear()
    try:
        yield server
    finally:
        (backup.http.api, backup.http.upload_signed, backup.http.fetch_signed,
         backup.http.machine_hwid, backup.onboarding.load_identity) = saved


def _no_network(*a, **k):
    raise AssertionError("network call made during a no-op cycle: %r" % (a[:2],))


def test_compressed_ledger_round_trip_is_byte_identical():
    """Compressed parts (forced to MANY parts) back up and restore to a db
    byte-identical to the snapshot that was backed up; every part is
    content-addressed by its COMPRESSED bytes and the server's own
    size rule (parts sum to snapshot_size) holds."""
    home, home2 = _home(), _home()
    saved_part = backup.RAW_PART_BYTES
    backup.RAW_PART_BYTES = 64 * 1024                                   
    try:
        _make_ledger(home, runs=3000)
        backup._record_restore_decision(home, "start_empty")
        with _patched(FakeServer()) as srv:
            result = backup.backup_once(home)
            check("compressed_backup_publishes", result.get("backed_up") is True, result)
            entry = next(e for e in srv.head[1] if e["type"] == "ledger")
            check("ledger_entry_marked_compressed",
                  entry.get("compression") == backup.LEDGER_COMPRESSION, entry.get("compression"))
            check("ledger_is_multi_part", len(entry["parts"]) > 3, len(entry["parts"]))
            check("parts_addressed_by_compressed_bytes",
                  all(hashlib.sha256(srv.objects[p["sha256"]]).hexdigest() == p["sha256"]
                      and len(srv.objects[p["sha256"]]) == p["size"] for p in entry["parts"]))
            check("compressed_smaller_than_raw", entry["snapshot_size"] < entry["raw_size"],
                  (entry["snapshot_size"], entry["raw_size"]))
                                                                      
            ref = home / "ref.db"
            src = sqlite3.connect(str(home / "pine-lab.db"))
            dst = sqlite3.connect(str(ref))
            src.backup(dst)
            dst.close()
            src.close()
            original = ref.read_bytes()
            check("raw_sha_names_the_snapshot",
                  hashlib.sha256(original).hexdigest() == entry["raw_sha256"])
            restored = backup.perform_restore(home2, "k", "h", srv.head[0],
                                              {"manifest": {"entries": srv.head[1]}})
            check("compressed_restore_reports_ledger", restored["ledger_restored"], restored)
            check("restored_ledger_byte_identical",
                  (home2 / "pine-lab.db").read_bytes() == original)
            con = sqlite3.connect(str(home2 / "pine-lab.db"))
            n = con.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
            con.close()
            check("restored_ledger_has_every_run", n == 3000, n)
    finally:
        backup.RAW_PART_BYTES = saved_part
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(home2, ignore_errors=True)


def test_hostile_compressed_part_is_refused():
    """A part that inflates past its declared raw_size (a zip bomb, or
    plain corruption) or carries trailing junk is refused, never written."""
    import zlib
    bomb = zlib.compress(b"\0" * (4 * 1024 * 1024))
    for name, data, size in (("bomb_past_declared_size", bomb, 1024),
                             ("trailing_junk", zlib.compress(b"abc") + b"junk", 3),
                             ("truncated_stream", zlib.compress(b"abcdef" * 100)[:-4], 600)):
        raised = None
        try:
            backup._inflate_part(data, size)
        except RuntimeError as exc:
            raised = exc
        check("inflate_refuses_%s" % name, raised is not None, raised)
    check("inflate_accepts_exact", backup._inflate_part(zlib.compress(b"x" * 10), 10) == b"x" * 10)


def test_bars_not_backed_up_and_listed_for_redownload():
    """Price files (bars CSV + engine .ohlcv/.toml) are never uploaded; the
    ledger entry names the symbols, and a restore on a fresh home lists
    them for re-download (never silently missing) until each one is
    fetched again."""
    home, home2 = _home(), _home()
    try:
        _make_ledger(home, runs=20)
        (home / "bars").mkdir()
        bars = BARS_HEADER + b"2026-10-01T13:30:00+00:00,2026-10-01T09:30:00-04:00,1,2,0.5,1.5,100,regular\r\n"
        (home / "bars" / "AAPL_5m.csv").write_bytes(bars)
        (home / "bars" / "DEMO_5m.csv").write_bytes(bars.replace(b"1.5", b"9.5"))
        eng = home / "bot-workdir" / "data"
        eng.mkdir(parents=True)
        (eng / "AAPL_5m.ohlcv").write_bytes(b"OHLCV-BYTES")
        (eng / "AAPL_5m.toml").write_bytes(b"toml")
        backup._record_restore_decision(home, "start_empty")
        with _patched(FakeServer()) as srv:
            result = backup.backup_once(home)
            check("bars_home_backup_publishes", result.get("backed_up") is True, result)
            types = sorted({e["type"] for e in srv.head[1]})
            check("manifest_has_no_bars_entries", "bars_month" not in types, types)
            stored = list(srv.objects.values())
            check("no_price_bytes_uploaded",
                  not any(b"timestamp_utc" in b or b"OHLCV-BYTES" in b for b in stored))
            ledger = next(e for e in srv.head[1] if e["type"] == "ledger")
            check("ledger_names_bar_symbols", ledger.get("bar_symbols") == ["AAPL", "DEMO"],
                  ledger.get("bar_symbols"))
            restored = backup.perform_restore(home2, "k", "h", srv.head[0],
                                              {"manifest": {"entries": srv.head[1]}})
            check("restore_lists_symbols_to_redownload",
                  restored.get("redownload_symbols") == ["AAPL", "DEMO"], restored)
            check("no_bars_file_appears_from_nowhere",
                  not list((home2 / "bars").glob("*")) if (home2 / "bars").exists() else True)
            check("pending_redownloads_lists_both",
                  backup.pending_redownloads(home2) == ["AAPL", "DEMO"],
                  backup.pending_redownloads(home2))
                                                                               
            backup._record_restore_decision(home2, "restored")
            check("bar_symbols_survive_until_refetched",
                  backup._local_bar_symbols(home2) == ["AAPL", "DEMO"],
                  backup._local_bar_symbols(home2))
            (home2 / "bars").mkdir(exist_ok=True)
            (home2 / "bars" / "AAPL_5m.csv").write_bytes(bars)                            
            check("refetched_symbol_drops_off", backup.pending_redownloads(home2) == ["DEMO"],
                  backup.pending_redownloads(home2))
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(home2, ignore_errors=True)


def test_old_manifest_with_bars_and_raw_ledger_still_restores():
    """Migration: a manifest written by the previous release - bars_month
    entries plus an UNcompressed sqlite-snapshot-v1 ledger - restores
    exactly as before (bars byte-identical, ledger byte-identical)."""
    home, src_home = _home(), _home()
    try:
        _make_ledger(src_home, runs=50)
        raw = (src_home / "pine-lab.db").read_bytes()
        bars = BARS_HEADER + b"2024-01-02T14:30:00+00:00,2024-01-02T09:30:00-05:00,1,2,0.5,1.5,100,regular\r\n"
        srv = FakeServer()
        parts = []
        for sha, size, chunk in backup.split_into_parts(src_home / "pine-lab.db", 16 * 1024):
            srv.objects[sha] = chunk
            parts.append({"sha256": sha, "size": size})
        bsha = hashlib.sha256(bars).hexdigest()
        srv.objects[bsha] = bars
        entries = [
            {"type": "bars_month", "symbol": "AAPL", "month": "2024-01", "sha256": bsha,
             "size": len(bars)},
            {"type": "ledger", "format": "sqlite-snapshot-v1", "schema_version": 0,
             "snapshot_sha256": hashlib.sha256(raw).hexdigest(), "snapshot_size": len(raw),
             "parts": parts},
        ]

        class _FakeMakeRth:
            @staticmethod
            def convert(sym, src_dir=None, dst_dir=None):
                os.makedirs(dst_dir, exist_ok=True)
                out = os.path.join(dst_dir, "%s_5m_rth.csv" % sym)
                open(out, "w").close()
                return out

        orig_make_rth = sys.modules.get("make_rth")
        sys.modules["make_rth"] = _FakeMakeRth
        try:
            with _patched(srv):
                result = backup.perform_restore(home, "k", "h", 4, {"manifest": {"entries": entries}})
        finally:
            if orig_make_rth is not None:
                sys.modules["make_rth"] = orig_make_rth
            else:
                sys.modules.pop("make_rth", None)
        check("old_manifest_restores_bars", result["symbols"] == ["AAPL"], result)
        check("old_manifest_bars_byte_identical",
              (home / "bars" / "AAPL_5m.csv").read_bytes() == bars)
        check("old_manifest_ledger_byte_identical", (home / "pine-lab.db").read_bytes() == raw)
        check("old_manifest_nothing_to_redownload", result["redownload_symbols"] == [], result)
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(src_home, ignore_errors=True)


def test_noop_cycle_makes_zero_network_calls():
    """After a cycle that pushed a run and published a backup, a second
    cycle with nothing queued and nothing changed makes NO network call at
    all (every network seam raises). Control: changing the ledger makes the
    very next cycle go back to the network."""
    home = _home()
    try:
        _make_ledger(home, runs=10)
        backup._record_restore_decision(home, "start_empty")
        con = sqlite3.connect(str(home / "pine-lab.db"))
        sync.enqueue(con, sync.build_run_row("AAPL", {}, {"stats": {}}, "s" * 64), "p")
        con.close()
        with _patched(FakeServer()) as srv:
            import pinelab_activity
            event = pinelab_activity.record("chat_user", {"text": "hello"},
                                            db_path=home / "pine-lab.db")
            check("activity_event_recorded_locally", bool(event), event)
            first = sync.run_cycle(home)
            check("first_cycle_pushes_the_run", first["shared_runs"].get("acked") == 1, first)
            check("first_cycle_pushes_activity", first["activity"].get("acked") == 1, first)
            check("first_cycle_backs_up", first["backup"].get("backed_up") is True, first)
            calls_before = len(srv.calls)
            backup.http.api = backup.http.upload_signed = backup.http.fetch_signed = _no_network
            second = sync.run_cycle(home)
            check("noop_cycle_skips_push", second["shared_runs"] == {"skipped": "nothing queued"}
                  and second["activity"] == {"skipped": "nothing queued"}, second)
            check("noop_cycle_skips_backup", second["backup"] == {"skipped": "nothing changed"},
                  second)
            check("noop_cycle_made_zero_network_calls", len(srv.calls) == calls_before,
                  srv.calls[calls_before:])
            summary = sync.sync_summary(home)
            check("summary_ok_after_noop", summary["state"] == "ok", summary)
                                                                 
            backup.http.api = srv.api
            backup.http.upload_signed = srv.upload_signed
            _make_ledger_rows(home, 5)
            check("summary_pending_after_change", sync.sync_summary(home)["state"] == "pending",
                  sync.sync_summary(home))
            third = sync.run_cycle(home)
            check("changed_ledger_backs_up_again", third["backup"].get("backed_up") is True, third)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def _make_ledger_rows(home, n):
    con = sqlite3.connect(str(home / "pine-lab.db"))
    con.executemany("INSERT INTO runs (phase, combo) VALUES ('viewer', ?)",
                    [("extra %d %f" % (i, time.time()),) for i in range(n)])
    con.commit()
    con.close()


def test_activity_hook_and_failure_surface_in_status():
    """register_outbox() lets another queue (the activity log) ride the
    same cycle; its error marks the cycle failed with that plain reason;
    has_due False means its push is never called."""
    home = _home()
    calls = []
    try:
        _make_ledger(home, runs=2)
        backup._record_restore_decision(home, "start_empty")
        sync.register_outbox("activity_test", lambda h, f: True,
                             lambda h, f: calls.append(f) or {"error": "network: offline"})
        with _patched(FakeServer()):
            sync.run_cycle(home)
            check("hook_push_called_once", calls == [False], calls)
            s = sync.sync_summary(home)
            check("hook_error_marks_failed", s["state"] == "failed"
                  and s["reason"] == "no internet connection", s)
            sync.register_outbox("activity_test", lambda h, f: False,
                                 lambda h, f: calls.append("never"))
            sync.run_cycle(home)
            check("hook_not_called_when_nothing_due", "never" not in calls, calls)
            check("status_recovers_after_good_cycle", sync.sync_summary(home)["state"] == "ok",
                  sync.sync_summary(home))
    finally:
        sync._OUTBOXES[:] = [o for o in sync._OUTBOXES if o[0] != "activity_test"]
        shutil.rmtree(home, ignore_errors=True)


def test_close_cycle_is_bounded():
    """The close-time cycle never holds the app open past its budget."""
    home = _home()
    release = threading.Event()
    try:
        sync.register_outbox("slow_test", lambda h, f: True,
                             lambda h, f: release.wait(10) and {} or {})
        t0 = time.monotonic()
        out = sync.run_close_cycle(home, budget_s=0.5)
        took = time.monotonic() - t0
        check("close_cycle_times_out_within_budget", out == {"timeout": True} and took < 2.0,
              (out, round(took, 2)))
    finally:
        release.set()
        sync._OUTBOXES[:] = [o for o in sync._OUTBOXES if o[0] != "slow_test"]
        deadline = time.time() + 5
        while sync._CYCLE_LOCK.locked() and time.time() < deadline:
            time.sleep(0.05)
        shutil.rmtree(home, ignore_errors=True)


def test_summary_off_without_identity():
    home = _home()
    try:
        orig = backup.onboarding.load_identity
        backup.onboarding.load_identity = lambda h: None
        try:
            s = sync.sync_summary(home)
            check("summary_off_without_key", s["state"] == "off", s)
        finally:
            backup.onboarding.load_identity = orig
    finally:
        shutil.rmtree(home, ignore_errors=True)


def main():
    test_nothing_pending_returns_none()
    for step in ("staging_download", "verifying", "rebuilding_bars"):
        test_early_steps_never_touch_existing_data(step)
    for step in ("restoring_ledger", "activating"):
        test_late_step_rolls_back_to_pre_restore(step)
        test_late_step_rolls_back_bars_settings_strategies_too(step)
    test_late_step_no_prior_data_marks_done()
    test_already_done_journal_is_not_pending()
    test_most_recent_pending_restore_wins()
    test_hostile_manifest_symbol_cannot_escape_home()
    test_hostile_manifest_month_cannot_escape_home()
    test_validators_accept_real_shapes_and_reject_traversal()
    test_safe_join_refuses_escape_independent_of_the_regex()
    test_backup_once_refuses_without_restore_decision()
    test_upload_and_verify_reuses_verified_hashes_first()
    test_upload_and_verify_new_object_falls_through_and_handles_409()
    test_offer_restore_never_auto_records_start_empty()
    test_replica_marker_survives_transient_failure()
    test_replica_marker_bound_to_local_generation_requires_reconfirm()
    test_settings_allowlist_drops_unknown_fields()
    test_restore_converts_bars_into_engine_dir_and_clears_stale_cache()
    test_rollback_rebuilds_engine_data_from_rolled_back_bars()
    test_preserve_predecessor_detects_corruption_and_refuses()
    test_interrupted_predecessor_copy_never_touches_live_files()
    test_retry_never_uses_earlier_attempts_stale_predecessor()
    test_replica_marker_detects_bars_only_change()
    test_decision_does_not_suppress_recovery_of_newly_empty_ledger()
    test_decision_made_while_empty_is_not_re_triggered_every_startup()
    test_backup_once_refuses_to_publish_empty_ledger_over_populated_remote()
    test_compressed_ledger_round_trip_is_byte_identical()
    test_hostile_compressed_part_is_refused()
    test_bars_not_backed_up_and_listed_for_redownload()
    test_old_manifest_with_bars_and_raw_ledger_still_restores()
    test_noop_cycle_makes_zero_network_calls()
    test_activity_hook_and_failure_surface_in_status()
    test_close_cycle_is_bounded()
    test_summary_off_without_identity()

    print("\n%d PASS, %d FAIL" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAILED:", FAIL)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
