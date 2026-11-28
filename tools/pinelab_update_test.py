#!/usr/bin/env python
"""Gates for pinelab_update.py's Supabase-backed update pipeline (R4.1-R4.7,
R5.1-R5.7): person-key DPAPI sealing with no plaintext fallback, no key ->
paused but the app keeps running, 401/403/5xx from the function -> paused,
no key/hwid ever reaches fetch_signed(), and the verify_and_stage refusals
(replay floor, wrong channel/arch, tampered exe, size mismatch, bad sig).

pinelab_http.py (the real module, not a stub) already proves its own
redirect/host/path/no-auth-header guarantees in tools/pinelab_http_test.py
(10/10) - this file does not re-prove those. It proves pinelab_update.py's
OWN logic by monkeypatching pinelab_http.api/fetch_signed/machine_hwid,
which pinelab_update.py imported as `http` (same module object, so patching
attributes on `pinelab_http` is visible through that name too).

Usage: python tools/pinelab_update_test.py
"""
import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pinelab_http  # noqa: E402 - the real module, committed on master
import pinelab_onboarding as onboarding  # noqa: E402 - the one identity store
import pinelab_runtime  # noqa: E402
import pinelab_supervisor as sup  # noqa: E402
import pinelab_update as upd  # noqa: E402

# Uses the REAL pinelab_runtime.current_schema_version (a fresh test home has
# no ledger -> schema 0), so manifests below declare the real range 0..1.


def _seed_identity(home, key, person_id="person-1", name="gate-tester"):
    """pinelab_update.py owns no identity storage of its own any more - it
    reads the ONE DPAPI-sealed store pinelab_onboarding.py (and
    pinelab_sync.py) also use (R4.6). Gates below seed/corrupt that store
    directly instead of a since-removed pinelab_update.save_person_key()."""
    onboarding._save_identity(Path(home), key, person_id, name)

FAILURES = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print("[%s] %s %s" % (status, name, detail))
    if not cond:
        FAILURES.append(name)
    return cond


class patched(object):
    """Monkeypatches attributes on the pinelab_http module for the
    duration of the block, restoring the originals on the way out.
    pinelab_update.py did `import pinelab_http as http`, so this is visible
    to it immediately - same module object, no reload needed."""
    def __init__(self, **kv):
        self.kv = kv
        self.prev = {}

    def __enter__(self):
        for k, v in self.kv.items():
            self.prev[k] = getattr(pinelab_http, k)
            setattr(pinelab_http, k, v)
        return self

    def __exit__(self, *exc):
        for k, v in self.prev.items():
            setattr(pinelab_http, k, v)


def _signed_manifest_and_exe(tmpdir, priv, **overrides):
    exe_path = os.path.join(tmpdir, "exe-%s.bin" % os.urandom(4).hex())
    content = os.urandom(256)
    with open(exe_path, "wb") as f:
        f.write(content)
    manifest = {
        "product": "PineLab", "channel": "test", "arch": "win_amd64",
        "release_no": 10, "version": "1.2.0",
        "exe_sha256": hashlib.sha256(content).hexdigest(), "exe_size": len(content),
        "min_schema": 0, "max_schema": 1,
    }
    manifest.update(overrides)
    sig_hex = priv.sign(sup.canonical_manifest_bytes(manifest)).hex()
    return manifest, sig_hex, exe_path


def gate_person_key_reads_the_shared_identity_store():
    """DPAPI mechanics themselves (CryptProtectData roundtrip, no plaintext
    fallback) are proven once, generically, by
    tools/test_secrets_no_plaintext.py against pinelab_runtime.write_secret/
    read_secret. This proves pinelab_update.load_person_key() wires through
    to that ONE store correctly (finding 4's single-identity-store fix)."""
    if os.name != "nt":
        print("[SKIP] person_key_identity_store (not Windows)")
        return
    home = tempfile.mkdtemp(prefix="pinelab-personkey-")
    try:
        check("personkey.no_identity_returns_none", upd.load_person_key(home) is None)

        _seed_identity(home, "pl_abcd1234_" + "s" * 43)
        sealed_path = Path(home) / "secrets" / "identity.dpapi"
        raw = sealed_path.read_bytes()
        check("personkey.not_plaintext_on_disk", b"pl_abcd1234" not in raw)
        check("personkey.roundtrip", upd.load_person_key(home) == "pl_abcd1234_" + "s" * 43)

        corrupt = bytearray(raw)
        corrupt[-1] ^= 0xFF
        sealed_path.write_bytes(bytes(corrupt))
        check("personkey.corrupted_blob_never_decrypts_to_plaintext",
              upd.load_person_key(home) is None)

        sealed_path.unlink()
        check("personkey.missing_file_returns_none", upd.load_person_key(home) is None)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def gate_no_key_pauses_updates_app_keeps_working():
    home = tempfile.mkdtemp(prefix="pinelab-nokey-")
    try:
        result = upd.check_for_update(home)
        check("no_key.paused", result["paused"] is True)
        check("no_key.no_exception_raised", "reason" in result)
    finally:
        shutil.rmtree(home, ignore_errors=True)


def gate_function_error_statuses_pause_without_raising():
    home = tempfile.mkdtemp(prefix="pinelab-errstatus-")
    try:
        _seed_identity(home, "pl_test_key")
        for code in (401, 403, 500, 503):
            def fake_api(route, method="GET", body=None, *, key, hwid, timeout=30, _c=code):
                return _c, {"error": "simulated"}

            with patched(api=fake_api):
                result = upd.check_for_update(home)
            check("error_status.%s_pauses" % code, result["paused"] is True, str(result))
    finally:
        shutil.rmtree(home, ignore_errors=True)


def gate_good_flow_stages_and_fetch_signed_gets_no_key():
    home = tempfile.mkdtemp(prefix="pinelab-goodflow-")
    tmpdir = tempfile.mkdtemp(prefix="pinelab-goodflow-src-")
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization

        priv = Ed25519PrivateKey.generate()
        pub_hex = priv.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
        # finding 6: the ENABLING flag is pinelab_build.ALLOW_TEST_KEY (a
        # build-time constant, not an env var) - this repo's committed dev
        # default is already True, so only the override VALUE needs to be
        # injected via the environment for this ephemeral per-run keypair.
        os.environ["PINELAB_TEST_PUBKEY_OVERRIDE"] = pub_hex
        import importlib
        importlib.reload(sup)

        manifest, sig_hex, exe_path = _signed_manifest_and_exe(tmpdir, priv, release_no=1)
        with open(exe_path, "rb") as f:
            exe_bytes = f.read()
        manifest_bytes = sup.canonical_manifest_bytes(manifest)
        sig_bytes = priv.sign(manifest_bytes)
        _seed_identity(home, "pl_test_key")

        seen = {}

        def fake_api(route, method="GET", body=None, *, key, hwid, timeout=30):
            seen["last_route"] = route
            seen.setdefault("keys_seen", []).append(key)
            if route.startswith("release/latest"):
                return 200, {"release_no": 1,
                              "manifest_b64": base64.b64encode(manifest_bytes).decode(),
                              "sig_b64": base64.b64encode(sig_bytes).decode()}
            if route.startswith("release/url"):
                return 200, {"url": "https://example.invalid/storage/v1/"
                                     "object/sign/releases/test/1/PineLab-1.2.0.exe?token=x"}
            return 404, {}

        def fake_fetch_signed(url, timeout=120, *args, **kwargs):
            seen["fetch_signed_args"] = args
            seen["fetch_signed_kwargs"] = kwargs
            seen["fetch_signed_url"] = url
            return exe_bytes

        with patched(api=fake_api, fetch_signed=fake_fetch_signed,
                     machine_hwid=lambda: "a" * 64):
            result = upd.check_for_update(home, channel="test", arch="win_amd64")

        check("good_flow.staged", result["staged"] is not None, str(result))
        check("good_flow.version", result.get("staged", {}).get("version") == "1.2.0")
        check("good_flow.fetch_signed_got_no_key_or_hwid_kwargs",
              not seen["fetch_signed_kwargs"], str(seen["fetch_signed_kwargs"]))
        check("good_flow.fetch_signed_got_no_extra_positional_args",
              not seen["fetch_signed_args"], str(seen["fetch_signed_args"]))

        # SINGLE JOURNAL WRITER (finding 4): stage_release() must never
        # touch state.json itself - only app/staging/<release_no>/.
        state = sup.read_state(home)
        check("good_flow.never_wrote_state_json_pending", state["pending"] is None, str(state))
        sdir = sup.staging_dir(home, 1)
        check("good_flow.staged_json_written",
              os.path.exists(os.path.join(sdir, "staged.json")))
        check("good_flow.staged_exe_written",
              os.path.exists(os.path.join(sdir, "PineLab-1.2.0.exe")))

        # The supervisor's own promote_staged() must independently accept
        # what the updater staged, by re-verifying from scratch. channel/
        # arch are passed explicitly (finding 6: promote_staged's defaults
        # are pinelab_build.CHANNEL - a build-time constant - never an
        # environment variable), matching the channel/arch check_for_update
        # above was called with.
        sup_state = sup.read_state(home)
        sup.promote_staged(home, sup_state, channel="test", arch="win_amd64")
        promoted = sup.read_state(home)
        check("good_flow.supervisor_promotes_it",
              promoted["pending"] is not None and promoted["pending"]["version"] == "1.2.0",
              str(promoted))
    finally:
        os.environ.pop("PINELAB_TEST_PUBKEY_OVERRIDE", None)
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(tmpdir, ignore_errors=True)


def _stage(home, manifest, sig_bytes, exe_path, channel, arch):
    """Test helper mirroring the real check_for_update() plumbing: reads the
    exe bytes and the manifest bytes, and calls stage_release() exactly
    like the real caller does."""
    with open(exe_path, "rb") as f:
        exe_bytes = f.read()
    manifest_bytes = sup.canonical_manifest_bytes(manifest)
    return upd.stage_release(home, manifest_bytes, sig_bytes, exe_bytes, channel, arch)


def gate_stage_release_refusals():
    import importlib
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization

    priv = Ed25519PrivateKey.generate()
    pub_hex = priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    os.environ["PINELAB_TEST_PUBKEY_OVERRIDE"] = pub_hex
    importlib.reload(sup)

    def sig_of(manifest):
        return priv.sign(sup.canonical_manifest_bytes(manifest))

    home = tempfile.mkdtemp(prefix="pinelab-stage-")
    tmpdir = tempfile.mkdtemp(prefix="pinelab-stage-src-")
    try:
        manifest, sig_hex, exe_path = _signed_manifest_and_exe(tmpdir, priv)
        staged = _stage(home, manifest, sig_of(manifest), exe_path, "test", "win_amd64")
        check("stage.good_release_stages", staged["version"] == "1.2.0")
        # Finding 4: stage_release() must NEVER write state.json.
        state = sup.read_state(home)
        check("stage.never_writes_state_json", state["pending"] is None, str(state))
        check("stage.staged_json_on_disk",
              os.path.exists(os.path.join(sup.staging_dir(home, manifest["release_no"]),
                                           "staged.json")))

        state["max_accepted_release"] = 10
        sup.write_state_atomic(home, state)
        replay_refused = False
        try:
            _stage(home, manifest, sig_of(manifest), exe_path, "test", "win_amd64")
        except upd.UpdateError:
            replay_refused = True
        check("stage.old_release_no_refused", replay_refused)

        m2, s2hex, e2 = _signed_manifest_and_exe(tmpdir, priv, release_no=11)
        wrong_channel = False
        try:
            _stage(home, m2, sig_of(m2), e2, "prod", "win_amd64")
        except upd.UpdateError as exc:
            wrong_channel = "channel" in str(exc)
        check("stage.wrong_channel_refused", wrong_channel)

        wrong_arch = False
        try:
            _stage(home, m2, sig_of(m2), e2, "test", "arm64")
        except upd.UpdateError as exc:
            wrong_arch = "arch" in str(exc)
        check("stage.wrong_arch_refused", wrong_arch)

        with open(e2, "r+b") as f:
            first = f.read(1)
            f.seek(0)
            f.write(bytes([first[0] ^ 0xFF]))
        tampered = False
        try:
            _stage(home, m2, sig_of(m2), e2, "test", "win_amd64")
        except upd.UpdateError as exc:
            tampered = "sha256" in str(exc) or "tampered" in str(exc)
        check("stage.tampered_exe_refused", tampered)

        m3, s3hex, e3 = _signed_manifest_and_exe(tmpdir, priv, release_no=12, exe_size=999999)
        size_mismatch = False
        try:
            _stage(home, m3, sig_of(m3), e3, "test", "win_amd64")
        except upd.UpdateError as exc:
            size_mismatch = "size" in str(exc)
        check("stage.size_mismatch_refused", size_mismatch)

        m4, s4hex, e4 = _signed_manifest_and_exe(tmpdir, priv, release_no=13)
        bad_sig_refused = False
        try:
            _stage(home, m4, bytes(64), e4, "test", "win_amd64")
        except upd.UpdateError:
            bad_sig_refused = True
        check("stage.bad_signature_refused", bad_sig_refused)

        m5, s5hex, e5 = _signed_manifest_and_exe(tmpdir, priv, release_no=14,
                                                    version="../../evil")
        traversal_refused = False
        try:
            _stage(home, m5, sig_of(m5), e5, "test", "win_amd64")
        except upd.UpdateError as exc:
            traversal_refused = "version" in str(exc)
        check("stage.path_traversal_version_refused", traversal_refused)
        check("stage.no_file_escaped_staging",
              not os.path.exists(os.path.join(sup.app_dir(home), "evil")))

        # R binding #4: a manifest with missing/malformed/inverted schema
        # bounds is refused by pinelab_update.py itself, not only by
        # pinelab_supervisor's fail-closed _schema_compat_ok at promotion.
        m6, s6hex, e6 = _signed_manifest_and_exe(tmpdir, priv, release_no=15,
                                                    min_schema="not-an-int")
        bad_min_schema = False
        try:
            _stage(home, m6, sig_of(m6), e6, "test", "win_amd64")
        except upd.UpdateError as exc:
            bad_min_schema = "schema" in str(exc)
        check("stage.non_int_min_schema_refused", bad_min_schema)

        m7, s7hex, e7 = _signed_manifest_and_exe(tmpdir, priv, release_no=16,
                                                    min_schema=5, max_schema=1)
        inverted_schema = False
        try:
            _stage(home, m7, sig_of(m7), e7, "test", "win_amd64")
        except upd.UpdateError as exc:
            inverted_schema = "schema" in str(exc)
        check("stage.inverted_schema_bounds_refused", inverted_schema)
    finally:
        os.environ.pop("PINELAB_TEST_PUBKEY_OVERRIDE", None)
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(tmpdir, ignore_errors=True)


def gate_every_check_logged_activity_on_change_or_error():
    """RELEASE 5: every check appends one update.log line (current, server
    latest, outcome) - never the key; an update_check activity event is
    written only when the outcome changes or on error."""
    import sqlite3
    home = tempfile.mkdtemp(prefix="pinelab-updlog-")
    key = "pl_deadbeef_" + "Kq7" * 14
    try:
        sqlite3.connect(os.path.join(home, "pine-lab.db")).close()   # a real ledger file
        log = os.path.join(home, "logs", "update.log")
        upd.check_for_update(home)                                   # 1 paused-no-identity
        _seed_identity(home, key)
        st = sup.read_state(home)
        st["max_accepted_release"] = 5
        sup.write_state_atomic(home, st)
        latest = {"release_no": 3, "manifest_b64": base64.b64encode(
            json.dumps({"release_no": 3}).encode()).decode(), "sig_b64": ""}

        def api_ok(route, method="GET", body=None, *, key, hwid, timeout=30):
            return (200, latest) if route.startswith("release/latest") else (404, {})

        def api_500(route, method="GET", body=None, *, key, hwid, timeout=30):
            return 500, {}

        with patched(api=api_ok, machine_hwid=lambda: "a" * 64):
            upd.check_for_update(home)                               # 2 up_to_date (changed)
            upd.check_for_update(home)                               # 3 up_to_date (same: no event)
        with patched(api=api_500, machine_hwid=lambda: "a" * 64):
            upd.check_for_update(home)                               # 4 http_error
            upd.check_for_update(home)                               # 5 http_error (error: event)

        latest9 = dict(latest, release_no=9, manifest_b64=base64.b64encode(
            json.dumps({"release_no": 9}).encode()).decode())

        def api_new(route, method="GET", body=None, *, key, hwid, timeout=30):
            if route.startswith("release/latest"):
                return 200, latest9
            return 200, {"url": "https://x.supabase.co/storage/v1/object/sign/r/9.exe?token=SIGNEDTOK"}

        def bad_stage(*a, **k):
            raise upd.UpdateError("sha256 mismatch - tampered exe")

        real_stage = upd.stage_release
        upd.stage_release = bad_stage
        try:
            with patched(api=api_new, fetch_signed=lambda url, timeout=120: b"x",
                         machine_hwid=lambda: "a" * 64):
                res = upd.check_for_update(home)                     # 6 sha_mismatch
        finally:
            upd.stage_release = real_stage
        check("updlog.sha_mismatch_outcome", res["outcome"] == "sha_mismatch", str(res))

        with open(log, encoding="utf-8") as f:
            lines = f.read().splitlines()
        outcomes = [l.split("outcome=")[1].split(" reason=")[0] for l in lines]
        check("updlog.one_line_per_check", len(lines) == 6, str(lines))
        check("updlog.outcomes", outcomes == ["paused-no-identity", "up_to_date", "up_to_date",
                                                "http_error", "http_error", "sha_mismatch"],
              str(outcomes))
        check("updlog.fields_present", all("current=r" in l and " latest=" in l for l in lines))
        check("updlog.server_latest_recorded", "latest=r3" in lines[1] and "latest=r9" in lines[5])
        check("updlog.never_the_key", not any(key in l or "deadbeef" in l for l in lines))
        check("updlog.never_signed_url_token", not any("SIGNEDTOK" in l for l in lines))

        con = sqlite3.connect(os.path.join(home, "pine-lab.db"))
        rows = [json.loads(r[0]) for r in con.execute(
            "SELECT payload_json FROM activity WHERE kind='update_check' ORDER BY ts")]
        con.close()
        got = [r["outcome"] for r in rows]
        check("updlog.activity_on_change_or_error_only",
              got == ["paused-no-identity", "up_to_date", "http_error", "http_error",
                      "sha_mismatch"], str(got))
        check("updlog.activity_never_the_key", key not in json.dumps(rows))
    finally:
        shutil.rmtree(home, ignore_errors=True)


GATES = [
    gate_every_check_logged_activity_on_change_or_error,
    gate_person_key_reads_the_shared_identity_store,
    gate_no_key_pauses_updates_app_keeps_working,
    gate_function_error_statuses_pause_without_raising,
    gate_good_flow_stages_and_fetch_signed_gets_no_key,
    gate_stage_release_refusals,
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
