"""Proves the R2.2/R2.4 run-side health handshake against a tiny FAKE
supervisor (this file), including the negative case: a wrong nonce must
produce NO bind on the final viewer port.

Does not touch Example user's live ports (8787/8797/8810) - everything here runs on
18xxx. Launches `py pinelab_app.py --run ...` as a real subprocess (the dev
entry point, same pinelab_runtime.py code path the packaged exe runs).

Usage: py tools/test_health_handshake.py
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
APP = os.path.join(ROOT, "pinelab_app.py")

SUPERVISOR_PORT = 18901
PROBE_PORT = 18902
ENGINE_PORT = 18903
FINAL_PORT = 18787
GOOD_NONCE = "a" * 32
GOOD_MANIFEST = "b" * 64


def make_supervisor(expect_nonce):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            commit = body.get("nonce") == expect_nonce
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"commit": commit}).encode())
    srv = HTTPServer(("127.0.0.1", SUPERVISOR_PORT), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


def port_open(host, port, timeout=0.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def run_case(sent_nonce, label):
    home = tempfile.mkdtemp(prefix="pinelab-handshake-")
    env = dict(os.environ)
    env.update({
        "PINELAB_HOME": home, "PINELAB_ENV": "test",
        "PINELAB_TEST_SETUP": json.dumps({
            "username": "tester", "password": "throwaway-pw-123"}),
        "PINELAB_ENGINE_PORT": str(ENGINE_PORT),
        "PINELAB_PORT": str(FINAL_PORT),
        "PYTHONIOENCODING": "utf-8",
    })
    proc = subprocess.Popen(
        [PY, APP, "--run", "--nonce", sent_nonce,
         "--manifest-sha256", GOOD_MANIFEST,
         "--supervisor-port", str(SUPERVISOR_PORT),
         "--probe-port", str(PROBE_PORT)],
        env=env, cwd=home, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace")
    try:
        deadline = time.time() + 45
        bound = False
        while time.time() < deadline:
            if port_open("127.0.0.1", FINAL_PORT):
                bound = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.5)
        exited = proc.poll()
        print("[%s] bound=%s exited=%s" % (label, bound, exited))
        return bound, exited, proc
    except Exception:
        proc.kill()
        raise


def main():
    failures = []

    srv = make_supervisor(expect_nonce=GOOD_NONCE)
    try:
        bound, exited, proc = run_case(GOOD_NONCE, "matching nonce")
        if not bound:
            tail = proc.stdout.read(4000) if proc.stdout else ""
            failures.append("matching nonce: viewer never bound 8787-equivalent "
                             "port. output:\n" + tail)
        else:
            print("PASS: matching nonce -> supervisor committed -> viewer bound "
                  "127.0.0.1:%d" % FINAL_PORT)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        srv.shutdown()

    srv = make_supervisor(expect_nonce=GOOD_NONCE)
    try:
        wrong_nonce = "c" * 32
        bound, exited, proc = run_case(wrong_nonce, "WRONG nonce")
        if bound:
            failures.append("WRONG nonce: viewer bound anyway - commit gate "
                             "did not enforce the nonce")
        elif exited not in (0, 1):
            failures.append("WRONG nonce: expected a clean non-zero exit, "
                             "got %r" % exited)
        else:
            print("PASS: wrong nonce -> supervisor refused commit -> viewer "
                  "NEVER bound 127.0.0.1:%d, process exited %r" % (FINAL_PORT, exited))
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        srv.shutdown()

    if failures:
        print("FAIL:")
        for f in failures:
            print("  - " + f)
        return 1
    print("health handshake: 2/2 checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
