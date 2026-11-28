"""overlays.py - what the chart draws for a spec strategy run (release 5, W1).

Pure functions over the three things a run stores: the plot manifest (what each
plotted series is), the plot CSV (the engine's own values, one row per bar) and
the trade rows. Nothing here recomputes an indicator - R, decision bars and the
initial stop/target are read off the stored series, so a replay shows exactly
what the original run saw.

  compact_plot_csv  pyne's plot CSV -> time + plotted columns only (stored form)
  payload           manifest + plot + trades -> the JSON the viewer draws from
  trade_cards       one dict per trade: signal, fills, P&L, initial stop/target, R
"""
import csv
import io
import json
import math
from datetime import datetime

_OHLCV = ("open", "high", "low", "close", "volume")


def compact_plot_csv(text: str) -> str:
    """pyne's -pp CSV repeats the bars (open..volume); the run's bar snapshot
    already holds those, so the stored plot keeps only time + plotted columns."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return ""
    keep = [i for i, h in enumerate(rows[0]) if h not in _OHLCV]
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    for r in rows:
        w.writerow([r[i] for i in keep])
    return out.getvalue()


def _cell(v: str):
    if v == "True":
        return True
    if v == "False":
        return False
    try:
        f = float(v)
    except ValueError:
        return None
    return None if math.isnan(f) else f


def parse_plot(text: str) -> dict:
    """{'t': [epoch seconds], 'cols': {plot title: [float | bool | None]}}."""
    rd = csv.reader(io.StringIO(text))
    head = next(rd, None)
    if not head:
        return {"t": [], "cols": {}}
    t, cols = [], {h: [] for h in head[1:]}
    for r in rd:
        t.append(int(datetime.fromisoformat(r[0]).timestamp()))
        for h, v in zip(head[1:], r[1:]):
            cols[h].append(_cell(v))
    return {"t": t, "cols": cols}


def _num(x, key):
    v = x.get(key)
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _last_value(col, lo, hi):
    """Last non-None value of col[lo..hi] (inclusive) and its index."""
    for b in range(min(hi, len(col) - 1), max(lo, 0) - 1, -1):
        if col[b] is not None:
            return col[b], b
    return None, None


def _first_value(col, lo, hi):
    for b in range(max(lo, 0), min(hi, len(col) - 1) + 1):
        if col[b] is not None:
            return col[b], b
    return None, None


def trade_cards(manifest: dict, plot: dict, rows: list) -> list:
    """One card per engine trade instance (trade number from trades.csv).

    Decision bar = fill bar - 1, claimed ONLY for a market entry from sig_* (and
    an 'indicator exit', checked against sig:exit_*). Protective exits are tied to
    their entry by side (entry id) + the exit row's comment, never by bar maths.

    Initial stop/target = the value of the exit order ACTIVE at the entry's fill
    bar: the last value submitted after the previous exit of the same entry id and
    up to the decision bar (which always counts), so a pre-fill bracket counts and one submitted at the fill bar's close
    (the next entry's) does not. A later
    amendment never replaces it. None active at fill -> r None and r_note says
    where it was placed. Risk <= 0 or no stop -> r None, never inf or an estimate.
    """
    cols = plot["cols"]
    t = plot["t"]
    ents = {e["side"]: e for e in manifest.get("entries", [])}
    by_n = {}
    for r in rows:
        by_n.setdefault(r.get("Trade #"), {})[
            "entry" if str(r.get("Type", "")).startswith("Entry") else "exit"] = r
    prev_exit = {}
    cards = []
    for n in sorted(by_n, key=lambda k: float(k)):
        en, ex = by_n[n].get("entry"), by_n[n].get("exit")
        if en is None or ex is None:
            continue
        side = "short" if "short" in str(en["Type"]) else "long"
        ent = ents.get(side, {})
        f, g = int(en["Bar Index"]), int(ex["Bar Index"])
        is_open = ex.get("Signal") == "Open"
        d = f - 1
        sig_col = cols.get(ent.get("sig") or "", [])
        card = {
            "n": int(float(n)), "side": side, "entry_id": ent.get("id"),
            "entry_bar": f, "exit_bar": g, "decision_bar": d,
            "decision_ok": 0 <= d < len(sig_col) and sig_col[d] is True,
            "signal": en.get("Signal"), "exit_signal": ex.get("Signal"),
            "entry_t": t[f] if f < len(t) else None, "exit_t": t[g] if g < len(t) else None,
            "entry_price": _num(en, "Price USD"), "exit_price": _num(ex, "Price USD"),
            "qty": _num(en, "Contracts"), "pnl": _num(ex, "Profit USD"),
            "pnl_pct": _num(ex, "Profit %"), "open": is_open,
            "exit_decision_bar": None, "stop": None, "target": None,
            "stop_note": None, "r": None, "r_note": None,
        }
        if ex.get("Signal") == "indicator exit":
            xs = cols.get("sig:exit_" + side, [])
            card["exit_decision_bar"] = g - 1 if 0 <= g - 1 < len(xs) and xs[g - 1] is True else None
        # Earlier bars only count after the previous trade of this entry id has
        # exited (an amendment on its exit bar is not this trade's); the decision
        # bar itself always counts, even when it IS the previous exit bar.
        lo = min(prev_exit.get(ent.get("id"), -1) + 1, d)
        for key in ("stop", "target"):
            col = cols.get(ent.get(key) or "")
            if col is None:
                continue
            # Active at the fill = submitted at or before the DECISION bar (f - 1):
            # a bracket submitted at the close of the fill bar belongs to the next
            # entry, and an intrabar entry+exit would otherwise be charged with it.
            v, _ = _last_value(col, lo, f - 1)
            if v is not None:
                card[key] = v
            elif key == "stop":
                late, b = _first_value(col, f + 1, g)
                card["stop_note"] = ("stop placed later at %s (bar %d)" % (late, b)
                                     if late is not None else "no stop placed")
        prev_exit[ent.get("id")] = g
        if is_open:
            card["r_note"] = "open"
        elif card["stop"] is None:
            card["r_note"] = card["stop_note"] or "no stop on this strategy"
        elif None in (card["entry_price"], card["qty"], card["pnl"]):
            card["r_note"] = "missing fill data"
        else:
            risk = abs(card["entry_price"] - card["stop"]) * card["qty"]
            if risk > 0:
                card["r"] = card["pnl"] / risk
            else:
                card["r_note"] = "zero risk"
        cards.append(card)
    return cards


def _series_payload(kind, col):
    if kind in ("sig", "stop", "tgt"):
        idx = [i for i, v in enumerate(col) if v is not None and v is not False]
        return {"idx": idx, "val": [1 if col[i] is True else round(col[i], 4) for i in idx]}
    vals = [round(v, 4) if v is not None else None for v in col]
    distinct = {v for v in vals if v is not None}
    if kind == "lvl" and len(distinct) == 1:
        return {"const": distinct.pop()}
    return {"v": vals}


def payload(manifest_bytes: bytes, plot_bytes: bytes, trade_list: list,
            open_trade_list: list) -> dict:
    """The JSON the viewer draws a run from. Built only from stored bytes, so a
    live run and a later replay of the same run produce identical output."""
    manifest = json.loads(manifest_bytes)
    plot = parse_plot(plot_bytes.decode("utf-8"))
    series = {}
    for s in manifest["series"]:
        col = plot["cols"].get(s["title"])
        if col is not None:
            series[s["id"]] = _series_payload(s["kind"], col)
    return {"manifest": manifest, "t": plot["t"], "series": series,
            "cards": trade_cards(manifest, plot, list(trade_list) + list(open_trade_list))}
