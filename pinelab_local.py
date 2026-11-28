"""Source-install launcher: one local profile, viewer and token-gated engine."""
import argparse
import csv
import json
import math
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen
import webbrowser
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent


def validate_tailscale_options(host, user):
    """Explicit Serve trust: one exact MagicDNS host and one login name."""
    import re
    if bool(host) != bool(user):
        raise ValueError("--tailscale-host and --tailscale-user must be supplied together")
    if not host:
        return
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if len(host) > 253 or not re.fullmatch(rf"(?:{label}\.){{2,}}ts\.net", host):
        raise ValueError("--tailscale-host must be an exact lowercase node.tailnet.ts.net hostname (no URL, port or wildcard)")
    if not re.fullmatch(r"[!-~]{1,254}", user) or "," in user:
        raise ValueError("--tailscale-user must be one exact printable ASCII Tailscale login, without spaces or commas")


def default_home():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share")
    return base / "PineLabCommunity"


def demo_rows():
    """Deterministic invented prices; no provider data or performance claims."""
    day = datetime(2026, 1, 5, 9, 30, tzinfo=ZoneInfo("America/New_York"))
    rows = []
    previous = 100.0
    for d in range(56):
        date = day + timedelta(days=d)
        if date.weekday() >= 5:
            continue
        for i in range(78):
            close = round(100 + d * .06 + 2 * math.sin(d * .7 + i / 8) + .6 * math.sin(i / 2), 2)
            op = previous
            rows.append(((date + timedelta(minutes=5*i)).astimezone(timezone.utc), op,
                         round(max(op, close) + .15, 2), round(min(op, close) - .15, 2),
                         close, 1000 + (i * 137 + d * 43) % 4000))
            previous = close
    return rows


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        return read_csv_stream(f)


def read_csv_stream(stream):
    rows = []
    for n, row in enumerate(csv.DictReader(stream), 2):
        try:
            dt = datetime.fromisoformat(row.get("time") or row.get("timestamp_utc") or row["timestamp"])
            values = [float(row[k]) for k in ("open", "high", "low", "close", "volume")]
            o, h, l, c, v = values
            et = dt.astimezone(ZoneInfo("America/New_York"))
            if (dt.tzinfo is None or not all(math.isfinite(x) for x in values)
                    or min(o,h,l,c) <= 0 or v < 0 or h < max(o,c) or l > min(o,c)
                    or l > h or dt.minute % 5 or dt.second or dt.microsecond
                    or et.weekday() >= 5 or not (570 <= et.hour*60 + et.minute < 960)
                    or (rows and dt <= rows[-1][0])):
                raise ValueError("expected increasing, timezone-aware 5-minute US regular-session OHLCV")
            rows.append((dt.astimezone(timezone.utc), *values))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"CSV row {n}: invalid timestamp/OHLCV or session; see docs/SETUP.md") from exc
    if not rows:
        raise ValueError("CSV contains no bars")
    return rows


def write_dataset(home, symbol, rows, synthetic=False):
    """Write matching chart/engine inputs, with explicit source metadata."""
    import re
    if not re.fullmatch(r"[A-Z][A-Z0-9]{0,9}", symbol):
        raise ValueError("symbol must contain 1-10 uppercase letters/digits and start with a letter")
    data = home / "bot-workdir/data"
    bars = home / "bars"
    data.mkdir(parents=True, exist_ok=True)
    bars.mkdir(parents=True, exist_ok=True)
    target = data / f"{symbol}_5m_rth.csv"
    if target.exists():
        raise ValueError(f"{symbol} already exists in this profile; use a new symbol or profile")
    with target.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time", "open", "high", "low", "close", "volume"])
        for dt, *values in rows:
            w.writerow([dt.isoformat(), *values])
    et_zone = ZoneInfo("America/New_York")
    with (bars / f"{symbol}_5m.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["timestamp_utc", "timestamp_et", "open", "high", "low", "close", "volume", "session"])
        for dt, *values in rows:
            w.writerow([dt.isoformat(), dt.astimezone(et_zone).isoformat(), *values, "regular"])
    target.with_suffix(".toml").write_text(
        '[symbol]\nprefix = "LOCAL"\ndescription = "Local CSV"\n'
        f'ticker = "{symbol}"\ncurrency = "USD"\nbasecurrency = "USD"\n'
        'period = "5"\ntype = "other"\nmintick = 0.01\npricescale = 100\n'
        'minmove = 1\npointvalue = 1.0\nmincontract = 1.0\ntimezone = "UTC"\nvolumetype = "base"\n'
        '[[opening_hours]]\nday = 1\nstart = "00:00:00"\nend = "23:59:59"\n'
        '[[session_starts]]\nday = 1\ntime = "00:00:00"\n'
        '[[session_ends]]\nday = 7\ntime = "23:59:59"\n', encoding="utf-8")
    target.with_suffix(".source.json").write_text(json.dumps({
        "symbol": symbol, "synthetic": synthetic, "source": "generated-demo-v1" if synthetic else "user-csv",
        "bars": len(rows), "timeframe": "5m", "regular_session_only": True,
        "currency": "USD", "tick_size": .01, "point_value": 1,
    }, indent=2), encoding="utf-8")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=default_home(), help="isolated local data profile")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--engine-port", type=int, default=0, help="0 chooses an available loopback port")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-demo", action="store_true")
    parser.add_argument("--import-csv", type=Path)
    parser.add_argument("--symbol", default="IMPORTED")
    parser.add_argument("--tailscale-host", help="opt in to authenticated Serve for this exact node.tailnet.ts.net host")
    parser.add_argument("--tailscale-user", help="only this exact Tailscale login may use the remote profile")
    args = parser.parse_args()
    try:
        validate_tailscale_options(args.tailscale_host, args.tailscale_user)
    except ValueError as exc:
        parser.error(str(exc))
    home = args.home.resolve()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    if not 0 <= args.engine_port <= 65535 or args.engine_port == args.port:
        parser.error("engine port must be 0 or a different valid port")

    if (home / "identity.json").exists() or (home / "app/state.json").exists():
        parser.error("this appears to be a legacy installation; choose a new --home")
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", args.port))
        except OSError:
            parser.error("viewer port is already in use; choose --port with another number")
    home.mkdir(parents=True, exist_ok=True)
    profile_lock = (home / ".local-profile.lock").open("a+b")
    if profile_lock.tell() == 0:
        profile_lock.write(b"\0")
        profile_lock.flush()
    profile_lock.seek(0)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(profile_lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(profile_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        parser.error("this data profile is already open; stop it or choose another --home")
    try:
        if args.import_csv:
            if args.symbol == "DEMO":
                raise ValueError("DEMO is reserved for synthetic data; choose another symbol")
            write_dataset(home, args.symbol, read_csv(args.import_csv))
        if not args.no_demo and not (home / "bot-workdir/data/DEMO_5m_rth.csv").exists():
            write_dataset(home, "DEMO", demo_rows(), synthetic=True)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    for directory in ("bot-workdir/scripts", "engine-tmp", "trades", "logs", "codex-homes"):
        (home / directory).mkdir(parents=True, exist_ok=True)
    import pinelab_runtime
    pinelab_runtime.ensure_ledger(home / "pine-lab.db")
    engine_port = args.engine_port or free_port()

    names = ("PATH", "PATHEXT", "SYSTEMROOT", "SystemRoot", "WINDIR", "COMSPEC", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA")
    env = {k: os.environ[k] for k in names if k in os.environ}
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PINELAB_HOME": str(home),
        "PYTHONPATH": str(ROOT),
        "PINELAB_LOCAL_LAUNCHER_PID": str(os.getpid()),
        "PINELAB_LOCAL_MODE": "1", "PINELAB_COMMUNITY_MODE": "1",
        "PINELAB_AUTH_MODE": "off", "PINELAB_2FA": "0",
        "PINELAB_ACTOR": "local-profile", "PINELAB_BIND": "127.0.0.1", "PORT": str(args.port),
        "PINELAB_PUBLIC_ORIGIN": f"http://127.0.0.1:{args.port},http://localhost:{args.port}",
        "PINELAB_DB": str(home / "pine-lab.db"), "PINELAB_WORKDIR": str(home / "bot-workdir"),
        "PINELAB_TMP_DIR": str(home / "engine-tmp"), "PINELAB_BARS_DIR": str(home / "bars"),
        "PINELAB_TRADES_DIR": str(home / "trades"), "PINELAB_CODEX_HOMES": str(home / "codex-homes"),
        "PINELAB_ENGINE_URL": f"http://127.0.0.1:{engine_port}",
        "PINELAB_ENGINE_NONCE": secrets.token_urlsafe(24),
        "PINELAB_ENGINE_ACCESS_TOKEN": secrets.token_urlsafe(32)})
    if args.tailscale_host:


        env["PINELAB_TAILSCALE_HOST"] = args.tailscale_host
        env["PINELAB_TAILSCALE_USER"] = args.tailscale_user
        env["PINELAB_PUBLIC_ORIGIN"] += f",https://{args.tailscale_host}"
    engine = None
    viewer = None
    try:

        engine, engine_job = pinelab_runtime.spawn_job_contained(
            [sys.executable, "-X", "utf8", "-m", "uvicorn", "main:app", "--app-dir", str(ROOT / "viewer/api"),
             "--host", "127.0.0.1", "--port", str(engine_port), "--log-level", "warning"], env, str(home))

        deadline = time.monotonic() + 30
        while True:
            if engine.poll() is not None:
                raise RuntimeError("engine exited during startup; check the terminal output")
            try:
                req = Request(env["PINELAB_ENGINE_URL"] + "/engine-ready", headers={"X-PineLab-Engine-Token": env["PINELAB_ENGINE_ACCESS_TOKEN"]})
                with urlopen(req, timeout=1) as r:
                    ready = json.load(r)


                if ready.get("nonce") != env["PINELAB_ENGINE_NONCE"] or Path(ready["db"]).resolve() != home / "pine-lab.db":
                    raise RuntimeError("engine identity/ledger mismatch")
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("engine did not become ready in 30 seconds")
                time.sleep(.15)
        viewer, viewer_job = pinelab_runtime.spawn_job_contained(
            [sys.executable, "-X", "utf8", str(ROOT / "viewer/server.py")], env, str(home))
        url = f"http://127.0.0.1:{args.port}/"
        deadline = time.monotonic() + 20
        while True:
            if viewer.poll() is not None:
                raise RuntimeError("viewer exited during startup; check the terminal output")
            try:
                with urlopen(url + "api/session", timeout=1) as r:
                    if not json.load(r).get("local_mode"):
                        raise RuntimeError("viewer is not the local profile")
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("viewer did not become ready in 20 seconds")
                time.sleep(.15)
        demo_note = "DEMO contains synthetic prices." if (home / "bot-workdir/data/DEMO_5m_rth.csv").exists() else "Use Import CSV to add data."
        remote_note = (f"Authenticated Tailscale Serve host allowed: https://{args.tailscale_host}/ (configure Serve separately)."
                       if args.tailscale_host else "Remote access disabled.")
        print(f"\nPine Lab ready: {url}\nLocal data: {home}\n{demo_note} Open Assistant to connect ChatGPT.\n{remote_note}\nCtrl+C stops both services.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        while engine.poll() is None and viewer.poll() is None:
            time.sleep(.3)
        raise RuntimeError("a service exited; restart Pine Lab and check the terminal output")
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError) as exc:
        print(f"Pine Lab: {exc}", file=sys.stderr)
        return 1
    finally:
        if viewer is not None:
            pinelab_runtime.kill_job_contained(viewer, viewer_job)
        if engine is not None:
            pinelab_runtime.kill_job_contained(engine, engine_job)
        profile_lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
