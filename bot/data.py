                      
'Fetch user-configured Alpaca 5-minute bars into the local cache. Credentials are read by name from environment or PINE_ENV_FILE; no provider secrets are printed. The adapter labels US Eastern pre/regular/post sessions and defaults to the IEX feed.'
import csv
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), 'tools'))
from lab_console import enable_utf8              
                                                                  
                                                                    
                                                       
enable_utf8()

BASE = os.path.dirname(os.path.abspath(__file__))
                                                                           
                                                                              
                                                                           
                                                              
BARS = os.environ.get("PINE_BARS_DIR") or os.path.join(BASE, "bars")
                                                                            
                                                                         
                                                                         
                                  
ENV = os.environ.get("PINE_ENV_FILE") or os.path.join(BASE, ".env")

                                                                          
                                                                              
                                                                              
def _et_offset(dt_utc):
    """US Eastern offset in hours. DST: second Sunday of March to first Sunday of November."""
    y = dt_utc.year
    mar = datetime(y, 3, 8, tzinfo=timezone.utc)
    while mar.weekday() != 6:
        mar += timedelta(days=1)
    dst_start = mar.replace(hour=7)
    nov = datetime(y, 11, 1, tzinfo=timezone.utc)
    while nov.weekday() != 6:
        nov += timedelta(days=1)
    dst_end = nov.replace(hour=6)
    return -4 if dst_start <= dt_utc < dst_end else -5


def _session_of(dt_et):
    m = dt_et.hour * 60 + dt_et.minute
    if 9 * 60 + 30 <= m < 16 * 60:
        return "regular"
    if 4 * 60 <= m < 9 * 60 + 30:
        return "pre"
    return "post"


def _read_env(name):
    'Read one named variable from the process environment, then the configured local env file.'
    v = os.environ.get(name)
    if v:
        return v
    try:
        with io.open(ENV, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except FileNotFoundError:
        return None
    return None


                                                                             
                                                                           
                                                                            
                                                                            
                                                                           
                                                                           
                                                  
DEFAULT_FEED = "iex"


def _creds():
    'Return configured provider credentials or (None, None). Never print secret values.'
    k = _read_env("ALPACA_API_KEY")
    s = _read_env("ALPACA_SECRET_KEY")
    if not k or not s:
        print("  ALPACA_API_KEY / ALPACA_SECRET_KEY not found in the .env")
        return None, None
    return k, s


class NoCredentials(RuntimeError):
    """ALPACA_API_KEY / ALPACA_SECRET_KEY are not available to this process."""


class AlpacaRejected(RuntimeError):
    """Alpaca answered 401/403 - the key is wrong, revoked, or lacks market data."""
    def __init__(self, status):
        self.status = status
        super().__init__("alpaca rejected the request: HTTP %d" % status)


class NoBarsReturned(RuntimeError):
    """Alpaca accepted the request but returned zero bars for this symbol."""


class FetchIncomplete(RuntimeError):
    'Pagination failed before completion. Callers using raise_errors=True must not activate this partial dataset.'
    def __init__(self, symbol, pages, bars):
        self.symbol, self.pages, self.bars = symbol, pages, bars
        super().__init__(
            "pagination stopped after %d page(s) / %d bars for %s - treating "
            "as incomplete, nothing written" % (pages, bars, symbol))


def fetch(symbol, start="2020-01-01", timeframe="5Min", feed=DEFAULT_FEED, bars_dir=None,
          raise_errors=False):
    'Fetch a symbol using explicit feed and optional cache directory. raise_errors=True gives importable callers typed failures.'
    key, sec = _creds()
    if not key or not sec:
        if raise_errors:
            raise NoCredentials()
        return None
    out_dir = bars_dir or BARS
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"{symbol}_5m.csv")

    rows, page, pages = [], None, 0
    complete = False
    while True:
        q = {
            "symbols": symbol, "timeframe": timeframe, "start": start,
            "limit": "10000", "adjustment": "raw", "feed": feed,
        }
        if page:
            q["page_token"] = page
        url = "https://data.alpaca.markets/v2/stocks/bars?" + urllib.parse.urlencode(q)
        req = urllib.request.Request(url, headers={
            "APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec, "accept": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if raise_errors and e.code in (401, 403):
                raise AlpacaRejected(e.code) from e
                                                                                  
                                                                        
            print(f"  request failed on page {pages + 1}: HTTPError {e.code}")
            break
        except Exception as e:
            print(f"  request failed on page {pages + 1}: {type(e).__name__}")
            break

        bars = (d.get("bars") or {}).get(symbol) or []
        rows.extend(bars)
        pages += 1
        page = d.get("next_page_token")
        print(f"    page {pages}: +{len(bars)} bars (total {len(rows)})")
        if not page:
            complete = True
            break
        time.sleep(0.35)                                           

                                                                          
                                                                            
                                                                       
                                                                          
                                                                        
                                                                           
                                                                          
                                                            
    if not complete and raise_errors:
        raise FetchIncomplete(symbol, pages, len(rows))

    if not rows:
        if raise_errors:
            raise NoBarsReturned(symbol)
        print(f"  {symbol}: NO BARS RETURNED — symbol may not exist on this feed, or the range is empty")
        return None

    with io.open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["timestamp_utc", "timestamp_et", "open", "high", "low", "close", "volume", "session"])
        for b in rows:
            dt = datetime.fromisoformat(b["t"].replace("Z", "+00:00"))
            et = dt + timedelta(hours=_et_offset(dt))
            w.writerow([dt.isoformat(), et.strftime("%Y-%m-%d %H:%M:%S"),
                        b["o"], b["h"], b["l"], b["c"], b["v"], _session_of(et)])

    first, last = rows[0]["t"][:10], rows[-1]["t"][:10]
    reg = sum(1 for b in rows
              if _session_of(datetime.fromisoformat(b["t"].replace("Z", "+00:00"))
                             + timedelta(hours=_et_offset(datetime.fromisoformat(b["t"].replace("Z", "+00:00"))))) == "regular")
    print(f"  {symbol}: {len(rows):,} bars  {first} -> {last}  ({reg:,} regular-session)  -> {out}")
    return out


def info(symbol):
    p = os.path.join(BARS, f"{symbol}_5m.csv")
    if not os.path.exists(p):
        print(f"  {symbol}: not cached")
        return
    rows = list(csv.DictReader(io.open(p, encoding="utf-8")))
    reg = [r for r in rows if r["session"] == "regular"]
    days = sorted({r["timestamp_et"][:10] for r in reg})
    closes = [float(r["close"]) for r in reg]
    print(f"  {symbol}: {len(rows):,} bars, {len(reg):,} regular-session, {len(days)} trading days")
    print(f"    {days[0]} -> {days[-1]}")
    print(f"    close range ${min(closes):,.2f} -> ${max(closes):,.2f}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "info"
    syms = sys.argv[2:]
    if not syms:
        raise SystemExit("Usage: python bot/data.py <fetch|info> SYMBOL [SYMBOL ...]")
    for s in syms:
        (fetch if cmd == "fetch" else info)(s)
