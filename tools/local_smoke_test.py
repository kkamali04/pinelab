"""Real source-install integration check; synthetic data, no account or cloud.

Boots two services from an empty profile, runs the real compiler/PyneCore,
checks stored replay after a restart, and checks local-access refusals.
Run with: uv run --frozen python -X utf8 tools/local_smoke_test.py
"""
import json
import os
import signal
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pinelab_local as local
import pinelab_runtime as runtime


def request(base, path, body=None, headers=None):
    h = dict(headers or {})
    if body is not None:
        h.setdefault("Content-Type", "application/json")
        h.setdefault("Origin", base)
    req = Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        with urlopen(req, timeout=150) as r:
            return r.status, json.load(r)
    except HTTPError as e:
        return e.code, json.load(e)


def start(home, port, engine_port):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc, job = runtime.spawn_job_contained(
        [sys.executable, "-X", "utf8", str(ROOT / "pinelab_local.py"),
         "--home", str(home), "--port", str(port), "--engine-port", str(engine_port), "--no-browser"], env, str(ROOT))
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise AssertionError("launcher exited during startup")
            try:
                if request(base, "/api/session")[1].get("local_mode"):
                    return proc, job, base
            except (OSError, ValueError, URLError):
                pass
            time.sleep(.2)
        raise AssertionError("startup deadline exceeded")
    except BaseException:
        runtime.kill_job_contained(proc, job)
        raise


def check(name, condition):
    if not condition:
        raise AssertionError(name)
    print("PASS " + name, flush=True)


def main():
    with tempfile.TemporaryDirectory(prefix="pine-lab community e2e ") as td:
        home = Path(td)
        port = local.free_port()
        engine_port = local.free_port()
        while engine_port == port:
            engine_port = local.free_port()
        proc, job, base = start(home, port, engine_port)
        try:
            check("empty profile launches without owner key/account", request(base, "/api/session")[1]["authenticated"])
            symbols = request(base, "/api/symbols")[1]
            check("demo clearly identified as synthetic", symbols["symbols"] == ["DEMO"] and symbols["provenance"]["DEMO"]["synthetic"])
            catalog = request(base, "/api/engine/families")[1]
            example_family = catalog["default"]
            check("community catalog contains only saved specification strategies",
                  catalog.get("community_mode") is True
                  and example_family == "user_ema_crossover_example_v1"
                  and set(catalog["families"]) == {example_family})
            check("unknown strategy refused", request(base, "/api/engine/backtest", {"symbol": "DEMO", "family": "missing_strategy", "params": {}})[0] == 400)
            check("strategy must be explicit", request(base, "/api/engine/backtest", {"symbol": "DEMO"})[0] == 400)
            check("old unstructured parameters refused", request(base, "/api/engine/backtest", {"symbol": "DEMO", "family": example_family, "custom_threshold": 2})[0] == 422)
            check("public bot directory contains generic adapters only", {p.name for p in (ROOT / "bot").glob("*.py")} == {"data.py", "make_rth.py", "nyse_calendar.py"})
            check("direct engine access requires launch token", request(f"http://127.0.0.1:{engine_port}", "/engine-ready")[0] == 401)
            csv_text = "time,open,high,low,close,volume\n" + "\n".join(
                ",".join([row[0].isoformat(), *map(str,row[1:])]) for row in local.demo_rows()[:10])
            imported = request(base, "/api/local-import", {"symbol": "MYDATA", "csv": csv_text})
            check("UI CSV import reaches both chart and engine", imported[0] == 201
                  and len(request(base, "/api/engine/bars?symbol=MYDATA")[1]) == 10)
            check("duplicate import refused", request(base, "/api/local-import", {"symbol": "MYDATA", "csv": csv_text})[0] == 400)
            check("bad CSV refused before creating data", request(base, "/api/local-import", {"symbol": "BADCSV", "csv": "time,open\ninvalid,NaN"})[0] == 400
                  and "BADCSV" not in request(base, "/api/symbols")[1]["symbols"])
            check("foreign Host refused on reads", request(base, "/api/session", headers={"Host": "foreign.invalid"})[0] == 403)
            check("proxy requests refused", request(base, "/api/session", headers={"X-Forwarded-For": "192.0.2.1"})[0] == 403)
            check("cross-site browser reads refused", request(base, "/api/session", headers={"Sec-Fetch-Site": "cross-site"})[0] == 403)
            check("foreign Origin refused on writes", request(base, "/api/engine/backtest", {}, {"Origin": "https://foreign.invalid"})[0] == 403)
            check("missing Origin refused on writes", request(base, "/api/engine/backtest", {}, {"Origin": ""})[0] == 403)
            # Duplicate-profile launch must refuse even when the viewer port differs.
            duplicate = subprocess.run([sys.executable, str(ROOT / "pinelab_local.py"), "--home", str(home),
                                        "--port", str(local.free_port()), "--no-browser"], capture_output=True, timeout=15)
            check("concurrent use of same profile refused", duplicate.returncode == 2 and b"already open" in duplicate.stderr)
            status, result = request(base, "/api/engine/backtest", {"symbol": "DEMO", "family": example_family, "params": {}})
            check("real generic example backtest succeeds", status == 200 and result.get("failed") is False and result["trades"] > 0)
            check("demo run reports synthetic source rather than Alpaca feed",
                  result.get("data_feed") == "synthetic"
                  and result.get("data_source", {}).get("synthetic") is True)
            check("generic example returns its own indicator and risk overlays",
                  bool(result.get("overlays")) and not result.get("overlays_error"))
            check("result retained for replay", result.get("history_logged") and result.get("run_history", {}).get("id"))
            spec = {"spec_version": 1, "name": "Local smoke RSI", "direction": "long",
                "indicators": [{"id": "rsi1", "kind": "rsi", "source": "close", "length": 14}],
                "entry": {"long": {"condition": {"op": "lte", "left": {"indicator": "rsi1"}, "right": {"const": 40}}}},
                "exits": {"take_profit": {"mode": "pct", "value": 2}, "stop": {"mode": "pct", "value": 1},
                          "trailing": None, "max_bars": 20, "indicator_exit": None, "end_of_day": True}}
            preview_status, preview = request(base, "/api/engine/strategy-preview", {"spec": spec})
            check("strategy preview", preview_status == 200)
            contract = preview["execution_contract"]
            check("preview discloses actual signal and session policy", contract["risk"]["price_reference"] == "signal_close"
                  and contract["session"]["entry_submission_end_minutes_before_close"] == 10)
            status, saved = request(base, "/api/engine/strategy-save", {"spec": spec})
            check("strategy saved", status == 200 and saved["family"].startswith("user_"))
            check("save and get return the same execution contract", saved["execution_contract"] == contract
                  and request(base, "/api/engine/strategy-get?name=" + saved["family"])[1]["execution_contract"] == contract)
            status, result2 = request(base, "/api/engine/backtest", {"symbol": "DEMO", "family": saved["family"], "params": {}})
            check("real compiled-strategy execution", status == 200 and result2.get("failed") is False)
            check("execution reports the previewed contract", result2.get("execution_contract") == contract)
            check("strategy overlays returned", bool(result2.get("overlays")) and not result2.get("overlays_error"))
            rid = result2["run_history"]["id"]
            status, replay = request(base, f"/api/runs/{rid}/replay")
            check("saved run replayable", status == 200 and bool(replay))
            check("retained replay preserves the executed contract", replay["result"].get("execution_contract") == contract)
            check("retained replay keeps input source metadata",
                  replay["result"].get("data_feed") == result2.get("data_feed") == "synthetic"
                  and replay["result"].get("data_source") == result2.get("data_source"))
            check("saved run can be starred", request(base, f"/api/runs/{rid}/star", {"starred": True})[0] == 200)
            replay = request(base, f"/api/runs/{rid}/replay")[1]
            check("history available", request(base, "/api/history?symbol=DEMO")[1]["total"] == 2)
            status, imported_result = request(base, "/api/engine/backtest", {
                "symbol": "MYDATA", "family": example_family, "params": {}})
            check("CSV run reports user source even when it has zero trades",
                  status == 200 and imported_result.get("failed") is False
                  and imported_result.get("data_feed") == "user-csv"
                  and imported_result.get("data_source", {}).get("synthetic") is False)
            check("bad symbol refused", request(base, "/api/engine/backtest", {"symbol": "../invalid", "family": example_family, "params": {}})[0] == 400)
            check("bad strategy refused", request(base, "/api/engine/backtest", {"symbol": "DEMO", "family": "../invalid", "params": {}})[0] == 400)
            # Kill only the actual launcher interpreter, not its tree or the
            # outer harness job. Its own containment must stop both services.
            launcher_pid = request(base, "/api/session")[1]["local_launcher_pid"]
            os.kill(launcher_pid, signal.SIGTERM)
            for p in (port, engine_port):
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with socket.socket() as s:
                        if s.connect_ex(("127.0.0.1", p)) != 0:
                            break
                    time.sleep(.1)
                else:
                    raise AssertionError("orphan service after launcher-only termination")
            check("killing only launcher leaves no listening services", True)
        finally:
            runtime.kill_job_contained(proc, job)
        # Verify both process cleanup and durable data, rather than only HTTP 200.
        for p in (port, engine_port):
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                with socket.socket() as s:
                    if s.connect_ex(("127.0.0.1", p)) != 0:
                        break
                time.sleep(.1)
            else:
                raise AssertionError("service still listening after shutdown")
        check("launcher shutdown releases viewer and engine ports", True)
        proc, job, base = start(home, port, engine_port)
        try:
            restarted_catalog = request(base, "/api/engine/families")[1]
            check("restart preserves example without duplicate versions",
                  restarted_catalog["default"] == example_family
                  and set(restarted_catalog["families"]) == {example_family, saved["family"]})
            check("saved strategy persists after restart", saved["family"] in json.dumps(request(base, "/api/engine/strategy-list")[1]))
            check("retained replay unchanged after restart", request(base, f"/api/runs/{rid}/replay")[1] == replay)
            check("no private activation identity created", not (home / "identity.json").exists())
        finally:
            runtime.kill_job_contained(proc, job)
    print("Local source-install smoke test passed (real engine, synthetic data; no live model).")


if __name__ == "__main__":
    main()
