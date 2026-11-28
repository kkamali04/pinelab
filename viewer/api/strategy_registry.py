'Immutable versioned storage for validated user specifications. Source code is generated from the canonical specification and compiler version; dropped-in arbitrary Python is not a registry entry.'
import json
import os
import re
import threading
from pathlib import Path

import strategy_compiler as sc
import strategy_spec as ss

_API_DIR = Path(__file__).resolve().parent
_PROJECT_DIR = _API_DIR.parent.parent
HOME_DIR = Path(os.environ.get("PINELAB_HOME") or _PROJECT_DIR)
STRATEGY_DIR = HOME_DIR / "strategies"

NAME_RE = re.compile(r"^user_([a-z0-9]+(?:_[a-z0-9]+)*)_v([1-9][0-9]*)$")
MAX_SLUG_LEN = 40

_lock = threading.Lock()


class RegistryError(ValueError):
    """A user_* name that does not resolve to a valid, saved strategy."""


def _spec_path(name: str) -> Path:
    return STRATEGY_DIR / f"{name}.json"


def _tunables_path(name: str) -> Path:
    return STRATEGY_DIR / f"{name}.tunables.json"


def _script_path(name: str) -> Path:
    return STRATEGY_DIR / f"{name}.py"


def is_user_name(name: str) -> bool:
    return isinstance(name, str) and bool(NAME_RE.match(name))


def is_spec_family(name: str) -> bool:
    """Every family whose source is compiled from a spec - the key for the
    engine's final-artifact AST check (plan 2026-10-09 P0.2), never
    is_user_name alone. Today that is only user_*."""
    return is_user_name(name)


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    s = re.sub(r"_+", "_", s) or "strategy"
    return s[:MAX_SLUG_LEN].strip("_") or "strategy"


def _versions(slug: str) -> list[int]:
    if not STRATEGY_DIR.is_dir():
        return []
    out = []
    for p in STRATEGY_DIR.glob(f"user_{slug}_v*.json"):
        m = NAME_RE.match(p.stem)
        if m and m.group(1) == slug:
            out.append(int(m.group(2)))
    return sorted(out)


def list_user_families() -> list[str]:
    if not STRATEGY_DIR.is_dir():
        return []
    out = []
    for p in STRATEGY_DIR.glob("user_*.json"):
        if NAME_RE.match(p.stem):
            out.append(p.stem)
    return sorted(out)


def load_spec(name: str) -> dict:
    """The canonical spec for `name`, re-validated now (R4: restore runs the
    same validator, not a cached pass from save time)."""
    m = NAME_RE.match(name)
    if not m:
        raise RegistryError(f"{name!r} is not a user strategy name")
    path = _spec_path(name)
    if not path.is_file():
        raise RegistryError(f"no saved spec for {name!r}")
    raw = path.read_text(encoding="utf-8")
    try:
        return ss.validate(ss.parse_json_strict(raw), mode="restore")
    except ss.SpecError as exc:
        raise RegistryError(f"{name}: saved spec no longer validates: {exc}") from exc


def _atomic_write(path: Path, text: str) -> None:
    """Publish a complete file atomically (PART 2 P2): write to a sibling
    temp file, then os.replace() it into place. `Path.write_text()` alone is
    open+write+close - not atomic - so a concurrent reader (another
    /strategy-* request, or the engine resolving this same name to run a
    backtest) can observe a truncated file mid-write; `_lock` only
    serializes this module's OWN writers against each other, never readers
    elsewhere. os.replace() is an atomic rename on both POSIX and Windows
    (same filesystem, which a sibling temp file guarantees), so any reader
    always sees either the complete old file or the complete new one."""
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def ensure_script(name: str) -> Path:
    """Regenerate <name>.py from <name>.json and return its path. Called on
    every family_path() resolution for a user_* name - this IS the "never
    load a dropped-in .py" rule, not merely a comment describing it."""
    spec = load_spec(name)
    src, tunable_map = sc.compile_spec(spec, spec["name"])
    sc.ast_check(src)
    path = _script_path(name)
    rp_parent = STRATEGY_DIR.resolve()
    if path.resolve().parent != rp_parent:
        raise RegistryError(f"{name!r} does not resolve inside {rp_parent}")
    with _lock:
        _atomic_write(path, src)
        _atomic_write(_tunables_path(name), json.dumps(tunable_map, sort_keys=True))


        sc.ast_check(path.read_text(encoding="utf-8"))
    return path


def plot_manifest(name: str) -> dict:
    """The plot manifest the compiler emits for this saved spec - the same
    compile that ensure_script() just wrote the script from (W1)."""
    spec = load_spec(name)
    return sc.compile_spec_full(spec, spec["name"])[2]


def tunable_map(name: str) -> dict:
    p = _tunables_path(name)
    if not p.is_file():
        ensure_script(name)
    return json.loads(p.read_text(encoding="utf-8"))


def _set_path(spec: dict, path: str, value: float) -> dict:
    """Overlay one overridden tunable value onto a deep copy of `spec`, by
    its compiler-recorded JSON-pointer-ish path (`$.indicators[0].length`,
    `$.exits.stop.value`, ...). Used only to re-validate an effective
    configuration (R4); the ORIGINAL saved spec.json is never mutated."""
    import copy
    out = copy.deepcopy(spec)
    assert path.startswith("$.")
    cur = out
    parts = re.findall(r"[^.\[\]]+|\[\d+\]", path[2:])
    for i, part in enumerate(parts):
        key = int(part[1:-1]) if part.startswith("[") else part
        if i == len(parts) - 1:
            cur[key] = value
        else:
            cur = cur[key]
    return out


def revalidate_effective(name: str, effective_params: dict) -> None:
    """R4: the validator runs again AFTER tunable overrides are merged, right
    before execution - so an override that breaks a cross-field rule (macd
    fast >= slow, an inverted bound) is refused with the SAME validator that
    gated save/preview, not waved through because only per-field minval/
    maxval were checked by the generic engine param splice."""
    spec = load_spec(name)
    tmap = tunable_map(name)
    overlaid = spec
    for pname, value in effective_params.items():
        info = tmap.get(pname)
        if info is None:
            continue
        overlaid = _set_path(overlaid, info["path"], float(value))
    try:
        ss.validate(overlaid, mode="execute")
    except ss.SpecError as exc:
        raise RegistryError(f"{name}: tunable override violates the spec: {exc}") from exc


def save_spec(raw_json: str, *, display_name: str | None = None) -> dict:
    """Validate, compile, and register the NEXT version for this spec's
    name. Returns {"family": "user_<slug>_v<n>", "spec": canonical_spec,
    "tunables": tunable_map}. Each version is an independent, immutable
    saved artifact - older versions are kept (S2: "older versions kept")."""
    spec = ss.validate(ss.parse_json_strict(raw_json), mode="save")
    slug = slugify(display_name or spec["name"])
    with _lock:
        STRATEGY_DIR.mkdir(parents=True, exist_ok=True)
        existing = _versions(slug)
        n = (existing[-1] + 1) if existing else 1
        name = f"user_{slug}_v{n}"
        _spec_path(name).write_text(ss.canonical_bytes(spec).decode("utf-8"),
                                     encoding="utf-8")
    path = ensure_script(name)
    return {"family": name, "spec": spec, "tunables": tunable_map(name),
            "script_path": str(path)}


def preview(raw_json: str) -> dict:
    """Validate + compile WITHOUT writing anything (S2: the preview card).
    Still runs the full validator and the compiler's AST gate, so a spec
    that would fail to save is reported as a failure here too, not only on
    Save & backtest."""
    spec = ss.validate(ss.parse_json_strict(raw_json), mode="preview")
    src, tmap = sc.compile_spec(spec, spec["name"])
    sc.ast_check(src)
    return {"spec": spec, "tunables": tmap, "spec_sha256": ss.spec_sha256(spec),
            "execution_contract": sc.execution_contract()}
