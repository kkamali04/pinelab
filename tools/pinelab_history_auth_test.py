#!/usr/bin/env python
"""Release 5 W2 review #8: the four run-history routes sit behind the SAME gates as every
other route, through BOTH of their URL aliases (/api/history ... and /api/engine/run-history ...).

Real viewer/server.py as a subprocess (tools/login_route_test.Server), no engine needed:
  gate OFF + a proxy-evidence header (tailnet) -> the same 403 refusal /api/symbols gets
  gate ON, no session cookie                   -> 401 on every route and alias (POST with a good Origin)
Controls: /api/session answers 200 (the gate is really on / off as claimed) and a proxied
request to a W2 route is NOT served.

Usage: py tools/pinelab_history_auth_test.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import login_route_test as LRT  # noqa: E402
import request_guard_test as RG  # noqa: E402

GETS = ["/api/history?symbol=DEMO", "/api/engine/run-history?symbol=DEMO",
        "/api/leaderboard?timeframe=5", "/api/engine/leaderboard?timeframe=5",
        "/api/runs/1/replay", "/api/engine/runs/1/replay"]
POSTS = ["/api/runs/1/star", "/api/engine/runs/1/star"]
FAILURES = []


def check(name, ok, detail=""):
    print("[%s] %s %s" % ("PASS" if ok else "FAIL", name, "" if ok else detail))
    if not ok:
        FAILURES.append(name)


def main():
    # the spawned viewer checks its ledger against an engine at boot: point it at a SCRATCH engine, never the real one
    url, dbp = os.environ.get("PINELAB_ENGINE_URL", ""), os.environ.get("PINELAB_DB", "")
    if not url or not dbp or any(p in url for p in (":8810", ":18810")):
        print("set PINELAB_ENGINE_URL and PINELAB_DB to a SCRATCH engine (not 8810/18810)")
        return 2
    work = tempfile.mkdtemp(prefix="w2auth_")
    srv = RG.gate_off_server(work)
    try:
        check("gate-off server starts", srv.wait())
        st, body, _ = srv.request("GET", "/api/session")
        check("DENOMINATOR: gate is off", st == 200 and json.loads(body)["auth_enabled"] is False, body[:80])
        fwd = {"X-Forwarded-For": RG.FWD_IP}
        ref_st, ref_body, _ = srv.request("GET", "/api/symbols", headers=fwd)
        check("DENOMINATOR: a proxied request to an ordinary route is refused 403", ref_st == 403, ref_st)
        origin = {"Origin": "http://127.0.0.1:%d" % srv.port}
        for path in GETS:
            s, b, _ = srv.request("GET", path, headers=fwd)
            check("auth off + proxied: GET %s -> the same 403 refusal" % path, s == ref_st and b == ref_body.replace(b"/api/symbols", path.split("?")[0].encode()) or s == ref_st and set(json.loads(b)) == set(json.loads(ref_body)), (s, b[:80]))
        for path in POSTS:
            s, b, _ = srv.request("POST", path, body="", headers=dict(fwd, **origin))
            check("auth off + proxied: POST %s -> 403 before the route" % path, s == 403, (s, b[:80]))
    finally:
        srv.stop()

    srv = LRT.Server(work, "w2-test-secret-" + "x" * 32, SUPABASE_JWT_SECRET="", PINELAB_ALLOW_OPEN_TAILNET="")
    try:
        check("gate-on server starts", srv.wait())
        st, body, _ = srv.request("GET", "/api/session")
        check("DENOMINATOR: gate is on", st == 200 and json.loads(body)["auth_enabled"] is True, body[:80])
        for path in GETS:
            s, b, _ = srv.request("GET", path)
            check("auth on, no session: GET %s -> 401" % path, s == 401 and b"not authenticated" in b, (s, b[:80]))
        for path in POSTS:
            s, b, _ = srv.request("POST", path, body="", headers={"Origin": "http://127.0.0.1:%d" % srv.port})
            check("auth on, no session: POST %s -> 401" % path, s == 401, (s, b[:80]))
        s, b, _ = srv.request("POST", "/api/runs/1/star", body="")
        check("auth on: POST without an Origin is refused 403 before anything", s == 403, s)
    finally:
        srv.stop()
    print("\n%d failure(s)" % len(FAILURES))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
