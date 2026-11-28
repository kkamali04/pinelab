'Shared original hand-calculated synthetic fixtures for the validated specification compiler. Prices and rules are invented to isolate signal timing, fills, stops, targets, reversal, slippage and end-of-day behavior. No market-data oracle or researched strategy is used.'
import csv
import io
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "viewer", "api"))
import strategy_compiler as sc  # noqa: E402
import strategy_spec as ss  # noqa: E402

PYNE = os.environ.get("PYNE_EXE") or shutil.which("pyne") or "pyne"
MINTICK = 0.01
SLIPPAGE_TICKS = 2
SLIP = MINTICK * SLIPPAGE_TICKS   # $0.02 - every fixture's slippage unit
QTY = 100

TOML_TEMPLATE = """[symbol]
prefix = "FIX"
description = "{sym}"
ticker = "{sym}"
currency = "USD"
basecurrency = "USD"
period = "5"
type = "other"
mintick = {mintick:.8f}
pricescale = {pricescale}
minmove = 1
pointvalue = 1.00000000
mincontract = 1.00000000
timezone = "UTC"
volumetype = "base"

[[opening_hours]]
day = 1
start = "00:00:00"
end = "23:59:59"

[[session_starts]]
day = 1
time = "00:00:00"

[[session_ends]]
day = 7
time = "23:59:59"
"""


def write_bars(dest_dir, stem, bars):
    "Write synthetic timestamp/OHLCV CSV and instrument metadata for the pinned engine. The all-week session lets the compiler's explicit clock rules control the test."
    os.makedirs(dest_dir, exist_ok=True)
    csv_path = os.path.join(dest_dir, stem + ".csv")
    with io.open(csv_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["timestamp", "open", "high", "low", "close", "volume"])
        for row in bars:
            ts, _et, o, h, l, c, v, _session = row
            w.writerow([ts, o, h, l, c, v])
    toml_path = os.path.join(dest_dir, stem + ".toml")
    with io.open(toml_path, "w", encoding="utf-8") as fh:
        fh.write(TOML_TEMPLATE.format(sym=stem, mintick=MINTICK, pricescale=100))
    return csv_path, toml_path


def bar(day, hour, minute, o, h, l, c, v=100):
    """One 5-minute bar at 2025-02-DD hh:mm:00 UTC (a Thursday-anchored week
    inside session_starts' Monday-Sunday span, so every bar is session
    "regular" for both the CSV's own label and the engine's clock-based
    detection)."""
    ts = "2025-02-%02dT%02d:%02d:00+00:00" % (day, hour, minute)
    et = "2025-02-%02d %02d:%02d:00" % (day, hour - 5, minute)  # cosmetic only
    return (ts, et, o, h, l, c, v, "regular")


def bar_on(date, hour, minute, o, h, l, c, v=100):
    """bar() on any YYYY-MM-DD (UTC clock) - for calendar-dependent fixtures
    such as NYSE half days."""
    ts = "%sT%02d:%02d:00+00:00" % (date, hour, minute)
    return (ts, ts, o, h, l, c, v, "regular")


def compile_and_write_script(spec_dict, scripts_dir, name):
    canon = ss.validate(ss.parse_json_strict(__import__("json").dumps(spec_dict)), mode="save")
    src, tunables = sc.compile_spec(canon, canon["name"])
    sc.ast_check(src)
    # Series-index support (x[1], x[2], ...) needs an explicit annotation on
    # a LOCAL variable (builtins close/open/high/low get it for free) - the
    # compiler already emits this for any indicator referenced by a rising/
    # falling condition; fixtures that use rising/falling exercise that path,
    # the rest do not need it.
    path = os.path.join(scripts_dir, name + ".py")
    os.makedirs(scripts_dir, exist_ok=True)
    with io.open(path, "w", encoding="utf-8") as fh:
        fh.write(src)
    return path, canon, tunables


def run_pyne(workdir, script_path, data_csv_path):
    stats = os.path.join(workdir, "stats.csv")
    trades = os.path.join(workdir, "trades.csv")
    for p in (stats, trades):
        if os.path.exists(p):
            os.remove(p)
    # PYTHONIOENCODING=utf-8: pyne's own "rich" progress spinner writes
    # glyphs (e.g. U+280B) that a captured pipe's default cp1252 decode
    # cannot handle - the exact class of bug bot/local_sweep.py's
    # lab_console.enable_utf8() exists to dodge, here on pyne's OWN stdout
    # rather than this project's.
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    cmd = [PYNE]
    if os.name == "nt" and not os.environ.get("PYNE_EXE"):
        # Match the source app's scoped workaround for the pinned engine's
        # Windows conversion rename bug. Keep explicit external overrides.
        cmd = [sys.executable, os.path.join(ROOT, "pinelab_pyne.py"),
               "--private-conversion-dir", os.path.dirname(data_csv_path)]
    r = subprocess.run(
        cmd + ["-w", workdir, "run", script_path, data_csv_path,
         "--no-plot", "-sp", stats, "-tp", trades],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60, env=env)
    if r.returncode != 0:
        raise RuntimeError("pyne failed (rc=%d):\n%s" % (r.returncode, (r.stderr or r.stdout)[-3000:]))
    return stats, trades


def read_trades(path):
    if not os.path.isfile(path):
        return []
    with io.open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def read_stats(path):
    out = {}
    if not os.path.isfile(path):
        return out
    for row in csv.reader(io.open(path, encoding="utf-8")):
        if len(row) >= 2 and row[0]:
            try:
                out[row[0]] = float(row[1])
            except ValueError:
                pass
    return out


class Fixture:
    """One synthetic-bar case: builds bars, compiles+runs a spec, and gives
    the test function `trades` (list of dict rows) and `stats` (dict) to
    assert hand-calculated expectations against. Cleans up its own temp dir."""

    def __init__(self, name, spec, bars):
        self.name = name
        self.spec = spec
        self.bars = bars
        self._tmp = None

    def __enter__(self):
        self._tmp = tempfile.mkdtemp(prefix="pinelab_fixture_" + self.name + "_")
        data_dir = os.path.join(self._tmp, "data")
        scripts_dir = os.path.join(self._tmp, "scripts")
        csv_path, toml_path = write_bars(data_dir, self.name, self.bars)
        script_path, canon, tunables = compile_and_write_script(self.spec, scripts_dir, self.name)
        self.canon = canon
        self.tunables = tunables
        stats_path, trades_path = run_pyne(self._tmp, script_path, csv_path)
        self.stats = read_stats(stats_path)
        self.trades = read_trades(trades_path)
        self.data_csv = csv_path   # pyne leaves its converted .ohlcv beside it
        return self

    def __exit__(self, *exc):
        if self._tmp:
            shutil.rmtree(self._tmp, ignore_errors=True)
        return False


def approx(a, b, tol=0.005):
    return abs(float(a) - float(b)) <= tol
