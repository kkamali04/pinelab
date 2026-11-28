"""Convert a user's cached Alpaca bars to regular-session engine CSV."""
import argparse
import csv
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent
SRC = os.environ.get("PINE_BARS_DIR") or str(BASE / "bars")
DST = os.environ.get("PINELAB_WORKDIR") or str(BASE / "workdir")
DST = str(Path(DST) / "data")

def convert(sym, src_dir=None, dst_dir=None):
    """Copy all regular-session rows without selecting a research window."""
    if not sym or not all(c.isalnum() or c in ".-" for c in sym):
        raise ValueError("invalid symbol")
    src = Path(src_dir or SRC) / f"{sym}_5m.csv"
    if not src.is_file():
        print(f"  {sym}: no cached bars at {src}")
        return None
    dest = Path(dst_dir or DST)
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"{sym}_5m_rth.csv"
    count = 0
    with src.open(encoding="utf-8", newline="") as source, out.open("w", encoding="utf-8", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(["time", "open", "high", "low", "close", "volume"])
        for row in csv.DictReader(source):
            if row.get("session") == "regular":
                writer.writerow([row["timestamp_utc"], *[row[k] for k in ("open", "high", "low", "close", "volume")]])
                count += 1
    print(f"  {sym}: {count:,} regular-session bars -> {out}")
    return str(out)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbols", nargs="+")
    parser.add_argument("--source", default=SRC)
    parser.add_argument("--dest", default=DST)
    args = parser.parse_args()
    for symbol in args.symbols:
        convert(symbol, args.source, args.dest)
