"""Real HTTP checks for the community loopback / opt-in Serve boundary.

Uses invented host/login headers and scratch profiles. Does not configure
Tailscale, contact a tailnet, sign in, or claim a physical-phone test.
"""
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pinelab_local as local
import pinelab_runtime as runtime

HOST = "desktop.tail123.ts.net"
USER = "tester@example.invalid"
SPEC = {"spec_version": 1, "name": "Access fixture", "direction": "long",
        "indicators": [{"id": "fast", "kind": "ema", "source": "close", "length": 9}],
        "entry": {"long": {"condition": {"op": "gt", "left": {"price": "close"},
                                                "right": {"indicator": "fast"}}}},
        "exits": {"stop": {"mode": "pct", "value": 1}, "end_of_day": True}}
CHECKS = 0


def check(name, condition):
    global CHECKS
    if not condition:
        raise AssertionError(name)
    CHECKS += 1
    print("PASS " + name, flush=True)


def request(port, headers, *, method="GET", path="/api/session", body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    raw = json.dumps(body).encode() if body is not None else b""
    try:
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for name, value in headers:
            conn.putheader(name, value)
        if method == "POST":
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(len(raw)))
        conn.endheaders(raw)
        response = conn.getresponse()
        data = response.read()
        try:
            payload = json.loads(data)
        except (ValueError, UnicodeDecodeError):
            payload = None
        return response.status, payload
    finally:
        conn.close()


def start(home, *, serve=False):
    port = local.free_port()
    env = dict(os.environ)
    # These inherited values must never opt in the source launcher.
    env.update(PINELAB_TAILSCALE_HOST=HOST, PINELAB_TAILSCALE_USER=USER,
               PINELAB_ALLOW_OPEN_TAILNET="1", PINELAB_BIND="0.0.0.0")
    args = [sys.executable, "-X", "utf8", str(ROOT / "pinelab_local.py"),
            "--home", str(home), "--port", str(port), "--no-browser"]
    if serve:
        args += ["--tailscale-host", HOST, "--tailscale-user", USER]
    proc, job = runtime.spawn_job_contained(args, env, str(ROOT))
    try:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise AssertionError("scratch launcher exited")
            try:
                if request(port, [("Host", f"127.0.0.1:{port}")])[0] == 200:
                    return proc, job, port
            except OSError:
                pass
            time.sleep(.1)
        raise AssertionError("scratch launcher did not start")
    except BaseException:
        runtime.kill_job_contained(proc, job)
        raise


def serve_headers(**replacements):
    values = {"Host": HOST, "X-Forwarded-Host": HOST, "X-Forwarded-Proto": "https",
              "Tailscale-User-Login": USER, "X-Forwarded-For": "192.0.2.45"}
    values.update(replacements)
    return [(k, v) for k, v in values.items() if v is not None]


def preview(port, headers):
    return request(port, headers, method="POST", path="/api/engine/strategy-preview", body={"spec": SPEC})[0]


def guard_post(port, headers):
    """Probe admission with no unread request body when a guard refuses.

    An early refusal closes the connection without consuming its body.
    Sending a nonempty body can make Windows reset that connection before
    http.client reads the 403. A zero-length malformed import is instead
    deterministically 400 if admitted, and must be 403 when the guard blocks
    it. Positive preview checks still send the complete valid spec.
    """
    return request(port, headers, method="POST", path="/api/local-import")[0]


def main():
    invalid = [
        ["--tailscale-host", HOST], ["--tailscale-user", USER],
        ["--tailscale-host", "https://" + HOST, "--tailscale-user", USER],
        ["--tailscale-host", "*.tail123.ts.net", "--tailscale-user", USER],
        ["--tailscale-host", "desktop.ts.net", "--tailscale-user", USER],
        ["--tailscale-host", HOST + ":443", "--tailscale-user", USER],
        ["--tailscale-host", HOST, "--tailscale-user", USER + ",other@example.invalid"],
    ]
    for flags in invalid:
        out = subprocess.run([sys.executable, str(ROOT / "pinelab_local.py"), *flags],
                             capture_output=True, timeout=10)
        check("invalid/missing opt-in flags refused before launch", out.returncode == 2)
    with tempfile.TemporaryDirectory(prefix="pinelab access ") as td:
        home = Path(td)
        proc, job, port = start(home / "direct")
        direct = [("Host", f"127.0.0.1:{port}")]
        origin = ("Origin", f"http://127.0.0.1:{port}")
        try:
            status, session = request(port, direct)
            check("default direct loopback authenticated", status == 200 and session["sub"] == "local-profile"
                  and session["local_transport"] == "loopback" and session["remote_access"] == "disabled")
            check("inherited Serve config and old bypass cannot enable remote", request(port, serve_headers())[0] == 403)
            check("direct write has exact local origin", preview(port, direct + [origin]) == 200
                  and guard_post(port, direct + [origin]) == 400)
            check("direct write refuses remote origin", guard_post(port, direct + [("Origin", "https://" + HOST)]) == 403)
            check("direct duplicate Host refused", request(port, direct + direct)[0] == 403)
            check("direct spoofed forwarded IP refused", request(port, direct + [("X-Forwarded-For", "127.0.0.1")])[0] == 403)
        finally:
            runtime.kill_job_contained(proc, job)

        proc, job, port = start(home / "serve", serve=True)
        direct = [("Host", f"127.0.0.1:{port}")]
        try:
            status, session = request(port, serve_headers())
            check("legitimate Serve-like headers use same profile", status == 200 and session["authenticated"]
                  and session["sub"] == "local-profile" and session["email"] == USER
                  and session["local_transport"] == "tailscale-serve")
            check("direct loopback remains available in Serve mode", request(port, direct)[0] == 200)
            check("forwarded IP is not required for identity", request(port, serve_headers(**{"X-Forwarded-For": None}))[0] == 200)
            check("forwarded IP never selects a different identity", request(port, serve_headers(**{"X-Forwarded-For": "203.0.113.77"}))[1]["sub"] == "local-profile")
            bad = [
                ("missing identity", {"Tailscale-User-Login": None}),
                ("wrong identity", {"Tailscale-User-Login": "other@example.invalid"}),
                ("combined identity", {"Tailscale-User-Login": USER + ",other@example.invalid"}),
                ("display name cannot authorize", {"Tailscale-User-Login": None, "Tailscale-User-Name": USER}),
                ("foreign Host", {"Host": "foreign.invalid"}),
                ("Host port alias", {"Host": HOST + ":443"}),
                ("missing forwarded Host", {"X-Forwarded-Host": None}),
                ("wrong forwarded Host", {"X-Forwarded-Host": "foreign.invalid"}),
                ("missing TLS marker", {"X-Forwarded-Proto": None}),
                ("plain HTTP marker", {"X-Forwarded-Proto": "http"}),
                ("cross-site read", {"Sec-Fetch-Site": "cross-site"}),
                ("Funnel marker", {"Tailscale-Funnel-Request": "?1"}),
                ("empty Funnel marker", {"Tailscale-Funnel-Request": ""}),
                ("underscore Funnel marker", {"Tailscale_Funnel_Request": "?1"}),
                ("underscore identity alias", {"Tailscale_User_Login": USER}),
                ("mixed underscore identity alias", {"Tailscale-User_Login": USER}),
                ("underscore forwarded alias", {"X_Forwarded_Host": HOST}),
                ("unknown proxy header", {"X-Forwarded-Anything": "x"}),
                ("generic Forwarded header", {"Forwarded": "for=127.0.0.1"}),
            ]
            for name, replacements in bad:
                check(name + " refused", request(port, serve_headers(**replacements))[0] == 403)
            for name in ("Host", "Tailscale-User-Login", "X-Forwarded-Host", "X-Forwarded-Proto",
                         "X-Forwarded-For", "Tailscale-User-Name", "Sec-Fetch-Site"):
                value = dict(serve_headers()).get(name, "same-origin" if name == "Sec-Fetch-Site" else "Tester")
                headers = serve_headers(**{name: value}) + [(name, value)]
                check("duplicate " + name + " refused", request(port, headers)[0] == 403)
            origin = ("Origin", "https://" + HOST)
            check("Serve write with exact HTTPS origin succeeds", preview(port, serve_headers() + [origin]) == 200
                  and guard_post(port, serve_headers() + [origin]) == 400)
            check("Serve write missing Origin refused", guard_post(port, serve_headers()) == 403)
            check("Serve write duplicate Origin refused", guard_post(port, serve_headers() + [origin, origin]) == 403)
            check("Serve write foreign Origin refused", guard_post(port, serve_headers() + [("Origin", "https://foreign.invalid")]) == 403)
            check("Serve write local Origin refused", guard_post(port, serve_headers() + [("Origin", f"http://127.0.0.1:{port}")]) == 403)
        finally:
            runtime.kill_job_contained(proc, job)
    print(f"{CHECKS} local-access checks passed (real HTTP, synthetic proxy headers; no actual Serve/phone).")


if __name__ == "__main__":
    main()
