"""Real-engine checks for the disclosed signal, risk and EOD contract.

All prices are invented. The pending-limit probe is trusted test code added to
a generated script; the mutation control never changes application source.
"""
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "viewer/api")]
import strategy_compiler as compiler
import strategy_registry as registry
import strategy_spec as schema
from pinelab_strategy_fixtures import Fixture, bar_on, read_trades, run_pyne, write_bars

CHECKS = 0

def check(name, condition):
    global CHECKS
    CHECKS += 1
    if not condition:
        raise AssertionError(name)
    print("PASS " + name, flush=True)

def spec():
    return {"spec_version": 1, "name": "Synthetic boundary fixture", "direction": "long",
            "indicators": [{"id": "display", "kind": "sma", "source": "close", "length": 2}],
            "entry": {"long": {"condition": {
                "op": "gt", "left": {"price": "close"}, "right": {"const": 10}}}},
            "exits": {"end_of_day": True, "max_bars": 2000}}

def main():
    contract = compiler.execution_contract()
    preview = registry.preview(json.dumps(spec()))
    check("preview uses the shared execution contract", preview["execution_contract"] == contract)
    check("risk anchor and frozen ATR are explicit", contract["risk"] == {
        "price_reference": "signal_close", "atr_reference": "signal_bar",
        "distances": "fixed_at_signal", "rounding": "nearest_instrument_tick"})
    check("size and modeled costs are explicit", contract["position"]["quantity"] == 100
          and contract["position"]["initial_capital"] == 500000
          and contract["costs"] == {"commission_type": "percent", "commission_value": 0, "slippage_ticks": 2})
    check("entry restriction coincides with flatten boundary", contract["session"]["entry_submission_end_minutes_before_close"] ==
          contract["session"]["flatten_submit_minutes_before_close"] == 10)
    with tempfile.TemporaryDirectory(prefix="pinelab-registry-upgrade-") as td:
        with patch.object(registry, "STRATEGY_DIR", Path(td)):
            saved = registry.save_spec(json.dumps(spec()))
            family = saved["family"]
            canonical_path = Path(td) / (family + ".json")
            canonical_bytes = canonical_path.read_bytes()
            stale_script = Path(saved["script_path"])
            stale_script.write_text('# Obsolete generated artifact from a prior compiler\nraise RuntimeError("must never execute")\n', encoding="utf-8")
            (Path(td) / (family + ".tunables.json")).write_text('{}', encoding="utf-8")
            refreshed = registry.ensure_script(family).read_text(encoding="utf-8")
            expected, _ = compiler.compile_spec(registry.load_spec(family), registry.load_spec(family)["name"])
            check("existing family regenerates the current compiler artifact", refreshed == expected
                  and f"v{compiler.COMPILER_VERSION}" in refreshed and "must never execute" not in refreshed)
            check("compiler upgrade preserves canonical version and identity", canonical_path.read_bytes() == canonical_bytes
                  and registry.list_user_families() == [family])
    warmup = bar_on("2026-01-02", 14, 30, 1, 1, 1, 1)
    for signal_minute in (40, 45, 50):
        bars = [warmup] + [bar_on("2026-01-05", 20, minute, price, price, price, price)
                            for minute in (30, 35, 40, 45, 50, 55)
                            for price in (100 if minute >= signal_minute else 1,)]
        with Fixture(f"zzcontract{signal_minute}", spec(), bars) as fixture:
            entries = [r for r in fixture.trades if r["Type"] == "Entry long"]
            exits = [r for r in fixture.trades if r["Type"] == "Exit long"]
            if signal_minute < 50:
                check(f"15:{signal_minute} signal is accepted", len(entries) == 1)
                check(f"15:{signal_minute} fills next available open", entries[0]["Date/Time"].startswith(f"2026-01-05T20:{signal_minute+5:02d}"))
                check(f"15:{signal_minute} position closes at 15:55", len(exits) == 1 and exits[0]["Date/Time"].startswith("2026-01-05T20:55"))
            else:
                check("15:50 signal cannot open a new position", not entries)

    # Plant a pending limit while flat before the flatten boundary. Without
    # unconditional cancellation it fills the next morning at the lower open.
    pending_spec = spec()
    pending_spec["entry"]["long"]["condition"]["right"]["const"] = 999
    canonical = schema.validate(pending_spec, mode="execute")
    generated, _ = compiler.compile_spec(canonical, canonical["name"])
    generated = generated.replace('    day_changed:',
        '    if bar_index == 1:\n        strategy.entry("pending", strategy.long, limit=50.0)\n    day_changed:', 1)
    compiler.ast_check(generated)
    pending_bars = [warmup,
        bar_on("2026-01-05", 20, 45, 100, 100, 100, 100),
        bar_on("2026-01-05", 20, 50, 100, 100, 100, 100),
        bar_on("2026-01-06", 14, 30, 40, 40, 40, 40),
        bar_on("2026-01-06", 14, 35, 40, 40, 40, 40)]
    for mutate in (False, True):
        with tempfile.TemporaryDirectory(prefix="pinelab-pending-contract-") as td:
            work = Path(td)
            csv_path, _ = write_bars(work / "data", "zzpending", pending_bars)
            script = work / "scripts/zzpending.py"
            script.parent.mkdir()
            source = generated
            if mutate:
                source = source.replace("if session_last:", "if session_last and strategy.position_size != 0:")
                source = source.replace("if session_last_missed:", "if session_last_missed and strategy.position_size != 0:")
            script.write_text(source, encoding="utf-8")
            _, trades = run_pyne(str(work), str(script), csv_path)
            entries = [r for r in read_trades(trades) if r["Type"] == "Entry long"]
            check("pending cancellation negative control fills overnight" if mutate else "flat EOD boundary cancels pending entry",
                  bool(entries) if mutate else not entries)

    # If both boundary bars are absent there is no event on which the engine
    # could flatten. Preserve and disclose the actual limitation.
    sparse = [warmup,
        bar_on("2026-01-05", 20, 40, 100, 100, 100, 100),
        bar_on("2026-01-05", 20, 45, 101, 101, 101, 101),
        bar_on("2026-01-06", 14, 30, 102, 102, 102, 102),
        bar_on("2026-01-06", 14, 35, 103, 103, 103, 103)]
    with Fixture("zzsparsecontract", spec(), sparse) as fixture:
        exits = [r for r in fixture.trades if r["Type"] == "Exit long"]
        check("sparse boundary data exposes overnight limitation", bool(exits)
              and exits[0]["Date/Time"].startswith("2026-01-06") and exits[0]["Signal"] == "stale overnight flat")
    check("contract discloses observed sparse-data limitation", "not guaranteed" in contract["session"]["missing_boundary_bars"].lower())
    print(f"Execution contract checks passed ({CHECKS}; real engine, synthetic data).")

if __name__ == "__main__":
    main()
