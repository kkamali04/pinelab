"""Proves R1.7: nothing PineLab writes to disk contains the plaintext Alpaca
secret or local password.

Runs pinelab_onboarding.ensure() via PINELAB_TEST_SETUP (onboarding moved
from pinelab_runtime.run_mode() to the supervisor's visible console - see
pinelab_onboarding.py's module docstring - so this is now the entry point
that actually collects and stores those secrets), then byte-greps EVERY file
under PINELAB_HOME for the exact marker strings. A bare "0 matches" is not
trusted on its own (feedback_grep_actor_matched_profit_factor / the
project's own standing rule): a CONTROL file containing the same marker is
written and found FIRST, proving the search itself works, then removed
before the real, trusted scan.

Usage: py tools/test_secrets_no_plaintext.py
"""
import os
import secrets
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import pinelab_onboarding as onboarding  # noqa: E402
import pinelab_runtime as rt  # noqa: E402


def grep_tree_for(root, needles_bytes):
    hits = []
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            p = os.path.join(dirpath, name)
            try:
                with open(p, "rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            for needle in needles_bytes:
                if needle in data:
                    hits.append((p, needle[:24]))
    return hits


def main():
    home = tempfile.mkdtemp(prefix="pinelab-secrets-")
    marker_alpaca_key = "ALPACA-KEY-MARKER-" + secrets.token_hex(8)
    marker_alpaca_secret = "ALPACA-SECRET-MARKER-" + secrets.token_hex(8)
    marker_password = "PASSWORD-MARKER-" + secrets.token_hex(8) + "-pw123456"

    os.environ["PINELAB_HOME"] = home
    os.environ["PINELAB_ENV"] = "test"
    os.environ["PINELAB_TEST_SETUP"] = __import__("json").dumps({
        "username": "tester", "password": marker_password,
        "alpaca_key": marker_alpaca_key, "alpaca_secret": marker_alpaca_secret,
    })

    onboarding.ensure(rt.data_dir())
    rt.ensure_session_secret(rt.data_dir())

    needles = [marker_alpaca_key.encode(), marker_alpaca_secret.encode(),
               marker_password.encode()]

    # --- control: prove the search mechanism actually finds a real hit ---
    control = os.path.join(home, "CONTROL-plaintext-proof.txt")
    with open(control, "w", encoding="utf-8") as fh:
        fh.write(marker_alpaca_key + "\n")
    control_hits = grep_tree_for(home, needles)
    os.remove(control)
    if not control_hits:
        print("FAIL: control file was not found by the scan - the search "
              "mechanism itself is broken; a clean result below would be "
              "meaningless")
        return 1
    print("control OK: scan found the planted marker (%d hit(s)) - search "
          "mechanism works" % len(control_hits))

    # --- the real, trusted scan ---
    real_hits = grep_tree_for(home, needles)
    if real_hits:
        print("FAIL: plaintext secret material found on disk:")
        for path, needle in real_hits:
            print("  - %s contains %r..." % (path, needle))
        return 1

    print("PASS: no plaintext Alpaca key/secret/password anywhere under %s" % home)
    secret_file = os.path.join(home, "secrets", "alpaca_key.dpapi")
    print("  %s exists=%s size=%d bytes (DPAPI ciphertext)"
          % (secret_file, os.path.exists(secret_file),
             os.path.getsize(secret_file) if os.path.exists(secret_file) else 0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
