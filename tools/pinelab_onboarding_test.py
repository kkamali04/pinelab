                     
"""Gates for pinelab_onboarding.py's round-2 review fixes:

  - finding 3 (P1): the person-key prompt must use getpass (no console
    echo), never a plaintext-echoing read.
  - finding 4 (P2): a stored identity is re-validated with GET /me on every
    run, not just checked for "a file exists" - 401/403/offline each have a
    distinct, correct outcome, and a replacement for a DIFFERENT person
    requires an explicit confirmation.
  - finding 5 (P2): a corrupted/partial Alpaca credential pair is detected
    and re-prompted; a pair that was never configured at all is left alone.

No real network, no real console, no real DPAPI call beyond what
pinelab_runtime.py's own write_secret/read_secret already do (same as
test_secrets_no_plaintext.py) - every HOME is a fresh tempfile.mkdtemp(),
never Example user's live PINELAB_HOME.

Usage: py tools/pinelab_onboarding_test.py
"""
import os
import pathlib
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import pinelab_onboarding as onboarding              
import pinelab_runtime as runtime              

FAILURES = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print("[%s] %s %s" % (status, name, detail))
    if not cond:
        FAILURES.append(name)
    return cond


def _scratch_home():
    return pathlib.Path(tempfile.mkdtemp(prefix="pinelab-onboarding-test-"))


class _Patch:
    """Minimal monkeypatch-and-restore helper - no pytest/mock dependency,
    matching the rest of this project's assert-based test style."""

    def __init__(self):
        self._saved = []

    def set(self, obj, name, value):
        self._saved.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    def restore(self):
        for obj, name, value in reversed(self._saved):
            setattr(obj, name, value)
        self._saved.clear()


def test_person_key_prompt_never_echoes():
    """finding 3: _read_secret_line() must go through getpass.getpass (no
    console echo), never _read_line()/sys.stdin (which echoes)."""
    p = _Patch()
    calls = []
    try:
        p.set(onboarding.getpass, "getpass", lambda prompt="": calls.append(prompt) or "typed-value")
        p.set(onboarding, "_read_line", lambda prompt: (_ for _ in ()).throw(
            AssertionError("_read_line (echoing) must never be used for a secret")))
        out = onboarding._read_secret_line("  person key: ")
        check("_read_secret_line uses getpass.getpass, not an echoing read",
              out == "typed-value" and len(calls) == 1, calls)
    finally:
        p.restore()


def test_ensure_identity_valid_key_is_a_noop():
    home = _scratch_home()
    identity = {"key": "pl_aaaaaaaa_x", "person_id": "person-A", "name": "Example user"}
    p = _Patch()
    try:
        p.set(onboarding, "load_identity", lambda h: dict(identity))
        p.set(onboarding, "_validate_key", lambda key: ((identity["person_id"], identity["name"]), None))
        p.set(onboarding, "_collect_replacement_key", lambda h, old: (_ for _ in ()).throw(
            AssertionError("a still-valid key must never trigger the replacement flow")))
        p.set(onboarding, "_save_identity", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("an unchanged identity must never be re-saved")))
        onboarding._ensure_identity(home)
        check("valid stored key: no prompt, no re-save", True)
    finally:
        p.restore()


def test_ensure_identity_offline_keeps_stored_identity():
    home = _scratch_home()
    identity = {"key": "pl_aaaaaaaa_x", "person_id": "person-A", "name": "Example user"}
    p = _Patch()
    try:
        p.set(onboarding, "load_identity", lambda h: dict(identity))
        p.set(onboarding, "_validate_key", lambda key: (None, None))                   
        p.set(onboarding, "_collect_replacement_key", lambda h, old: (_ for _ in ()).throw(
            AssertionError("offline must never prompt for a replacement")))
        onboarding._ensure_identity(home)
        check("offline: identity kept, no replacement prompt", True)
    finally:
        p.restore()


def test_ensure_identity_transient_server_error_keeps_stored_identity():
    """C2 (r3-review-2.txt finding 2): a 500/503/429 is NOT a rejected key -
    only 401/403 are definitive. Reproduced bug: HTTP 503 used to fall into
    the interactive replacement prompt and block local startup."""
    home = _scratch_home()
    identity = {"key": "pl_aaaaaaaa_x", "person_id": "person-A", "name": "Example user"}
    p = _Patch()
    try:
        for transient_status in (500, 503, 429):
            p.set(onboarding, "load_identity", lambda h: dict(identity))
            p.set(onboarding, "_validate_key",
                  lambda key, s=transient_status: (None, s))
            p.set(onboarding, "_collect_replacement_key", lambda h, old: (_ for _ in ()).throw(
                AssertionError("a transient server error must never prompt "
                               "for a replacement")))
            onboarding._ensure_identity(home)
        check("transient 500/503/429: identity kept, no replacement prompt", True)
    finally:
        p.restore()


def test_ensure_identity_401_prompts_for_replacement_same_person():
    """A revoked key (401) that the user replaces with a NEW key for the
    SAME person_id must save without requiring the explicit YES switch -
    that confirmation is only for a DIFFERENT person."""
    home = _scratch_home()
    identity = {"key": "pl_aaaaaaaa_old", "person_id": "person-A", "name": "Example user"}
    p = _Patch()
    saved = {}
    try:
        p.set(onboarding, "load_identity", lambda h: dict(identity))
        p.set(onboarding, "_validate_key", lambda key: (
            (None, None) if key == identity["key"] else (("person-A", "Example user"), None)))
        p.set(onboarding, "_save_identity", lambda h, key, pid, name: saved.update(
            key=key, person_id=pid, name=name))
        answers = iter(["pl_bbbbbbbb_new"])
        p.set(onboarding, "_read_secret_line", lambda prompt: next(answers, ""))
        p.set(onboarding, "_read_line", lambda prompt: (_ for _ in ()).throw(
            AssertionError("same-person replacement must not need a YES confirmation")))
                                                                           
                                                                      
        p.set(onboarding, "_validate_key", lambda key: (
            (None, 401) if key == identity["key"] else (("person-A", "Example user"), None)))
        onboarding._ensure_identity(home)
        check("401 + same-person replacement key is accepted without a YES prompt",
              saved.get("key") == "pl_bbbbbbbb_new" and saved.get("person_id") == "person-A",
              saved)
    finally:
        p.restore()


def test_replacement_for_a_different_person_requires_explicit_yes():
    home = _scratch_home()
    old_identity = {"key": "pl_aaaaaaaa_old", "person_id": "person-A", "name": "Example user"}
    p = _Patch()
    saved = {}
    try:
        p.set(onboarding, "_pending_outbox_count", lambda h, pid: 0)
        p.set(onboarding, "_validate_key", lambda key: (("person-B", "Example user"), None))
        p.set(onboarding, "_save_identity", lambda h, key, pid, name: saved.update(
            key=key, person_id=pid, name=name))

                                                                           
                                                                            
                                                                       
                                                
        confirms = iter(["nope", "YES"])
        p.set(onboarding, "_read_secret_line", lambda prompt: "pl_bbbbbbbb_new")
        p.set(onboarding, "_read_line", lambda prompt: next(confirms, ""))
        onboarding._collect_replacement_key(home, old_identity)
        check("a different person is only accepted after typing YES, with "
              "the actual replacement key saved (not the confirmation text)",
              saved.get("person_id") == "person-B"
              and saved.get("key") == "pl_bbbbbbbb_new", saved)
    finally:
        p.restore()


def test_replacement_with_pending_outbox_still_requires_yes_not_a_hard_block():
    """Binding decision: pending rows for the OLD person make the warning
    stronger but do not make the switch impossible - it is always an
    explicit confirmation, never silent and never a refusal."""
    home = _scratch_home()
    old_identity = {"key": "pl_aaaaaaaa_old", "person_id": "person-A", "name": "Example user"}
    p = _Patch()
    saved = {}
    try:
        p.set(onboarding, "_pending_outbox_count", lambda h, pid: 3)
        p.set(onboarding, "_validate_key", lambda key: (("person-B", "Example user"), None))
        p.set(onboarding, "_save_identity", lambda h, key, pid, name: saved.update(
            key=key, person_id=pid, name=name))
        answers = iter(["pl_bbbbbbbb_new"])
        confirms = iter(["YES"])
        p.set(onboarding, "_read_secret_line", lambda prompt: next(answers, ""))
        p.set(onboarding, "_read_line", lambda prompt: next(confirms, ""))
        onboarding._collect_replacement_key(home, old_identity)
        check("pending rows for the old person: YES still switches (not a hard block)",
              saved.get("person_id") == "person-B", saved)
    finally:
        p.restore()


def test_alpaca_never_configured_is_not_broken():
    home = _scratch_home()
    p = _Patch()
    try:
        p.set(onboarding, "_collect_alpaca_credentials", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("never-configured Alpaca creds must not be reported as broken")))
        onboarding._ensure_alpaca_credentials(home)
        check("neither file present: no re-prompt (deliberate skip, stays silent)", True)
    finally:
        p.restore()


def test_alpaca_partial_pair_is_detected_and_reprompted():
    """finding 5: a key saved without its secret (interrupted write, or a
    corrupted blob) must be repairable - not silently treated as configured
    and not nagged forever once repaired."""
    home = _scratch_home()
    runtime.write_secret(home, "alpaca_key", "AKFAKE123")
                                                                    
                                                                   
    p = _Patch()
    prompted = []
    try:
        p.set(onboarding, "_collect_alpaca_credentials",
              lambda h, header, clear_if_blank=False: prompted.append(header))
        onboarding._ensure_alpaca_credentials(home)
        check("partial Alpaca pair (key without secret) triggers a re-prompt",
              len(prompted) == 1, prompted)
    finally:
        p.restore()


def test_alpaca_both_present_and_valid_is_not_broken():
    home = _scratch_home()
    runtime.write_secret(home, "alpaca_key", "AKFAKE123")
    runtime.write_secret(home, "alpaca_secret", "SECFAKE456")
    p = _Patch()
    try:
        p.set(onboarding, "_collect_alpaca_credentials", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("a complete, decryptable pair must not be re-prompted")))
        onboarding._ensure_alpaca_credentials(home)
        check("complete Alpaca pair: no re-prompt", True)
    finally:
        p.restore()


if __name__ == "__main__":
    test_person_key_prompt_never_echoes()
    test_ensure_identity_valid_key_is_a_noop()
    test_ensure_identity_offline_keeps_stored_identity()
    test_ensure_identity_transient_server_error_keeps_stored_identity()
    test_ensure_identity_401_prompts_for_replacement_same_person()
    test_replacement_for_a_different_person_requires_explicit_yes()
    test_replacement_with_pending_outbox_still_requires_yes_not_a_hard_block()
    test_alpaca_never_configured_is_not_broken()
    test_alpaca_partial_pair_is_detected_and_reprompted()
    test_alpaca_both_present_and_valid_is_not_broken()
    print("\n%d FAIL" % len(FAILURES) if FAILURES else "\nall checks passed")
    sys.exit(1 if FAILURES else 0)
