#!/usr/bin/env python
"""Gate for release 5 W0 (run records): viewer/api/run_history.py, the
db.record_run() hook, and the backup export filter in pinelab_backup.py.

Every test builds its OWN scratch ledger (db/schema.sql applied to a tempfile)
and points db.DB_PATH at it - never db/pine-lab.db, never %LOCALAPPDATA%.
No network, no engine process, no ports.

Usage: py tools/pinelab_run_history_test.py
"""
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import types
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRATCH = tempfile.mkdtemp(prefix="pinelab-run-history-")
os.environ["PINELAB_HOME"] = SCRATCH
os.environ["PINELAB_DB"] = os.path.join(SCRATCH, "boot.db")
os.environ["PINELAB_WORKDIR"] = os.path.join(SCRATCH, "bot-workdir")
os.environ["PINELAB_TMP_DIR"] = os.path.join(SCRATCH, "engine-tmp")
os.environ.setdefault("PINELAB_ENGINE_PORT", "0")
os.environ["PINELAB_ACTIVITY"] = "0"
sys.path.insert(0, str(ROOT / "viewer" / "api"))
sys.path.insert(0, str(ROOT))
import db  # noqa: E402
import run_history as rh  # noqa: E402
import pinelab_backup as backup  # noqa: E402

FIXTURE_SCRIPT = Path(SCRATCH) / "synthetic-script.py"
FIXTURE_SCRIPT.write_text("# Original inert storage fixture\nfixture_value = 1\n", encoding="utf-8")

FAILURES = []
_CAPS = (rh.CHART_CAP_BYTES, rh.TRADES_CAP_BYTES, rh.KEEP_PER_SYMBOL)
_n = [0]


def check(name, cond, detail=""):
    print("[%s] %s %s" % ("PASS" if cond else "FAIL", name, "" if cond else detail))
    if not cond:
        FAILURES.append(name)
    return cond


def _no_identity_sync():
    fake = types.ModuleType("pinelab_sync")
    fake.resolve_owner = lambda: (None, None)
    sys.modules["pinelab_sync"] = fake


def fresh(seed_runs=()):
    """New scratch ledger + default caps. seed_runs: dicts inserted into `runs`
    BEFORE any run_history exists (a pre-0.5 ledger)."""
    _n[0] += 1
    d = Path(SCRATCH) / ("t%d" % _n[0])
    d.mkdir()
    path = d / "pine-lab.db"
    con = sqlite3.connect(path)
    con.executescript((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))
    for r in seed_runs:
        cols = ",".join('"%s"' % k for k in r)
        con.execute("INSERT INTO runs (%s) VALUES (%s)" % (cols, ",".join("?" * len(r))),
                    tuple(r.values()))
    con.commit()
    con.close()
    db.DB_PATH = path
    rh.CHART_CAP_BYTES, rh.TRADES_CAP_BYTES, rh.KEEP_PER_SYMBOL = _CAPS
    _no_identity_sync()
    return d


def q(sql, args=()):
    con = sqlite3.connect(db.DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def make_result(bars=None, data_key="DEMO_5m_rth", n_trades=3, size=4000):
    bars = bars if bars is not None else os.urandom(size)
    sha = hashlib.sha256(bars).hexdigest()
    return {
        "trades": n_trades, "bars_sha256": sha, "_bars_snapshot": (bars, "ohlcv"),
        "stats": {"net_profit": 10.0, "net_profit_pct": 1.0, "profit_factor": 1.5,
                  "buy_hold_return_pct": 7.25, "winning_trades": 2},
        "trade_list": [{"Trade #": i, "Signal": "s%d" % i} for i in range(n_trades)],
        "open_trade_list": [], "execution": {"data_key": data_key},
    }


def rec(symbol="DEMO", mid=50.0, family=None, history=None, **kw):
    """One record_run; returns (history dict, result, params)."""
    params = {"sample_period": 4, "threshold": mid}
    result = make_result(**kw)
    history = history if history is not None else {}
    db.record_run(symbol, params, result, bars_sha256=result["bars_sha256"],
                  family=family, history=history, script_path=FIXTURE_SCRIPT)
    return history, result, params


def chart_used():
    return (q("SELECT COALESCE(SUM(length(data)),0) n FROM run_blobs WHERE kind!='trades'")[0]["n"]
            + q("SELECT COALESCE(SUM(length(data)),0) n FROM bar_snapshots")[0]["n"])


def trades_used():
    return q("SELECT COALESCE(SUM(length(data)),0) n FROM run_blobs WHERE kind='trades'")[0]["n"]


def payloads():
    return {r["id"]: r["payload"] for r in q("SELECT id, payload FROM run_history")}


# --------------------------------------------------------------------------
def test_scanner_fields_written_for_every_family_shape():
    fresh()
    rec(symbol="AAA", mid=50.0)
    rec(symbol="AAA", mid=51.0, family="user_fixture_v1", data_key="AAA_5m")
    rec(symbol="AAA", mid=52.0, family="user_x_v1", data_key="AAA_15m_rth",
        history={"spec": {"exits": {"stop": {"mode": "pct", "value": 1}, "end_of_day": True}},
                 "spec_sha256": "ss", "compiler_version": "c9"})
    rows = q("SELECT * FROM runs WHERE phase=?", (db.PHASE,))
    default = next(r for r in rows if r["strategy"] == db.DEFAULT_FAMILY)
    check("default identifier is generic", default["strategy"].startswith("user_"))
    check("default storage metadata", (default["engine"], default["window"], default["timeframe"], default["exit_mode"]) ==
          ("pynecore", "ALL", "5", "saved specification"))
    fixture = next(r for r in rows if r["strategy"] == "user_fixture_v1")
    check("unknown historical identifier is preserved as metadata", fixture["exit_mode"] == "saved specification")
    user = next(r for r in rows if r["strategy"] == "user_x_v1")
    check("timeframe is parsed rather than hardcoded", user["timeframe"] == "15")
    check("spec exit mode names configured exits", user["exit_mode"] == "spec: end_of_day+stop")
    retained = q("SELECT exit_mode FROM run_history WHERE strategy='user_x_v1'")
    check("spec exit mode retained", retained[0]["exit_mode"] == "spec: end_of_day+stop")
    check("all scanner fields present", all(r[c] is not None for r in rows for c in ("strategy", "engine", "window", "timeframe")))


def test_rerun_repairs_a_row_written_with_nulls():
    fresh()
    params = {"sample_period": 4, "threshold": 50.0}
    con = sqlite3.connect(db.DB_PATH)
    con.execute("INSERT INTO runs (phase, combo, symbol, actor, exit_mode, timeframe)"
                " VALUES (?,?,?,?,?,?)",
                (db.PHASE, db.combo_for("DEMO", params), "DEMO", db.actor(), "saved specification", "5"))
    con.commit()
    con.close()
    rec()
    r = q("SELECT * FROM runs WHERE phase=?", (db.PHASE,))
    check("one row, upserted not duplicated", len(r) == 1, len(r))
    check("NULL strategy/engine/window repaired by the re-run",
          (r[0]["strategy"], r[0]["engine"], r[0]["window"]) == (db.DEFAULT_FAMILY, "pynecore", "ALL"), dict(r[0]))


def test_record_stores_every_field_and_replays_bytes():
    fresh()
    h, res, params = rec(family="user_y_v2", history={
        "spec": {"k": "v"}, "spec_sha256": "abc", "compiler_version": "cv1",
        "chart": {"plot": b"PLOT-CSV", "manifest": b'{"series":[]}'}})
    out = h["out"]
    check("run recorded as payload full", out["payload"] == "full" and out["note"] is None, out)
    r = q("SELECT * FROM run_history WHERE id=?", (out["id"],))[0]
    check("metadata columns", (r["symbol"], r["timeframe"], r["window"], r["kind"], r["strategy"],
                               r["family"], r["compiler_version"], r["status"]) ==
          ("DEMO", "5", "ALL", "spec", "user_y_v2", "user_y_v2", "cv1", "ready"), dict(r))
    check("spec_json + shas + bars sha persisted",
          json.loads(r["spec_json"]) == {"k": "v"} and r["bars_sha256"] == res["bars_sha256"]
          and r["script_sha256"] and r["engine_version"], dict(r))
    check("buy_hold_pct and trades persisted", (r["buy_hold_pct"], r["trades"]) == (7.25, 3))
    check("is_holdout persisted as 0 for an app run", r["is_holdout"] == 0)
    check("config_key persisted (sha256 hex)", r["config_key"] and len(r["config_key"]) == 64)
    check("resolved params persisted", json.loads(r["params_json"]) == params, r["params_json"])
    con = sqlite3.connect(db.DB_PATH)
    trades = json.loads(rh.get_blob(con, out["id"], "trades"))
    check("trades blob round-trips", trades["trade_list"] == res["trade_list"], trades)
    check("plot + manifest blobs (W1 hook) round-trip",
          rh.get_blob(con, out["id"], "plot") == b"PLOT-CSV"
          and rh.get_blob(con, out["id"], "manifest") == b'{"series":[]}')
    bars, fmt = rh.get_bars(con, out["id"])
    check("bar snapshot is byte-identical and hashes to bars_sha256",
          bars == res["_bars_snapshot"][0] and hashlib.sha256(bars).hexdigest() == res["bars_sha256"]
          and fmt == "ohlcv")
    sha_ok = q("SELECT sha256 FROM run_blobs WHERE run_id=? AND kind='trades'", (out["id"],))[0][0]
    check("blob sha256 is of the raw bytes", sha_ok == hashlib.sha256(
        json.dumps({"trade_list": res["trade_list"], "open_trade_list": []},
                   separators=(",", ":")).encode()).hexdigest())
    con.close()
    try:
        sqlite3.connect(db.DB_PATH).execute("UPDATE run_history SET symbol='X' WHERE id=?", (out["id"],))
        check("run_history is append-only (symbol UPDATE refused)", False)
    except sqlite3.DatabaseError:
        check("run_history is append-only (symbol UPDATE refused)", True)


def test_original_metric_semantics_round_trip_and_old_unknown_stays_unknown():
    fresh()
    old_history, _, _ = rec()
    result = make_result()
    result.pop("_bars_snapshot")  # trades_only replay does not need a bar decoder.
    original = {"stats_units": {"net_profit_pct": "original_fixture_unit"},
                "stats_exposure": {"net_profit_pct": "original_fixture_denominator"},
                "benchmark_questions": ["Original fixture limitation"]}
    result.update(json.loads(json.dumps(original)))
    history = {}
    db.record_run("DEMO", {"sample_period": 7}, result, family="user_semantics_v1",
                  history=history, script_path=FIXTURE_SCRIPT)
    con = sqlite3.connect(db.DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        saved = json.loads(rh.get_blob(con, history["out"]["id"], "trades"))
        check("original metric units/exposure/benchmark metadata stored in trade blob",
              all(saved.get(k) == v for k, v in original.items()))
        result["stats_units"] = {"net_profit_pct": "changed_current_unit"}
        result["stats_exposure"] = {"net_profit_pct": "changed_current_denominator"}
        replay = rh.replay(con, history["out"]["id"])["result"]
        check("replay preserves immutable original metric semantics", all(replay.get(k) == v for k, v in original.items()))
        check("replay retains original numeric values with those semantics", replay["stats"] == result["stats"])
        # Old fixture used random container bytes, so remove only its scratch
        # snapshot to exercise its retained trade payload without decoding bars.
        con.execute("DELETE FROM bar_snapshots WHERE bars_sha256=(SELECT bars_sha256 FROM run_history WHERE id=?)",
                    (old_history["out"]["id"],))
        old = rh.replay(con, old_history["out"]["id"])["result"]
        check("old retained runs do not synthesize current metric semantics", not any(k in old for k in original))
    finally:
        con.close()


def test_snapshot_that_does_not_match_its_hash_is_not_stored():
    fresh()
    params = {"sample_period": 4, "threshold": 50.0}
    res = make_result()
    res["_bars_snapshot"] = (b"other bytes", "ohlcv")
    h = {}
    db.record_run("DEMO", params, res, bars_sha256=res["bars_sha256"], history=h)
    check("mismatched snapshot -> trades_only, no snapshot row",
          h["out"]["payload"] == "trades_only" and not q("SELECT 1 FROM bar_snapshots"), h["out"])


def test_dedup_two_runs_one_snapshot():
    fresh()
    bars = os.urandom(3000)
    rec(mid=50.0, bars=bars)
    rec(mid=51.0, bars=bars)
    check("two runs on identical bars share one snapshot row",
          q("SELECT COUNT(*) n FROM bar_snapshots")[0]["n"] == 1 and
          q("SELECT COUNT(*) n FROM run_history WHERE payload='full'")[0]["n"] == 2)


def test_config_key_identical_for_repeat_and_differs_by_input():
    fresh()
    bars = os.urandom(500)
    a = rec(mid=50.0, bars=bars)[0]["out"]["id"]
    b = rec(mid=50.0, bars=bars)[0]["out"]["id"]
    c = rec(mid=51.0, bars=bars)[0]["out"]["id"]
    d = rec(mid=50.0, bars=os.urandom(500))[0]["out"]["id"]
    k = {r["id"]: r["config_key"] for r in q("SELECT id, config_key FROM run_history")}
    check("repeat of the same execution has the same config_key", k[a] == k[b])
    check("different inputs / different bars change config_key",
          len({k[a], k[c], k[d]}) == 3)
    check("a repeat is a new run_history row, not an overwrite", a != b)


def test_crash_between_inserts_leaves_nothing():
    fresh()
    rec(mid=40.0)                                    # tables exist; baseline = 1 run
    base = (len(q("SELECT 1 FROM run_history")), len(q("SELECT 1 FROM run_blobs")),
            len(q("SELECT 1 FROM bar_snapshots")), len(q("SELECT 1 FROM runs")))
    real = rh._put_blob
    calls = []

    def boom(con, rid, kind, raw, z):
        calls.append(kind)
        if kind == "trades":
            real(con, rid, kind, raw, z)       # first blob lands...
        else:
            raise RuntimeError("simulated crash mid-blobs")

    rh._put_blob = boom
    try:
        rec(mid=41.0, history={"chart": {"plot": b"p"}})
        check("crash must propagate out of record_run", False)
    except RuntimeError:
        pass
    finally:
        rh._put_blob = real
    check("the crash happened after the history row + first blob", calls == ["trades", "plot"], calls)
    now = (len(q("SELECT 1 FROM run_history")), len(q("SELECT 1 FROM run_blobs")),
           len(q("SELECT 1 FROM bar_snapshots")), len(q("SELECT 1 FROM runs")))
    check("history row, blobs, snapshot and the runs upsert all rolled back", now == base, (base, now))
    check("no half-written run is visible as ready",
          len(q("SELECT 1 FROM run_history WHERE status='ready'")) == 1)
    rec(mid=42.0)
    check("a later run works after the crash", len(q("SELECT 1 FROM run_history WHERE payload='full'")) == 2)


def test_legacy_cutover_once():
    fresh(seed_runs=[
        {"phase": "search", "combo": "c1", "symbol": "AAA", "window": "W1", "strategy": "user_fixture_v1",
         "exit_mode": "atr trail",
         "engine": "pynecore", "profit_factor": 2.0, "total_trades": 50, "ts": "2026-01-01",
         "buy_hold_return_pct": 3.0, "exec_generation": "g1", "timeframe": "5"},
        {"phase": "search", "combo": "c2", "symbol": "AAA", "window": "TRAIN", "strategy": "user_fixture_v1",
         "engine": "pynecore", "profit_factor": 1.1, "total_trades": 40},
        {"phase": "search", "combo": "c3", "symbol": "AAAW3", "window": "ALL", "strategy": "x",
         "engine": "pynecore", "profit_factor": 1.1, "total_trades": 40},
    ])
    check("no run_history before first use", not q("SELECT name FROM sqlite_master WHERE name='run_history'"))
    rec(symbol="BBB")
    leg = q("SELECT * FROM run_history WHERE payload='legacy_metrics' ORDER BY legacy_run_id")
    check("3 legacy rows copied once", len(leg) == 3, len(leg))
    check("legacy: unknown fields NULL, known fields carried",
          leg[0]["kind"] is None and leg[0]["spec_json"] is None and leg[0]["exit_mode"] == "atr trail"
          and leg[1]["exit_mode"] is None
          and leg[0]["config_key"] is None and leg[0]["strategy"] == "user_fixture_v1"
          and leg[0]["buy_hold_pct"] == 3.0 and leg[0]["trades"] == 50
          and leg[0]["engine_version"] == "g1", dict(leg[0]))
    check("legacy stats_json keeps the metrics",
          json.loads(leg[0]["stats_json"])["profit_factor"] == 2.0)
    check("legacy is_holdout: TRAIN window and sealed W3 symbol are 1, W1 is 0",
          [r["is_holdout"] for r in leg] == [0, 1, 1], [r["is_holdout"] for r in leg])
    check("legacy rows have no blobs", not q("SELECT 1 FROM run_blobs WHERE run_id IN"
                                             " (SELECT id FROM run_history WHERE payload='legacy_metrics')"))
    for i in range(3):                        # later upserts must not re-copy or replace
        rec(symbol="BBB", mid=60.0)
    rec(symbol="AAA", mid=70.0)
    check("legacy rows unchanged after later runs (no duplicates)",
          q("SELECT COUNT(*) n FROM run_history WHERE payload='legacy_metrics'")[0]["n"] == 3)
    con = sqlite3.connect(db.DB_PATH)
    rh.ensure_schema(con)
    rh.ensure_schema(con)
    con.commit()
    check("ensure_schema is idempotent",
          con.execute("SELECT COUNT(*) FROM run_history WHERE payload='legacy_metrics'").fetchone()[0] == 3)
    con.close()


def test_per_symbol_keep_and_starred():
    fresh()
    rh.KEEP_PER_SYMBOL = 3
    ids = [rec(symbol="KEEP", mid=50.0 + i)[0]["out"]["id"] for i in range(2)]
    con = sqlite3.connect(db.DB_PATH)
    con.execute("UPDATE run_history SET starred=1 WHERE id=?", (ids[0],))
    con.commit()
    con.close()
    ids += [rec(symbol="KEEP", mid=60.0 + i)[0]["out"]["id"] for i in range(4)]
    other = rec(symbol="OTHER")[0]["out"]["id"]
    p = payloads()
    check("starred oldest run keeps its payload past the keep limit", p[ids[0]] == "full", p)
    check("unstarred run beyond the newest 3 is metrics_only", p[ids[1]] == "metrics_only", p)
    check("the newest 3 are kept", all(p[i] == "full" for i in ids[-3:]), p)
    check("another symbol is not touched", p[other] == "full")
    check("evicted run holds no blobs", not q("SELECT 1 FROM run_blobs WHERE run_id=?", (ids[1],)))
    check("snapshots exist only for runs that are still full",
          q("SELECT COUNT(*) n FROM bar_snapshots")[0]["n"] ==
          q("SELECT COUNT(*) n FROM run_history WHERE payload='full'")[0]["n"])


def _sizes(size=3000, plot=1000):
    bars = os.urandom(size)
    pl = os.urandom(plot)
    return bars, pl, len(zlib.compress(bars)), len(zlib.compress(pl))


def test_chart_cap_boundary_exact_fit_then_evict():
    fresh()
    bars, pl, zb, zp = _sizes()
    bars2 = os.urandom(3000)
    need2 = len(zlib.compress(bars2)) + zp
    rh.CHART_CAP_BYTES = max(zb + zp, need2)           # exactly one run's chart payload
    h = {"chart": {"plot": pl}}
    a = rec(bars=bars, history=dict(h))[0]["out"]
    check("payload at the cap is admitted", a["payload"] == "full" and chart_used() <= rh.CHART_CAP_BYTES, a)
    b = rec(mid=51.0, bars=bars2, history=dict(h))[0]["out"]
    check("next run evicts the oldest unstarred chart (-> trades_only) and fits",
          b["payload"] == "full" and [e["run_id"] for e in b["evicted"]] == [a["id"]] and payloads()[a["id"]] == "trades_only", b)
    check("evicted run keeps its trades blob", rh.get_blob(sqlite3.connect(db.DB_PATH), a["id"], "trades"))
    check("chart total never exceeds the cap", chart_used() <= rh.CHART_CAP_BYTES, chart_used())
    bars3 = os.urandom(3000)
    rh.CHART_CAP_BYTES = len(zlib.compress(bars3)) + zp - 1
    fresh_ok = rec(mid=52.0, bars=bars3, history=dict(h))[0]["out"]
    check("one byte under the need -> not admitted as full", fresh_ok["payload"] == "trades_only"
          and fresh_ok["note"].startswith("chart storage full"), fresh_ok)


def test_chart_cap_all_starred_downgrades_new_run():
    fresh()
    bars, pl, zb, zp = _sizes()
    rh.CHART_CAP_BYTES = zb + zp
    a = rec(bars=bars, history={"chart": {"plot": pl}})[0]["out"]
    con = sqlite3.connect(db.DB_PATH)
    con.execute("UPDATE run_history SET starred=1 WHERE id=?", (a["id"],))
    con.commit()
    con.close()
    before = payloads()
    b = rec(mid=51.0, history={"chart": {"plot": pl}})[0]["out"]
    check("starred-only chart payload at cap: new run saved trades_only with a message",
          b["payload"] == "trades_only" and "chart storage full" in b["note"] and b["evicted"] == [], b)
    check("the starred run is untouched", payloads()[a["id"]] == "full" and before[a["id"]] == "full")
    check("the new run still has its trades", rh.get_blob(sqlite3.connect(db.DB_PATH), b["id"], "trades"))
    check("chart total did not exceed the cap", chart_used() <= rh.CHART_CAP_BYTES)


def test_oversize_single_run_evicts_nothing():
    fresh()
    old = rec(mid=50.0)[0]["out"]
    rh.CHART_CAP_BYTES = 100                      # smaller than any one run's chart
    big = rec(mid=51.0)[0]["out"]
    check("single run larger than the chart cap -> trades_only + message",
          big["payload"] == "trades_only" and "chart storage full" in big["note"], big)
    check("existing runs were NOT evicted to try and fit it", payloads()[old["id"]] == "full" and big["evicted"] == [])
    rh.CHART_CAP_BYTES = _CAPS[0]
    rh.TRADES_CAP_BYTES = 1                       # smaller than any trades blob
    t = rec(mid=52.0)[0]["out"]
    check("single trades blob larger than the trades cap -> metrics_only + message",
          t["payload"] == "metrics_only" and "trade storage full" in t["note"], t)
    check("metrics_only run stores no blobs and no snapshot",
          not q("SELECT 1 FROM run_blobs WHERE run_id=?", (t["id"],)))
    check("run row still exists with its stats", json.loads(q("SELECT stats_json FROM run_history WHERE id=?", (t["id"],))[0][0])["profit_factor"] == 1.5)
    check("older runs survive an oversize trades blob", payloads()[old["id"]] == "full")


def test_trades_cap_boundary_and_eviction():
    fresh()
    res = make_result()
    ztr = len(zlib.compress(json.dumps({"trade_list": res["trade_list"], "open_trade_list": []},
                                       separators=(",", ":")).encode()))
    rh.TRADES_CAP_BYTES = ztr
    a = rec()[0]["out"]
    check("trades exactly at the cap admitted", a["payload"] == "full" and trades_used() == ztr, (a, trades_used(), ztr))
    b = rec(mid=51.0)[0]["out"]
    check("next run evicts the oldest unstarred (-> metrics_only, chart dropped too)",
          payloads()[a["id"]] == "metrics_only" and b["payload"] == "full"
          and not q("SELECT 1 FROM run_blobs WHERE run_id=?", (a["id"],)), (payloads(), b))
    con = sqlite3.connect(db.DB_PATH)
    con.execute("UPDATE run_history SET starred=1 WHERE id=?", (b["id"],))
    con.commit()
    con.close()
    c = rec(mid=52.0)[0]["out"]
    check("trades cap full of starred runs: new run metrics_only + trade storage message",
          c["payload"] == "metrics_only" and "trade storage full" in c["note"], c)
    check("trades total never exceeds the cap", trades_used() <= ztr)


# ---- backup export --------------------------------------------------------
def _home_with_ledger_from(db_path):
    home = Path(SCRATCH) / ("home%d" % len(os.listdir(SCRATCH)))
    home.mkdir()
    shutil.copyfile(db_path, home / "pine-lab.db")
    return home


def test_backup_export_filters_a_copy_not_the_live_ledger():
    fresh(seed_runs=[{"phase": "search", "combo": "c1", "symbol": "AAA", "window": "W1",
                      "strategy": "user_fixture_v1", "engine": "pynecore", "profit_factor": 2.0,
                      "total_trades": 50}])
    full = rec(symbol="AAA", history={"chart": {"plot": os.urandom(20000), "manifest": b"{}"}})[0]["out"]
    rec(symbol="AAA", mid=51.0, size=50000)
    rh.TRADES_CAP_BYTES = 1
    meta_only = rec(symbol="AAA", mid=52.0)[0]["out"]
    rh.TRADES_CAP_BYTES = _CAPS[1]
    live_before = Path(db.DB_PATH).read_bytes()
    home = Path(db.DB_PATH).parent
    snap = backup.freeze_ledger_snapshot(home, home / "staging")
    check("live ledger bytes unchanged by the export", Path(db.DB_PATH).read_bytes() == live_before)
    live = {r["id"]: r["payload"] for r in q("SELECT id, payload FROM run_history")}
    check("live ledger still holds full payload and snapshots",
          list(live.values()).count("full") == 2 and q("SELECT COUNT(*) n FROM bar_snapshots")[0]["n"] == 2, live)
    s = sqlite3.connect(snap)
    s.row_factory = sqlite3.Row
    sp = {r["id"]: r["payload"] for r in s.execute("SELECT id, payload FROM run_history")}
    check("export: full -> trades_only", sp[full["id"]] == "trades_only" and list(sp.values()).count("full") == 0, sp)
    check("export: metrics_only and legacy_metrics unchanged",
          sp[meta_only["id"]] == "metrics_only" and list(sp.values()).count("legacy_metrics") == 1, sp)
    check("export: no plot/manifest blobs, no bar snapshots",
          s.execute("SELECT COUNT(*) FROM run_blobs WHERE kind!='trades'").fetchone()[0] == 0
          and s.execute("SELECT COUNT(*) FROM bar_snapshots").fetchone()[0] == 0)
    check("export: trades blobs kept",
          s.execute("SELECT COUNT(*) FROM run_blobs WHERE kind='trades'").fetchone()[0] == 2)
    check("export: runs table intact", s.execute("SELECT COUNT(*) FROM runs").fetchone()[0] ==
          sqlite3.connect(db.DB_PATH).execute("SELECT COUNT(*) FROM runs").fetchone()[0])
    check("export: integrity ok", s.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
    s.close()
    check("export: VACUUM reclaimed the stripped space (copy is smaller)",
          Path(snap).stat().st_size < len(live_before) - 60000, (Path(snap).stat().st_size, len(live_before)))
    return snap


def test_restore_old_format_backup_then_cutover():
    d = fresh(seed_runs=[{"phase": "search", "combo": "c1", "symbol": "AAA", "window": "W1",
                          "strategy": "user_fixture_v1", "engine": "pynecore", "profit_factor": 2.0,
                          "total_trades": 50}])
    snap = backup.freeze_ledger_snapshot(d, d / "staging")          # pre-0.5 ledger: no run_history
    s = sqlite3.connect(snap)
    check("old-format export adds nothing and strips nothing",
          not s.execute("SELECT 1 FROM sqlite_master WHERE name IN ('run_history','run_blobs','bar_snapshots')").fetchone()
          and s.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1)
    s.close()
    restored = Path(SCRATCH) / "restored-old.db"
    shutil.copyfile(snap, restored)
    db.DB_PATH = restored                                          # "restore" = this is now the live ledger
    out = rec(symbol="AAA")[0]["out"]
    check("new app on a restored old-format ledger: cutover copies the old runs once",
          q("SELECT COUNT(*) n FROM run_history WHERE payload='legacy_metrics'")[0]["n"] == 1 and out["payload"] == "full")


def test_restore_new_format_then_rerun_identical_bars_then_evict_reclaims():
    fresh(seed_runs=[{"phase": "search", "combo": "c1", "symbol": "AAA", "window": "W1",
                      "strategy": "user_fixture_v1", "engine": "pynecore", "profit_factor": 2.0,
                      "total_trades": 50}])
    bars = os.urandom(6000)
    orig = rec(symbol="AAA", bars=bars, history={"chart": {"plot": os.urandom(800)}})[0]["out"]
    rh.TRADES_CAP_BYTES = 1
    meta = rec(symbol="AAA", mid=55.0)[0]["out"]                    # originally metrics_only
    rh.TRADES_CAP_BYTES = _CAPS[1]
    d = Path(db.DB_PATH).parent
    snap = backup.freeze_ledger_snapshot(d, d / "staging")
    restored = Path(SCRATCH) / "restored-new.db"
    shutil.copyfile(snap, restored)
    db.DB_PATH = restored
    con = sqlite3.connect(restored)
    check("restored: original run is trades_only, trades readable, chart gone",
          payloads()[orig["id"]] == "trades_only" and rh.get_blob(con, orig["id"], "trades") is not None
          and rh.get_bars(con, orig["id"]) is None and rh.get_blob(con, orig["id"], "plot") is None)
    con.close()
    again = rec(symbol="AAA", mid=60.0, bars=bars)[0]["out"]        # identical bars, re-run
    check("re-run on identical bars: new run is full and gets the snapshot back",
          again["payload"] == "full" and q("SELECT COUNT(*) n FROM bar_snapshots")[0]["n"] == 1)
    check("the old restored run did NOT regain a chart (a re-run is a new run)",
          payloads()[orig["id"]] == "trades_only")
    zb = len(zlib.compress(bars))
    rh.CHART_CAP_BYTES = zb                                          # room for exactly one snapshot
    other = rec(symbol="AAA", mid=61.0)[0]["out"]                    # different bars: evicts `again`
    p = payloads()
    check("evicting the only run on those bars reclaims the snapshot",
          p[again["id"]] == "trades_only" and other["payload"] == "full"
          and [r[0] for r in q("SELECT bars_sha256 FROM bar_snapshots")] ==
          [q("SELECT bars_sha256 FROM run_history WHERE id=?", (other["id"],))[0][0]], p)
    check("originally metrics_only and legacy rows are untouched by all of it",
          p[meta["id"]] == "metrics_only"
          and q("SELECT COUNT(*) n FROM run_history WHERE payload='legacy_metrics'")[0]["n"] == 1)
    check("snapshot refcount == count of full runs naming it",
          q("SELECT COUNT(*) n FROM bar_snapshots")[0]["n"] ==
          q("SELECT COUNT(DISTINCT bars_sha256) n FROM run_history WHERE payload='full'")[0]["n"])


def test_null_exit_mode_never_overwrites_a_known_one():
    fresh()
    params = {"sample_period": 4, "threshold": 50.0}
    con = sqlite3.connect(db.DB_PATH)
    con.execute("INSERT INTO runs (phase, combo, symbol, actor, exit_mode) VALUES (?,?,?,?,?)",
                (db.PHASE, db.combo_for("DEMO", params), "DEMO", db.actor(), "known"))
    con.commit()
    con.close()
    orig = db.exit_mode_of
    db.exit_mode_of = lambda *a, **k: None
    try:
        rec()
    finally:
        db.exit_mode_of = orig
    check("upsert keeps a known exit_mode when the new one is NULL",
          q("SELECT exit_mode FROM runs")[0]["exit_mode"] == "known")


def test_cap_eviction_prefers_this_symbols_own_retention():
    """codex W0 #1: trades cap holds B(oldest) + KEEP runs of A. Saving one more
    A must drop A's oldest (due anyway), never B's."""
    fresh()
    rh.KEEP_PER_SYMBOL = 3
    h, _, _ = rec(symbol="BBB", mid=1.0, n_trades=40)
    for i in range(3):
        rec(symbol="AAA", mid=10.0 + i, n_trades=40)
    rh.TRADES_CAP_BYTES = trades_used()          # exactly full
    before = payloads()
    rec(symbol="AAA", mid=99.0, n_trades=40)
    after = payloads()
    bid = h["out"]["id"] if "out" in h else min(before)
    check("other symbol's run keeps its trades", after[min(before)] == before[min(before)],
          (before, after))
    check("trades never exceed cap", trades_used() <= rh.TRADES_CAP_BYTES)
    check("new run stored with trades", after[max(after)] in ("full", "trades_only"), after)


def test_rejected_run_does_not_cost_another_run_its_payload():
    """codex W0 r2: a run that ends metrics_only (too big for the trades cap)
    must not have evicted this symbol's oldest retained run on the way."""
    fresh()
    rh.KEEP_PER_SYMBOL = 3
    for i in range(3):
        rec(symbol="AAA", mid=10.0 + i, n_trades=5)
    before = payloads()
    rh.TRADES_CAP_BYTES = trades_used() + 50
    h, _, _ = rec(symbol="AAA", mid=99.0, n_trades=4000)   # trades blob > cap
    after = payloads()
    check("oversize run saved metrics_only", after[max(after)] == "metrics_only", after)
    check("existing runs keep their payload", all(after[k] == v for k, v in before.items()),
          (before, after))
    check("no eviction reported for the rejected run", not (h.get("out") or {}).get("evicted"),
          h.get("out"))


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print("--", name)
            try:
                fn()
            except Exception as exc:                      # a crash is a failure, loudly
                import traceback
                traceback.print_exc()
                check(name + " ran to completion", False, repr(exc))
    shutil.rmtree(SCRATCH, ignore_errors=True)
    print("\n%d failure(s)" % len(FAILURES))
    if FAILURES:
        print("FAILED:", FAILURES)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
