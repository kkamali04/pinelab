"""Long-turn exact-fact retention with large synthetic receipts; no model/engine process."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "viewer"), str(ROOT / "viewer" / "api"), str(ROOT / "tools")]
import assistant_harness as H
import strategy_compiler
from assistant_harness_test import Engine, tool, wait

COUNT = 0


def check(name, condition):
    global COUNT
    assert condition, name
    COUNT += 1
    print("PASS " + name)


class LargeEngine(Engine):
    def __init__(self, spec):
        super().__init__(spec)
        self.attempts, self.successes = 0, []

    def __call__(self, name, method, args, timeout):
        if name == "backtest":
            self.attempts += 1
            if self.attempts == 2:
                self.calls.append((name, method, deepcopy(args)))
                return {"error": "Synthetic conversion failure; no run created"}, 502
            result, status = super().__call__(name, method, args, timeout)
            rid = result["run_history"]["id"]
            result.update(symbol=args["symbol"], family=args["family"], params={"variant": self.attempts},
                          stats={"net_profit": 100 * rid, "net_profit_pct": rid / 100,
                                 "profit_factor": rid / 10, "win_rate_pct": 40 + rid / 10,
                                 "max_drawdown_pct": rid / 1000, "winning_trades": rid, "losing_trades": 3},
                          stats_units={"net_profit": "USD", "net_profit_pct": "%", "win_rate_pct": "%", "max_drawdown_pct": "%"},
                          stats_exposure={"net_profit_pct": "initial_capital", "win_rate_pct": "closed_trades"},
                          execution_contract=strategy_compiler.execution_contract(),
                          trade_list=[{"Trade #": i, "Profit": 1.5, "note": "Invented trade fixture " * 12} for i in range(5000)],
                          overlays={"large_synthetic_plot": "x" * 1200000})
            self.runs[rid]["result"] = deepcopy(result)
            self.successes.append(deepcopy(result))
            return result, status
        return super().__call__(name, method, args, timeout)


def app_data(prompt):
    return json.loads(prompt.split("<<<APP_DATA\n", 1)[1].split("\nAPP_DATA>>>", 1)[0])


def main():
    spec = json.loads((ROOT / "skills/pinelab-strategies/examples/ema-cross.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="pine-summary-") as td:
        engine, contexts = LargeEngine(spec), []
        steps = [tool("run_backtest", family="user_base_v1", symbol="DEMO") for _ in range(4)]
        steps += [tool("catalog"), tool("get_strategy", family="user_base_v1"), tool("list_runs"),
                  tool("get_run", run_id=41), tool("catalog"), tool("list_runs", limit=1),
                  tool("compare_runs", run_ids=[41, 42, 43])]
        steps.append(json.dumps({"type": "final", "answer": "Used all three recorded successful run metrics; one earlier backtest failed."}))
        def model(prompt, cancel, timeout):
            contexts.append(app_data(prompt))
            return steps.pop(0)
        h = H.Harness(Path(td), engine, model=model)
        result = wait(h, h.start("alice", "Backtest three variants and compare the retained results.", {
            "screen": {"symbol": "DEMO"}, "turn_successful_runs": [{"run_id": 999999, "stats": {"net_profit": 999999}}],
            "turn_backtest_failures": [{"error": "invented client failure"}]}))
        final = contexts[-1]
        check("twelve-step workflow completes with eleven operations and three successes", result["turn"]["status"] == "completed"
              and len(contexts) == 12 and result["turn"]["run_ids"] == [41, 42, 43])
        check("each successful raw receipt exceeds one megabyte", len(engine.successes) == 3
              and all(len(H.dumps(r).encode()) > 1000000 for r in engine.successes))
        check("old successful receipts actually leave the bounded rolling window", len(final["app_tool_receipts"]) <= 6
              and not any(r.get("tool") == "run_backtest" for r in final["app_tool_receipts"]))
        ledger = final["turn_successful_runs"]
        check("all successful IDs remain in independent server ledger", [r["run_id"] for r in ledger] == [41, 42, 43])
        check("first and all actual metrics, units and exposures survive exactly", all(
            summary["stats"] == raw["stats"] and summary["stats_units"] == raw["stats_units"]
            and summary["stats_exposure"] == raw["stats_exposure"] and summary["trades"] == raw["trades"]
            for summary, raw in zip(ledger, engine.successes)))
        check("exact original input, contract and synthetic provenance survive", all(
            r["execution"]["input_sha256"] == "a" * 64
            and r["execution_contract"] == strategy_compiler.execution_contract()
            and r["data_source"] == {"kind": "synthetic"} for r in ledger))
        check("client cannot fabricate server run ledger or failure memory", "999999" not in H.dumps(ledger)
              and "invented client failure" not in H.dumps(final["turn_backtest_failures"]))
        check("early failed request remains explicit beyond rolling window", len(final["turn_backtest_failures"]) == 1
              and final["turn_backtest_failures"][0]["receipt"]["http_status"] == 502
              and "no run created" in final["turn_backtest_failures"][0]["receipt"]["response"]["error"])
        compared = next(x["result"] for x in final["app_tool_receipts"] if x.get("tool") == "compare_runs")
        check("comparison projection preserves every run and metrics without whole-runs omission", compared["compatible"]
              and [r["run_id"] for r in compared["runs"]] == [41, 42, 43]
              and all(r["stats"] == raw["stats"] and r["stats_units"] == raw["stats_units"]
                      for r, raw in zip(compared["runs"], engine.successes)))
        check("final facts and rolling receipts remain bounded", len(H.dumps(ledger).encode()) < 48000
              and len(H.dumps(compared).encode()) < 64000 and len(H.dumps(final["app_tool_receipts"]).encode()) < 72000)
        check("SQLite retains full raw trades and overlays separately", all(
            len(e["payload"]["receipt"]["response"]["trade_list"]) == 5000
            and len(e["payload"]["receipt"]["response"]["overlays"]["large_synthetic_plot"]) == 1200000
            for e in result["events"] if e["type"] == "tool_result" and e["payload"]["name"] == "run_backtest"
            and e["payload"]["receipt"]["ok"]))
        check("recorded deterministic run facts match actual later prompt ledger", [e["payload"] for e in result["events"]
              if e["type"] == "successful_run_facts"] == ledger)
        missing = H.run_facts({"run_history": {"id": 9}})
        check("missing original metrics/units/contracts remain unknown", missing["stats"] is None
              and missing["stats_units"] is None and missing["execution_contract"] is None)
        bulky = {**engine.successes[0], "stats": {**engine.successes[0]["stats"], "huge_extension": ["x" * 100000]},
                 "execution_contract": {"huge": "x" * 100000}, "data_source": {"huge": "x" * 100000}}
        compact = H.run_facts(bulky)
        check("oversized extensions cannot evict known metrics or invent a contract", compact["stats"]["net_profit_pct"] == bulky["stats"]["net_profit_pct"]
              and compact["stats"]["summary_omissions"]["field_count"] == 1
              and compact["execution_contract"]["omitted_from_summary"] and len(H.dumps(compact).encode()) < 16000)
        incompatible = H.model_receipt({"compatible": False, "reasons": ["different input"], "scope": "fixture",
            "runs": [{"run": {"id": i}, **{k: bulky[k] for k in ("stats", "execution", "execution_contract", "data_source")}}
                     for i in range(1, 7)]})
        check("six-row incompatible comparisons preserve reasons, all IDs and core metrics within budget", not incompatible["compatible"]
              and incompatible["reasons"] == ["different input"] and len(incompatible["runs"]) == 6
              and all(r["stats"]["net_profit_pct"] == bulky["stats"]["net_profit_pct"] for r in incompatible["runs"])
              and len(H.dumps(incompatible).encode()) < 64000)
        stress = {"run": {k: "r" * 40 for k in ("symbol", "family", "strategy", "window", "timeframe", "created_at", "engine_version")},
                  "stats": {**{k: "m" * 55 for k in H._METRIC_PRIORITY}, "net_profit_pct": 1.25},
                  "stats_units": {k: "u" * 20 for k in H._METRIC_PRIORITY},
                  "stats_exposure": {k: "e" * 20 for k in H._METRIC_PRIORITY},
                  "execution_contract": {"summary": "c" * 3500}, "params": {"fixture": "v" * 1000},
                  "data_source": {"provenance": "d" * 800}, "benchmark_questions": ["b" * 800],
                  "execution": {k: "p" * 80 for k in ("input_sha256", "ohlcv_container_sha256", "ohlcv_values_sha256",
                      "source_input_sha256", "digest_covers", "digest_scope", "ohlcv_values_scope", "reader_lossless_prices",
                      "hlc_quantised", "ran_from_csv", "cache_was_stale", "conversion_compat", "input_comparison")}}
        stress_summary = H.model_receipt({"compatible": False, "reasons": ["fixture"], "scope": "fixture",
            "runs": [{**stress, "run": {**stress["run"], "id": i}} for i in range(1, 7)]})
        check("size fallback keeps every row/core metric instead of dropping comparison", stress_summary.get("summary_reduced")
              and len(H.dumps(stress_summary).encode()) < 64000 and [r["run_id"] for r in stress_summary["runs"]] == list(range(1, 7))
              and all(r["stats"]["net_profit_pct"] == 1.25 for r in stress_summary["runs"]))
    print("assistant_summary_test: %d checks passed; fixture model and large synthetic engine receipts" % COUNT)


if __name__ == "__main__":
    main()
