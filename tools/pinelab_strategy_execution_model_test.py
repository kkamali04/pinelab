'Original hand-calculated synthetic execution-model fixtures. Exercises validated compiler output in the actual pinned engine for signals, fills, exits, reversal, session boundaries and future invariance. No market-data results are used.'
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "viewer", "api"))
from pinelab_strategy_fixtures import (
    Fixture, bar, bar_on, write_bars, compile_and_write_script, run_pyne,
    read_trades, read_stats, approx,
)
import engine


def _ohlcv(f):
    return os.path.splitext(f.data_csv)[0] + ".ohlcv"

FAILURES = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILURES.append(name)
    return cond


WARMUP = bar(9, 13, 30, 1, 1, 1, 1)
GATE_ABOVE_10 = {"op": "gt", "left": {"price": "close"}, "right": {"const": 10.0}}


def _dummy_indicator():
    return {"id": "sma1", "kind": "sma", "source": "close", "length": 2}


def base_spec(direction, entry_cond_long=None, entry_cond_short=None,
               exits=None, indicators=None):
    entry = {}
    if entry_cond_long is not None:
        entry["long"] = {"condition": entry_cond_long}
    if entry_cond_short is not None:
        entry["short"] = {"condition": entry_cond_short}
    return {
        "spec_version": 1, "name": "fixture", "direction": direction,
        "indicators": indicators or [_dummy_indicator()],
        "entry": entry,
        "exits": exits or {"take_profit": None, "stop": None, "trailing": None,
                            "max_bars": 50, "indicator_exit": None, "end_of_day": True},
    }


def fx1_long():
    spec = base_spec("long", entry_cond_long=GATE_ABOVE_10,
                      exits={"take_profit": None, "stop": None, "trailing": None,
                             "max_bars": 2, "indicator_exit": None, "end_of_day": True})
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 101, 101, 101, 101),
            bar(10, 13, 40, 102, 102, 102, 102),
            bar(10, 13, 45, 103, 103, 103, 103)]
    with Fixture("zzfx1", spec, bars) as f:
        t = f.trades
        check("fx1_two_rows", len(t) == 2, t)
        if len(t) == 2:
            check("fx1_entry_fill_101_02", approx(t[0]["Price USD"], 101.02))
            check("fx1_exit_fill_102_98", approx(t[1]["Price USD"], 102.98))
            check("fx1_exit_reason_max_bars", t[1]["Signal"] == "max bars")
            check("fx1_pnl_196", approx(t[1]["Profit USD"], 196.00))
        check("fx1_commission_zero", f.stats.get("Commission paid", 0.0) == 0.0)


def fx2_short():
    spec = base_spec("short", entry_cond_short=GATE_ABOVE_10,
                      exits={"take_profit": None, "stop": None, "trailing": None,
                             "max_bars": 2, "indicator_exit": None, "end_of_day": True})
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 101, 101, 101, 101),
            bar(10, 13, 40, 102, 102, 102, 102),
            bar(10, 13, 45, 103, 103, 103, 103)]
    with Fixture("zzfx2", spec, bars) as f:
        t = f.trades
        check("fx2_two_rows", len(t) == 2, t)
        if len(t) == 2:
            check("fx2_entry_fill_100_98", approx(t[0]["Price USD"], 100.98))
            check("fx2_exit_fill_103_02", approx(t[1]["Price USD"], 103.02))
            check("fx2_pnl_minus_204", approx(t[1]["Profit USD"], -204.00))


def fx3_gap_through_stop():
    spec = base_spec("long", entry_cond_long=GATE_ABOVE_10,
                      exits={"take_profit": None, "stop": {"mode": "pct", "value": 2.0},
                             "trailing": None, "max_bars": 50, "indicator_exit": None,
                             "end_of_day": True})
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 101, 101, 101, 101),
            bar(10, 13, 40, 102, 103, 101, 102.5),
            bar(10, 13, 45, 95, 96, 90, 92)]
    with Fixture("zzfx3", spec, bars) as f:
        t = f.trades
        check("fx3_two_rows", len(t) == 2, t)
        if len(t) == 2:
            check("fx3_entry_fill", approx(t[0]["Price USD"], 101.02))
            check("fx3_gap_fill_94_98", approx(t[1]["Price USD"], 94.98))
            check("fx3_pnl_minus_604", approx(t[1]["Profit USD"], -604.00))


def fx4_stop_and_target_same_bar():
    spec = base_spec("long", entry_cond_long=GATE_ABOVE_10,
                      exits={"take_profit": {"mode": "pct", "value": 2.0},
                             "stop": {"mode": "pct", "value": 2.0},
                             "trailing": None, "max_bars": 50, "indicator_exit": None,
                             "end_of_day": True})
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 101, 101, 101, 101),
            bar(10, 13, 40, 102, 105, 95, 100)]
    with Fixture("zzfx4", spec, bars) as f:
        t = f.trades
        check("fx4_two_rows", len(t) == 2, t)
        if len(t) == 2:
            check("fx4_entry_fill", approx(t[0]["Price USD"], 101.02))
            check("fx4_target_wins_exactly_102", approx(t[1]["Price USD"], 102.00))


            check("fx4_exit_labelled_not_bare_id_B10",
                  t[1]["Signal"] == "stop or target (filled at the open)", t[1]["Signal"])
            check("fx4_exit_same_bar_as_touch", t[1]["Bar Index"] == "3")
            check("fx4_pnl_98", approx(t[1]["Profit USD"], 98.00))

            r = engine.relabel_open_gap_exits([dict(x) for x in t], _ohlcv(f))
            check("fx4_relabelled_take_profit_R5",
                  r[1]["Signal"] == "take profit (filled at the open)", r[1]["Signal"])


def fx5_stop_hit_on_entry_bar():
    spec = base_spec("long", entry_cond_long=GATE_ABOVE_10,
                      exits={"take_profit": None, "stop": {"mode": "pct", "value": 5.0},
                             "trailing": None, "max_bars": 50, "indicator_exit": None,
                             "end_of_day": True})
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 100, 101, 94, 99)]
    with Fixture("zzfx5", spec, bars) as f:
        t = f.trades
        check("fx5_two_rows", len(t) == 2, t)
        if len(t) == 2:
            check("fx5_entry_fill_100_02", approx(t[0]["Price USD"], 100.02))
            check("fx5_stop_fill_94_98", approx(t[1]["Price USD"], 94.98))
            check("fx5_exit_labelled_stop_loss_B10", t[1]["Signal"] == "stop loss", t[1]["Signal"])
            check("fx5_same_bar_as_entry", t[0]["Bar Index"] == t[1]["Bar Index"])
            check("fx5_pnl_minus_504", approx(t[1]["Profit USD"], -504.00))


def fx6_target_hit_on_entry_bar():
    spec = base_spec("long", entry_cond_long=GATE_ABOVE_10,
                      exits={"take_profit": {"mode": "pct", "value": 5.0}, "stop": None,
                             "trailing": None, "max_bars": 50, "indicator_exit": None,
                             "end_of_day": True})
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 100, 106, 99, 101)]
    with Fixture("zzfx6", spec, bars) as f:
        t = f.trades
        check("fx6_two_rows", len(t) == 2, t)
        if len(t) == 2:
            check("fx6_entry_fill_100_02", approx(t[0]["Price USD"], 100.02))
            check("fx6_target_fill_exactly_105", approx(t[1]["Price USD"], 105.00))
            check("fx6_same_bar_as_entry", t[0]["Bar Index"] == t[1]["Bar Index"])
            check("fx6_pnl_498", approx(t[1]["Profit USD"], 498.00))


def fx7_atr_frozen():
    spec = base_spec(
        "long", entry_cond_long=GATE_ABOVE_10,
        exits={"take_profit": None,
               "stop": {"mode": "atr", "value": 1.0, "atr_indicator": "atr1"},
               "trailing": None, "max_bars": 50, "indicator_exit": None, "end_of_day": True},
        indicators=[{"id": "atr1", "kind": "atr", "length": 2}])
    bars = [WARMUP,


            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 102, 110, 99, 108),
            bar(10, 13, 40, 105, 106, 60, 70),
            bar(10, 13, 45, 55, 56, 45, 48)]
    with Fixture("zzfx7", spec, bars) as f:
        t = f.trades
        check("fx7_two_rows", len(t) == 2, t)
        if len(t) == 2:
            check("fx7_entry_fill_102_02", approx(t[0]["Price USD"], 102.02))
            check("fx7_frozen_stop_fill_50_48", approx(t[1]["Price USD"], 50.48))
            check("fx7_pnl_minus_5154", approx(t[1]["Profit USD"], -5154.00))


def fx8_trailing():
    spec = base_spec(
        "long", entry_cond_long={"op": "gt", "left": {"indicator": "sma1"},
                                  "right": {"const": -1000000000.0}},
        exits={"take_profit": None, "stop": None,
               "trailing": {"mode": "pct", "value": 5.0},
               "max_bars": None, "indicator_exit": None, "end_of_day": True})
    bars = [bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 100, 100, 100, 100),
            bar(10, 13, 40, 100, 101, 100, 100),
            bar(10, 13, 45, 102, 108, 100, 101)]


    with Fixture("zzfx8", spec, bars) as f:
        t = f.trades
        check("fx8_two_rows", len(t) == 2, t)
        if len(t) == 2:
            check("fx8_entry_fill_100_02", approx(t[0]["Price USD"], 100.02))
            check("fx8_trail_fill_102_98", approx(t[1]["Price USD"], 102.98))

            check("fx8_exit_reason_trailing_label", t[1]["Signal"] == "trailing stop", t[1]["Signal"])
            check("fx8_same_bar_as_arm", t[0]["Bar Index"] != t[1]["Bar Index"])
            check("fx8_pnl_296", approx(t[1]["Profit USD"], 296.00))


def fx9_late_session_no_entry():
    cond = {"op": "gt", "left": {"price": "close"}, "right": {"const": 150.0}}
    spec = base_spec("long", entry_cond_long=cond)
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 20, 40, 100, 100, 100, 100),
            bar(10, 20, 45, 100, 100, 100, 100),
            bar(10, 20, 50, 162, 162, 162, 162),
            bar(10, 20, 55, 163, 163, 163, 163)]
    with Fixture("zzfx9", spec, bars) as f:
        check("fx9_zero_trades", len(f.trades) == 0, f.trades)
        check("fx9_stats_reports_zero_trades", f.stats.get("Total trades", -1) == 0.0)


def fx10_eod_flat():
    spec = base_spec("long", entry_cond_long=GATE_ABOVE_10,
                      exits={"take_profit": None, "stop": None, "trailing": None,
                             "max_bars": 2000, "indicator_exit": None, "end_of_day": True})
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 101, 101, 101, 101),
            bar(10, 20, 45, 102, 102, 102, 102),
            bar(10, 20, 50, 103, 103, 103, 103),
            bar(10, 20, 55, 104, 104, 104, 104)]
    with Fixture("zzfx10", spec, bars) as f:
        t = f.trades
        check("fx10_two_rows", len(t) == 2, t)
        if len(t) == 2:
            check("fx10_entry_fill_101_02", approx(t[0]["Price USD"], 101.02))
            check("fx10_eod_fill_103_98", approx(t[1]["Price USD"], 103.98))
            check("fx10_exit_reason_eod", t[1]["Signal"] == "end of day flat")
            check("fx10_pnl_296", approx(t[1]["Profit USD"], 296.00))


def fx11_no_trade():
    cond = {"op": "gt", "left": {"price": "close"}, "right": {"const": 999999.0}}
    spec = base_spec("long", entry_cond_long=cond)
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 101, 101, 101, 101),
            bar(10, 13, 40, 102, 102, 102, 102)]
    with Fixture("zzfx11", spec, bars) as f:
        check("fx11_zero_trades", len(f.trades) == 0, f.trades)
        check("fx11_total_trades_stat_zero", f.stats.get("Total trades", -1) == 0.0)
        check("fx11_commission_zero_even_with_no_trades",
              f.stats.get("Commission paid", 0.0) == 0.0)
        check("fx11_net_profit_zero", f.stats.get("Net profit", -1) == 0.0)


def fx12_prior_day_snapshot():
    spec = base_spec(
        "long",
        entry_cond_long={"op": "gt", "left": {"price": "close"}, "right": {"session": "pd_high"}},
        exits={"take_profit": None, "stop": None, "trailing": None,
               "max_bars": 1, "indicator_exit": None, "end_of_day": True},
        indicators=[{"id": "pd1", "kind": "prior_day"}])


    bars = [bar(9, 13, 30, 200, 200, 200, 200),
            bar(10, 13, 30, 82, 85, 80, 82),
            bar(10, 13, 35, 82, 120, 81, 100),
            bar(10, 13, 40, 100, 105, 95, 98),
            bar(11, 13, 30, 99, 101, 99, 99),
            bar(11, 13, 35, 100, 106, 99, 103),
            bar(11, 13, 40, 115, 116, 114, 115),
            bar(11, 13, 45, 125, 126, 124, 125),
            bar(11, 13, 50, 130, 130, 130, 130),
            bar(11, 13, 55, 131, 131, 131, 131)]
    with Fixture("zzfx12", spec, bars) as f:
        t = f.trades
        check("fx12_only_the_125_bar_entered", len(t) == 2, t)
        if len(t) == 2:
            check("fx12_entry_fill_130_02", approx(t[0]["Price USD"], 130.02))
            check("fx12_exit_fill_130_98", approx(t[1]["Price USD"], 130.98))
            check("fx12_pnl_96", approx(t[1]["Profit USD"], 96.00))


def fx13_opening_range_one_bar():
    spec = base_spec(
        "long",
        entry_cond_long={"op": "gt", "left": {"price": "close"}, "right": {"session": "or_high"}},
        exits={"take_profit": None, "stop": None, "trailing": None,
               "max_bars": 1, "indicator_exit": None, "end_of_day": True},
        indicators=[{"id": "or1", "kind": "opening_range", "bars": 1}])
    bars = [WARMUP,
            bar(10, 13, 30, 100, 105, 99, 100),
            bar(10, 13, 35, 110, 112, 109, 110),
            bar(10, 13, 40, 120, 120, 120, 120),
            bar(10, 13, 45, 121, 121, 121, 121)]
    with Fixture("zzfx13", spec, bars) as f:
        t = f.trades
        check("fx13_or_high_populated_and_usable", len(t) == 2, t)
        if len(t) == 2:
            check("fx13_entry_fill_120_02", approx(t[0]["Price USD"], 120.02))
            check("fx13_exit_fill_120_98", approx(t[1]["Price USD"], 120.98))
            check("fx13_pnl_96", approx(t[1]["Profit USD"], 96.00))


def fx14_id_collision():
    spec = base_spec(
        "long",
        entry_cond_long={"op": "gt", "left": {"indicator": "m_signal"},
                          "right": {"indicator": "m", "field": "signal"}},
        exits={"take_profit": None, "stop": None, "trailing": None,
               "max_bars": 1, "indicator_exit": None, "end_of_day": True},
        indicators=[{"id": "m", "kind": "macd", "source": "close", "fast": 2, "slow": 4, "signal": 2},
                    {"id": "m_signal", "kind": "ema", "source": "close", "length": 2}])
    bars = [WARMUP] + [bar(10, 13, 30 + 5 * i, 100 + i, 100 + i, 100 + i, 100 + i)
                        for i in range(6)]
    with Fixture("zzfx14", spec, bars) as f:
        check("fx14_distinct_ids_let_the_entry_fire", len(f.trades) > 0, f.trades)


def fx15_both_direction_reversal():
    long_cond = {"op": "and", "terms": [
        {"op": "gt", "left": {"price": "close"}, "right": {"const": 10.0}},
        {"op": "lt", "left": {"price": "close"}, "right": {"const": 50.0}}]}
    short_cond = {"op": "lt", "left": {"price": "close"}, "right": {"const": 10.0}}
    spec = base_spec("both", entry_cond_long=long_cond, entry_cond_short=short_cond,
                      exits={"take_profit": None, "stop": None, "trailing": None,
                             "max_bars": 2000, "indicator_exit": None, "end_of_day": True})


    bars = [bar(9, 13, 30, 60, 60, 60, 60),
            bar(10, 13, 30, 11, 11, 11, 11),
            bar(10, 13, 35, 100, 100, 100, 100),
            bar(10, 13, 40, 95, 95, 5, 5),
            bar(10, 13, 45, 90, 90, 90, 90),
            bar(10, 16, 0, 85, 85, 85, 85),
            bar(10, 20, 50, 80, 80, 80, 80),
            bar(10, 20, 55, 70, 70, 70, 70)]
    with Fixture("zzfx15", spec, bars) as f:
        t = f.trades
        check("fx15_four_rows_two_round_trips", len(t) == 4, t)
        if len(t) == 4:
            check("fx15_long_entry_fill_100_02", approx(t[0]["Price USD"], 100.02))
            check("fx15_long_reversed_not_stranded", t[1]["Type"] == "Exit long")
            check("fx15_long_close_fill_89_98", approx(t[1]["Price USD"], 89.98))
            check("fx15_long_leg_pnl_minus_1004", approx(t[1]["Profit USD"], -1004.00))
            check("fx15_short_opened_same_bar_same_price", t[2]["Type"] == "Entry short")
            check("fx15_short_entry_fill_89_98", approx(t[2]["Price USD"], 89.98))
            check("fx15_short_eod_fill_70_02", approx(t[3]["Price USD"], 70.02))
            check("fx15_short_leg_pnl_1996", approx(t[3]["Profit USD"], 1996.00))


def fx16_max_bars_after_long_to_short_reversal():
    long_cond = {"op": "and", "terms": [
        {"op": "gt", "left": {"price": "close"}, "right": {"const": 10.0}},
        {"op": "lt", "left": {"price": "close"}, "right": {"const": 50.0}}]}
    short_cond = {"op": "lt", "left": {"price": "close"}, "right": {"const": 10.0}}
    spec = base_spec("both", entry_cond_long=long_cond, entry_cond_short=short_cond,
                      exits={"take_profit": None, "stop": None, "trailing": None,
                             "max_bars": 5, "indicator_exit": None, "end_of_day": True})
    bars = [bar(9, 13, 30, 60, 60, 60, 60),
            bar(10, 13, 30, 11, 11, 11, 11),
            bar(10, 13, 35, 100, 100, 100, 100),
            bar(10, 13, 40, 101, 101, 101, 101),
            bar(10, 13, 45, 95, 95, 5, 5),
            bar(10, 13, 50, 90, 90, 90, 90),
            bar(10, 14, 0, 85, 85, 85, 85),
            bar(10, 15, 0, 80, 80, 80, 80),
            bar(10, 16, 0, 75, 75, 75, 75),
            bar(10, 17, 0, 70, 70, 70, 70),
            bar(10, 18, 0, 65, 65, 65, 65)]
    with Fixture("zzfx16", spec, bars) as f:
        t = f.trades
        check("fx16_four_rows", len(t) == 4, t)
        if len(t) == 4:
            check("fx16_long_entry_fill_100_02", approx(t[0]["Price USD"], 100.02))
            check("fx16_long_reversed_fill_89_98", approx(t[1]["Price USD"], 89.98))
            check("fx16_long_leg_pnl_minus_1004", approx(t[1]["Profit USD"], -1004.00))
            check("fx16_short_entry_fill_89_98", approx(t[2]["Price USD"], 89.98))
            check("fx16_short_got_its_own_5_bars_not_an_early_exit",
                  t[3]["Signal"] == "max bars" and approx(t[3]["Price USD"], 65.02),
                  t[3])
            check("fx16_short_leg_pnl_2496", approx(t[3]["Profit USD"], 2496.00))


def fx17_max_bars_after_short_to_long_reversal():
    long_cond = {"op": "and", "terms": [
        {"op": "gt", "left": {"price": "close"}, "right": {"const": 10.0}},
        {"op": "lt", "left": {"price": "close"}, "right": {"const": 50.0}}]}
    short_cond = {"op": "lt", "left": {"price": "close"}, "right": {"const": 10.0}}
    spec = base_spec("both", entry_cond_long=long_cond, entry_cond_short=short_cond,
                      exits={"take_profit": None, "stop": None, "trailing": None,
                             "max_bars": 5, "indicator_exit": None, "end_of_day": True})
    bars = [bar(9, 13, 30, 60, 60, 60, 60),
            bar(10, 13, 30, 5, 5, 5, 5),
            bar(10, 13, 35, 100, 100, 100, 100),
            bar(10, 13, 40, 99, 99, 99, 99),
            bar(10, 13, 45, 30, 30, 30, 30),
            bar(10, 13, 50, 50, 50, 50, 50),
            bar(10, 14, 0, 55, 55, 55, 55),
            bar(10, 15, 0, 60, 60, 60, 60),
            bar(10, 16, 0, 65, 65, 65, 65),
            bar(10, 17, 0, 70, 70, 70, 70),
            bar(10, 18, 0, 75, 75, 75, 75)]
    with Fixture("zzfx17", spec, bars) as f:
        t = f.trades
        check("fx17_four_rows", len(t) == 4, t)
        if len(t) == 4:
            check("fx17_short_entry_fill_99_98", approx(t[0]["Price USD"], 99.98))
            check("fx17_short_reversed_fill_50_02", approx(t[1]["Price USD"], 50.02))
            check("fx17_short_leg_pnl_4996", approx(t[1]["Profit USD"], 4996.00))
            check("fx17_long_entry_fill_50_02", approx(t[2]["Price USD"], 50.02))
            check("fx17_long_got_its_own_5_bars_not_an_early_exit",
                  t[3]["Signal"] == "max bars" and approx(t[3]["Price USD"], 74.98),
                  t[3])
            check("fx17_long_leg_pnl_2496", approx(t[3]["Profit USD"], 2496.00))


def fx18_eod_flat_when_1550_bar_missing():
    spec = base_spec("long", entry_cond_long=GATE_ABOVE_10,
                      exits={"take_profit": None, "stop": None, "trailing": None,
                             "max_bars": 2000, "indicator_exit": None, "end_of_day": True})
    bars = [WARMUP,
            bar(10, 14, 50, 100, 100, 100, 100),
            bar(10, 14, 55, 101, 101, 101, 101),
            bar(10, 20, 45, 102, 102, 102, 102),
            bar(10, 20, 55, 104, 104, 104, 104),
            bar(11, 14, 30, 90, 90, 90, 90),
            bar(11, 14, 35, 90, 90, 90, 90)]
    with Fixture("zzfx18", spec, bars) as f:
        t = f.trades
        exits = [r for r in t if r["Type"].startswith("Exit")]
        check("fx18_first_exit_same_day", bool(exits) and exits[0]["Date/Time"].startswith("2025-02-10"),
              exits[:1])
        if exits:
            check("fx18_exit_reason_eod", exits[0]["Signal"] == "end of day flat", exits[0]["Signal"])
            check("fx18_never_stale_overnight",
                  not any(r["Signal"] == "stale overnight flat" for r in exits), exits)


def fx19_eod_flat_after_late_first_bar():
    spec = base_spec("long", entry_cond_long=GATE_ABOVE_10,
                      exits={"take_profit": None, "stop": None, "trailing": None,
                             "max_bars": 2000, "indicator_exit": None, "end_of_day": True})
    bars = [WARMUP,
            bar(10, 16, 45, 100, 100, 100, 100),
            bar(10, 16, 50, 101, 101, 101, 101),
            bar(10, 20, 50, 103, 103, 103, 103),
            bar(10, 20, 55, 104, 104, 104, 104),
            bar(11, 14, 30, 90, 90, 90, 90)]
    with Fixture("zzfx19", spec, bars) as f:
        t = f.trades
        check("fx19_two_rows", len(t) == 2, t)
        if len(t) == 2:
            check("fx19_exit_reason_eod", t[1]["Signal"] == "end of day flat", t[1]["Signal"])
            check("fx19_eod_fill_103_98", approx(t[1]["Price USD"], 103.98))


EOD_ONLY = {"take_profit": None, "stop": None, "trailing": None,
            "max_bars": 2000, "indicator_exit": None, "end_of_day": True}


def fx20_half_day_eod_flat():
    spec = base_spec("long", entry_cond_long=GATE_ABOVE_10, exits=dict(EOD_ONLY))
    d = "2025-11-28"                                                    
    bars = [WARMUP,
            bar_on(d, 16, 0, 100, 100, 100, 100),
            bar_on(d, 16, 5, 101, 101, 101, 101),
            bar_on(d, 17, 45, 102, 102, 102, 102),
            bar_on(d, 17, 50, 103, 103, 103, 103),
            bar_on(d, 17, 55, 104, 104, 104, 104),
            bar_on("2025-12-01", 14, 30, 90, 90, 90, 90)]
    with Fixture("zzfx20", spec, bars) as f:
        exits = [r for r in f.trades if r["Type"].startswith("Exit")]
        check("fx20_half_day_exit_same_day_R2",
              bool(exits) and exits[0]["Date/Time"].startswith(d), exits[:1])
        if exits:
            check("fx20_exit_reason_eod_R2", exits[0]["Signal"] == "end of day flat", exits[0]["Signal"])
            check("fx20_eod_fill_103_98_R2", approx(exits[0]["Price USD"], 103.98), exits[0]["Price USD"])


def fx21_half_day_entry_cutoff():
    spec = base_spec("long", entry_cond_long=GATE_ABOVE_10, exits=dict(EOD_ONLY))
    for day, want in (("2025-11-28", 0), ("2025-11-26", 1)):
        bars = [WARMUP,
                bar_on(day, 17, 40, 5, 5, 5, 5),
                bar_on(day, 17, 45, 5, 5, 5, 5),
                bar_on(day, 17, 50, 101, 101, 101, 101),
                bar_on(day, 17, 55, 102, 102, 102, 102)]
        with Fixture("zzfx21", spec, bars) as f:
            n = len([r for r in f.trades if r["Type"].startswith("Entry")])
            check(f"fx21_entries_on_{day}_R2", n == want, f"{n} entries, want {want}")


BRACKET = {"take_profit": {"mode": "pct", "value": 2.0}, "stop": {"mode": "pct", "value": 2.0},
           "trailing": None, "max_bars": 50, "indicator_exit": None, "end_of_day": True}


def _gap_case(name, direction, gap_open, want_raw, want, exits=None):
    cond = {"entry_cond_long" if direction == "long" else "entry_cond_short": GATE_ABOVE_10}
    spec = base_spec(direction, exits=dict(exits or BRACKET), **cond)
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 100, 100, 100, 100),
            bar(10, 13, 40, gap_open, gap_open, gap_open, gap_open)]
    with Fixture(name, spec, bars) as f:
        t = f.trades
        check(f"{name}_two_rows", len(t) >= 2, t)
        if len(t) >= 2:
            check(f"{name}_raw_label", t[1]["Signal"] == want_raw, t[1]["Signal"])
            r = engine.relabel_open_gap_exits([dict(x) for x in t], _ohlcv(f))
            check(f"{name}_relabelled_R5", r[1]["Signal"] == want, r[1]["Signal"])


def fx22_to_25_gap_labels():
    both = "stop or target (filled at the open)"
    _gap_case("zzfx22", "long", 97, both, "stop loss (filled at the open)")
    _gap_case("zzfx23", "long", 103, both, "take profit (filled at the open)")
    _gap_case("zzfx24", "short", 103, both, "stop loss (filled at the open)")
    _gap_case("zzfx25", "short", 97, both, "take profit (filled at the open)")
    stop_only = dict(BRACKET, take_profit=None)
    _gap_case("zzfx26", "long", 97, "stop loss (filled at the open)",
              "stop loss (filled at the open)", exits=stop_only)


ALL_FIXTURES = [fx1_long, fx2_short, fx3_gap_through_stop, fx4_stop_and_target_same_bar,
                fx5_stop_hit_on_entry_bar, fx6_target_hit_on_entry_bar, fx7_atr_frozen,
                fx8_trailing, fx9_late_session_no_entry, fx10_eod_flat, fx11_no_trade,
                fx12_prior_day_snapshot, fx13_opening_range_one_bar, fx14_id_collision,
                fx15_both_direction_reversal, fx16_max_bars_after_long_to_short_reversal,
                fx17_max_bars_after_short_to_long_reversal,
                fx18_eod_flat_when_1550_bar_missing, fx19_eod_flat_after_late_first_bar,
                fx20_half_day_eod_flat, fx21_half_day_entry_cutoff, fx22_to_25_gap_labels]


def _run_on_bars(spec, bars, name):
    import tempfile
    import shutil
    tmp = tempfile.mkdtemp(prefix="pinelab_fi_" + name + "_")
    try:
        data_dir = os.path.join(tmp, "data")
        scripts_dir = os.path.join(tmp, "scripts")
        csv_path, toml_path = write_bars(data_dir, name, bars)
        script_path, canon, tun = compile_and_write_script(spec, scripts_dir, name)
        stats_path, trades_path = run_pyne(tmp, script_path, csv_path)
        return read_trades(trades_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def future_invariance(label, spec, bars_at_t, extra_future_bars):
    """Runs on bars_at_t (cut at T) and on bars_at_t+extra (cut at T+k). Every
    row the SHORT run reported must appear, byte-for-byte, as a prefix of
    the LONG run's rows - a later bar must never rewrite the past."""
    short_rows = _run_on_bars(spec, bars_at_t, "fi" + label + "s")
    long_rows = _run_on_bars(spec, bars_at_t + extra_future_bars, "fi" + label + "l")
    prefix_matches = long_rows[:len(short_rows)] == short_rows
    check(f"future_invariance_{label}", prefix_matches,
          None if prefix_matches else (short_rows, long_rows[:len(short_rows)]))


def t_future_invariance():

    spec_a = base_spec("long", entry_cond_long=GATE_ABOVE_10,
                        exits={"take_profit": None, "stop": None, "trailing": None,
                               "max_bars": 2, "indicator_exit": None, "end_of_day": True},
                        indicators=[{"id": "rsi1", "kind": "rsi", "source": "close", "length": 2}])
    bars_a = [WARMUP, bar(10, 13, 30, 100, 100, 100, 100), bar(10, 13, 35, 101, 101, 101, 101),
              bar(10, 13, 40, 102, 102, 102, 102), bar(10, 13, 45, 103, 103, 103, 103)]
    future_invariance("rsi", spec_a, bars_a,
                       [bar(10, 13, 50, 999, 1500, 1, 1000)])


    spec_b = base_spec(
        "long",
        entry_cond_long={"op": "gt", "left": {"session": "or_high"}, "right": {"const": 0.0}},
        exits={"take_profit": None, "stop": None, "trailing": None, "max_bars": 2,
               "indicator_exit": None, "end_of_day": True},
        indicators=[{"id": "or1", "kind": "opening_range", "bars": 2}])
    bars_b = [WARMUP, bar(10, 13, 30, 100, 105, 95, 100), bar(10, 13, 35, 100, 110, 90, 100),
              bar(10, 13, 40, 100, 100, 100, 100), bar(10, 13, 45, 100, 100, 100, 100),
              bar(10, 13, 50, 100, 100, 100, 100)]
    future_invariance("opening_range", spec_b, bars_b,
                       [bar(10, 13, 55, 5000, 5000, 1, 5000)])


    spec_c = base_spec(
        "long",
        entry_cond_long={"op": "gt", "left": {"session": "pd_close"}, "right": {"const": 0.0}},
        exits={"take_profit": None, "stop": None, "trailing": None, "max_bars": 2,
               "indicator_exit": None, "end_of_day": True},
        indicators=[{"id": "pd1", "kind": "prior_day"}])
    bars_c = [WARMUP, bar(10, 13, 30, 100, 100, 100, 100), bar(11, 13, 30, 101, 101, 101, 101),
              bar(11, 13, 35, 102, 102, 102, 102)]
    future_invariance("prior_day", spec_c, bars_c,
                       [bar(11, 13, 40, 103, 103, 103, 103),
                        bar(11, 13, 45, 9000, 9000, 1, 9000)])


    spec_d = base_spec(
        "long",
        entry_cond_long={"op": "gt", "left": {"session": "gap_pct"}, "right": {"const": -1000.0}},
        exits={"take_profit": None, "stop": None, "trailing": None, "max_bars": 2,
               "indicator_exit": None, "end_of_day": True},
        indicators=[{"id": "gap1", "kind": "gap_pct"}])
    bars_d = [WARMUP, bar(10, 13, 30, 100, 100, 100, 100), bar(11, 13, 30, 101, 101, 101, 101),
              bar(11, 13, 35, 102, 102, 102, 102)]
    future_invariance("gap_pct", spec_d, bars_d,
                       [bar(11, 13, 40, 103, 103, 103, 103),
                        bar(11, 13, 45, 1, 1, 1, 1)])


    spec_e = base_spec(
        "long", exits={"take_profit": None, "stop": None, "trailing": None, "max_bars": 2,
                        "indicator_exit": None, "end_of_day": True},
        indicators=[{"id": "rsi1", "kind": "rsi", "source": "close", "length": 2}])
    spec_e["entry"]["long"] = {"sequence": {
        "arm": {"op": "lte", "left": {"indicator": "rsi1"}, "right": {"const": 50.0}},
        "then": {"op": "cross_above", "left": {"indicator": "rsi1"}, "right": {"const": 60.0}},
        "within_bars": 5}}
    bars_e = [WARMUP, bar(10, 13, 30, 100, 100, 100, 100), bar(10, 13, 35, 90, 90, 90, 90),
              bar(10, 13, 40, 95, 95, 95, 95), bar(10, 13, 45, 150, 150, 150, 150),
              bar(10, 13, 50, 150, 150, 150, 150)]
    future_invariance("sequence", spec_e, bars_e,
                       [bar(10, 13, 55, 1, 1, 1, 1)])


def t_v1_composite():


    spec = base_spec(
        "long",
        entry_cond_long={"op": "and", "terms": [
            {"op": "gt", "left": {"price": "close"}, "right": {"const": 500.0}},
            {"op": "cross_above", "left": {"indicator": "rsi1"}, "right": {"const": 50.0}}]},
        exits={"take_profit": None, "stop": None, "trailing": None, "max_bars": 50,
               "indicator_exit": None, "end_of_day": True},
        indicators=[{"id": "rsi1", "kind": "rsi", "source": "close", "length": 2}])
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 40, 40, 40, 40),
            bar(10, 13, 40, 200, 200, 200, 200),
            bar(10, 13, 45, 201, 201, 201, 201),
            bar(10, 13, 50, 600, 600, 600, 600),
            bar(10, 13, 55, 601, 601, 601, 601)]
    with Fixture("zzv1a", spec, bars) as f:
        check("v1_stale_cross_not_treated_as_fresh", len(f.trades) == 0, f.trades)


    spec2 = base_spec(
        "long",
        entry_cond_long={"op": "and", "terms": [
            {"op": "gt", "left": {"price": "close"}, "right": {"const": 500.0}},
            {"op": "cross_above", "left": {"indicator": "rsi1"}, "right": {"const": 50.0}}]},
        exits={"take_profit": None, "stop": None, "trailing": None, "max_bars": 50,
               "indicator_exit": None, "end_of_day": True},
        indicators=[{"id": "rsi1", "kind": "rsi", "source": "close", "length": 2}])


    bars2 = [bar(9, 13, 30, 200, 200, 200, 200),
             bar(10, 13, 30, 100, 100, 100, 100),
             bar(10, 13, 35, 40, 40, 40, 40),
             bar(10, 13, 40, 45, 45, 45, 45),
             bar(10, 13, 45, 600, 600, 600, 600),
             bar(10, 13, 50, 601, 601, 601, 601)]
    with Fixture("zzv1b", spec2, bars2) as f:
        check("v1_fresh_cross_detected_once_gate_opens_same_bar", len(f.trades) >= 1, f.trades)


    spec3 = base_spec(
        "long", exits={"take_profit": None, "stop": None, "trailing": None, "max_bars": 50,
                        "indicator_exit": None, "end_of_day": True},
        indicators=[{"id": "rsi1", "kind": "rsi", "source": "close", "length": 2}])
    spec3["entry"]["long"] = {"sequence": {
        "arm": {"op": "lte", "left": {"indicator": "rsi1"}, "right": {"const": 30.0}},
        "then": {"op": "cross_above", "left": {"indicator": "rsi1"}, "right": {"const": 50.0}},
        "within_bars": 5}}
    bars3 = [WARMUP,
             bar(10, 13, 30, 100, 100, 100, 100),
             bar(10, 13, 35, 100, 100, 100, 100),
             bar(10, 13, 40, 200, 200, 200, 200),
             bar(10, 13, 45, 10, 10, 10, 10),
             bar(10, 13, 50, 10, 10, 10, 10),
             bar(10, 13, 55, 10, 10, 10, 10)]
    with Fixture("zzv1c", spec3, bars3) as f:
        check("v1_cross_while_unarmed_is_never_banked", len(f.trades) == 0, f.trades)


def t_sabotage_fx5_stop_sign():
    import shutil
    import tempfile
    spec = base_spec("long", entry_cond_long=GATE_ABOVE_10,
                      exits={"take_profit": None, "stop": {"mode": "pct", "value": 5.0},
                             "trailing": None, "max_bars": 50, "indicator_exit": None,
                             "end_of_day": True})
    bars = [WARMUP,
            bar(10, 13, 30, 100, 100, 100, 100),
            bar(10, 13, 35, 100, 101, 94, 99),
            bar(10, 13, 40, 99, 99, 99, 99)]
    tmp = tempfile.mkdtemp(prefix="pinelab_sabotage_fx5_")
    try:
        data_dir = os.path.join(tmp, "data")
        scripts_dir = os.path.join(tmp, "scripts")
        csv_path, toml_path = write_bars(data_dir, "zzfx5sab", bars)
        script_path, canon, tun = compile_and_write_script(spec, scripts_dir, "zzfx5sab")
        good_src = open(script_path, encoding="utf-8").read()
        needle = "long_stop_price = math.round_to_mintick(close - "
        if not check("sabotage_setup_found_the_stop_sign_line", needle in good_src):
            return
        bad_src = good_src.replace(needle,
                                    "long_stop_price = math.round_to_mintick(close + ")
        with open(script_path, "w", encoding="utf-8") as fh:
            fh.write(bad_src)
        stats_path, trades_path = run_pyne(tmp, script_path, csv_path)
        bad_trades = read_trades(trades_path)


        exit_rows = [r for r in bad_trades if r["Type"] == "Exit long"]
        still_matches_fx5 = any(approx(r["Price USD"], 94.98) for r in exit_rows)
        check("sabotage_fx5_would_have_caught_a_flipped_stop_sign",
              not still_matches_fx5, bad_trades)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t_first_session_and_session_trends():


    spec = base_spec("long", entry_cond_long={
        "op": "gt", "left": {"price": "close"}, "right": {"session": "or_high"}},
        indicators=[{"id": "range", "kind": "opening_range", "bars": 1}],
        exits={"max_bars": 1, "end_of_day": True})
    bars = [bar(10, 14, 30, 100, 100, 100, 100),
            bar(10, 14, 35, 101, 101, 101, 101),
            bar(10, 14, 40, 102, 102, 102, 102),
            bar(10, 14, 45, 103, 103, 103, 103)]
    with Fixture("zzfx32", spec, bars) as f:
        entries = [t for t in f.trades if t["Type"] == "Entry long"]
        check("first_dataset_session_opening_range_fires", len(entries) == 1, f.trades)
        if entries:
            check("first_dataset_session_signal_fills_bar2", entries[0]["Bar Index"] == "2")
            check("first_dataset_session_fill_price", approx(entries[0]["Price USD"], 102.02))


    bars = [bar(day, 14, minute, price, price, price, price)
            for day, opening in ((10, 100), (11, 110), (12, 120))
            for minute, price in ((30, opening), (35, opening + 1), (40, opening + 2))]
    cases = (
        ("zzfx33", "or_high", {"id": "range", "kind": "opening_range", "bars": 1}, "rising", "4"),
        ("zzfx34", "pd_high", {"id": "prior", "kind": "prior_day"}, "rising", "7"),
        ("zzfx35", "gap_pct", {"id": "gap", "kind": "gap_pct"}, "falling", "7"),
    )
    for stem, ref, indicator, op, expected_fill in cases:
        spec = base_spec("long", entry_cond_long={
            "op": op, "ref": {"session": ref}, "bars": 1},
            indicators=[indicator], exits={"max_bars": 1, "end_of_day": True})
        with Fixture(stem, spec, bars) as f:
            entries = [t for t in f.trades if t["Type"] == "Entry long"]
            check(f"{ref}_{op}_executes_with_history", bool(entries), f.trades)
            if entries:
                check(f"{ref}_{op}_first_fill_bar", entries[0]["Bar Index"] == expected_fill,
                      entries[0]["Bar Index"])


def t_dataset_provenance():
    import json
    import tempfile
    from pathlib import Path
    from unittest.mock import patch
    with tempfile.TemporaryDirectory(prefix="pinelab-source-provenance-") as td:
        with patch.object(engine, "DATA_DIR", Path(td)):
            path = Path(td) / "DEMO_5m_rth.source.json"
            check("missing_source_metadata_never_claims_default_feed",
                  engine.dataset_provenance("DEMO_5m_rth.csv")["data_feed"] == "unknown")
            path.write_text(json.dumps({"source": "generated-demo-v1", "synthetic": True}), encoding="utf-8")
            check("synthetic_source_applies_to_csv_and_converted_cache",
                  engine.dataset_provenance("DEMO_5m_rth.csv")["data_feed"] == "synthetic"
                  and engine.dataset_provenance("DEMO_5m_rth.ohlcv")["data_source"]["synthetic"] is True)
            path.write_text(json.dumps({"source": "user-csv", "synthetic": False}), encoding="utf-8")
            check("csv_source_does_not_imply_provider_verification",
                  engine.dataset_provenance("DEMO_5m_rth.csv")["data_source"] == {
                      "source": "user-csv", "synthetic": False, "provenance": "local-metadata"})
            path.write_text('{"source":"generated-demo-v1","synthetic":false}', encoding="utf-8")
            check("inconsistent_source_metadata_is_unknown",
                  engine.dataset_provenance("DEMO_5m_rth.csv")["data_feed"] == "unknown")
            path.write_text("not JSON", encoding="utf-8")
            check("malformed_source_metadata_is_unknown",
                  engine.dataset_provenance("DEMO_5m_rth.csv")["data_feed"] == "unknown")


def main():
    for fn in ALL_FIXTURES:
        fn()
    t_future_invariance()
    t_v1_composite()
    t_sabotage_fx5_stop_sign()
    t_first_session_and_session_trends()
    t_dataset_provenance()
    print("\n%d FAIL(s)" % len(FAILURES) if FAILURES else "\nALL PASSED")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
