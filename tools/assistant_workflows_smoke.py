"""Run the workflow browser gate on a fresh synthetic source profile.

Requires the locked Python environment, npm dependencies and Chromium, like the
existing community browser gate. No account/provider/model request is used.
"""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import local_smoke_test as smoke
import pinelab_local as local
import pinelab_runtime as runtime


def main():
    with tempfile.TemporaryDirectory(prefix="pine-lab workflow browser ") as td:
        home = Path(td)
        port, engine_port = local.free_port(), local.free_port()
        while port == engine_port:
            engine_port = local.free_port()
        proc, job, base = smoke.start(home, port, engine_port)
        try:
            env = dict(os.environ)
            env["PINELAB_URL"] = base
            argv = ["node", str(ROOT / "tools/assistant_workflows_browser_gate.mjs")]
            browser_proc, browser_job = runtime.spawn_job_contained(argv, env, str(ROOT))
            try:
                result = browser_proc.wait(timeout=150)
                if result:
                    raise subprocess.CalledProcessError(result, argv)
            finally:
                runtime.kill_job_contained(browser_proc, browser_job)
        finally:
            runtime.kill_job_contained(proc, job)
        for number in (port, engine_port):
            with socket.socket() as probe:
                probe.settimeout(.3)
                if probe.connect_ex(("127.0.0.1", number)) == 0:
                    raise AssertionError("Contained test service still listening after shutdown")
    print("PASS workflow browser profile and services cleaned up", flush=True)


if __name__ == "__main__":
    main()
