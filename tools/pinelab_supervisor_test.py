#!/usr/bin/env python
"""Gates for pinelab_supervisor.py against R1.12 / R2.9's proof list:
good commit, stale/wrong-nonce receipt, hung candidate (killed, ports freed,
rejected, not retried), crash falls back fast, two simultaneous launches
(one supervisor), supervisor killed after pointer write (recovers to
last_good, journal consistent), and journal write atomicity.

Uses tools/pinelab_fake_child.py (NOT the real app) launched via
PINELAB_TEST_LAUNCH_PREFIX, in a scratch PINELAB_HOME. Never touches
%LOCALAPPDATA%\\PineLab or a real Desktop. Exit 0 only if every gate passes;
2 = NOT_RUN (an exception outside a gate's own try).

Usage: python tools/pinelab_supervisor_test.py
"""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TOOLS = os.path.dirname(os.path.abspath(__file__))
FAKE_CHILD = os.path.join(TOOLS, "pinelab_fake_child.py")

import pinelab_supervisor as sup  # noqa: E402

# A2 narrowed the unsigned bootstrap exception to ONLY first_run_install()'s
# own candidate (release_no/channel must equal THIS build's pinelab_build
# constants, and its hash must equal stage-0's own running bytes) - a
# journal-seeded test fixture can no longer borrow that shortcut for an
# arbitrary release_no. These gates test journal/launch/rollback mechanics,
# not signature authenticity (pinelab_manifest_test.py / pinelab_update_test
# .py own that), so seed_version() below signs a REAL manifest with this
# file's own ephemeral test key - exactly what a staged release looks like -
# registered as pinelab_supervisor.TEST_PUBKEY_HEX via the same
# PINELAB_TEST_PUBKEY_OVERRIDE + reload mechanism pinelab_update_test.py
# uses (only reachable because this is a non-frozen dev/test run; see B6).
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
import importlib as _importlib

_TEST_PRIV = Ed25519PrivateKey.generate()
_TEST_PUB_HEX = _TEST_PRIV.public_key().public_bytes(
    serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
os.environ["PINELAB_TEST_PUBKEY_OVERRIDE"] = _TEST_PUB_HEX
_importlib.reload(sup)

FAILURES = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print("[%s] %s %s" % (status, name, detail))
    if not cond:
        FAILURES.append(name)
    return cond


def fresh_home():
    return tempfile.mkdtemp(prefix="pinelab-sup-test-")


def seed_version(home, version, release_no, channel="test", arch="win_amd64"):
    """Installs a copy of the fake child as app/PineLab-r<release_no>.exe
    (A1: filenames are keyed by release_no, never version) and returns its
    candidate record, carrying a REAL manifest signed with this file's own
    ephemeral test key (see module header) - exactly what a staged release
    looks like, never the bootstrap shortcut. A version marker is appended
    so each installed "exe" has distinct bytes and therefore a distinct
    manifest_sha256 - otherwise every seeded copy of the same fixture
    script would hash identically and the per-version
    PINELAB_FAKE_CHILD_MODE_MAP lookup below could never distinguish them.
    min_schema=0/max_schema=1 matches a fresh test home's ledger-less
    current_schema_version() of 0 (pinelab_runtime.current_schema_version)."""
    versioned = sup.versioned_exe_path(home, release_no)
    os.makedirs(os.path.dirname(versioned), exist_ok=True)
    with open(FAKE_CHILD, "rb") as f:
        content = f.read()
    content += ("\n# test-version-marker: %s/%s\n" % (version, release_no)).encode()
    with open(versioned, "wb") as f:
        f.write(content)
    digest = sup._sha256_file(versioned)
    size = os.path.getsize(versioned)
    manifest = {"product": sup.PRODUCT, "channel": channel, "arch": arch,
                "release_no": release_no, "version": version,
                "exe_sha256": digest, "exe_size": size,
                "min_schema": 0, "max_schema": 1}
    manifest_bytes = sup.canonical_manifest_bytes(manifest)
    sig_bytes = _TEST_PRIV.sign(manifest_bytes)
    rec = sup._candidate_record(version, release_no, digest, channel, arch,
                                 manifest_b64=base64.b64encode(manifest_bytes).decode(),
                                 sig_b64=base64.b64encode(sig_bytes).decode(), exe_size=size)
    return rec


def set_baseline(home, candidate):
    state = sup.read_state(home)
    state["active"] = candidate
    state["last_good"] = candidate
    state["max_accepted_release"] = max(state["max_accepted_release"], candidate["release_no"])
    sup.write_state_atomic(home, state)


def set_pending(home, candidate, predecessor=None):
    state = sup.read_state(home)
    rec = dict(candidate)
    rec["state"] = "staged"
    rec["predecessor"] = predecessor
    state["pending"] = rec
    sup.write_state_atomic(home, state)


class scoped_env(object):
    """Sets env vars for the duration of the block, restoring whatever was
    there before (including "was unset") on the way out."""
    def __init__(self, **kv):
        self.kv = kv
        self.prev = {}

    def __enter__(self):
        for k, v in self.kv.items():
            self.prev[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *exc):
        for k, v in self.prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def port_is_free(port, timeout=0.3):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(("127.0.0.1", port))
    except (ConnectionRefusedError, socket.timeout, OSError):
        return True
    else:
        s.close()
        return False


# --------------------------------------------------------------------------
# G1: a healthy single-version install commits.
# --------------------------------------------------------------------------

def gate_good_commit():
    home = fresh_home()
    try:
        cand = seed_version(home, "0.1.0", 1)
        set_baseline(home, cand)
        with scoped_env(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                         PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
                         PINELAB_FAKE_CHILD_MODE="good"):
            rc = sup.run(health_timeout_s=10)
        state = sup.read_state(home)
        check("good_commit.exit_code", rc == 0, "rc=%s" % rc)
        check("good_commit.active_version",
              state["active"] and state["active"]["version"] == "0.1.0", str(state["active"]))
        check("good_commit.last_good_equals_active", state["last_good"] == state["active"])
    finally:
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G2: a stale/wrong-nonce receipt is refused (never committed), and with no
# fallback available the start ends in recovery (never "runs itself").
# --------------------------------------------------------------------------

def gate_bad_nonce_refused_and_no_fallback():
    home = fresh_home()
    try:
        cand = seed_version(home, "0.2.0", 1)
        set_baseline(home, cand)
        with scoped_env(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                         PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
                         PINELAB_FAKE_CHILD_MODE="bad-nonce"):
            rc = sup.run(health_timeout_s=3)
        state = sup.read_state(home)
        check("bad_nonce.recovery_exit", rc == 1, "rc=%s" % rc)
        check("bad_nonce.rejected_recorded",
              sup._is_rejected(state, cand["release_no"], cand["manifest_sha256"]),
              str(state["rejected"]))
    finally:
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G3: a hung update candidate is killed, its probe port is freed, it is
# recorded rejected, the supervisor falls back to last_good, and a second
# start never retries it.
# --------------------------------------------------------------------------

def gate_hung_candidate_falls_back_ports_freed_not_retried():
    home = fresh_home()
    try:
        good = seed_version(home, "1.0.0", 1)
        bad = seed_version(home, "2.0.0", 2)
        set_baseline(home, good)
        set_pending(home, bad, predecessor=good)

        mode_map_path = os.path.join(home, "modes.json")
        with open(mode_map_path, "w") as f:
            json.dump({bad["manifest_sha256"]: "hang", good["manifest_sha256"]: "good"}, f)

        probe_port = sup._free_port()
        with scoped_env(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                         PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
                         PINELAB_FAKE_CHILD_MODE_MAP=mode_map_path):
            # Pin the ports used for the FIRST (hung) launch attempt so we
            # can assert the probe port is free again afterward; the
            # fallback launch gets fresh ports (it's a new child).
            sup_port = sup._free_port()
            t0 = time.monotonic()
            rc = sup.run(health_timeout_s=3, ports=(sup_port, probe_port))
            elapsed = time.monotonic() - t0

        state = sup.read_state(home)
        check("hung.falls_back_exit", rc == 0, "rc=%s" % rc)
        check("hung.elapsed_bounded_by_timeout", elapsed < 15, "elapsed=%.1fs" % elapsed)
        check("hung.rejected_has_bad",
              sup._is_rejected(state, bad["release_no"], bad["manifest_sha256"]),
              str(state["rejected"]))
        check("hung.active_is_last_good",
              state["active"] and state["active"]["version"] == "1.0.0", str(state["active"]))
        check("hung.pending_cleared", state["pending"] is None)
        check("hung.probe_port_freed", port_is_free(probe_port), "port=%s" % probe_port)

        # Not retried: staging the same (release_no, digest) again must be
        # refused outright, and a plain restart (no new pending) must not
        # reattempt it either - it just runs last_good again.
        staged_again = False
        try:
            sup.mark_pending(home, bad, predecessor=good)
            staged_again = True
        except ValueError:
            pass
        check("hung.not_retried_via_mark_pending", not staged_again)

        with scoped_env(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                         PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
                         PINELAB_FAKE_CHILD_MODE="good"):
            rc2 = sup.run(health_timeout_s=5)
        check("hung.restart_runs_last_good_only", rc2 == 0)
    finally:
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G4: a crashing candidate is detected fast (not a full timeout wait) and
# falls back.
# --------------------------------------------------------------------------

def gate_crash_falls_back_fast():
    home = fresh_home()
    try:
        good = seed_version(home, "1.0.0", 1)
        bad = seed_version(home, "3.0.0", 3)
        set_baseline(home, good)
        set_pending(home, bad, predecessor=good)
        mode_map_path = os.path.join(home, "modes.json")
        with open(mode_map_path, "w") as f:
            json.dump({bad["manifest_sha256"]: "crash", good["manifest_sha256"]: "good"}, f)

        with scoped_env(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                         PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
                         PINELAB_FAKE_CHILD_MODE_MAP=mode_map_path):
            t0 = time.monotonic()
            rc = sup.run(health_timeout_s=30)  # generous; a crash must not wait this long
            elapsed = time.monotonic() - t0

        state = sup.read_state(home)
        check("crash.falls_back_exit", rc == 0, "rc=%s" % rc)
        check("crash.detected_fast", elapsed < 10, "elapsed=%.1fs (timeout was 30s)" % elapsed)
        check("crash.rejected_has_bad",
              sup._is_rejected(state, bad["release_no"], bad["manifest_sha256"]))
        check("crash.active_is_fallback", state["active"]["version"] == "1.0.0")
    finally:
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G5: two simultaneous launches - exactly one supervisor runs.
# --------------------------------------------------------------------------

def gate_two_simultaneous_launches():
    home = fresh_home()
    try:
        cand = seed_version(home, "0.5.0", 1)
        set_baseline(home, cand)
        env = dict(os.environ)
        env["PINELAB_HOME"] = home
        env["PINELAB_TEST_LAUNCH_PREFIX"] = sys.executable
        env["PINELAB_NO_BROWSER"] = "1"
        env["PINELAB_TEST_SKIP_ONBOARDING"] = "1"
        env["PINELAB_FAKE_CHILD_MODE"] = "good"
        helper = (
            "import sys; sys.path.insert(0, %r); import pinelab_supervisor as sup; "
            "print('RC=%%d' %% sup.run(health_timeout_s=8))" % ROOT
        )
        p1 = subprocess.Popen([sys.executable, "-c", helper], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(1.0)  # let p1 win the mutex before p2 starts
        p2 = subprocess.Popen([sys.executable, "-c", helper], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        out1, _ = p1.communicate(timeout=20)
        out2, _ = p2.communicate(timeout=20)
        check("two_launches.first_ran", "RC=0" in out1 and "already running" not in out1, out1)
        check("two_launches.second_deferred", "already running" in out2, out2)
    finally:
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G6: supervisor killed right after the pointer write (activating, before
# any health commit) recovers to last_good with a consistent journal.
# --------------------------------------------------------------------------

def gate_killed_after_pointer_write_recovers():
    home = fresh_home()
    try:
        good = seed_version(home, "1.0.0", 1)
        bad = seed_version(home, "4.0.0", 4)
        set_baseline(home, good)
        set_pending(home, bad, predecessor=good)

        env = dict(os.environ)
        env["PINELAB_HOME"] = home
        env["PINELAB_TEST_LAUNCH_PREFIX"] = sys.executable
        env["PINELAB_NO_BROWSER"] = "1"
        env["PINELAB_TEST_SKIP_ONBOARDING"] = "1"
        env["PINELAB_FAKE_CHILD_MODE"] = "good"
        env["PINELAB_ABORT_AT"] = "activating_write"
        r = subprocess.run([sys.executable, "pinelab_supervisor.py"], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=20)
        check("killed_after_write.hard_exit", r.returncode == 9, "rc=%s" % r.returncode)

        mid_state = sup.read_state(home)
        check("killed_after_write.journal_shows_activating",
              mid_state["pending"] and mid_state["pending"]["state"] == "activating",
              str(mid_state["pending"]))

        env.pop("PINELAB_ABORT_AT")
        with scoped_env(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                         PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
                         PINELAB_FAKE_CHILD_MODE="good"):
            rc = sup.run(health_timeout_s=8)
        final_state = sup.read_state(home)
        check("killed_after_write.recovers_exit", rc == 0, "rc=%s" % rc)
        check("killed_after_write.active_is_last_good",
              final_state["active"]["version"] == "1.0.0", str(final_state["active"]))
        check("killed_after_write.pending_cleared", final_state["pending"] is None)
        check("killed_after_write.bad_release_rejected",
              sup._is_rejected(final_state, bad["release_no"], bad["manifest_sha256"]))
    finally:
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G7: a crash mid-write of the tmp file never corrupts state.json (os.replace
# atomicity) - proven by killing the FIRST-run install write itself.
# --------------------------------------------------------------------------

def gate_mid_write_tmp_never_corrupts():
    home = fresh_home()
    try:
        env = dict(os.environ)
        env["PINELAB_HOME"] = home
        env["PINELAB_TEST_LAUNCH_PREFIX"] = sys.executable
        env["PINELAB_NO_BROWSER"] = "1"
        env["PINELAB_TEST_SKIP_ONBOARDING"] = "1"
        env["PINELAB_FAKE_CHILD_MODE"] = "good"
        env["PINELAB_ABORT_AT"] = "mid_write_tmp"
        r = subprocess.run([sys.executable, "pinelab_supervisor.py"], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=20)
        check("mid_write.hard_exit", r.returncode == 9, "rc=%s" % r.returncode)

        state_path = sup._state_path(home)
        check("mid_write.no_half_written_state", not os.path.exists(state_path),
              "state.json should not exist yet (crash was before os.replace)")
        leftover_tmp = [n for n in os.listdir(sup.app_dir(home)) if ".tmp-" in n] \
            if os.path.isdir(sup.app_dir(home)) else []
        check("mid_write.orphan_tmp_left_behind_not_live_file", len(leftover_tmp) >= 1,
              str(leftover_tmp))

        env.pop("PINELAB_ABORT_AT")
        with scoped_env(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                         PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
                         PINELAB_FAKE_CHILD_MODE="good"):
            rc = sup.run(source_exe=FAKE_CHILD, version="9.9.9", health_timeout_s=8)
        check("mid_write.normal_rerun_still_works", rc == 0, "rc=%s" % rc)
    finally:
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G8: a pending release at or below the replay floor is dropped WITHOUT
# ever being attempted, even if someone bypasses mark_pending() and writes
# it into the journal directly (defense-in-depth #2 in run()).
# --------------------------------------------------------------------------

def gate_stale_pending_dropped_without_attempt():
    home = fresh_home()
    try:
        good = seed_version(home, "5.0.0", 5)
        set_baseline(home, good)
        old = seed_version(home, "3.0.0", 3)  # release_no 3 <= floor 5
        set_pending(home, old, predecessor=good)

        with scoped_env(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                         PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
                         PINELAB_FAKE_CHILD_MODE="good"):
            rc = sup.run(health_timeout_s=8)
        state = sup.read_state(home)
        check("stale_pending.exit", rc == 0, "rc=%s" % rc)
        check("stale_pending.active_never_became_old",
              state["active"]["version"] == "5.0.0", str(state["active"]))
        check("stale_pending.old_recorded_rejected",
              sup._is_rejected(state, old["release_no"], old["manifest_sha256"]))
        check("stale_pending.pending_cleared", state["pending"] is None)
    finally:
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G9: onboarding is mandatory and runs before any child launch (finding 6).
# pinelab_onboarding.py now exists in this tree (landed on another
# builder's branch) - the "missing module" branch is simulated by forcing
# the import to fail via sys.modules, exactly as Python itself does for a
# genuinely absent module (sys.modules[name] = None -> ImportError), rather
# than relying on the module's real absence (which is no longer true).
# --------------------------------------------------------------------------

def gate_missing_onboarding_module_blocks_start():
    home = fresh_home()
    real_mod = sys.modules.pop("pinelab_onboarding", None)
    sys.modules["pinelab_onboarding"] = None
    try:
        cand = seed_version(home, "0.9.0", 1)
        set_baseline(home, cand)
        with scoped_env(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                         PINELAB_NO_BROWSER="1", PINELAB_FAKE_CHILD_MODE="good",
                         PINELAB_TEST_SKIP_ONBOARDING=None):
            rc = sup.run(health_timeout_s=5)
        state = sup.read_state(home)
        check("onboarding.missing_module_blocks_start", rc == 1, "rc=%s" % rc)
        check("onboarding.journal_untouched_no_child_ever_tried",
              state["active"] == cand and state["rejected"] == [], str(state))
    finally:
        del sys.modules["pinelab_onboarding"]
        if real_mod is not None:
            sys.modules["pinelab_onboarding"] = real_mod
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G10: a present onboarding module that itself declines (ensure() ->
# False, or raises) also blocks the start - "never skip" applies to both
# "missing" and "refused". Runs in a SEPARATE PROCESS (its own sys.path,
# its own sys.modules) so stubbing out the real pinelab_onboarding.py here
# can never leak into any other gate in this file.
# --------------------------------------------------------------------------

def gate_onboarding_refusal_blocks_start():
    home = fresh_home()
    fake_mod_dir = tempfile.mkdtemp(prefix="pinelab-onboarding-fake-")
    try:
        cand = seed_version(home, "0.9.0", 1)
        set_baseline(home, cand)
        with open(os.path.join(fake_mod_dir, "pinelab_onboarding.py"), "w") as f:
            f.write("def ensure(home):\n    return False\n")
        env = dict(os.environ)
        env["PINELAB_HOME"] = home
        env["PINELAB_TEST_LAUNCH_PREFIX"] = sys.executable
        env["PINELAB_NO_BROWSER"] = "1"
        env["PINELAB_FAKE_CHILD_MODE"] = "good"
        env.pop("PINELAB_TEST_SKIP_ONBOARDING", None)
        env.pop("PYTHONPATH", None)
        # ROOT first, fake_mod_dir LAST insert(0, ...) - so fake_mod_dir ends
        # up at sys.path[0], ahead of ROOT's real pinelab_onboarding.py.
        helper = ("import sys; sys.path.insert(0, %r); sys.path.insert(0, %r); "
                  "import pinelab_supervisor as sup; "
                  "print('RC=%%d' %% sup.run(health_timeout_s=5))" % (ROOT, fake_mod_dir))
        r = subprocess.run([sys.executable, "-c", helper], env=env,
                            capture_output=True, text=True, timeout=20)
        check("onboarding.refusal_blocks_start", "RC=1" in r.stdout, r.stdout + r.stderr)
        check("onboarding.child_never_launched", "committed" not in r.stdout, r.stdout)
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(fake_mod_dir, ignore_errors=True)


# --------------------------------------------------------------------------
# G11: a commit is journaled durably BEFORE the health handler's on_commit
# callback is allowed to report success - if the callback itself fails
# (simulating a disk/journal write failure), the receipt is NEVER treated
# as committed (finding 5).
# --------------------------------------------------------------------------

def gate_commit_callback_failure_never_acks():
    calls = []

    class _FakeJob(object):
        def poll(self):
            return None

    def failing_commit():
        calls.append(1)
        raise OSError("simulated journal write failure")

    port = sup._free_port()
    import threading as _threading

    def fire():
        time.sleep(0.2)
        import urllib.request
        body = json.dumps({"nonce": "n", "manifest_sha256": "d"}).encode()
        req = urllib.request.Request("http://127.0.0.1:%d/health" % port, data=body,
                                       headers={"Content-Type": "application/json"}, method="POST")
        try:
            urllib.request.urlopen(req, timeout=5).read()
        except Exception:
            pass

    t = _threading.Thread(target=fire)
    t.start()
    committed = sup.wait_for_health(port, "n", "d", _FakeJob(), timeout_s=2,
                                      on_commit=failing_commit)
    t.join()
    check("commit_callback.failure_never_returns_true", committed is False)
    check("commit_callback.was_actually_invoked", len(calls) == 1)


# --------------------------------------------------------------------------
# G12: codex round-2 finding 2 repro (fix-review-1a.txt) - a durable-write
# failure INSIDE _commit_candidate must never mutate active/last_good/
# max_accepted_release/pending in memory. Before the fix, the old
# _commit_candidate mutated `state` directly and only THEN called
# write_state_atomic(); a raised OSError left the mutation in place with no
# write on disk, so the in-memory predecessor was lost even though nothing
# was ever durably committed.
# --------------------------------------------------------------------------

def gate_failed_commit_write_preserves_predecessor():
    home = fresh_home()
    try:
        old = {"version": "1", "release_no": 1, "manifest_sha256": "old",
               "channel": "test", "arch": "win_amd64", "bootstrap": True}
        new = {"version": "2", "release_no": 2, "manifest_sha256": "new",
               "channel": "test", "arch": "win_amd64"}
        state = {"active": dict(old), "last_good": dict(old),
                  "pending": {"version": "2", "release_no": 2, "manifest_sha256": "new"},
                  "max_accepted_release": 1, "rejected": []}

        real_write = sup.write_state_atomic

        def failing_write(h, s):
            raise OSError("simulated disk failure")

        sup.write_state_atomic = failing_write
        raised = False
        try:
            sup._commit_candidate(home, state, new)
        except OSError:
            raised = True
        finally:
            sup.write_state_atomic = real_write

        check("failed_commit.write_failure_propagated", raised)
        check("failed_commit.active_unchanged", state["active"]["version"] == "1",
              str(state["active"]))
        check("failed_commit.last_good_unchanged", state["last_good"]["version"] == "1",
              str(state["last_good"]))
        check("failed_commit.floor_unchanged", state["max_accepted_release"] == 1)
        check("failed_commit.pending_unchanged",
              state["pending"] is not None and state["pending"]["release_no"] == 2,
              str(state["pending"]))
    finally:
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G13: codex round-2 finding 5 repro - a journal file that exists but was
# never fully initialized (no "active" key - never produced by this
# module's own write_state_atomic) must raise CorruptJournalError, NEVER be
# treated as "no journal at all" and silently re-bootstrap-trust whatever
# bytes already sit at the versioned exe path.
# --------------------------------------------------------------------------

def gate_malformed_existing_journal_never_bootstraps():
    home = fresh_home()
    try:
        os.makedirs(sup.app_dir(home), exist_ok=True)
        with open(sup._state_path(home), "w", encoding="utf-8") as f:
            f.write("{}")  # valid JSON, but missing "active" entirely
        raised = False
        try:
            sup.read_state(home)
        except sup.CorruptJournalError:
            raised = True
        check("malformed_journal.raises_not_bootstraps", raised)

        with scoped_env(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                         PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
                         PINELAB_FAKE_CHILD_MODE="good"):
            rc = sup.run(health_timeout_s=5)
        check("malformed_journal.run_goes_to_recovery_not_bootstrap", rc == 1, "rc=%s" % rc)
    finally:
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G14: codex round-2 finding 5 (second half) repro - a genuinely fresh
# install (no journal file at all) must NOT trust a pre-existing file that
# happens to already sit at the exact versioned destination path; it must
# always overwrite from the verified source bytes.
# --------------------------------------------------------------------------

def gate_fresh_install_overwrites_preexisting_destination():
    home = fresh_home()
    try:
        poisoned = sup.versioned_exe_path(home, sup.pinelab_build.RELEASE_NO)
        os.makedirs(os.path.dirname(poisoned), exist_ok=True)
        with open(poisoned, "wb") as f:
            f.write(b"PLANTED-NOT-THE-REAL-BUILD")
        real_digest = sup._sha256_file(FAKE_CHILD)

        with scoped_env(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                         PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
                         PINELAB_FAKE_CHILD_MODE="good"):
            rc = sup.run(source_exe=FAKE_CHILD, version="9.9.9", health_timeout_s=8)
        state = sup.read_state(home)
        check("fresh_install.exit_zero", rc == 0, "rc=%s" % rc)
        check("fresh_install.overwrote_planted_file",
              sup._sha256_file(poisoned) == real_digest)
        check("fresh_install.active_matches_real_bytes",
              state["active"]["manifest_sha256"] == real_digest, str(state["active"]))
    finally:
        shutil.rmtree(home, ignore_errors=True)


# --------------------------------------------------------------------------
# G15-G18 (RELEASE 5): rollback pointer + logs. A commit keeps the previous
# good release as previous_good (exe still on disk); a release that commits
# once but fails a LATER start falls back to it; exes beyond the fallback are
# pruned; the app child's output and the supervisor's log reach <home>/logs.
# --------------------------------------------------------------------------

def _run_good(home, mode_map=None, **kw):
    env = dict(PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
               PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
               PINELAB_FAKE_CHILD_MODE="good", PINELAB_FAKE_CHILD_MODE_MAP=None)
    if mode_map:
        path = os.path.join(home, "modes.json")
        with open(path, "w") as f:
            json.dump(mode_map, f)
        env["PINELAB_FAKE_CHILD_MODE_MAP"] = path
    with scoped_env(**env):
        return sup.run(**kw)


def _wait_for_text(path, text, timeout_s=5.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with open(path, "r", encoding="utf-8") as f:
                if text in f.read():
                    return True
        except OSError:
            pass
        time.sleep(0.1)
    return False


def gate_commit_keeps_previous_good_fallback():
    home = fresh_home()
    try:
        r1 = seed_version(home, "1.0.0", 1)
        r2 = seed_version(home, "2.0.0", 2)
        set_baseline(home, r1)
        set_pending(home, r2, predecessor=r1)
        rc = _run_good(home, health_timeout_s=10)
        state = sup.read_state(home)
        check("prev_good.commit_exit", rc == 0, "rc=%s" % rc)
        check("prev_good.active_and_last_good_are_new",
              state["active"]["release_no"] == 2 and state["last_good"]["release_no"] == 2,
              str((state["active"], state["last_good"])))
        check("prev_good.previous_good_is_old_release",
              (state.get("previous_good") or {}).get("release_no") == 1,
              str(state.get("previous_good")))
        check("prev_good.fallback_exe_kept_on_disk",
              os.path.exists(sup.versioned_exe_path(home, 1)))
        check("prev_good.child_output_in_app_log",
              _wait_for_text(os.path.join(home, "logs", "app.log"), "child: health status=200"))
    finally:
        shutil.rmtree(home, ignore_errors=True)


def gate_later_start_failure_falls_back_to_previous():
    home = fresh_home()
    try:
        r1 = seed_version(home, "1.0.0", 1)
        r2 = seed_version(home, "2.0.0", 2)
        set_baseline(home, r1)
        set_pending(home, r2, predecessor=r1)
        rc1 = _run_good(home, health_timeout_s=10)          # r2 passes once
        check("later_fail.first_start_commits_r2", rc1 == 0 and
              sup.read_state(home)["active"]["release_no"] == 2)
        # ...then breaks on the NEXT start: last_good == active == r2, so
        # only previous_good (r1) can save this start.
        rc2 = _run_good(home, mode_map={r2["manifest_sha256"]: "crash",
                                         r1["manifest_sha256"]: "good"}, health_timeout_s=10)
        state = sup.read_state(home)
        check("later_fail.falls_back_exit", rc2 == 0, "rc=%s" % rc2)
        check("later_fail.active_is_previous_release", state["active"]["release_no"] == 1,
              str(state["active"]))
        check("later_fail.broken_release_rejected",
              sup._is_rejected(state, 2, r2["manifest_sha256"]), str(state["rejected"]))
        check("later_fail.no_rejected_fallback_kept",
              state.get("previous_good") is None, str(state.get("previous_good")))
    finally:
        shutil.rmtree(home, ignore_errors=True)


def gate_old_exes_beyond_fallback_pruned():
    home = fresh_home()
    try:
        r1 = seed_version(home, "1.0.0", 1)
        r2 = seed_version(home, "2.0.0", 2)
        stage0 = sup.stage0_exe_path(home)
        shutil.copy2(FAKE_CHILD, stage0)
        set_baseline(home, r1)
        set_pending(home, r2, predecessor=r1)
        _run_good(home, health_timeout_s=10)
        check("prune.r1_kept_while_fallback", os.path.exists(sup.versioned_exe_path(home, 1)))
        # Installed + journaled together, like promote_staged() does.
        r3 = seed_version(home, "3.0.0", 3)
        set_pending(home, r3, predecessor=r2)
        rc = _run_good(home, health_timeout_s=10)
        state = sup.read_state(home)
        check("prune.commit_r3", rc == 0 and state["active"]["release_no"] == 3, str(state["active"]))
        check("prune.previous_good_is_r2", (state.get("previous_good") or {}).get("release_no") == 2)
        check("prune.r1_pruned", not os.path.exists(sup.versioned_exe_path(home, 1)))
        check("prune.r2_fallback_kept", os.path.exists(sup.versioned_exe_path(home, 2)))
        check("prune.r3_active_kept", os.path.exists(sup.versioned_exe_path(home, 3)))
        check("prune.stage0_untouched", os.path.exists(stage0))
    finally:
        shutil.rmtree(home, ignore_errors=True)


def gate_supervisor_log_survives_hard_kill_and_rotates():
    home = fresh_home()
    try:
        good = seed_version(home, "1.0.0", 1)
        bad = seed_version(home, "4.0.0", 4)
        set_baseline(home, good)
        set_pending(home, bad, predecessor=good)
        env = dict(os.environ, PINELAB_HOME=home, PINELAB_TEST_LAUNCH_PREFIX=sys.executable,
                   PINELAB_NO_BROWSER="1", PINELAB_TEST_SKIP_ONBOARDING="1",
                   PINELAB_ABORT_AT="activating_write")
        r = subprocess.run([sys.executable, "pinelab_supervisor.py"], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=20)
        log = os.path.join(home, "logs", "supervisor.log")
        check("suplog.hard_exit", r.returncode == 9, "rc=%s" % r.returncode)
        check("suplog.start_line_on_disk_after_hard_kill", _wait_for_text(log, "[supervisor] start", 1))

        # The tee writes through to the file without any explicit flush call.
        class _Sink(object):
            def write(self, s):
                return len(s)

            def flush(self):
                pass
        tee = sup._Tee(_Sink(), home)
        tee.write("tee-line pl_0123abcd_SECRETSECRET\n")
        with open(log, "r", encoding="utf-8") as f:
            text = f.read()
        tee.file.close()
        check("suplog.tee_written_before_flush", "tee-line" in text)
        check("suplog.tee_redacts_key", "SECRETSECRET" not in text)

        # Size rotation: one old generation kept, fresh file continues.
        old_max = sup.LOG_MAX_BYTES
        sup.LOG_MAX_BYTES = 100
        try:
            for i in range(30):
                sup.append_log(home, "rot.log", "line %02d xxxxxxxxxx" % i)
        finally:
            sup.LOG_MAX_BYTES = old_max
        rot = os.path.join(home, "logs", "rot.log")
        check("rotate.has_one_old_generation", os.path.exists(rot + ".1"))
        check("rotate.current_is_small", os.path.getsize(rot) <= 200, str(os.path.getsize(rot)))
        with open(rot, encoding="utf-8") as f:
            check("rotate.newest_line_in_current", "line 29" in f.read())
    finally:
        shutil.rmtree(home, ignore_errors=True)


GATES = [
    gate_commit_keeps_previous_good_fallback,
    gate_later_start_failure_falls_back_to_previous,
    gate_old_exes_beyond_fallback_pruned,
    gate_supervisor_log_survives_hard_kill_and_rotates,
    gate_good_commit,
    gate_bad_nonce_refused_and_no_fallback,
    gate_hung_candidate_falls_back_ports_freed_not_retried,
    gate_crash_falls_back_fast,
    gate_two_simultaneous_launches,
    gate_killed_after_pointer_write_recovers,
    gate_mid_write_tmp_never_corrupts,
    gate_stale_pending_dropped_without_attempt,
    gate_missing_onboarding_module_blocks_start,
    gate_onboarding_refusal_blocks_start,
    gate_commit_callback_failure_never_acks,
    gate_failed_commit_write_preserves_predecessor,
    gate_malformed_existing_journal_never_bootstraps,
    gate_fresh_install_overwrites_preexisting_destination,
]


def main():
    for gate in GATES:
        print("=== %s ===" % gate.__name__)
        try:
            gate()
        except Exception as exc:
            FAILURES.append(gate.__name__ + " (exception)")
            print("[FAIL] %s raised %r" % (gate.__name__, exc))
    if FAILURES:
        print("FAILED: %s" % ", ".join(FAILURES))
        return 1
    print("ALL GATES PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
