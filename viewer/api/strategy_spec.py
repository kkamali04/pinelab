'Strict schema and canonical validation for declarative strategy specifications. The validator rejects unsupported, malformed and non-finite inputs before compilation.'
import json
import math

SPEC_VERSION = 1

                                                                            
                                                                       
                        
                                                                            
MAX_INDICATORS = 12
MAX_BOOL_DEPTH = 4
MAX_BOOL_TERMS = 6
MIN_LENGTH, MAX_LENGTH = 2, 500
MIN_OR_BARS, MAX_OR_BARS = 1, 60
MIN_WITHIN_BARS, MAX_WITHIN_BARS = 1, 50
MIN_RISE_BARS, MAX_RISE_BARS = 1, 50
MIN_MAX_BARS, MAX_MAX_BARS = 1, 2000
MIN_BB_MULT, MAX_BB_MULT = 0.5, 10.0
MIN_DIST_VALUE, MAX_DIST_VALUE = 1e-9, 1_000_000.0
MAX_NAME_LEN = 80
MAX_SPEC_BYTES = 16 * 1024                                   
MAX_ID_LEN = 24

PRICE_FIELDS = ("open", "high", "low", "close")
SESSION_REFS = ("or_high", "or_low", "pd_high", "pd_low", "pd_close", "gap_pct")
INDICATOR_KINDS = ("sma", "ema", "rsi", "atr", "vwap", "bb", "macd",
                   "opening_range", "prior_day", "gap_pct")
DIRECTIONS = ("long", "short", "both")
DIST_MODES = ("pct", "atr")
CMP_OPS = ("gt", "lt", "gte", "lte")
CROSS_OPS = ("cross_above", "cross_below")
TREND_OPS = ("rising", "falling")
BOOL_OPS = ("and", "or")
ID_RE_FIRST = "abcdefghijklmnopqrstuvwxyz"
ID_RE_REST = ID_RE_FIRST + "0123456789_"


class SpecError(ValueError):
    """A spec that is malformed or violates a policy bound. The message is
    shown to the assistant/caller verbatim - it names the offending field, so
    the caller (model or UI) gets an actionable reason rather than a generic
    400."""


def _err(path, msg):
    raise SpecError(f"{path}: {msg}")


def _is_plain_dict(v):
    return isinstance(v, dict)


def _finite_number(v, path):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        _err(path, f"must be a number, got {type(v).__name__}")
    try:
        number = float(v)
    except OverflowError:
        _err(path, "number is too large to represent as a finite value")
    if not math.isfinite(number):
        _err(path, "must be finite (no NaN/Infinity)")
    return number


def _int_in(v, lo, hi, path):
    n = _finite_number(v, path)
    if n != int(n):
        _err(path, "must be an integer")
    n = int(n)
    if not (lo <= n <= hi):
        _err(path, f"must be an integer in [{lo}, {hi}], got {n}")
    return n


def _float_in(v, lo, hi, path):
    n = _finite_number(v, path)
    if not (lo <= n <= hi):
        _err(path, f"must be a number in [{lo}, {hi}], got {n}")
    return n


def _str_enum(v, options, path):
    if not isinstance(v, str) or v not in options:
        _err(path, f"must be one of {options}, got {v!r}")
    return v


def _check_extra_keys(obj, allowed, path):
    extra = sorted(set(obj) - set(allowed))
    if extra:
        _err(path, f"unknown field(s) {extra}; allowed {sorted(allowed)}")


                                                                            
                                                                        
                                                                          
                                                                        
                                                                       
                                                                        
                                                                            
                                                                            
def _no_dup_keys(pairs):
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise SpecError(f"duplicate key {k!r} in the same object")
        seen[k] = v
    return seen


def parse_json_strict(raw: "str | bytes") -> dict:
    if isinstance(raw, bytes):
        if len(raw) > MAX_SPEC_BYTES:
            raise SpecError(f"spec is {len(raw)} bytes, over the {MAX_SPEC_BYTES} cap")
    elif isinstance(raw, str):
        if len(raw.encode("utf-8")) > MAX_SPEC_BYTES:
            raise SpecError(f"spec is over the {MAX_SPEC_BYTES} byte cap")
    else:
        raise SpecError(f"spec must be JSON text, got {type(raw).__name__}")
    def _reject_non_finite(text):
                                                                     
                                                                          
                                                                          
        raise SpecError(f"non-finite JSON literal {text!r} is not allowed")

    try:
        doc = json.loads(raw, object_pairs_hook=_no_dup_keys,
                          parse_constant=_reject_non_finite)
    except json.JSONDecodeError as exc:
        raise SpecError(f"not valid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise SpecError("spec must be a JSON object at the top level")
    return doc


                                                                            
                                               
                                                                            
_MULTI_OUTPUT_FIELDS = {"bb": ("upper", "mid", "lower"),
                        "macd": ("macd", "signal", "hist")}
                                                                       
                                                                          
                                                                          
                                                                          
                                                                         
                                                                         
                    
_NO_DIRECT_REF_KINDS = ("opening_range", "prior_day", "gap_pct")


def _validate_ref(ref, indicators_by_id, path):
    if not _is_plain_dict(ref) or not (1 <= len(ref) <= 2):
        _err(path, "must be an object with one of const/indicator/price/session "
                    "(indicator may carry a sibling `field`)")
    if "indicator" in ref:
        _check_extra_keys(ref, ("indicator", "field"), path)
        val = ref["indicator"]
        if not isinstance(val, str) or val not in indicators_by_id:
            _err(f"{path}.indicator", f"references unknown indicator id {val!r}")
        kind = indicators_by_id[val]["kind"]
        if kind in _NO_DIRECT_REF_KINDS:
            _err(f"{path}.indicator", f"{kind} has no single output to reference "
                                       f"directly; use a `session` ref (or_high/or_low, "
                                       f"pd_high/pd_low/pd_close, gap_pct) instead")
        if kind in _MULTI_OUTPUT_FIELDS:
            field = ref.get("field")
            _str_enum(field, _MULTI_OUTPUT_FIELDS[kind], f"{path}.field")
        elif "field" in ref:
            _err(f"{path}.field", f"{kind} has a single output; omit `field`")
        return ref
    if len(ref) != 1:
        _err(path, "`field` is only valid alongside `indicator`")
    (key, val), = ref.items()
    if key == "const":
        _finite_number(val, f"{path}.const")
    elif key == "price":
        _str_enum(val, PRICE_FIELDS, f"{path}.price")
    elif key == "session":
        _str_enum(val, SESSION_REFS, f"{path}.session")
        need = {"or_high": "opening_range", "or_low": "opening_range",
                "pd_high": "prior_day", "pd_low": "prior_day",
                "pd_close": "prior_day", "gap_pct": "gap_pct"}[val]
        if not any(i["kind"] == need for i in indicators_by_id.values()):
            _err(f"{path}.session", f"{val!r} needs an indicator of kind "
                                     f"{need!r} declared in `indicators`")
    else:
        _err(path, f"unknown ref kind {key!r}")
    return ref


                                                                            
                                                              
                                                                            
def _validate_cond(cond, indicators_by_id, path, depth):
    if not _is_plain_dict(cond) or "op" not in cond:
        _err(path, "must be an object with an `op`")
    op = cond.get("op")
    if op in BOOL_OPS:
        if depth >= MAX_BOOL_DEPTH:
            _err(path, f"boolean nesting exceeds the policy limit of {MAX_BOOL_DEPTH}")
        _check_extra_keys(cond, ("op", "terms"), path)
        terms = cond.get("terms")
        if not isinstance(terms, list) or not (2 <= len(terms) <= MAX_BOOL_TERMS):
            _err(f"{path}.terms", f"must be a list of 2..{MAX_BOOL_TERMS} conditions")
        for i, t in enumerate(terms):
            _validate_cond(t, indicators_by_id, f"{path}.terms[{i}]", depth + 1)
    elif op in CMP_OPS:
        _check_extra_keys(cond, ("op", "left", "right"), path)
        if "left" not in cond or "right" not in cond:
            _err(path, "comparison needs `left` and `right`")
        _validate_ref(cond["left"], indicators_by_id, f"{path}.left")
        _validate_ref(cond["right"], indicators_by_id, f"{path}.right")
    elif op in CROSS_OPS:
        _check_extra_keys(cond, ("op", "left", "right"), path)
        if "left" not in cond or "right" not in cond:
            _err(path, "cross needs `left` and `right`")
        _validate_ref(cond["left"], indicators_by_id, f"{path}.left")
        _validate_ref(cond["right"], indicators_by_id, f"{path}.right")
    elif op in TREND_OPS:
        _check_extra_keys(cond, ("op", "ref", "bars"), path)
        if "ref" not in cond or "bars" not in cond:
            _err(path, f"{op} needs `ref` and `bars`")
        _validate_ref(cond["ref"], indicators_by_id, f"{path}.ref")
        if "const" in cond["ref"]:
            _err(f"{path}.ref", "rising/falling needs a changing price, indicator "
                                "or session reference; a constant has no trend")
        _int_in(cond["bars"], MIN_RISE_BARS, MAX_RISE_BARS, f"{path}.bars")
    else:
        _err(path, f"unknown op {op!r}; expected one of "
                   f"{BOOL_OPS + CMP_OPS + CROSS_OPS + TREND_OPS}")
    return cond


                                                                            
              
                                                                            
_INDICATOR_FIELDS = {
    "sma": ("source", "length"), "ema": ("source", "length"),
    "rsi": ("source", "length"),
    "atr": ("length",),
    "vwap": (),
    "bb": ("source", "length", "mult"),
    "macd": ("source", "fast", "slow", "signal"),
    "opening_range": ("bars",),
    "prior_day": (),
    "gap_pct": (),
}


def _validate_indicator(ind, path):
    if not _is_plain_dict(ind):
        _err(path, "must be an object")
    _check_extra_keys(ind, ("id", "kind", *{f for fs in _INDICATOR_FIELDS.values()
                                             for f in fs}), path)
    iid = ind.get("id")
    if not isinstance(iid, str) or not iid or len(iid) > MAX_ID_LEN:
        _err(f"{path}.id", f"must be a string up to {MAX_ID_LEN} chars")
    if iid[0] not in ID_RE_FIRST or any(c not in ID_RE_REST for c in iid):
        _err(f"{path}.id", "must match ^[a-z][a-z0-9_]*$")
    kind = _str_enum(ind.get("kind"), INDICATOR_KINDS, f"{path}.kind")
    fields = _INDICATOR_FIELDS[kind]
    present = {k for k in ind if k not in ("id", "kind")}
    missing = set(fields) - present
    extra = present - set(fields)
    if missing:
        _err(path, f"{kind} is missing required field(s) {sorted(missing)}")
    if extra:
        _err(path, f"{kind} does not take field(s) {sorted(extra)}")
    if "source" in fields:
        _str_enum(ind["source"], PRICE_FIELDS, f"{path}.source")
    if "length" in fields:
        _int_in(ind["length"], MIN_LENGTH, MAX_LENGTH, f"{path}.length")
    if "mult" in fields:
        _float_in(ind["mult"], MIN_BB_MULT, MAX_BB_MULT, f"{path}.mult")
    if "bars" in fields:
        _int_in(ind["bars"], MIN_OR_BARS, MAX_OR_BARS, f"{path}.bars")
    if kind == "macd":
        fast = _int_in(ind["fast"], 1, MAX_LENGTH, f"{path}.fast")
        slow = _int_in(ind["slow"], 1, MAX_LENGTH, f"{path}.slow")
        _int_in(ind["signal"], 1, MAX_LENGTH, f"{path}.signal")
        if not (fast < slow):
            _err(path, f"macd fast ({fast}) must be less than slow ({slow})")
    return {"id": iid, "kind": kind, **{k: ind[k] for k in fields}}


                                                                            
                                           
                                                                            
def _validate_dist(d, indicators_by_id, path):
    if not _is_plain_dict(d):
        _err(path, "must be an object")
    mode = _str_enum(d.get("mode"), DIST_MODES, f"{path}.mode")
    value = _float_in(d.get("value", None) if "value" in d else _err(path, "missing `value`"),
                       MIN_DIST_VALUE, MAX_DIST_VALUE, f"{path}.value")
    if mode == "atr":
        _check_extra_keys(d, ("mode", "value", "atr_indicator"), path)
        aid = d.get("atr_indicator")
        if not isinstance(aid, str) or aid not in indicators_by_id:
            _err(f"{path}.atr_indicator", "required when mode=atr; must name a "
                                           "declared indicator id")
        if indicators_by_id[aid]["kind"] != "atr":
            _err(f"{path}.atr_indicator", f"{aid!r} is not an atr indicator")
    else:
        _check_extra_keys(d, ("mode", "value"), path)
    return {"mode": mode, "value": value, **({"atr_indicator": d["atr_indicator"]}
                                              if mode == "atr" else {})}


                                                                            
                    
                                                                            
def _validate_side_entry(se, indicators_by_id, path):
    if not _is_plain_dict(se):
        _err(path, "must be an object")
    _check_extra_keys(se, ("sequence", "condition"), path)
    seq = se.get("sequence")
    cond = se.get("condition")
    if seq is not None and cond is not None:
        _err(path, "give either `sequence` or `condition`, not both")
    if seq is None and cond is None:
        _err(path, "needs `sequence` or `condition`")
    out = {}
    if seq is not None:
        if not _is_plain_dict(seq):
            _err(f"{path}.sequence", "must be an object")
        _check_extra_keys(seq, ("arm", "then", "within_bars"), f"{path}.sequence")
        for k in ("arm", "then"):
            if k not in seq:
                _err(f"{path}.sequence", f"missing `{k}`")
        _validate_cond(seq["arm"], indicators_by_id, f"{path}.sequence.arm", 0)
        _validate_cond(seq["then"], indicators_by_id, f"{path}.sequence.then", 0)
        if "within_bars" not in seq:
                                                                         
                                                                         
                                                                           
                                                                     
                                                                        
                                                   
            _err(f"{path}.sequence", "missing `within_bars`")
        wb = _int_in(seq["within_bars"], MIN_WITHIN_BARS, MAX_WITHIN_BARS,
                     f"{path}.sequence.within_bars")
        out["sequence"] = {"arm": seq["arm"], "then": seq["then"], "within_bars": wb}
    else:
        _validate_cond(cond, indicators_by_id, f"{path}.condition", 0)
        out["condition"] = cond
    return out


                                                                            
                      
                                                                            
_TOP_FIELDS = ("spec_version", "name", "direction", "indicators", "entry",
               "session", "exits")


def validate(doc, *, mode: str = "preview") -> dict:
    """Validate `doc` (a dict already parsed by parse_json_strict, or any
    dict - duplicate keys cannot be detected post-parse, so callers that have
    raw text MUST go through parse_json_strict first) and return the
    CANONICAL spec (same shape, every field normalised to its validated
    type). Raises SpecError on any violation.

    `mode` is one of "preview" | "save" | "restore" | "execute" - currently
    all four run the identical rule set (R4: "ONE validator ... used at
    preview, save, backup restore, and execution"). The parameter exists so
    a call site's INTENT is explicit at the call, and so a future rule that
    legitimately differs by mode (there is none today) has one place to add
    a branch instead of four.
    """
    if mode not in ("preview", "save", "restore", "execute"):
        raise SpecError(f"internal: unknown validate() mode {mode!r}")
    if not _is_plain_dict(doc):
        raise SpecError("spec must be a JSON object")
    _check_extra_keys(doc, _TOP_FIELDS, "$")
    if doc.get("spec_version") != SPEC_VERSION:
        _err("$.spec_version", f"must equal {SPEC_VERSION}")
    name = doc.get("name")
    if not isinstance(name, str) or not (1 <= len(name) <= MAX_NAME_LEN):
        _err("$.name", f"must be a string 1..{MAX_NAME_LEN} chars")
    direction = _str_enum(doc.get("direction"), DIRECTIONS, "$.direction")

    indicators_raw = doc.get("indicators")
    if not isinstance(indicators_raw, list) or not (1 <= len(indicators_raw) <= MAX_INDICATORS):
        _err("$.indicators", f"must be a list of 1..{MAX_INDICATORS} indicators")
    indicators = []
    indicators_by_id = {}
    for i, ind in enumerate(indicators_raw):
        v = _validate_indicator(ind, f"$.indicators[{i}]")
        if v["id"] in indicators_by_id:
            _err(f"$.indicators[{i}].id", f"duplicate indicator id {v['id']!r}")
        indicators.append(v)
        indicators_by_id[v["id"]] = v
                                                                            
                                                                    
                                                                          
                                                                     
                                                                           
                                                
    for kind in ("opening_range", "prior_day", "gap_pct"):
        n = sum(1 for i in indicators if i["kind"] == kind)
        if n > 1:
            _err("$.indicators", f"at most one {kind!r} indicator is allowed "
                                  f"(found {n}); session refs to it are not id-qualified")

    entry_raw = doc.get("entry")
    if not _is_plain_dict(entry_raw):
        _err("$.entry", "must be an object")
    _check_extra_keys(entry_raw, ("long", "short"), "$.entry")
    entry = {"long": None, "short": None}
    for side in ("long", "short"):
        need = direction in (side, "both")
        val = entry_raw.get(side)
        if need and val is None:
            _err(f"$.entry.{side}", f"required when direction is {direction!r}")
        if not need and val is not None:
            _err(f"$.entry.{side}", f"must be omitted when direction is {direction!r}")
        if val is not None:
            entry[side] = _validate_side_entry(val, indicators_by_id, f"$.entry.{side}")

    session_raw = doc.get("session", {"rth_only": True, "time_window": None})
    if not _is_plain_dict(session_raw):
        _err("$.session", "must be an object")
    _check_extra_keys(session_raw, ("rth_only", "time_window"), "$.session")
    rth_only = session_raw.get("rth_only", True)
    if not isinstance(rth_only, bool):
        _err("$.session.rth_only", "must be a boolean")
    if rth_only is not True:
        _err("$.session.rth_only", "must be true; extended-hours sessions are "
                                  "not supported in this build")
    time_window = session_raw.get("time_window")
    if time_window is not None:
                                                                               
                                                                             
                                                                         
                                                                             
                                                                          
                                                   
        _err("$.session.time_window", "custom time windows are not supported yet; "
                                       "omit `time_window` (RTH-only session is implied)")

    exits_raw = doc.get("exits")
    if not _is_plain_dict(exits_raw):
        _err("$.exits", "must be an object")
    _check_extra_keys(exits_raw, ("take_profit", "stop", "trailing", "max_bars",
                                  "indicator_exit", "end_of_day"), "$.exits")
    exits = {"take_profit": None, "stop": None, "trailing": None,
             "max_bars": None, "indicator_exit": None, "end_of_day": True}
    for k in ("take_profit", "stop", "trailing"):
        v = exits_raw.get(k)
        if v is not None:
            exits[k] = _validate_dist(v, indicators_by_id, f"$.exits.{k}")
    mb = exits_raw.get("max_bars")
    if mb is not None:
        exits["max_bars"] = _int_in(mb, MIN_MAX_BARS, MAX_MAX_BARS, "$.exits.max_bars")
    ie = exits_raw.get("indicator_exit")
    if ie is not None:
        if not _is_plain_dict(ie):
            _err("$.exits.indicator_exit", "must be an object")
        _check_extra_keys(ie, ("long", "short"), "$.exits.indicator_exit")
        out_ie = {"long": None, "short": None}
        for side in ("long", "short"):
            v = ie.get(side)
            if v is not None:
                if entry[side] is None:
                    _err(f"$.exits.indicator_exit.{side}",
                         f"given but direction has no {side} entry")
                _validate_cond(v, indicators_by_id, f"$.exits.indicator_exit.{side}", 0)
                out_ie[side] = v
        exits["indicator_exit"] = out_ie
    eod = exits_raw.get("end_of_day", True)
    if eod is not True:
                                                                          
                                                                               
                                                                         
                                                                             
        _err("$.exits.end_of_day", "must be true; flattening at end of day is "
                                    "mandatory in this build")
    exits["end_of_day"] = True

    at_least_one_exit = any([exits["take_profit"], exits["stop"], exits["trailing"],
                              exits["max_bars"], exits["indicator_exit"]])
    if not at_least_one_exit:
        _err("$.exits", "needs at least one of take_profit/stop/trailing/max_bars/"
                        "indicator_exit (end_of_day alone can hold a position all day)")

    return {
        "spec_version": SPEC_VERSION,
        "name": name,
        "direction": direction,
        "indicators": indicators,
        "entry": entry,
        "session": {"rth_only": rth_only, "time_window": None},
        "exits": exits,
    }


def canonical_bytes(spec: dict) -> bytes:
    """Deterministic bytes for hashing: sorted keys, no extra whitespace, so
    the same logical spec always hashes to the same spec_sha256 regardless of
    how it was serialised on the way in."""
    return json.dumps(spec, sort_keys=True, separators=(",", ":")).encode("utf-8")


def spec_sha256(spec: dict) -> str:
    import hashlib
    return hashlib.sha256(canonical_bytes(spec)).hexdigest()
