'Compile validated declarative specifications into self-contained PyneCore programs. User input can select only the supported indicators, conditions, exits and session behavior. An AST allowlist validates every generated program before execution.'
import ast
import os
import re
import sys

import strategy_spec as ss

COMPILER_VERSION = "5"


def execution_contract() -> dict:
    """The compiler's fixed execution policy, shared by preview and results.

    A retained result must store this object at execution time. Do not attach
    today's contract to a historical run that did not record one.
    """
    return {
        "version": 1,
        "compiler_version": COMPILER_VERSION,
        "summary": [
            "Signals are evaluated at bar close. Market entries and ordinary timed exits fill at the next available bar open.",
            "Stop and target prices use the signal bar's close; ATR distances use that same signal bar's ATR. Distances stay fixed for the trade and prices round to the instrument's nearest tick. Risk measured from the actual fill can differ.",
            "Position size is fixed at 100 units, with $500,000 initial capital, zero percent commission and two ticks of simulated slippage.",
            "End-of-day flattening starts ten minutes before the scheduled close: 15:50 ET normally or 12:50 ET on a listed early close. New entries stop then and all pending orders are cancelled, even when flat.",
            "The flatten order normally fills at the next available open. On a bar in the final five minutes, an immediate flatten is attempted instead.",
            "Missing boundary bars can leave a position open overnight or until a later available bar. End-of-day flatness is not guaranteed on sparse data. The static early-close calendar ends in 2028.",
            "A maximum-bars exit counts the entry-fill bar as one; after the requested count it submits an exit for the next available open.",
        ],
        "signals": {"evaluation": "bar_close", "entry_fill": "next_available_bar_open",
                    "max_bars_count": "entry_fill_bar_is_one", "timed_exit_fill": "next_available_bar_open"},
        "risk": {"price_reference": "signal_close", "atr_reference": "signal_bar",
                 "distances": "fixed_at_signal", "rounding": "nearest_instrument_tick"},
        "position": {"mode": "fixed", "quantity": 100, "initial_capital": 500000, "currency": "USD"},
        "costs": {"commission_type": "percent", "commission_value": 0, "slippage_ticks": 2},
        "session": {"timezone": "America/New_York", "regular_close": "16:00", "early_close": "13:00",
                    "calendar_through": 2028, "entry_submission_end_minutes_before_close": 10,
                    "flatten_submit_minutes_before_close": 10, "flatten_immediate_minutes_before_close": 5,
                    "pending_orders_cancelled_at_flatten": True,
                    "missing_boundary_bars": "Flatness is not guaranteed; a position can remain open overnight or until a later available bar."},
    }

_IMPORT_LINES = (
    "from pynecore import Series, Persistent\n"
    "from pynecore.lib import (\n"
    "    script, strategy, input, ta, timeframe, hour, minute, bar_index,\n"
    "    year, month, dayofmonth, plot,\n"
    "    open as bar_open, high, low, close, hlc3, na, nz, math, syminfo,\n"
    ")\n"
)


_BOT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "bot")
if _BOT_DIR not in sys.path:
    sys.path.append(_BOT_DIR)
from nyse_calendar import NYSE_EARLY_CLOSES

_ALLOWED_TA = {"rsi", "atr", "vwap", "bb", "macd", "sma", "ema",
               "crossover", "crossunder"}
_ALLOWED_STRATEGY_CALLS = {"entry", "exit", "close_all", "cancel_all"}
_ALLOWED_MATH = {"max", "min", "round_to_mintick"}
_ALLOWED_SYMINFO = {"mintick"}
_ALLOWED_INPUT_CALLS = {"int", "float"}
_ALLOWED_DECORATOR_CALLS = {"strategy"}
_ALLOWED_TIMEFRAME_CALLS = {"change"}


_ALLOWED_BARE_CALLS = {"na", "nz", "float", "int", "hour", "minute",
                       "year", "month", "dayofmonth", "plot"}
_ALLOWED_CALL_OWNERS = {
    "ta": _ALLOWED_TA, "strategy": _ALLOWED_STRATEGY_CALLS,
    "math": _ALLOWED_MATH, "input": _ALLOWED_INPUT_CALLS,
    "script": _ALLOWED_DECORATOR_CALLS, "timeframe": _ALLOWED_TIMEFRAME_CALLS,
}


_PLOT_TITLE_RE = re.compile(r"^(ind|lvl|sig|stop|tgt):[A-Za-z0-9_]+(:[a-z]+)?$")
_FORBIDDEN_NAMES = {"exec", "eval", "compile", "__import__", "open", "os",
                    "sys", "subprocess", "getattr", "setattr",
                    "globals", "locals", "vars", "importlib"}


def _parsed_template_imports():
    """The compiler's OWN fixed import statements (_IMPORT_LINES), parsed
    once, as {module: {(name, asname), ...}} - the single source of truth
    for ast_check's exact-import-match and anti-rebinding checks, so the
    check can never drift from what this module actually emits."""
    tree = ast.parse(_IMPORT_LINES)
    return {n.module: {(a.name, a.asname) for a in n.names}
            for n in tree.body if isinstance(n, ast.ImportFrom)}


_TEMPLATE_IMPORTS = _parsed_template_imports()
_ALLOWED_IMPORT_MODULES = set(_TEMPLATE_IMPORTS)


_PROTECTED_NAMES = {(asname or name) for aliases in _TEMPLATE_IMPORTS.values()
                     for (name, asname) in aliases}


_PROTECTED_NAMES |= _ALLOWED_BARE_CALLS | set(_ALLOWED_CALL_OWNERS)


class CompileError(ValueError):
    """The spec was valid but something about turning it into source failed -
    should not be reachable once strategy_spec.validate() has run, so a hit
    here is a compiler bug, not a bad spec."""


class _Ids:
    """Deterministic, compiler-assigned identifiers. No model text is ever
    used as a Python name (P2) - these come only from positional counters
    and from a disjoint per-indicator SLOT this class hands out, never the
    raw spec id itself.

    P1 #3: two spec-valid, DISTINCT ids can still collide once the compiler
    embeds them in a name - a macd id `m` emits `ind_m_signal` for its own
    signal line, which is byte-for-byte the name an ema id `m_signal` emits
    for itself; an opening_range id `max` emits a bars tunable `max_bars`,
    which the (unrelated, fixed-name) holding-period tunable also uses.
    slot() breaks that: every generated identifier for an indicator goes
    through the disjoint `v<n>` namespace below, never through the spec's
    own id text, so no spec-chosen id string can ever collide with another
    id's generated names or with this module's own fixed vocabulary."""

    def __init__(self):
        self._counters = {}
        self._slots = {}
        self._next_slot = 0

    def const(self, ctx: str) -> str:
        n = self._counters.get(ctx, 0) + 1
        self._counters[ctx] = n
        return f"k_{ctx}_{n}"

    def slot(self, iid: str) -> str:
        s = self._slots.get(iid)
        if s is None:
            s = f"v{self._next_slot}"
            self._next_slot += 1
            self._slots[iid] = s
        return s


def _ref_expr(ref: dict, by_id: dict, ids: "_Ids") -> str:
    if "indicator" in ref:
        iid = ref["indicator"]
        field = ref.get("field")
        kind = by_id[iid]["kind"]
        slot = ids.slot(iid)
        if kind in ("bb", "macd"):
            return f"ind_{slot}_{field}"
        return f"ind_{slot}"
    if "const" in ref:
        return repr(float(ref["const"]))
    if "price" in ref:
        p = ref["price"]
        return "bar_open" if p == "open" else p
    if "session" in ref:
        name = ref["session"]
        oid = next(i["id"] for i in by_id.values() if i["kind"] == "opening_range")  \
            if name in ("or_high", "or_low") else None
        pid = next(i["id"] for i in by_id.values() if i["kind"] == "prior_day")      \
            if name in ("pd_high", "pd_low", "pd_close") else None
        gid = next(i["id"] for i in by_id.values() if i["kind"] == "gap_pct")        \
            if name == "gap_pct" else None
        o_slot = ids.slot(oid) if oid is not None else None
        p_slot = ids.slot(pid) if pid is not None else None
        g_slot = ids.slot(gid) if gid is not None else None
        return {
            "or_high": f"ind_{o_slot}_hi", "or_low": f"ind_{o_slot}_lo",
            "pd_high": f"ind_{p_slot}_hi", "pd_low": f"ind_{p_slot}_lo",
            "pd_close": f"ind_{p_slot}_close", "gap_pct": f"ind_{g_slot}_pct",
        }[name]
    raise CompileError(f"unreachable ref shape {ref!r}")


class _CondCompiler:
    """Walks one <cond> tree. Emits top-level pre-computed lines for every
    cross_above/cross_below leaf (V1) and returns a pure-expression string
    for the tree itself, with those leaves replaced by the precomputed name."""

    def __init__(self, by_id: dict, ids: _Ids, ctx: str, levels: "list | None" = None):
        self.by_id = by_id
        self.ids = ids
        self.ctx = ctx
        self.precompute: list[str] = []
        self.tunables: dict[str, tuple] = {}

        self.levels = levels if levels is not None else []

    def _tunable_const(self, ref: dict, path: str) -> str:
        """A `const` ref becomes its own tunable input (S1: every number is a
        tunable). Any other ref kind is just an expression, not a number this
        compiler owns the identity of."""
        if "const" not in ref:
            return _ref_expr(ref, self.by_id, self.ids)
        name = self.ids.const(self.ctx)


        self.tunables[name] = (float(ref["const"]), None, None, f"{path}.const")
        return name

    def _note_level(self, lref: dict, lexpr: str, rref: dict, rexpr: str) -> None:
        """A const compared with a non-const is a level the chart should draw."""
        if "const" in rref and "const" not in lref:
            self.levels.append((rexpr, lref))
        elif "const" in lref and "const" not in rref:
            self.levels.append((lexpr, rref))

    def compile(self, cond: dict, path: str) -> str:
        op = cond["op"]
        if op in ss.BOOL_OPS:
            parts = [self.compile(t, f"{path}.terms[{i}]")
                     for i, t in enumerate(cond["terms"])]
            joiner = " and " if op == "and" else " or "
            return "(" + joiner.join(parts) + ")"
        if op in ss.CMP_OPS:
            left = self._tunable_const(cond["left"], f"{path}.left")
            right = self._tunable_const(cond["right"], f"{path}.right")
            pyop = {"gt": ">", "lt": "<", "gte": ">=", "lte": "<="}[op]
            self._note_level(cond["left"], left, cond["right"], right)
            return f"({left} {pyop} {right})"
        if op in ss.CROSS_OPS:


            left = self._tunable_const(cond["left"], f"{path}.left")
            right = self._tunable_const(cond["right"], f"{path}.right")
            fn = "crossover" if op == "cross_above" else "crossunder"
            self._note_level(cond["left"], left, cond["right"], right)
            name = f"atom_{len(self.precompute) + 1}_{self.ctx}"


            self.precompute.append(f"{name} = ta.{fn}({left}, {right})")
            return name
        if op in ss.TREND_OPS:
            ref_expr = _ref_expr(cond["ref"], self.by_id, self.ids)
            if "session" in cond["ref"]:


                name = f"trend_{len(self.precompute) + 1}_{self.ctx}"
                self.precompute.append(f"{name}: Series[float] = {ref_expr}")
                ref_expr = name
            bars = int(cond["bars"])


            steps = [f"({ref_expr}" + (f"[{i}]" if i else "") + " > " +
                     f"{ref_expr}[{i + 1}])" for i in range(bars)] \
                if op == "rising" else \
                    [f"({ref_expr}" + (f"[{i}]" if i else "") + " < " +
                     f"{ref_expr}[{i + 1}])" for i in range(bars)]
            return "(" + " and ".join(steps) + ")"
        raise CompileError(f"unreachable op {op!r}")


def _indicator_lines(indicators: list, ids: _Ids):
    """Returns (precompute_lines, tunables). Every indicator is a bare
    top-level assignment (V1), computed every bar regardless of whether
    anything downstream currently gates on it."""
    lines = []
    tunables = {}
    for i, ind in enumerate(indicators):
        iid, kind = ind["id"], ind["kind"]
        slot = ids.slot(iid)
        path = f"$.indicators[{i}]"
        if kind in ("sma", "ema", "rsi"):
            length_name = f"{slot}_length"
            tunables[length_name] = (ind["length"], ss.MIN_LENGTH, ss.MAX_LENGTH,
                                      f"{path}.length")
            src = "bar_open" if ind["source"] == "open" else ind["source"]
            lines.append(f"ind_{slot}: Series[float] = ta.{kind}({src}, {length_name})")
        elif kind == "atr":
            length_name = f"{slot}_length"
            tunables[length_name] = (ind["length"], ss.MIN_LENGTH, ss.MAX_LENGTH,
                                      f"{path}.length")
            lines.append(f"ind_{slot}: Series[float] = ta.atr({length_name})")
        elif kind == "vwap":
            lines.append(f"ind_{slot}: Series[float] = ta.vwap(hlc3, anchor=session_start)")
        elif kind == "bb":
            length_name, mult_name = f"{slot}_length", f"{slot}_mult"
            tunables[length_name] = (ind["length"], ss.MIN_LENGTH, ss.MAX_LENGTH,
                                      f"{path}.length")
            tunables[mult_name] = (ind["mult"], ss.MIN_BB_MULT, ss.MAX_BB_MULT,
                                    f"{path}.mult")
            src = "bar_open" if ind["source"] == "open" else ind["source"]


            lines.append(f"bb_{slot} = ta.bb({src}, {length_name}, {mult_name})")
            for k, part in enumerate(("mid", "upper", "lower")):
                lines.append(f"ind_{slot}_{part}: Series[float] = bb_{slot}[{k}]")
        elif kind == "macd":
            fast_n, slow_n, sig_n = f"{slot}_fast", f"{slot}_slow", f"{slot}_signal"
            tunables[fast_n] = (ind["fast"], 1, ss.MAX_LENGTH, f"{path}.fast")
            tunables[slow_n] = (ind["slow"], 1, ss.MAX_LENGTH, f"{path}.slow")
            tunables[sig_n] = (ind["signal"], 1, ss.MAX_LENGTH, f"{path}.signal")
            src = "bar_open" if ind["source"] == "open" else ind["source"]
            lines.append(f"macd_{slot} = ta.macd({src}, {fast_n}, {slow_n}, {sig_n})")
            for k, part in enumerate(("macd", "signal", "hist")):
                lines.append(f"ind_{slot}_{part}: Series[float] = macd_{slot}[{k}]")
        elif kind == "opening_range":
            bars_name = f"{slot}_bars"
            tunables[bars_name] = (ind["bars"], ss.MIN_OR_BARS, ss.MAX_OR_BARS,
                                    f"{path}.bars")


            lines.append(f"ind_{slot}_hi: Persistent[float] = na")
            lines.append(f"ind_{slot}_lo: Persistent[float] = na")
            lines.append(f"ind_{slot}_hi_acc: Persistent[float] = na")
            lines.append(f"ind_{slot}_lo_acc: Persistent[float] = na")
            lines.append("if session_start:")
            lines.append(f"    ind_{slot}_hi = na")
            lines.append(f"    ind_{slot}_lo = na")
            lines.append(f"    ind_{slot}_hi_acc = na")
            lines.append(f"    ind_{slot}_lo_acc = na")
            lines.append(f"if (not na(bars_since_open)) and bars_since_open < {bars_name}:")
            lines.append(f"    ind_{slot}_hi_acc = math.max(nz(ind_{slot}_hi_acc, high), high)")
            lines.append(f"    ind_{slot}_lo_acc = math.min(nz(ind_{slot}_lo_acc, low), low)")
            lines.append(f"    if bars_since_open == {bars_name} - 1:")
            lines.append(f"        ind_{slot}_hi = ind_{slot}_hi_acc")
            lines.append(f"        ind_{slot}_lo = ind_{slot}_lo_acc")
        elif kind == "prior_day":


            lines.append(f"ind_{slot}_hi: Persistent[float] = na")
            lines.append(f"ind_{slot}_lo: Persistent[float] = na")
            lines.append(f"ind_{slot}_close: Persistent[float] = na")
            lines.append("if session_start:")
            lines.append(f"    ind_{slot}_hi = prior_sess_hi")
            lines.append(f"    ind_{slot}_lo = prior_sess_lo")
            lines.append(f"    ind_{slot}_close = sess_close_running")
        elif kind == "gap_pct":
            lines.append(f"ind_{slot}_pct: Persistent[float] = na")
            lines.append("if session_start:")
            lines.append(
                f"    ind_{slot}_pct = (\n"
                f"        na if (na(sess_close_running) or sess_close_running == 0)\n"
                f"        else 100.0 * (bar_open - sess_close_running) / sess_close_running)")
        else:
            raise CompileError(f"unreachable indicator kind {kind!r}")
    return lines, tunables


def _side_signal(side_entry: dict, by_id: dict, ids: _Ids, ctx: str, levels: list):
    """Returns (precompute_lines, signal_expr_or_None, sequence_block_or_None,
    tunables). `condition` form returns a plain expr; `sequence` form returns
    a (armed_var, within_name, arm_expr, then_expr) tuple instead, compiled
    into a state machine by the caller (V3: cancels on entry AND on expiry,
    no reset enum)."""
    if "condition" in side_entry:
        c = _CondCompiler(by_id, ids, ctx, levels)
        expr = c.compile(side_entry["condition"], f"$.entry.{ctx}.condition")
        return c.precompute, expr, None, c.tunables
    seq = side_entry["sequence"]
    arm_c = _CondCompiler(by_id, ids, f"{ctx}_arm", levels)
    arm_expr = arm_c.compile(seq["arm"], f"$.entry.{ctx}.sequence.arm")
    then_c = _CondCompiler(by_id, ids, f"{ctx}_then", levels)
    then_expr = then_c.compile(seq["then"], f"$.entry.{ctx}.sequence.then")
    within_name = f"{ctx}_within_bars"
    tunables = dict(arm_c.tunables)
    tunables.update(then_c.tunables)
    tunables[within_name] = (seq["within_bars"], ss.MIN_WITHIN_BARS,
                              ss.MAX_WITHIN_BARS, f"$.entry.{ctx}.sequence.within_bars")
    return (arm_c.precompute + then_c.precompute, None,
            (within_name, arm_expr, then_expr), tunables)


_IND_OUTPUTS = {
    "sma": ((("", ""),), "price"), "ema": ((("", ""),), "price"),
    "vwap": ((("", ""),), "price"),
    "rsi": ((("", ""),), "osc"), "atr": ((("", ""),), "osc"),
    "bb": ((("_mid", "mid"), ("_upper", "upper"), ("_lower", "lower")), "price"),
    "macd": ((("_macd", "macd"), ("_signal", "signal"), ("_hist", "hist")), "osc"),
    "opening_range": ((("_hi", "hi"), ("_lo", "lo")), "price"),
    "prior_day": ((("_hi", "hi"), ("_lo", "lo"), ("_close", "close")), "price"),
    "gap_pct": ((("_pct", "pct"),), "osc"),
}


def _referenced_ids(spec: dict) -> set:
    """Indicator ids a CONDITION reads (entry or indicator exit): an `indicator`
    ref or a session ref (which reads that kind's indicator). An ATR used only as
    a stop/target/trailing distance is not drawn: the resulting stop/target are."""
    found, kinds = set(), {"or_high": "opening_range", "or_low": "opening_range",
                           "pd_high": "prior_day", "pd_low": "prior_day",
                           "pd_close": "prior_day", "gap_pct": "gap_pct"}

    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("indicator"), str):
                found.add(o["indicator"])
            if o.get("session") in kinds:
                found.update(i["id"] for i in spec["indicators"] if i["kind"] == kinds[o["session"]])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(spec["entry"])
    walk(spec["exits"].get("indicator_exit"))
    return found


def _pane_of(ref: dict, by_id: dict) -> str:
    """'price' or 'osc:<indicator id>' - where a compared-with level belongs."""
    iid = ref.get("indicator")
    if iid is None and ref.get("session") == "gap_pct":
        iid = next(i for i, d in by_id.items() if d["kind"] == "gap_pct")
    if iid is not None and _IND_OUTPUTS[by_id[iid]["kind"]][1] == "osc":
        return f"osc:{iid}"
    return "price"


def compile_spec(spec: dict, strategy_title: str) -> tuple[str, dict]:
    src, tunable_map, _ = compile_spec_full(spec, strategy_title)
    return src, tunable_map


def compile_spec_full(spec: dict, strategy_title: str) -> tuple[str, dict, dict]:
    """(source_text, tunable_map, plot_manifest). tunable_map: {input_name: {"path": json
    pointer into the canonical spec, "minval":, "maxval":}} - used by the
    registry to map a submitted override back onto the spec for re-validation
    (R4: validate again AFTER merging tunable overrides, before compiling)."""
    by_id = {i["id"]: i for i in spec["indicators"]}
    ids = _Ids()
    ind_lines, ind_tunables = _indicator_lines(spec["indicators"], ids)

    all_tunables = dict(ind_tunables)
    body: list[str] = []


    body.append("day_changed: Series[bool] = timeframe.change(\"1D\")")
    body.append("session_start: Series[bool] = bar_index == 0 or day_changed")


    body.append("et_minute_of_day: Series[float] = "
                "hour(None, \"America/New_York\") * 60 + minute(None, \"America/New_York\")")


    body.append("et_ymd: Series[float] = year(None, \"America/New_York\") * 10000 + "
                "month(None, \"America/New_York\") * 100 + dayofmonth(None, \"America/New_York\")")
    body.append("early_close: Series[bool] = " + " or ".join(
        f"et_ymd == {d}" for d in NYSE_EARLY_CLOSES))
    body.append("et_close_minute: Series[float] = 780 if early_close else 960")


    body.append("session_last: Series[bool] = et_minute_of_day >= et_close_minute - 10 "
                "and et_minute_of_day < et_close_minute - 5")


    body.append("session_last_missed: Series[bool] = et_minute_of_day >= et_close_minute - 5")

    body.append("entries_cutoff: Series[bool] = et_minute_of_day >= et_close_minute - 10")


    body.append("sess_hi: Persistent[float] = na")
    body.append("sess_lo: Persistent[float] = na")
    body.append("sess_close_running: Persistent[float] = na")


    body.append("prior_sess_hi: Persistent[float] = na")
    body.append("prior_sess_lo: Persistent[float] = na")
    body.append("if session_start:")
    body.append("    prior_sess_hi = sess_hi")
    body.append("    prior_sess_lo = sess_lo")
    body.append("    sess_hi = high")
    body.append("    sess_lo = low")
    body.append("else:")
    body.append("    sess_hi = math.max(nz(sess_hi, high), high)")
    body.append("    sess_lo = math.min(nz(sess_lo, low), low)")
    body.append("bars_since_open: Persistent[float] = na")
    body.append("if session_start:")
    body.append("    bars_since_open = 0")
    body.append("else:")
    body.append("    if not na(bars_since_open):")
    body.append("        bars_since_open = bars_since_open + 1")

    for line in ind_lines:
        body.append(line)


    body.append("sess_close_running = close")

    tunables_by_name = dict(all_tunables)
    side_blocks = {}
    levels: list = []
    for side in ("long", "short"):
        se = spec["entry"][side]
        if se is None:
            continue
        pre, expr, seq, tun = _side_signal(se, by_id, ids, side, levels)
        tunables_by_name.update(tun)
        body.extend(pre)
        side_blocks[side] = (expr, seq)


    for side, (expr, seq) in side_blocks.items():
        if seq is None:
            continue
        within_name, arm_expr, then_expr = seq
        armed_var = f"{side}_armed_at"
        fire_var = f"{side}_seq_fire"
        body.append(f"{armed_var}: Persistent[float] = na")
        body.append(f"{fire_var} = ((not na({armed_var})) and {then_expr} and "
                    f"(bar_index - {armed_var}) <= {within_name})")
        body.append(f"if (not na({armed_var})) and (bar_index - {armed_var}) > "
                    f"{within_name} and not {fire_var}:")
        body.append(f"    {armed_var} = na")
        body.append(f"if na({armed_var}) and {arm_expr} and not {fire_var}:")
        body.append(f"    {armed_var} = bar_index")
        side_blocks[side] = (fire_var, armed_var)

    direction = spec["direction"]
    long_allowed = direction != "short"
    short_allowed = direction != "long"


    for side in ("long", "short"):
        if side in side_blocks and (long_allowed if side == "long" else short_allowed)                 and side_blocks[side][1] is None:
            body.append(f"sig_{side}: Series[bool] = {side_blocks[side][0]}")
            side_blocks[side] = (f"sig_{side}", None)


    exits = spec["exits"]
    stop_price_names = {}
    target_price_names = {}
    for side in ("long", "short"):
        if side not in side_blocks:
            continue
        for kind, dist_key in (("stop", "stop"), ("target", "take_profit")):
            d = exits.get(dist_key)
            if d is None:
                continue
            value_name = f"{dist_key}_value"
            if value_name not in tunables_by_name:
                tunables_by_name[value_name] = (
                    d["value"], ss.MIN_DIST_VALUE, ss.MAX_DIST_VALUE,
                    f"$.exits.{dist_key}.value")
            if d["mode"] == "pct":
                dist_expr = f"close * ({value_name} / 100.0)"
            else:
                dist_expr = f"ind_{ids.slot(d['atr_indicator'])} * {value_name}"
            price_var = f"{side}_{kind}_price"
            sign = "-" if (kind == "stop") == (side == "long") else "+"
            store = stop_price_names if kind == "stop" else target_price_names
            store[side] = (price_var, dist_expr, sign)

    trail = exits.get("trailing")
    trail_value_name = None
    if trail is not None:
        trail_value_name = "trail_value"
        tunables_by_name[trail_value_name] = (
            trail["value"], ss.MIN_DIST_VALUE, ss.MAX_DIST_VALUE,
            "$.exits.trailing.value")

    max_bars = exits.get("max_bars")
    if max_bars is not None:
        tunables_by_name["max_bars"] = (max_bars, ss.MIN_MAX_BARS, ss.MAX_MAX_BARS,
                                         "$.exits.max_bars")


        body.append("bars_in_trade: Persistent[float] = na")
        body.append("bars_in_trade_sign: Persistent[float] = na")
        body.append("cur_pos_sign = (1.0 if strategy.position_size > 0 "
                    "else (-1.0 if strategy.position_size < 0 else 0.0))")
        body.append("if strategy.position_size != 0:")
        body.append("    if nz(bars_in_trade_sign, 0.0) != cur_pos_sign:")
        body.append("        bars_in_trade = 1.0")
        body.append("    else:")
        body.append("        bars_in_trade = nz(bars_in_trade, 0.0) + 1")
        body.append("else:")
        body.append("    bars_in_trade = na")
        body.append("bars_in_trade_sign = cur_pos_sign")


    for side in ("long", "short"):
        if side not in side_blocks or (side == "long" and not long_allowed) \
                or (side == "short" and not short_allowed):
            continue
        sig, armed_var = side_blocks[side]
        strat_dir = "strategy.long" if side == "long" else "strategy.short"
        order_id = "L" if side == "long" else "S"
        lines = []
        for kind, store in (("stop", stop_price_names), ("target", target_price_names)):
            if side in store:
                pv, expr, sign = store[side]


                body.append(f"{pv}: Series[float] = na")
                lines.append(f"    {pv} = math.round_to_mintick(close {sign} ({expr}))")
        if armed_var is not None:


            lines.append(f"    {armed_var} = na")
        if direction == "both":


            opposite_cmp = "< 0" if side == "long" else "> 0"
            entry_head = (
                f"if (strategy.position_size == 0 or strategy.position_size {opposite_cmp}) "
                f"and {sig} and not entries_cutoff:\n"
                f"    if strategy.position_size {opposite_cmp}:\n"
                f"        strategy.cancel_all()\n"
                f"        strategy.close_all(comment=\"reverse\")\n"
                f"    strategy.entry(\"{order_id}\", {strat_dir}, comment=\"entry\")\n"
            )
        else:
            entry_head = (
                f"if strategy.position_size == 0 and {sig} and not entries_cutoff:\n"
                f"    strategy.entry(\"{order_id}\", {strat_dir}, comment=\"entry\")\n"
            )
        body.append(entry_head + "\n".join(lines))
        exit_kwargs = []
        if side in stop_price_names:
            exit_kwargs.append(f"stop={stop_price_names[side][0]}")
        if side in target_price_names:
            exit_kwargs.append(f"limit={target_price_names[side][0]}")
        if trail_value_name is not None:


            td_price = f"close * ({trail_value_name} / 100.0)" if trail["mode"] == "pct" \
                else f"ind_{ids.slot(trail['atr_indicator'])} * {trail_value_name}"
            td_ticks = f"({td_price}) / syminfo.mintick"
            exit_kwargs.append(f"trail_points={td_ticks}")
            exit_kwargs.append(f"trail_offset={td_ticks}")


        if side in stop_price_names:
            exit_kwargs.append("comment_loss=\"stop loss\"")
        if side in target_price_names:
            exit_kwargs.append("comment_profit=\"take profit\"")
        if trail_value_name is not None:
            exit_kwargs.append("comment_trailing=\"trailing stop\"")


        legs = [n for n, on in (("stop", side in stop_price_names),
                                ("target", side in target_price_names),
                                ("trailing stop", trail_value_name is not None)) if on]


        if len(legs) == 1:
            legs = [{"stop": "stop loss", "target": "take profit"}.get(legs[0], legs[0])]
        if legs:
            exit_kwargs.append(f"comment=\"{' or '.join(legs)} (filled at the open)\"")
        if exit_kwargs:
            body[-1] += (f"\n    strategy.exit(\"{order_id}X\", from_entry=\"{order_id}\", "
                         + ", ".join(exit_kwargs) + ")")


    ie = exits.get("indicator_exit")
    exit_sigs: list = []
    if ie is not None:
        for side in ("long", "short"):
            cond = ie.get(side)
            if cond is None:
                continue
            c = _CondCompiler(by_id, ids, f"exit_{side}", levels)
            expr = c.compile(cond, f"$.exits.indicator_exit.{side}")
            tunables_by_name.update(c.tunables)
            body.extend(c.precompute)
            cmp = "> 0" if side == "long" else "< 0"
            body.append(f"sig_exit_{side}: Series[bool] = {expr}")
            exit_sigs.append(side)
            body.append(f"if strategy.position_size {cmp} and sig_exit_{side}:")
            body.append(f"    strategy.close_all(comment=\"indicator exit\")")

    if max_bars is not None:
        body.append("if strategy.position_size != 0 and "
                    "(not na(bars_in_trade)) and bars_in_trade >= max_bars:")
        body.append("    strategy.close_all(comment=\"max bars\")")


    body.append("if session_last:")
    body.append("    strategy.cancel_all()")
    body.append("    if strategy.position_size != 0:")
    body.append("        strategy.close_all(comment=\"end of day flat\")")
    body.append("if session_last_missed:")
    body.append("    strategy.cancel_all()")
    body.append("    if strategy.position_size != 0:")
    body.append("        strategy.close_all(comment=\"end of day flat\", immediately=True)")


    body.append("if session_start and strategy.position_size != 0:")
    body.append("    strategy.close_all(comment=\"stale overnight flat\")")


    series: list = []
    panes: dict = {}

    def add(var, title, sid, kind, pane, spec_path, label):
        body.append(f'plot({var}, title="{title}")')
        series.append({"id": sid, "title": title, "kind": kind, "pane": pane,
                       "scale": "price" if pane == "price" else "own",
                       "spec_path": spec_path, "label": label})

    used = _referenced_ids(spec)
    for i, ind in enumerate(spec["indicators"]):
        if ind["id"] not in used:
            continue
        outs, pane_kind = _IND_OUTPUTS[ind["kind"]]
        pane = "price" if pane_kind == "price" else f"osc:{ind['id']}"
        if pane != "price":
            panes[pane] = {"id": pane, "label": f"{ind['kind'].upper()} {ind['id']}"}
        for vsuf, isuf in outs:
            add(f"ind_{ids.slot(ind['id'])}{vsuf}",
                f"ind:{ids.slot(ind['id'])}" + (f":{isuf}" if isuf else ""),
                f"ind:{ind['id']}" + (f":{isuf}" if isuf else ""), "ind", pane,
                f"$.indicators[{i}]", f"{ind['kind'].upper()} {ind['id']} {isuf}".strip())
    seen = set()
    for name, other in levels:
        if name not in seen:
            seen.add(name)
            add(name, f"lvl:{name}", f"lvl:{name}", "lvl", _pane_of(other, by_id),
                tunables_by_name[name][3], "level")
    entries = []
    for side in ("long", "short"):
        if side not in side_blocks or (side == "long" and not long_allowed)                 or (side == "short" and not short_allowed):
            continue
        oid = "L" if side == "long" else "S"
        add(side_blocks[side][0], f"sig:{side}", f"sig:{side}", "sig", "price",
            f"$.entry.{side}", f"{side} signal")
        ent = {"id": oid, "side": side, "exit_id": f"{oid}X", "sig": f"sig:{side}",
               "stop": None, "target": None}
        for key, store, tag, dist in (("stop", stop_price_names, "stop", "stop"),
                                      ("target", target_price_names, "tgt", "take_profit")):
            if side in store:
                add(store[side][0], f"{tag}:{oid}", f"{tag}:{oid}", tag, "price",
                    f"$.exits.{dist}", f"{side} {key}")
                ent[key] = f"{tag}:{oid}"
        entries.append(ent)
    for side in exit_sigs:
        add(f"sig_exit_{side}", f"sig:exit_{side}", f"sig:exit_{side}", "sig", "price",
            f"$.exits.indicator_exit.{side}", f"{side} indicator exit")
    manifest = {"v": 1, "compiler_version": COMPILER_VERSION, "series": series,
                "panes": list(panes.values()), "entries": entries}


    input_lines = []
    tunable_map = {}
    for name in sorted(tunables_by_name):
        value, lo, hi, path = tunables_by_name[name]
        typ = "int" if float(value) == int(value) and "within_bars" in name \
            or name == "max_bars" or name.endswith("_length") or name.endswith("_bars") \
            or name.endswith("_fast") or name.endswith("_slow") or name.endswith("_signal") \
            else "float"
        kw = []
        if lo is not None:
            kw.append(f"minval={lo!r}")
        if hi is not None:
            kw.append(f"maxval={hi!r}")
        lit = repr(int(value)) if typ == "int" else repr(float(value))
        input_lines.append(f"    {name}=input.{typ}({lit}, {name!r}"
                           + ("" if not kw else ", " + ", ".join(kw)) + "),")
        tunable_map[name] = {"path": path, "minval": lo, "maxval": hi, "type": typ}

    title_literal = repr(str(strategy_title)[:80])
    src = (
        '"""\n@pyne\n"""\n'
        f"# COMPILER-GENERATED by strategy_compiler.py v{COMPILER_VERSION} - "
        "DO NOT HAND EDIT.\n"
        "# Regenerated from the saved spec on every load; a hand edit here is\n"
        "# silently discarded the next time this strategy is used.\n"
        + _IMPORT_LINES
        + "\n\n"
        + "@script.strategy(\n"
        f"    title={title_literal},\n"
        '    shorttitle="USR",\n'
        "    overlay=False,\n"
        "    initial_capital=500_000,\n"
        "    default_qty_type=strategy.fixed,\n"
        "    default_qty_value=100,\n"
        "    commission_type=strategy.commission.percent,\n"
        "    commission_value=0.0,\n"
        "    slippage=2,\n"
        "    process_orders_on_close=False,\n"
        "    calc_on_every_tick=False,\n"
        "    margin_long=100,\n"
        "    margin_short=100,\n"
        ")\n"
        "def main(\n"
        + ("\n".join(input_lines) + "\n" if input_lines else "")
        + "):\n"
        + "\n".join("    " + line.replace("\n", "\n    ") for line in body)
        + "\n"
    )
    return src, tunable_map, manifest


_STRUCTURAL_BLOCKERS = (ast.BoolOp, ast.IfExp, ast.Compare, ast.If)


def _check_plot(n: ast.Call) -> None:
    """W1: plot(<variable>, title="<fixed vocabulary>") and nothing else - no
    computed argument (the plotted thing must be the variable the logic reads),
    no extra keyword, no non-literal title."""
    if len(n.args) != 1 or not isinstance(n.args[0], ast.Name)             or not isinstance(n.args[0].ctx, ast.Load):
        raise CompileError("plot() takes exactly one plain variable")
    kw = n.keywords
    if len(kw) != 1 or kw[0].arg != "title" or not isinstance(kw[0].value, ast.Constant)             or not isinstance(kw[0].value.value, str)             or not _PLOT_TITLE_RE.match(kw[0].value.value):
        raise CompileError("plot() title must be a fixed-vocabulary string literal")


def _check_call(n: ast.Call) -> None:
    """P2 #5: a STRICT allowlist of call shapes - every call anywhere in the
    module must be either `<owner>.<attr>(...)` with owner/attr both in
    _ALLOWED_CALL_OWNERS, or a bare name in _ALLOWED_BARE_CALLS. Replaces the
    old owner-conditional checks, which only fired for ta/strategy/math and
    left everything else - including a bare `print(...)` - unexamined."""
    func = n.func
    if isinstance(func, ast.Attribute):
        owner = func.value
        if not isinstance(owner, ast.Name):
            raise CompileError("calls on a computed object are not allowed")
        allowed = _ALLOWED_CALL_OWNERS.get(owner.id)
        if allowed is None or func.attr not in allowed:
            raise CompileError(f"{owner.id}.{func.attr}(...) is not in the compiler's allowlist")
    elif isinstance(func, ast.Name):
        if func.id not in _ALLOWED_BARE_CALLS:
            raise CompileError(f"forbidden call: {func.id}")
        if func.id == "plot":
            _check_plot(n)
    else:
        raise CompileError("call target is not a plain name or attribute")


def ast_check(source: str) -> None:
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise CompileError(f"generated source does not parse: {exc}") from exc

    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    if len(funcs) != 1 or funcs[0].name != "main":
        raise CompileError("expected exactly one function, named main")


    for n in tree.body:
        if n is funcs[0]:
            continue
        if (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                and isinstance(n.value.value, str)):
            continue
        if isinstance(n, ast.ImportFrom):


            expected = _TEMPLATE_IMPORTS.get(n.module)
            got = {(a.name, a.asname) for a in n.names}
            if expected is not None and got == expected:
                continue
            raise CompileError(
                f"import from {n.module!r} does not match the compiler's "
                "fixed import vocabulary exactly")
        raise CompileError(
            f"unexpected module-level statement ({ast.dump(n, annotate_fields=False)})")

    for n in ast.walk(funcs[0]):
        if isinstance(n, ast.FunctionDef) and n is not funcs[0]:
            raise CompileError("nested function definitions are not allowed")
        if isinstance(n, ast.Lambda):
            raise CompileError("lambda is not allowed")
        if isinstance(n, ast.ClassDef):
            raise CompileError("class definitions are not allowed")
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            raise CompileError("imports inside the function body are not allowed")
        if isinstance(n, ast.Name) and n.id in _FORBIDDEN_NAMES:
            raise CompileError(f"forbidden name used: {n.id}")


        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) \
                and n.id in _PROTECTED_NAMES:
            raise CompileError(f"reassigning {n.id!r} is not allowed")
        if isinstance(n, ast.arg) and n.arg in _PROTECTED_NAMES:
            raise CompileError(f"parameter name {n.arg!r} shadows an imported name")
        if isinstance(n, ast.Attribute) and n.attr.startswith("__"):
            raise CompileError(f"dunder attribute access is not allowed: {n.attr}")
        if (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                and n.value.id == "syminfo" and n.attr not in _ALLOWED_SYMINFO):
            raise CompileError(f"syminfo.{n.attr} is not in the compiler's allowlist")
        if isinstance(n, ast.Call):
            _check_call(n)


    parent = {}
    for p in ast.walk(funcs[0]):
        for child in ast.iter_child_nodes(p):
            parent[child] = p

    def _inside_blocker(node):
        cur = parent.get(node)
        while cur is not None and cur is not funcs[0]:
            if isinstance(cur, _STRUCTURAL_BLOCKERS):
                return True
            cur = parent.get(cur)
        return False

    for n in ast.walk(funcs[0]):

        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "plot"
                and not (isinstance(parent.get(n), ast.Expr)
                         and parent.get(parent[n]) is funcs[0])):
            raise CompileError("plot() must be a top-level statement")
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "ta"
                and n.func.attr in _ALLOWED_TA):
            if _inside_blocker(n):
                raise CompileError(
                    f"ta.{n.func.attr} call is not a bare top-level statement "
                    "(V1 compute-then-combine gate)")


            stmt = parent.get(n)
            while stmt is not None and not isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                if isinstance(stmt, ast.FunctionDef):
                    raise CompileError(
                        f"ta.{n.func.attr} call is not assigned at statement level")
                stmt = parent.get(stmt)
