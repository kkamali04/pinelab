"""Exact input receipts against an independent real-engine plot and stored bytes."""
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import os
from pathlib import Path
import subprocess
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "viewer/api")]
import engine
import pinelab_local as local
import run_history


def check(name, condition):
    if not condition:
        raise AssertionError(name)
    print("PASS " + name, flush=True)


def main():
    with tempfile.TemporaryDirectory(prefix="pinelab-exact-input-") as td:
        root = Path(td)
        # Include a later off-grid value to force the real converter's writer
        # to promote/rebuild after first writing compact on-grid records.
        for symbol, closes in (("ONTICK", (100.1, 100.2, 100.3)),
                               ("OFFGRID", (100.1, 100.123456789, 100.234567891))):
            profile = root / symbol
            rows = [(datetime(2026, 1, 5, 14, 30, tzinfo=timezone.utc) + timedelta(minutes=5*i),
                     100., 102., 99., close, 1000.) for i, close in enumerate(closes)]
            local.write_dataset(profile, symbol, rows)
            work = profile / "bot-workdir"
            (work / "scripts").mkdir()
            script = work / "scripts/input_probe.py"
            script.write_text('"""@pyne"""\nfrom pynecore.lib import script, close, plot\n'
                              '@script.strategy("Input receipt probe")\ndef main():\n'
                              '    plot(close, title="observed_close")\n', encoding="utf-8")
            source = work / f"data/{symbol}_5m_rth.csv"
            plot = profile / "observed.csv"
            cmd = ([sys.executable, str(ROOT / "pinelab_pyne.py"), "--private-conversion-dir", str(source.parent)]
                   if os.name == "nt" else [str(Path(sys.executable).parent / "pyne")])
            child = subprocess.run(cmd + ["-w", str(work), "run", str(script), str(source), "-pp", str(plot)],
                env=dict(os.environ, PYTHONIOENCODING="utf-8"), capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=60)
            if child.returncode:
                print(child.stderr[-2500:], flush=True)
            check(symbol + " trusted probe executes in actual pinned engine", child.returncode == 0)
            with plot.open(encoding="utf-8", newline="") as f:
                observed = [{"time": int(datetime.fromisoformat(r["time"]).timestamp()),
                             "close": float(r["observed_close"])} for r in csv.DictReader(f)]
            captured = engine.execution_input_snapshot(source)
            receipt = captured["_input_receipt"]
            check(symbol + " receipt equals strategy's independently plotted close series",
                  receipt["bars_digest"] == engine.digest_series(observed) and receipt["bars"] == len(closes))
            check(symbol + " exact price scope and artifact hash are explicit",
                  receipt["digest_scope"] == "time-seconds-and-close"
                  and captured["bars_sha256"] == hashlib.sha256(source.with_suffix(".ohlcv").read_bytes()).hexdigest())
            if symbol == "ONTICK":
                raw_container = source.with_suffix(".ohlcv").read_bytes()
                # Read only the observed pinned writer's standard compact
                # record to prove the stored delta itself is quantized. This
                # independent probe is not used by production receipts.
                header_size, record_size = struct.unpack_from("<II", raw_container, 12)
                raw_close = (struct.unpack_from("<d", raw_container, header_size + 8)[0]
                             + struct.unpack_from("<f", raw_container, header_size + 24)[0])
                check("tick-grid snapping uses actual reader, not raw f32 delta reconstruction",
                      record_size == 36 and raw_close != observed[0]["close"]
                      and receipt["input_comparison"]["matches_source"] is True)
            else:
                check("off-grid prices survive actual converter promotion exactly",
                      [r["close"] for r in observed] == list(closes))
            raw, fmt = captured["_bars_snapshot"]
            source.write_text("source replaced after run", encoding="utf-8")
            source.with_suffix(".ohlcv").unlink()
            replayed = run_history.snapshot_bars(raw, fmt)
            check(symbol + " replay uses retained converted input after source and cache removal",
                  engine.digest_series(replayed) == receipt["bars_digest"])
            changed = [dict(r) for r in replayed]
            changed[-1]["close"] += .01
            check(symbol + " a changed displayed close cannot match the receipt",
                  engine.digest_series(changed) != receipt["bars_digest"])
        from pynecore.core.ohlcv import OHLCVWriter
        from pynecore.types.ohlcv import OHLCV
        for label, ms, grid in (("subsecond", 1767623400123, True),
                                ("lossy", 1767623400000, False)):
            path = root / f"{label}.ohlcv"
            kwargs = {"minmove": 1, "pricescale": 100} if grid else {}
            with OHLCVWriter(path, "5", truncate=True, **kwargs) as writer:
                writer.write(OHLCV(ms, 100., 102., 99., 100.1, 1000.))
            rejected = False
            try:
                engine.execution_input_snapshot(path)
            except ValueError:
                rejected = True
            check(label + " input cannot earn an exact browser receipt", rejected)
    print("Exact input receipt checks passed (real engine and synthetic prices).")


if __name__ == "__main__":
    main()
