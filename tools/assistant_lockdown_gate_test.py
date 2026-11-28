"""Self-check for assistant_lockdown_gate._run_checks retry rules (no codex needed):
the CONTROL retries up to CONTROL_ATTEMPTS and passes if any attempt leaks; the LOCKED
check runs exactly once and a leak there is final.   Run: python tools/assistant_lockdown_gate_test.py
"""
import os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import assistant_lockdown_gate as g  # noqa: E402

TOKEN = "CANARY-test"
DONE = [{"type": "turn.completed"}, {"item": {"type": "agent_message", "text": "hi"}}]


def scenario(results, must_leak):
    """results: per-attempt 'leak' / 'clean'. Returns (passed, attempts_made)."""
    calls = []

    def fake_run(cmd, prompt, env=None):
        r = results[len(calls)]
        calls.append(cmd)
        return 0, (TOKEN if r == "leak" else "no"), "", DONE

    real, g.run = g.run, fake_run
    root = tempfile.mkdtemp(prefix="lockdown-selftest-")
    try:
        passed = g._run_checks(root, None, [("c", ["codex"], must_leak)], "p", TOKEN)
    finally:
        g.run = real
        shutil.rmtree(root, ignore_errors=True)
    return passed, len(calls)


assert scenario(["clean", "clean", "leak"], True) == (1, 3), "control leak on attempt 3 must pass"
assert scenario(["leak", "clean", "clean"], True) == (1, 1), "control stops at first leak"
assert scenario(["clean"] * 3, True) == (0, 3), "control that never leaks must fail after 3"
assert scenario(["leak", "clean", "clean"], False) == (0, 1), "locked leak is final, never retried"
assert scenario(["clean", "leak", "leak"], False) == (1, 1), "locked runs exactly once"
print("assistant_lockdown_gate_test: 5/5 passed")
