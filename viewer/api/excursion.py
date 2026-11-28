'Pure per-trade signed favourable/adverse price excursions. The calculation scans entry through exit bars inclusively and preserves negative displacements. Provider run-up/drawdown values are returned separately, divided by contracts. ATR normalization is available only when an explicit ATR series is supplied.'

                                                                               
                                                               
COL_TRADE_NO = "Trade #"
COL_BAR_INDEX = "Bar Index"
COL_TYPE = "Type"
COL_TIME = "Date/Time"
COL_PRICE = "Price USD"
COL_PNL = "Profit USD"
                                                                      
COL_RUNUP = "Run-up USD"
COL_DRAWDOWN = "Drawdown USD"
COL_CONTRACTS = "Contracts"


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def pair_trades(trade_list):
    """PyneCore's two-rows-per-trade -> one record per trade, in Trade # order.

    A record always carries entry_bar; exit_bar is None for a trade still open
    at the end of the data, and `open` says so rather than the caller having to
    infer it from a null.
    """
    by_no = {}
    order = []
    for row in trade_list or []:
        no = _num(row.get(COL_TRADE_NO))
        if no is None:
            continue
        rec = by_no.get(no)
        if rec is None:
            rec = {"trade_no": int(no), "direction": None,
                   "entry_bar": None, "exit_bar": None,
                   "entry_time": None, "exit_time": None,
                   "entry_price": None, "exit_price": None, "pnl": None,
                   "engine_mfe": None, "engine_mae": None}
            by_no[no] = rec
            order.append(no)
        typ = str(row.get(COL_TYPE) or "")
        bar = _num(row.get(COL_BAR_INDEX))
        bar = int(bar) if bar is not None else None
        if "entry" in typ.lower():
            rec["direction"] = "short" if "short" in typ.lower() else "long"
            rec["entry_bar"] = bar
            rec["entry_time"] = row.get(COL_TIME)
            rec["entry_price"] = _num(row.get(COL_PRICE))
        else:
            rec["exit_bar"] = bar
            rec["exit_time"] = row.get(COL_TIME)
            rec["exit_price"] = _num(row.get(COL_PRICE))
        pnl = _num(row.get(COL_PNL))
        if pnl is not None:
            rec["pnl"] = pnl
                                                                               
                                                                            
                                                                             
                                                                               
        runup, dd, qty = (_num(row.get(COL_RUNUP)), _num(row.get(COL_DRAWDOWN)),
                          _num(row.get(COL_CONTRACTS)))
        if qty:
            if runup is not None:
                rec["engine_mfe"] = runup / qty
            if dd is not None:
                rec["engine_mae"] = dd / qty
    return [by_no[n] for n in sorted(order)]


def max_consecutive_losses(paired):
    """Longest run of trades with Profit USD < 0, in Trade # order.

    A trade with no P&L recorded neither extends nor breaks a run - it is not
    evidence of a win, and counting it as one would shorten the worst streak,
    which is the direction that flatters the strategy.
    """
    worst = run = 0
    for t in paired:
        pnl = t.get("pnl")
        if pnl is None:
            continue
        if pnl < 0:
            run += 1
            worst = max(worst, run)
        else:
            run = 0
    return worst


def _excursion(direction, entry_price, window):
    """(mfe, mae) in price for one already-sliced window of bars."""
    hi = max(float(b["high"]) for b in window)
    lo = min(float(b["low"]) for b in window)
    if direction == "short":
        return entry_price - lo, hi - entry_price
    return hi - entry_price, entry_price - lo


def analyse(trade_list, bars, atr_by_index=None):
    """Per-trade MFE/MAE + max_consecutive_losses. Pure: no I/O, no globals.

    bars: the list engine.read_bars() returns - dicts with high/low/time, in the
          order 'Bar Index' indexes.
    atr_by_index: optional {bar_index: atr}; absent means the price versions are
          the only honest answer and the response says so.
    """
    paired = pair_trades(trade_list)
    n_bars = len(bars or [])
    atr_available = bool(atr_by_index)
    out = []
    for t in paired:
        rec = dict(t)
        rec["mfe_signed"] = rec["mae_signed"] = None
        rec["mfe_atr_signed"] = rec["mae_atr_signed"] = None
        rec["atr_at_entry"] = None
        rec["open"] = t["exit_bar"] is None
        rec["bars_scanned"] = None
        i = t["entry_bar"]
                                                                                 
                                                                               
                                                
        j = t["exit_bar"] if t["exit_bar"] is not None else n_bars - 1
        if (i is None or t["entry_price"] is None or n_bars == 0
                or not (0 <= i <= j < n_bars)):
            rec["excursion_problem"] = (
                "no usable entry bar / entry price / bar window for this trade")
            out.append(rec)
            continue
        mfe, mae = _excursion(t["direction"], t["entry_price"], bars[i:j + 1])
        rec["mfe_signed"], rec["mae_signed"] = mfe, mae
        rec["bars_scanned"] = j - i + 1
        rec["excursion_problem"] = None
        atr = (atr_by_index or {}).get(i)
        if atr:
            rec["atr_at_entry"] = float(atr)
            rec["mfe_atr_signed"] = mfe / float(atr)
            rec["mae_atr_signed"] = mae / float(atr)
        out.append(rec)
    return {
        "trades": out,
        "max_consecutive_losses": max_consecutive_losses(paired),
        "atr_available": atr_available,
        "atr_note": None if atr_available else (
            "No ATR series was supplied. Excursions are in price units; normalized fields are null."),
        "window": "entry_bar..exit_bar inclusive, unclamped",
                                                                            
                                                                          
                                                                          
                                                                              
                                                   
        "excursion_contract": {
            "fields": ["mfe_signed", "mae_signed",
                       "mfe_atr_signed", "mae_atr_signed"],
            "unit": "price (same units as entry_price); the _atr_ variants are "
                    "multiples of ATR and are null here",
            "sign": "SIGNED, NOT CLAMPED. mfe_signed < 0 means the trade never "
                    "traded even one tick in its favour over the window - its "
                    "best moment was still against it by that amount. Named "
                    "_signed rather than mfe/mae precisely because a negative "
                    "'maximum favourable excursion' is a contradiction, and a "
                    "capture ratio built on it silently inverts.",
            "clamp_if_you_need_the_engine_convention": "max(0.0, mfe_signed)",
            "engine_fields": ["engine_mfe", "engine_mae"],
            "engine_sign": "Provider run-up/drawdown values are passed through independently of the inclusive signed calculation.",
        },
                                                                                 
                                                                              
        "engine_window": "Engine run-up/drawdown values are passed through and divided by contracts; their convention may differ from the inclusive scan.",
    }
