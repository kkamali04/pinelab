'Regression test for Windows job-object descendant containment after parent termination.'
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import psutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
APP = os.path.join(ROOT, "pinelab_app.py")

SUPERVISOR_PORT = 18911
PROBE_PORT = 18912
ENGINE_PORT = 18913
FINAL_PORT = 18788  # different from the handshake test's port, run independently
NONCE = "d" * 32
MANIFEST = "e" * 64


def make_committing_supervisor():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"commit": True}).encode())
    srv = HTTPServer(("127.0.0.1", SUPERVISOR_PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def port_open(host, port, timeout=0.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def engine_procs(marker):
    """marker is unused for cmdline matching: PINELAB_HOME travels as an
    environment variable, not an argv entry (dev mode's argv is just
    `python.exe pinelab_app.py --engine`), so the only reliable cmdline
    signal is the app script's own path. Fine for this test: nothing else on
    the machine runs pinelab_app.py --engine concurrently."""
    out = []
    for p in psutil.process_iter(["pid", "cmdline"]):
        try:
            cmd = p.info["cmdline"] or []
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        joined = " ".join(cmd)
        if "--engine" in joined and "pinelab_app" in joined:
            out.append(p.info["pid"])
    return out


def main():
    home = tempfile.mkdtemp(prefix="pinelab-orphan-")
    env = dict(os.environ)
    env.update({
        "PINELAB_HOME": home, "PINELAB_ENV": "test",
        "PINELAB_TEST_SETUP": json.dumps({
            "username": "tester", "password": "throwaway-pw-123"}),
        "PINELAB_ENGINE_PORT": str(ENGINE_PORT),
        "PINELAB_PORT": str(FINAL_PORT),
        "PYTHONIOENCODING": "utf-8",
    })

    srv = make_committing_supervisor()
    proc = subprocess.Popen(
        [PY, APP, "--run", "--nonce", NONCE, "--manifest-sha256", MANIFEST,
         "--supervisor-port", str(SUPERVISOR_PORT), "--probe-port", str(PROBE_PORT)],
        env=env, cwd=home, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace")

    try:
        deadline = time.time() + 45
        bound = False
        while time.time() < deadline:
            if port_open("127.0.0.1", FINAL_PORT) and port_open("127.0.0.1", ENGINE_PORT):
                bound = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.5)
        if not bound:
            tail = proc.stdout.read(4000) if proc.stdout else ""
            print("SETUP FAILED: viewer/engine never both came up.\n" + tail)
            return 2

        before = engine_procs(home)
        print("engine process(es) running before kill: %s" % before)
        if not before:
            print("SETUP FAILED: no engine process found by command-line marker")
            return 2

        parent_pid = proc.pid
        print("hard-killing ONLY the --run parent, pid=%d (no /T)" % parent_pid)
        subprocess.run(["taskkill", "/F", "/PID", str(parent_pid)],
                       capture_output=True, text=True)

        deadline = time.time() + 15
        engine_port_free = False
        while time.time() < deadline:
            if not port_open("127.0.0.1", ENGINE_PORT):
                engine_port_free = True
                break
            time.sleep(0.5)

        time.sleep(1.0)  # let the OS finish tearing down the job
        after = engine_procs(home)
        print("engine port free: %s" % engine_port_free)
        print("engine process(es) remaining after kill: %s" % after)

        ok = engine_port_free and not after
        print("PASS: 0 orphaned processes, port free" if ok else
              "FAIL: orphan(s) survived the parent's death")
        return 0 if ok else 1
    finally:
        srv.shutdown()
        if proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        for pid in engine_procs(home):
            try:
                psutil.Process(pid).kill()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
