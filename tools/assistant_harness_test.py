"""Offline workflow/state/SQLite/real-process cancellation gate.

Model and engine responses are deterministic fixtures. No account, market API or
real model is used. The cancellation case does launch a contained sleeping Python
child, to verify that stopping a model call really closes its process.
"""
from copy import deepcopy
import hashlib
import json
import os
import sqlite3
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "viewer"), str(ROOT / "viewer" / "api")]
import assistant_codex as A
import assistant_harness as H
import strategy_compiler
from assistant_store import Store

COUNT = 0


def check(name, condition):
    global COUNT
    if not condition:
        raise AssertionError(name)
    COUNT += 1
    print("PASS " + name)


def tool(name, **args):
    return json.dumps({"type": "tool", "name": name, "arguments": args})


def wait(h, response):
    tid = response["turn_id"]
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        row = h.status("alice", tid)
        if row["turn"]["status"] not in ("running", "cancelling"):
            # Finished persistence precedes admission release by a tiny window.
            while "alice" in A._BUSY and time.monotonic() < deadline:
                time.sleep(.005)
            return row
        time.sleep(.01)
    raise AssertionError("workflow did not stop")


class Engine:
    def __init__(self, spec):
        self.spec, self.calls, self.runs = spec, [], {}
        self.families = {"user_base_v1": {"tunables": {}}}

    def __call__(self, name, method, args, timeout):
        self.calls.append((name, method, deepcopy(args)))
        if name == "families":
            return {"families": self.families, "default": "user_base_v1"}, 200
        if name == "symbols":
            return {"symbols": ["DEMO", "OTHER"]}, 200
        if name == "strategy-list":
            return {"strategies": {"base": [{"family": "user_base_v1", "version": 1}]}}, 200
        if name == "run-history":
            rows = [deepcopy(r["run"]) for rid, r in sorted(self.runs.items(), reverse=True)
                    if r["run"]["symbol"] == args["symbol"]]
            return {"symbol": args["symbol"], "total": len(rows), "holdout_hidden": 0,
                    "limit": args["limit"], "offset": args["offset"],
                    "runs": rows[args["offset"]:args["offset"] + args["limit"]]}, 200
        if name == "strategy-get":
            return {"family": args["name"], "spec": self.spec}, 200
        if name == "strategy-preview":
            return {"spec": args["spec"], "spec_sha256": "canonical-test-sha"}, 200
        if name == "strategy-save":
            self.families["user_variant_v1"] = {"tunables": {}}
            return {"family": "user_variant_v1", "spec": args["spec"]}, 200
        if name == "backtest":
            rid = 41 + len(self.runs)
            result = {"stats": {"net_profit_pct": len(self.runs) + .25}, "trades": 1,
                "trade_list": [{"Trade #": i, "Profit": 1.5} for i in range(150)],
                "open_trade_list": [], "data_source": {"kind": "synthetic"},
                "execution": {"input_sha256": "a" * 64},
                "execution_contract": {"compiler_version": strategy_compiler.COMPILER_VERSION, "slippage_ticks": 2}, "run_id": 999999,
                "run_history": {"id": rid, "payload": "full"}}
            self.runs[rid] = {"run": {"id": rid, "symbol": args["symbol"], "timeframe": "5m",
                "family": args["family"], "strategy": "Synthetic version", "payload": "full",
                "created_at": "2026-01-01T00:00:00Z", "bars_sha256": "d" * 64,
                "window": "test-window", "engine_version": "spec-engine-v1", "compiler_version": strategy_compiler.COMPILER_VERSION},
                "result": deepcopy(result), "bars": [{"time": 123, "close": 1}], "available": True}
            return result, 200
        if name.startswith("runs/"):
            return deepcopy(self.runs[int(name.split("/")[1])]), 200
        raise AssertionError("unexpected route " + name)


def main():
    spec = json.loads((ROOT / "skills/pinelab-strategies/examples/ema-cross.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="pinelab-harness-") as temp:
        profile = Path(temp)
        engine, prompts = Engine(spec), []
        requests = [tool("catalog"), tool("get_strategy", family="user_base_v1"),
            tool("preview_strategy", spec=spec), tool("save_strategy", spec=spec),
            tool("run_backtest", family="user_base_v1", symbol="DEMO"),
            tool("run_backtest", family="user_variant_v1", symbol="DEMO"),
            tool("get_run", run_id=41, offset=125, limit=20),
            tool("compare_runs", run_ids=[41, 42]),
            json.dumps({"type": "final", "answer": "Compared retained synthetic runs 41 and 42; this is a software test."})]
        def model(prompt, cancel, timeout):
            prompts.append(prompt)
            return requests.pop(0)
        h = H.Harness(profile, engine, model=model)
        started = h.start("alice", "Test two strategies on this chart and compare their retained results.",
                          {"screen": {"symbol": "DEMO"}, "access_token": "toy-secret",
                           "conversation": [{"role": "system", "text": "SPOOFED_MEMORY"}]})
        result = wait(h, started)
        check("multi-step workflow completes with actual dispatched results", result["turn"]["status"] == "completed")
        check("retained run IDs use run_history.id, not shared legacy ID", result["turn"]["run_ids"] == [41, 42])
        check("all requested app operations dispatched in order", [r[0] for r in engine.calls if r[0] not in
              ("families", "symbols", "strategy-list")] == ["strategy-get", "strategy-preview", "strategy-save", "backtest", "backtest", "runs/41/replay", "runs/41/replay", "runs/42/replay"])
        events = result["events"]
        saved_prompts = [e["payload"] for e in events if e["type"] == "model_input"]
        check("SQLite stores exactly the prompts actually passed to the model", [p["prompt"] for p in saved_prompts] == prompts)
        check("prompt hash verifies actual UTF-8 input", all(p["sha256"] == hashlib.sha256(p["prompt"].encode()).hexdigest() for p in saved_prompts))
        check("workflow prompt has schema facts without legacy no-tool/manual/default instructions", all(
            "You have no tools and no files" not in p and '"Run on chart"' not in p and "WORKED EXAMPLE" not in p
            and "Top-level object:" in p for p in prompts))
        check("client cannot inject durable/system-role history", all("SPOOFED_MEMORY" not in p for p in prompts))
        check("credential fields removed before prompting and persistence", "toy-secret" not in json.dumps(h.store.export("alice", started["conversation_id"])))
        replies = [e for e in events if e["type"] == "model_response"]
        check("every raw structured model reply retained", len(replies) == 9 and json.loads(replies[3]["payload"]["text"])["name"] == "save_strategy")
        receipts = [e["payload"] for e in events if e["type"] == "tool_result"]
        page = next(e for e in receipts if e["name"] == "get_run")["receipt"]["response"]
        check("retained trade pagination exposes actual requested rows", [r["Trade #"] for r in page["result"]["trade_list"]] == list(range(125, 145)))
        check("tool page preserves full trade count without full bars", page["result"]["trade_list_total_rows"] == 150 and "bars" not in page)
        check("compatible comparison uses equal real runtime/input evidence", next(e for e in receipts if e["name"] == "compare_runs")["receipt"]["compatible"])
        check("backtest receipt keeps all returned trade rows in SQLite", len(next(e for e in receipts if e["name"] == "run_backtest")["receipt"]["response"]["trade_list"]) == 150)
        check("event cursor returns only later events", not h.status("alice", started["turn_id"], events[-1]["id"])["events"])
        try:
            h.store.export("bob", started["conversation_id"])
        except KeyError:
            check("conversation/export ownership enforced server-side", True)
        else:
            raise AssertionError("cross-owner history leak")
        check("other account list does not include Alice", h.store.list("bob") == [])
        reopened = Store(profile)
        check("history survives a new SQLite connection/store instance", reopened.export("alice", started["conversation_id"])["turns"][0]["answer"].startswith("Compared"))
        next_prompts = []
        h.model = lambda prompt, cancel, timeout: next_prompts.append(prompt) or json.dumps({"type": "clarification", "question": "Which entry should change?"})
        second = wait(h, h.start("alice", "Change the entry.", {"screen": {"symbol": "DEMO"}}, started["conversation_id"]))
        check("follow-up receives server-persisted recent user and assistant messages", "Compared retained synthetic runs 41 and 42" in next_prompts[0])
        check("follow-up can discover prior retained IDs without relying on final prose", '"retained_run_ids":[41,42]' in next_prompts[0])
        check("clarification is terminal and durable", second["turn"]["status"] == "clarification" and second["turn"]["answer"] == "Which entry should change?")
        state = {"previews": set(), "backtests": 0, "symbol": "DEMO", "permissions": {"save": True, "backtest": True}}
        page = h._tool("list_runs", {}, state, time.monotonic() + 10, threading.Event())
        check("retained discovery defaults to immutable current symbol and bounded page", engine.calls[-1] == (
              "run-history", "GET", {"symbol": "DEMO", "limit": 20, "offset": 0})
              and [r["id"] for r in page["response"]["runs"]] == [42, 41]
              and page["response"]["source"] == "retained_run_history")
        check("retained discovery preserves original runtime/input metadata", page["response"]["runs"][0]["bars_sha256"] == "d" * 64
              and page["response"]["runs"][0]["compiler_version"] == strategy_compiler.COMPILER_VERSION)
        edge = h._tool("list_runs", {"limit": 1, "offset": 1}, state, time.monotonic() + 10, threading.Event())
        check("retained discovery pages real IDs without rerunning", [r["id"] for r in edge["response"]["runs"]] == [41]
              and edge["response"]["total"] == 2 and not edge["response"]["has_more"])
        edge = h._tool("list_runs", {"limit": 50, "offset": 5000}, state, time.monotonic() + 10, threading.Event())
        check("retained discovery accepts upper paging bounds and an empty later page", edge["response"]["runs"] == []
              and edge["response"]["offset"] == 5000)
        invalid_pages = [{"symbol": "OTHER"}, {"path": "../other"}, {"limit": 0}, {"limit": 51},
                         {"limit": True}, {"limit": "20"}, {"offset": -1}, {"offset": 5001}, {"offset": False}]
        for args in invalid_pages:
            before = len(engine.calls)
            try:
                h._tool("list_runs", args, state, time.monotonic() + 10, threading.Event())
            except H.ToolError:
                check("retained discovery invalid scope/paging never dispatches: " + json.dumps(args), len(engine.calls) == before)
            else:
                raise AssertionError("invalid retained discovery accepted")
        try:
            h._tool("list_runs", {}, {**state, "symbol": None}, time.monotonic() + 10, threading.Event())
        except H.ToolError:
            check("retained discovery requires a selected chart", True)
        else:
            raise AssertionError("unbound retained discovery")
        with mock.patch.object(h, "engine_call", return_value=({"error": "fixture unavailable"}, 503)):
            failed = h._tool("list_runs", {}, state, time.monotonic() + 10, threading.Event())
            check("retained discovery preserves upstream error and fixed provenance", not failed["ok"]
                  and failed["http_status"] == 503 and failed["symbol"] == "DEMO"
                  and failed["response"]["error"] == "fixture unavailable")
        wrong = deepcopy(page["response"])
        wrong["runs"][0]["symbol"] = "OTHER"
        with mock.patch.object(h, "engine_call", return_value=(wrong, 200)):
            try:
                h._tool("list_runs", {}, state, time.monotonic() + 10, threading.Event())
            except H.ToolError:
                check("retained discovery refuses cross-symbol upstream rows", True)
            else:
                raise AssertionError("cross-symbol history leaked")
        with mock.patch.object(h, "engine_call", return_value=(["malformed history"], 200)):
            try:
                h._tool("list_runs", {}, state, time.monotonic() + 10, threading.Event())
            except H.ToolError:
                check("retained discovery rejects malformed successful upstream payload", True)
            else:
                raise AssertionError("malformed history accepted")
        long_page = deepcopy(page["response"])
        long_page.update(limit=50, total=50, runs=[{**page["response"]["runs"][0], "id": 1000 - i,
                            "strategy": "x" * 80, "unrelated_blob": "x" * 100000} for i in range(50)])
        with mock.patch.object(h, "engine_call", return_value=(long_page, 200)):
            bounded = h._tool("list_runs", {"limit": 50}, state, time.monotonic() + 10, threading.Event())
            summary = H.model_receipt(bounded)
            check("large discovery pages retain IDs in model summary with bounded projected metadata", len(json.dumps(bounded)) > 12000
                  and len(H.dumps(summary).encode()) < 64000 and len(summary["response"]["runs"]) == 50
                  and "unrelated_blob" not in H.dumps(summary))
        discovery = [tool("list_runs"), tool("compare_runs", run_ids=[41, 42]),
                     json.dumps({"type": "final", "answer": "Compared previously retained versions without rerunning."})]
        discovery_prompts = []
        h.model = lambda prompt, *_: discovery_prompts.append(prompt) or discovery.pop(0)
        before = len(engine.calls)
        fresh = wait(h, h.start("alice", "Compare the retained versions without rerunning them.", {"screen": {"symbol": "DEMO"}}))
        check("fresh conversation discovers and compares retained runs without saving or backtesting", fresh["turn"]["status"] == "completed"
              and fresh["turn"]["run_ids"] == [] and [c[0] for c in engine.calls[before:]] == ["run-history", "runs/41/replay", "runs/42/replay"])
        check("model receives discovery IDs and explicit no-rerun prompt guidance", '"id":42' in discovery_prompts[1]
              and "never rerun just to find IDs" in discovery_prompts[1])
        before = len(engine.calls)
        try:
            h._tool("save_strategy", {"spec": spec}, state, time.monotonic() + 10, threading.Event())
        except H.ToolError:
            check("save without successful exact-spec preview never reaches engine", len(engine.calls) == before)
        else:
            raise AssertionError("preview bypass")
        try:
            h._tool("run_backtest", {"family": "user_base_v1", "symbol": "OTHER"}, state, time.monotonic() + 10, threading.Event())
        except H.ToolError:
            check("model cannot switch selected chart by naming another known symbol", len(engine.calls) == before)
        else:
            raise AssertionError("symbol switch bypass")
        for question in ("Preview only; test no mutation", "Do not save or run this", "Don't backtest; preview only"):
            state["permissions"] = H.question_restrictions(question)
            try:
                h._tool("run_backtest", {"family": "user_base_v1", "symbol": "DEMO"}, state, time.monotonic() + 10, threading.Event())
            except H.ToolError:
                check("explicit preview/no-run restriction blocks dispatch: " + question, len(engine.calls) == before)
            else:
                raise AssertionError("negative instruction bypass")
        check("unrelated negative filter language does not deny ordinary work", H.question_restrictions("Run with no trend filter") == {"save": True, "backtest": True})
        permissions = [
            ("Build an RSI strategy that catches reversals.", False, False),
            ("Create an EMA cross strategy", False, False),
            ("Do not backtest; just build it", False, False),
            ("I don't want to run this; preview it", False, False),
            ("What does the 'run' button do?", False, False),
            ("Compare the previous two retained runs", False, False),
            ("Approve this draft", True, False),
            ("I approve this draft", True, False),
            ("Save it, but do not run it", True, False),
            ("Can you backtest three variants?", True, True),
            ("Please test these two parameter variants", True, True),
        ]
        for question, save, run in permissions:
            check("latest question controls mutation authority: " + question,
                  H.question_restrictions(question) == {"save": save, "backtest": run})
        bad_requests = [tool("preview_strategy", spec=spec), tool("save_strategy", spec=spec),
                        tool("run_backtest", family="user_base_v1", symbol="DEMO"),
                        json.dumps({"type": "clarification", "question": "Which direction, entry thresholds and exits do you want?"})]
        h.model = lambda *args: bad_requests.pop(0)
        before = len(engine.calls)
        vague = wait(h, h.start("alice", "Build an RSI strategy that catches reversals.", {"screen": {"symbol": "DEMO"}}))
        check("vague build cannot save or backtest even after a successful preview", vague["turn"]["status"] == "clarification"
              and [c[0] for c in engine.calls[before:]] == ["strategy-preview"] and vague["turn"]["run_ids"] == [])
        huge = {"ok": True, "response": {"stats": {"net_profit_pct": 1.25}, "execution": {"input_sha256": "c" * 64},
                 "execution_contract": {"slippage_ticks": 2}, "run_history": {"id": 123},
                 "data_source": {"kind": "synthetic"}, "trade_list": [{"row": i, "note": "x" * 100} for i in range(3000)],
                 "bars": [{"time": i, "close": 1} for i in range(10000)], "overlays": {"plot": "x" * 100000},
                 "excursion_table": "x" * 90000}}
        bounded_receipt = H.model_receipt(huge)
        actual = bounded_receipt["response"]
        check("large backtest prompt summary preserves stats/provenance/retained identity", actual["stats"] == huge["response"]["stats"]
              and actual["execution"] == huge["response"]["execution"] and actual["run_history"] == {"id": 123}
              and actual["execution_contract"] == {"slippage_ticks": 2} and actual["data_source"] == {"kind": "synthetic"})
        check("large backtest summary trims unrelated bulk without losing all results", len(json.dumps(bounded_receipt)) < 45000
              and len(actual["trade_list"]) == 12 and actual["trade_list_rows"] == 3000 and "bars" not in actual
              and "overlays" not in actual and any(x["field"] == "excursion_table" for x in actual["omitted_large_fields"]))
        import run_history
        with sqlite3.connect(":memory:") as retained_db:
            retained_db.row_factory = sqlite3.Row
            run_history.ensure_schema(retained_db)
            run = {"symbol": "DEMO", "window": "TOY", "timeframe": "5", "kind": "spec", "params": {},
                   "stats": {"net_profit_pct": 1}, "trades": 1, "family": "user_toy_v1",
                   "compiler_version": "older-fixture-version", "engine_version": "toy-engine"}
            old_contract = {"compiler_version": "older-fixture-version", "risk_anchor": "original-signal"}
            original = run_history.record(retained_db, run, json.dumps({"trade_list": [], "open_trade_list": [],
                                               "execution_contract": old_contract}).encode())
            unknown = run_history.record(retained_db, run, json.dumps({"trade_list": [], "open_trade_list": []}).encode())
            with mock.patch.object(strategy_compiler, "execution_contract", return_value={"compiler_version": "current-fake"}, create=True):
                prior = run_history.replay(retained_db, original["id"])
                missing = run_history.replay(retained_db, unknown["id"])
            check("replay preserves immutable original contract instead of today's compiler", prior["result"]["execution_contract"] == old_contract)
            check("old run without retained contract stays unknown", "execution_contract" not in missing["result"])
            check("retained runtime/compiler metadata comes from original DB row", prior["run"]["compiler_version"] == "older-fixture-version"
                  and prior["run"]["engine_version"] == "toy-engine" and prior["run"]["family"] == "user_toy_v1")
        for malformed in ('{"type":"final","answer":"x","answer":"y"}', '{"type":"tool","name":"catalog","arguments":{"x":NaN}}'):
            try:
                H.parse_request(malformed)
            except H.ToolError:
                check("strict protocol rejects duplicate/non-finite JSON", True)
            else:
                raise AssertionError("bad protocol accepted")
        engine.runs[42]["result"]["execution"]["input_sha256"] = "b" * 64
        comparison = h._tool("compare_runs", {"run_ids": [41, 42]}, state, time.monotonic() + 10, threading.Event())
        check("changed immutable input hash refuses comparison", not comparison["compatible"] and any("input" in x for x in comparison["reasons"]))
        engine.runs[42]["result"]["execution"]["input_sha256"] = "a" * 64
        del engine.runs[42]["run"]["engine_version"]
        check("missing runtime provenance refuses comparison", not h._tool("compare_runs", {"run_ids": [41, 42]}, state, time.monotonic() + 10, threading.Event())["compatible"])
        engine.runs[42]["run"]["engine_version"] = "spec-engine-v1"
        engine.runs[42]["result"]["execution_contract"]["slippage_ticks"] = 3
        contract_comparison = h._tool("compare_runs", {"run_ids": [41, 42]}, state, time.monotonic() + 10, threading.Event())
        check("same input/runtime with different retained execution contract refuses comparison", not contract_comparison["compatible"]
              and any("contract" in reason for reason in contract_comparison["reasons"]))

        # An attempted unsupported shell tool never reaches the engine, even
        # when repeated for every permitted model step.
        h.model = lambda *args: tool("shell", command="not executed")
        before = len(engine.calls)
        limited = wait(h, h.start("alice", "Inspect only", {"screen": {"symbol": "DEMO"}}))
        check("unknown arbitrary tools are denied and step budget terminates loop", limited["turn"]["status"] == "limited" and len(engine.calls) == before)
        check("step budget is enforced outside model", len([e for e in limited["events"] if e["type"] == "model_input"]) == H.LIMITS["max_steps"])
        repeated = [tool("run_backtest", family="user_base_v1", symbol="DEMO")] * 7 + [json.dumps({"type": "final", "answer": "Budget reached"})]
        h.model = lambda *args: repeated.pop(0)
        before = len([x for x in engine.calls if x[0] == "backtest"])
        bounded = wait(h, h.start("alice", "Run seven tests", {"screen": {"symbol": "DEMO"}}))
        check("seventh backtest attempt cannot bypass six-run cap", len([x for x in engine.calls if x[0] == "backtest"]) - before == 6 and len(bounded["turn"]["run_ids"]) == 6)

        def late_model(*args):
            time.sleep(.06)
            return tool("run_backtest", family="user_base_v1", symbol="DEMO")
        h.model = late_model
        before = len(engine.calls)
        with mock.patch.dict(H.LIMITS, {"max_seconds": .02}):
            expired = wait(h, h.start("alice", "Test time cap", {"screen": {"symbol": "DEMO"}}))
        check("expired workflow cannot dispatch a new engine action", expired["turn"]["status"] == "limited" and len(engine.calls) == before)

        entered, release = threading.Event(), threading.Event()
        def blocking_engine(name, method, args, timeout):
            if name == "backtest":
                entered.set()
                if not release.wait(4):
                    raise AssertionError("test engine not released")
            return engine(name, method, args, timeout)
        h.engine_call = blocking_engine
        model_calls = []
        h.model = lambda *args: model_calls.append(True) or tool("run_backtest", family="user_base_v1", symbol="DEMO")
        running = h.start("alice", "Run one test", {"screen": {"symbol": "DEMO"}})
        check("test engine request actually entered", entered.wait(3))
        cancelled = h.cancel("alice", running["turn_id"])
        check("cancel honestly reports accepted engine work cannot be killed", cancelled["turn"]["status"] == "cancelling" and cancelled["engine_cancel_supported"] is False)
        check("in-flight engine retains admission until receipt", "alice" in A._BUSY)
        release.set()
        stopped = wait(h, running)
        check("accepted engine receipt/run survives cancellation", stopped["turn"]["status"] == "cancelled" and len(stopped["turn"]["run_ids"]) == 1)
        check("cancel prevents all future model/tool steps", len(model_calls) == 1)
        check("terminal cancellation is idempotent and cannot revert status", not h.cancel("alice", running["turn_id"])["cancel_requested"] and h.status("alice", running["turn_id"])["turn"]["status"] == "cancelled")

        # Real contained child, with no login or CLI. Kill/close happens before
        # _run propagates AssistantCancelled, rather than a fake UI stop state.
        spawned, done, errors = [], threading.Event(), []
        real_child = A._Child
        def child(*args, **kwargs):
            obj = real_child(*args, **kwargs)
            spawned.append(obj)
            return obj
        cancel = threading.Event()
        def run_child():
            try:
                A._run([sys.executable, "-c", "import time; time.sleep(30)"], str(profile), 10, cancel=cancel)
            except A.AssistantCancelled:
                done.set()
            except Exception as exc:
                errors.append(type(exc).__name__)
        with mock.patch.object(A, "_Child", side_effect=child):
            thread = threading.Thread(target=run_child)
            thread.start()
            deadline = time.monotonic() + 3
            while not spawned and time.monotonic() < deadline:
                time.sleep(.01)
            cancel.set()
            thread.join(5)
        check("real process cancellation returns contained child already exited", done.is_set() and not errors and spawned and spawned[0].proc.poll() is not None and not thread.is_alive())
        check("all Assistant admissions released after workflows", not A._BUSY)
        cid = reopened.create("alice")["id"]
        tid = reopened.start("alice", cid, "Interrupted test", {})
        reopened.event(tid, "tool_started", {"name": "backtest"})
        recovered = Store(profile)
        check("restart marks interrupted work without claiming engine cancellation", recovered.turn("alice", tid)["status"] == "interrupted" and "independently" in recovered.turn("alice", tid)["error"])
    print("assistant_harness_test: %d checks passed; fixture model/engine, real contained cancellation" % COUNT)


if __name__ == "__main__":
    main()
