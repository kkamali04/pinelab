"""Synthetic retained history, leaderboard, replay, authentication and transaction gates.

Uses invented records only. Real-engine restart/replay is covered separately
by local_smoke_test.py, with generated prices and an isolated profile.
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
TOKEN = "w2-test-token"
base = None            # pinelab_run_history_test, imported in main() (child processes must not import it)


def ohlcv(n=50, start=1_700_000_000):
    """A valid 48-byte-record PyneCore container: exact doubles, 5-minute bars."""
    head = b"\x89PYN\r\n\x1a\n" + struct.pack("<5i", 65538, 208, 48, 6, n)
    body = b"".join(struct.pack("<q5d", (start + 300 * i) * 1000, 10 + i, 11 + i, 9 + i,
                                10.5 + i, 1000.0 + i) for i in range(n))
    return head + b"\x00" * (208 - len(head)) + body


def synth(stats=None, symbol="DEMO", mid=50.0, **kw):
    """One recorded run with `stats` merged over make_result's; returns (out, result)."""
    result = base.make_result(**kw)
    result["stats"].update(stats or {})
    history = {}
    base.db.record_run(symbol, {"sample_period": 4, "threshold": mid},
                       result, bars_sha256=result["bars_sha256"], history=history)
    return history["out"], result


def client():
    import main as app_main
    from fastapi.testclient import TestClient
    return TestClient(app_main.app, base_url="http://127.0.0.1", headers={"x-pinelab-engine-token": TOKEN})


def test_history():
    base.fresh(seed_runs=[{"phase": "search", "combo": "c%d" % i, "symbol": "AAA", "window": "ALL",
                           "actor": (None, "batch:sweeper", base.db.actor())[i], "strategy": "user_fixture_v1",
                           "engine": "pynecore", "profit_factor": 2.0, "total_trades": 50} for i in range(3)])
    ids = [synth(symbol="AAA", mid=40.0 + i, bars=ohlcv())[0]["id"] for i in range(3)]
    synth(symbol="BBB", bars=ohlcv())
    synth(symbol="AAATEST", bars=ohlcv())
    c = client()
    r = c.get("/run-history", params={"symbol": "AAA", "limit": 4}).json()
    got = [x["id"] for x in r["runs"]]
    base.check("history: this symbol only, newest first, page of 4", got[:3] == ids[::-1] and len(got) == 4
               and r["total"] == 6 and all(x["symbol"] == "AAA" for x in r["runs"]), r)
    p2 = c.get("/run-history", params={"symbol": "AAA", "limit": 4, "offset": 4}).json()
    base.check("history: second page continues, no overlap",
               len(p2["runs"]) == 2 and not set(got) & {x["id"] for x in p2["runs"]}, p2)
    legacy = [x for x in r["runs"] + p2["runs"] if x["legacy"]]
    base.check("history: legacy rows listed as payload legacy_metrics with unknown fields None",
               len(legacy) == 3 and all(x["payload"] == "legacy_metrics" and x["win_pct"] is None
                                        and x["kind"] is None and x["buy_hold_pct"] is None
                                        and x["net_pct"] is None for x in legacy), legacy[:1])
    new = r["runs"][0]
    base.check("history: new row carries metrics, payload badge and star flag",
               new["payload"] == "full" and new["net_pct"] == 1.0 and new["pf"] == 1.5
               and new["buy_hold_pct"] == 7.25 and new["starred"] is False and new["trades"] == 3, new)
    base.check("history: unknown symbol -> empty page, not an error",
               c.get("/run-history", params={"symbol": "NOPE"}).json()["runs"] == [])
    base.check("history: bad symbol -> 400", c.get("/run-history", params={"symbol": "a b"}).status_code == 400)
    sealed = c.get("/run-history", params={"symbol": "AAATEST"}).json()
    base.check("history: sealed holdout never listed, but counted", sealed["runs"] == [] and sealed["holdout_hidden"] == 1, sealed)
    os.environ["PINELAB_ACTOR"] = "someone-else"
    try:
        other = c.get("/run-history", params={"symbol": "AAA"}).json()
    finally:
        os.environ.pop("PINELAB_ACTOR", None)
    base.check("history: runs are install-shared - another caller sees the same runs", other["total"] == 6, other["total"])
    allp = c.get("/run-history", params={"symbol": "AAA", "limit": 50}).json()["runs"]
    base.check("history: all 3 legacy rows (NULL actor, batch, own) are listed",
               sum(x["legacy"] for x in allp) == 3, [x["legacy"] for x in allp])


def test_leaderboard():
    base.fresh()
    inf = {"profit_factor": None, "gross_profit": 500.0, "gross_loss": 0.0}
    a1 = synth({"profit_factor": 9.0, "net_profit_pct": 1.0}, n_trades=40, mid=41.0, bars=ohlcv())[0]
    a2 = synth({"profit_factor": 3.0, "net_profit_pct": 2.0}, n_trades=40, mid=41.0, bars=ohlcv())[0]  # same config: replaces a1
    lo = synth({"profit_factor": 1.2}, n_trades=40, mid=42.0, bars=ohlcv())[0]
    mid = synth({"profit_factor": 2.0}, n_trades=40, mid=43.0, bars=ohlcv())[0]
    big = synth(inf, n_trades=40, mid=44.0, bars=ohlcv())[0]
    few = synth({"profit_factor": 50.0}, n_trades=29, mid=45.0, bars=ohlcv())[0]
    other_tf = synth({"profit_factor": 60.0}, n_trades=40, mid=46.0, data_key="DEMO_15m_rth", bars=ohlcv())[0]
    held = synth({"profit_factor": 70.0}, symbol="DEMOTEST", n_trades=40, bars=ohlcv())[0]
    c = client()
    r = c.get("/leaderboard", params={"timeframe": "5"}).json()
    rows = r["rows"]
    order = [x["id"] for x in rows]
    base.check("leaderboard: dedup by config_key keeps the LATEST execution (a2, not a1)",
               a2["id"] in order and a1["id"] not in order, order)
    base.check("leaderboard: finite PF high->low, then infinity LAST, run id on every row",
               order == [a2["id"], mid["id"], lo["id"], big["id"]]
               and [x["pf_inf"] for x in rows] == [False, False, False, True]
               and [x["rank"] for x in rows] == [1, 2, 3, 4] and all(x["id"] for x in rows), order)
    base.check("leaderboard: <30 trades, other timeframe and holdout runs excluded",
               not {few["id"], other_tf["id"], held["id"]} & set(order), order)
    base.check("leaderboard: mandatory filters are returned for the page to show",
               r["filters"] == {"timeframe": "5", "min_trades": 30, "holdout": "excluded"}, r["filters"])
    base.check("leaderboard: cohort list = symbol|window at this timeframe",
               r["cohort"] == "DEMO|ALL" and [x["cohort"] for x in r["cohorts"]] == ["DEMO|ALL"], r["cohorts"])
    r15 = c.get("/leaderboard", params={"timeframe": "15"}).json()
    base.check("leaderboard: the 15 minute board holds only the 15 minute run",
               [x["id"] for x in r15["rows"]] == [other_tf["id"]], r15["rows"])
    synth({"profit_factor": 4.0}, symbol="ZZZ", n_trades=40, bars=ohlcv())
    two = c.get("/leaderboard", params={"timeframe": "5", "cohort": "ZZZ|ALL"}).json()
    base.check("leaderboard: cohort switch ranks only that symbol+window",
               two["cohort"] == "ZZZ|ALL" and [x["symbol"] for x in two["rows"]] == ["ZZZ"]
               and len(two["cohorts"]) == 2, two["cohorts"])
    base.check("leaderboard: unknown cohort falls back to the largest, never an error",
               c.get("/leaderboard", params={"timeframe": "5", "cohort": "NOPE|ALL"}).json()["cohort"] == "DEMO|ALL")


def test_leaderboard_legacy_never_ranks():
    base.fresh(seed_runs=[{"phase": "search", "combo": "c1", "symbol": "AAA", "window": "ALL", "timeframe": "5", "actor": base.db.actor(),
                           "strategy": "user_fixture_v1", "engine": "pynecore", "profit_factor": 2.0, "total_trades": 99}])
    r = client().get("/leaderboard", params={"timeframe": "5"}).json()
    base.check("leaderboard: legacy rows (no config_key) never rank", r["rows"] == [] and r["cohort"] is None, r)


def test_replay_states():
    base.fresh(seed_runs=[{"phase": "search", "combo": "c1", "symbol": "AAA", "window": "ALL",
                           "actor": base.db.actor(), "strategy": "user_fixture_v1", "engine": "pynecore",
                           "profit_factor": 2.0, "total_trades": 50}])
    bars = ohlcv()
    import engine
    expect = engine.decode_ohlcv(bars)[0]
    pct = (expect[-1]["close"] / expect[0]["open"] - 1) * 100
    manifest = json.dumps({"series": [{"id": "ind:x", "title": "X", "kind": "ind"}], "entries": []}).encode()
    plot = "time,X\n" + "".join(
        "%s,%d\n" % (datetime.fromtimestamp(b["time"], timezone.utc).isoformat(), i)
        for i, b in enumerate(expect))
    plot = plot.encode()
    result = base.make_result(bars=bars)
    result["stats"]["buy_hold_return_pct"] = pct
    h = {"chart": {"plot": plot, "manifest": manifest}}
    base.db.record_run("AAA", {"sample_period": 4, "threshold": 77.0}, result,
                       bars_sha256=result["bars_sha256"], history=h)
    rid = h["out"]["id"]
    c = client()
    r = c.get("/runs/%d/replay" % rid).json()
    base.check("replay full: available, candles == stored snapshot, overlays from stored plot",
               r["available"] and r["bars"] == expect and r["overlays"]["series"]["ind:x"]["v"][3] == 3.0
               and r["reason"] is None, {k: r[k] for k in ("available", "reason")})
    base.check("replay full: trades and stats are the saved ones",
               r["result"]["trade_list"] == result["trade_list"] and r["result"]["stats"] == result["stats"]
               and r["result"]["trades"] == 3 and r["run"]["payload"] == "full")
    base.check("replay full: buy-and-hold from the snapshot == engine scalar within 0.01 pp",
               r["buy_hold"]["ok"] and abs(r["buy_hold"]["pct"] - pct) < 1e-9, r["buy_hold"])
    off = base.make_result(bars=bars)
    off["stats"]["buy_hold_return_pct"] = pct + 0.5
    ho = {}
    base.db.record_run("AAA", {"sample_period": 4, "threshold": 78.0}, off,
                       bars_sha256=off["bars_sha256"], history=ho)
    base.check("replay full: a scalar that disagrees is reported, not hidden",
               c.get("/runs/%d/replay" % ho["out"]["id"]).json()["buy_hold"]["ok"] is False)
    # evicted -> trades_only
    con = base.db._connect()
    con.execute("BEGIN IMMEDIATE")
    base.rh._downgrade(con, rid, "trades_only")
    con.commit()
    ev = c.get("/runs/%d/replay" % rid).json()
    base.check("replay trades_only: unavailable with the explicit reason, trades still returned",
               ev["available"] is False and ev["reason"] == base.rh.NO_CHART and ev["bars"] is None
               and ev["overlays"] is None and ev["result"]["trade_list"] == result["trade_list"], ev["reason"])
    con.execute("BEGIN IMMEDIATE")
    base.rh._downgrade(con, rid, "metrics_only")
    con.commit(); con.close()
    mo = c.get("/runs/%d/replay" % rid).json()
    base.check("replay metrics_only: unavailable, no trades", mo["available"] is False and mo["result"] is None
               and "metrics only" in mo["reason"], mo["reason"])
    leg = base.q("SELECT id FROM run_history WHERE payload='legacy_metrics'")[0]["id"]
    lg = c.get("/runs/%d/replay" % leg).json()
    base.check("replay legacy: 'metrics only (before 0.5)' and nothing else",
               lg["available"] is False and "before 0.5" in lg["reason"] and lg["result"] is None and lg["bars"] is None)
    base.check("replay: unknown id -> 404", c.get("/runs/99999/replay").status_code == 404)
    os.environ["PINELAB_ACTOR"] = "someone-else"
    try:
        base.check("replay: runs are install-shared - another caller can open it",
                   c.get("/runs/%d/replay" % rid).status_code == 200)
    finally:
        os.environ.pop("PINELAB_ACTOR", None)


def test_replay_of_a_restored_run():
    base.fresh()
    bars = ohlcv()
    out, result = synth(symbol="AAA", bars=bars)
    d = Path(base.db.DB_PATH).parent
    snap = base.backup.freeze_ledger_snapshot(d, d / "staging")
    restored = Path(base.SCRATCH) / "restored-w2.db"
    shutil.copyfile(snap, restored)
    base.db.DB_PATH = restored
    r = client().get("/runs/%d/replay" % out["id"]).json()
    base.check("replay restored: chart not in backup -> says so and that Run again is a NEW run",
               r["available"] is False and "Run again creates a new run" in r["reason"]
               and r["result"]["trade_list"] == result["trade_list"] and r["bars"] is None, r["reason"])


def test_star_toggles_only_starred():
    base.fresh()
    out, _ = synth(symbol="AAA", bars=ohlcv())
    c = client()
    before = base.q("SELECT * FROM run_history WHERE id=?", (out["id"],))[0]
    on = c.post("/runs/%d/star" % out["id"]).json()
    mid = base.q("SELECT * FROM run_history WHERE id=?", (out["id"],))[0]
    off = c.post("/runs/%d/star" % out["id"]).json()
    after = base.q("SELECT * FROM run_history WHERE id=?", (out["id"],))[0]
    diff = [k for k in before.keys() if before[k] != mid[k]]
    base.check("star: toggles on then off, and only `starred` ever changes",
               on["starred"] is True and off["starred"] is False and diff == ["starred"]
               and tuple(before) == tuple(after), (on, off, diff))
    base.check("star: shown in history", c.get("/run-history", params={"symbol": "AAA"}).json()["runs"][0]["starred"] is False)
    c.post("/runs/%d/star" % out["id"])
    base.check("star: a starred run survives the per-symbol keep",
               c.get("/run-history", params={"symbol": "AAA"}).json()["runs"][0]["starred"] is True)
    os.environ["PINELAB_ACTOR"] = "someone-else"
    try:
        base.check("star: install-shared - another caller can toggle it",
                   c.post("/runs/%d/star" % out["id"]).json()["starred"] is False)
    finally:
        os.environ.pop("PINELAB_ACTOR", None)
    base.check("star: unknown id -> 404", c.post("/runs/99999/star").status_code == 404)


def test_holdout_run_is_never_replayed_or_starred_by_id():
    """review #1 (P1): history hid sealed-holdout runs but replay/star served them by id."""
    base.fresh()
    held, _ = synth(symbol="AAATEST", bars=ohlcv())
    ok, _ = synth(symbol="AAA", bars=ohlcv())
    c = client()
    r = c.get("/runs/%d/replay" % held["id"])
    base.check("holdout: replay by id -> 404 and no data in the body",
               r.status_code == 404 and "bars" not in r.text and "trade_list" not in r.text, r.text[:120])
    s = c.post("/runs/%d/star" % held["id"])
    base.check("holdout: star by id -> 404 and `starred` unchanged",
               s.status_code == 404 and base.q("SELECT starred FROM run_history WHERE id=?", (held["id"],))[0]["starred"] == 0)
    base.check("holdout: a normal run still replays and stars",
               c.get("/runs/%d/replay" % ok["id"]).status_code == 200 and c.post("/runs/%d/star" % ok["id"]).status_code == 200)


def test_install_shared_scope_applies_before_dedup():
    """review #2 (P1): no actor filter anywhere; the shared scope feeds MAX(id) dedup."""
    base.fresh()
    os.environ["PINELAB_ACTOR"] = "alice"
    try:
        a = synth({"profit_factor": 2.0}, n_trades=40, mid=41.0, bars=ohlcv())[0]
        os.environ["PINELAB_ACTOR"] = "bob"
        # the ledger refuses a second person's write of alice's configuration (LedgerOwnershipError), so
        # bob's later execution of the SAME config_key is inserted the way a migrated ledger would hold it
        w = base.db._connect()
        cols = ("created_at, symbol, timeframe, window, kind, strategy, family, exit_mode, spec_json, script_sha256,"
                " bars_sha256, engine_version, compiler_version, params_json, buy_hold_pct, trades, is_holdout, config_key")
        bid = w.execute("INSERT INTO run_history (actor, stats_json, payload, " + cols + ") SELECT 'batch:bob',"
                        " json_set(stats_json,'$.profit_factor',3.0), 'metrics_only', " + cols + " FROM run_history WHERE id=?",
                        (a["id"],)).lastrowid
        w.commit()
        w.close()
        b = {"id": bid}
        c2 = synth({"profit_factor": 1.5}, n_trades=40, mid=42.0, bars=ohlcv())[0]
    finally:
        os.environ.pop("PINELAB_ACTOR", None)
    c = client()
    ids = [x["id"] for x in c.get("/leaderboard", params={"timeframe": "5"}).json()["rows"]]
    base.check("shared: one row per config across people - the LATEST (bob's) wins, the other config still ranks",
               ids == [b["id"], c2["id"]], ids)
    h = c.get("/run-history", params={"symbol": "DEMO"}).json()
    base.check("shared: history lists everyone's runs", {x["id"] for x in h["runs"]} == {a["id"], b["id"], c2["id"]})
    base.check("shared: replay and star work for a run recorded by someone else",
               c.get("/runs/%d/replay" % a["id"]).status_code == 200 and c.post("/runs/%d/star" % a["id"]).status_code == 200)


def test_replay_always_gives_a_reason_and_reads_one_snapshot():
    """review #7: a blob or snapshot GC'd under the reader must never give available=false, reason=null."""
    base.fresh()
    out, res = synth(symbol="AAA", bars=ohlcv())
    c = client()
    con = base.db._connect()
    con.execute("DELETE FROM bar_snapshots")
    con.commit()
    r = c.get("/runs/%d/replay" % out["id"]).json()
    base.check("gc: payload full but snapshot gone -> available false WITH a reason, trades still returned",
               r["available"] is False and r["reason"] and "missing" in r["reason"] and r["result"] is not None, r["reason"])
    con.execute("DELETE FROM run_blobs WHERE run_id=? AND kind='trades'", (out["id"],))
    con.commit()
    con.close()
    r = c.get("/runs/%d/replay" % out["id"]).json()
    base.check("gc: trades blob gone too -> still an explicit reason, no result",
               r["available"] is False and r["reason"] and r["result"] is None, r["reason"])
    # one read transaction: a cleanup that commits between the row read and the blob reads is not seen
    out2, _ = synth(symbol="BBB", bars=ohlcv(60), mid=77.0)
    real = base.rh.get_bars

    def get_bars_after_cleanup(c_, rid):
        w = base.db._connect()
        w.execute("PRAGMA busy_timeout=300")
        try:
            w.execute("BEGIN IMMEDIATE")
            base.rh._downgrade(w, rid, "trades_only")
            w.commit()
        except Exception:
            w.rollback()          # rollback-journal mode: the reader's lock refused the writer - also consistent
        finally:
            w.close()
        return real(c_, rid)
    base.rh.get_bars = get_bars_after_cleanup
    try:
        r = c.get("/runs/%d/replay" % out2["id"]).json()
    finally:
        base.rh.get_bars = real
    base.check("gc: a cleanup landing mid-replay does not tear the answer (one read transaction)",
               r["available"] is True and r["reason"] is None and r["bars"], (r["available"], r["reason"]))


def test_routes_require_the_engine_token_and_the_viewer_session():
    base.fresh()
    import main as app_main
    from fastapi.testclient import TestClient
    anon = TestClient(app_main.app, base_url="http://127.0.0.1")
    calls = [("get", "/run-history?symbol=AAA"), ("get", "/leaderboard?timeframe=5"),
             ("get", "/runs/1/replay"), ("post", "/runs/1/star")]
    base.check("auth: all four engine routes refuse a caller without the token",
               [getattr(anon, m)(p).status_code for m, p in calls] == [401] * 4)
    sys.path.insert(0, str(ROOT / "viewer"))
    import server
    base.check("auth: viewer maps the /api paths to engine routes and none is a public path",
               [server.run_api_name(p) for p in ("/api/history", "/api/leaderboard", "/api/runs/7/replay",
                                                  "/api/runs/7/star", "/api/runs/x/star", "/api/engine/bars")]
               == ["run-history", "leaderboard", "runs/7/replay", "runs/7/star", None, None]
               and not any(p.startswith(("/api/history", "/api/leaderboard", "/api/runs")) for p in server.PUBLIC_PATHS))
    base.check("auth: the proxy refuses an unlisted engine route",
               server.proxy_engine("runs/1/delete", "")[1] == 404 and server.proxy_engine("history", "")[1] == 404)


# --- the replay gate (#9), real engine in child processes --------------------
def main():
    global base
    # the identity gate must be OFF here (these tests are about the data, not the gate)
    for k in ("PINELAB_JWKS_FILE", "PINELAB_SUPABASE_JWKS_URL", "PINELAB_SUPABASE_URL",
              "SUPABASE_JWKS_URL", "SUPABASE_URL", "PINELAB_AUTH_MODE"):
        os.environ.pop(k, None)
    os.environ["PINELAB_ENGINE_ACCESS_TOKEN"] = TOKEN
    import pinelab_run_history_test as base
    base._no_identity_sync()
    sys.path.insert(0, str(ROOT / "viewer" / "api"))
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print("--", name)
            try:
                fn()
            except Exception as exc:
                import traceback
                traceback.print_exc()
                base.check(name + " ran to completion", False, repr(exc))
    shutil.rmtree(base.SCRATCH, ignore_errors=True)
    print("\n%d failure(s)" % len(base.FAILURES))
    if base.FAILURES:
        print("FAILED:", base.FAILURES)
    return 1 if base.FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
