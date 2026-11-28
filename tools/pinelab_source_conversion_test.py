"""Real source launcher/conversion checks in ordinary and deep scratch profiles.

Uses generated prices only. Checks the Windows conversion adapter, imported
and missing source metadata, retained replay, and isolation across profiles.
"""
import os
from pathlib import Path
import tempfile

import local_smoke_test as smoke


def main():
    with tempfile.TemporaryDirectory(prefix="pinelab-conversion-") as td:
        base = Path(td)
        for label, home in (
                ("ordinary", base / "ordinary profile"),
                ("deep", base / ("deep workspace " * 5 + "inside") / "isolated profile")):
            port, engine_port = smoke.local.free_port(), smoke.local.free_port()
            while port == engine_port:
                engine_port = smoke.local.free_port()
            proc, job, url = smoke.start(home, port, engine_port)
            try:
                family = smoke.request(url, "/api/engine/families")[1]["default"]
                status, result = smoke.request(url, "/api/engine/backtest", {
                    "symbol": "DEMO", "family": family, "params": {}})
                smoke.check(label + " profile runs actual engine", status == 200
                            and result.get("failed") is False and result["trades"] > 0)
                smoke.check(label + " compatibility is recorded", os.name != "nt"
                            or result["execution"]["conversion_compat"] == "windows-private-publication-v2")
                ex = result["execution"]
                smoke.check(label + " reports actual converted time-and-close input",
                            ex["digest_covers"] == "execution-input" and ex["digest_scope"] == "time-seconds-and-close"
                            and ex["bars"] == 3120 and ex["bars_digest"] == ex["source_digest"]
                            and ex["input_sha256"] == result["bars_sha256"]
                            and ex["data_file"].endswith(".ohlcv"))
                rid = result["run_history"]["id"]
                replay = smoke.request(url, f"/api/runs/{rid}/replay")[1]
                smoke.check(label + " synthetic provenance survives retained replay",
                            replay["result"]["data_source"] == result["data_source"]
                            and replay["result"]["data_feed"] == "synthetic")
                smoke.check(label + " actual input receipt survives retained replay",
                            replay["result"]["execution"] == result["execution"]
                            and len(replay["bars"]) == ex["bars"])
                import hashlib
                import sqlite3
                import zlib
                from contextlib import closing
                with closing(sqlite3.connect(home / "pine-lab.db")) as con:
                    fmt, compressed = con.execute("SELECT fmt,data FROM bar_snapshots WHERE bars_sha256=?",
                                                  (result["bars_sha256"],)).fetchone()
                raw = zlib.decompress(compressed)
                smoke.check(label + " exact converted container is retained and hashed",
                            fmt == "pyne-reader-v1" and hashlib.sha256(raw).hexdigest() == ex["input_sha256"]
                            and raw[:8] == b"\x89PYN\r\n\x1a\n")
                smoke.check(label + " profile starts with its own empty history",
                            smoke.request(url, "/api/history?symbol=DEMO")[1]["total"] == 1)
                csv_text = "time,open,high,low,close,volume\n" + "\n".join(
                    ",".join([row[0].isoformat(), *map(str, row[1:])])
                    for row in smoke.local.demo_rows()[:10])
                smoke.check(label + " imports separate CSV", smoke.request(url, "/api/local-import", {
                    "symbol": "MYDATA", "csv": csv_text})[0] == 201)
                status, imported = smoke.request(url, "/api/engine/backtest", {
                    "symbol": "MYDATA", "family": family, "params": {}})
                smoke.check(label + " zero-trade CSV conversion is a real result", status == 200
                            and imported.get("failed") is False and imported["trades"] == 0
                            and imported["data_feed"] == "user-csv"
                            and imported["data_source"]["synthetic"] is False)
                smoke.check(label + " zero-trade run also retains exact input verification",
                            imported["execution"]["digest_covers"] == "execution-input"
                            and imported["execution"]["bars"] == 10
                            and imported["execution"]["input_comparison"]["matches_source"] is True)
                (home / "bot-workdir/data/MYDATA_5m_rth.source.json").unlink()
                status, unknown = smoke.request(url, "/api/engine/backtest", {
                    "symbol": "MYDATA", "family": family, "params": {}})
                smoke.check(label + " missing metadata does not invent an Alpaca feed", status == 200
                            and unknown["data_feed"] == "unknown"
                            and unknown["data_source"]["synthetic"] is None)
                # Earlier replay must keep its recorded metadata, independent
                # of today's sidecar removal and another execution.
                imported_id = imported["run_history"]["id"]
                replay_imported = smoke.request(url, f"/api/runs/{imported_id}/replay")[1]
                smoke.check(label + " prior replay does not re-read changed metadata",
                            replay_imported["result"]["data_feed"] == "user-csv")
                print(f"PROFILE {label}: {len(str(home))} path characters", flush=True)
            finally:
                smoke.runtime.kill_job_contained(proc, job)
    print("Source conversion checks passed (two isolated profiles; synthetic data).")


if __name__ == "__main__":
    main()
