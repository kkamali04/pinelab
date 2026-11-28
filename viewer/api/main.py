'Authenticated local API for saved strategy specifications, execution and retained history.'
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from typing import Any

import hmac
import ipaddress
import json
import math
import os
import sqlite3
import sys
import auth
import db
import engine
import overlays
import run_history
import strategy_compiler
import strategy_registry
import strategy_spec
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))), 'tools'))
from lab_console import enable_utf8


enable_utf8()


_auth_cfg = auth.config_status()
_AUTH_ORIGIN = _auth_cfg.get("origin") or ""
_AUTH_ON = (
    os.environ.get("PINELAB_AUTH_MODE", "").strip().lower() == "on"
    or (_auth_cfg["key_material"] and _AUTH_ORIGIN.startswith("PINELAB_"))
)
if _auth_cfg["key_material"] and not _AUTH_ON:
    print(f"pine-lab: ignoring inherited {_AUTH_ORIGIN} - it is not this project's. "
          "Set PINELAB_SUPABASE_URL (or PINELAB_AUTH_MODE=on) to enable the gate.")
def _bind_host(argv=None, env=None):
    """The host uvicorn was actually told to bind, resolved the way it does.

    uvicorn's own precedence: an explicit --host on the command line, then
    UVICORN_HOST, then its documented default of 127.0.0.1. Both `--host X`
    and `--host=X` are accepted, because both work on the CLI and a guard that
    understood only one spelling would wave the other straight through.

    🔴 THE LAST --host WINS, NOT THE FIRST. uvicorn's CLI is click, and a
    repeated option without multiple=True keeps the LAST value. MEASURED:

        argv = --host 127.0.0.1 --host 0.0.0.0
        first-wins parser -> 127.0.0.1   (this guard would ALLOW it)
        click / uvicorn   -> 0.0.0.0     (uvicorn BINDS it)

    A first-wins parser is a straight BYPASS of this guard, not a cosmetic
    disagreement.
    """
    argv = list(sys.argv if argv is None else argv)
    env = os.environ if env is None else env
    found = None
    for i, a in enumerate(argv):
        if a == "--host" and i + 1 < len(argv):
            found = argv[i + 1].strip()
        elif a.startswith("--host="):
            found = a.split("=", 1)[1].strip()
    if found is not None:
        return found
    return (env.get("UVICORN_HOST") or "127.0.0.1").strip()


def _is_loopback(host):
    """Only an address nobody else can reach counts as loopback.

    '', '0.0.0.0', '::' and '*' mean EVERY interface, which is the opposite of
    safe - and they are exactly the spellings someone reaches for.

    🔴 DNS-REBINDING: `h.startswith("127.")` used to accept ANY hostname that
    merely began with that text - "127.attacker.example" and
    "127.0.0.1.attacker.example" both passed, because startswith knows
    nothing about dot-boundaries in a DNS name. A page on such a domain,
    resolved by its own attacker-controlled DNS to the real loopback address,
    could then have its JS fetch this host with THAT Host header and clear
    the check below while the TCP connection still lands on 127.0.0.1/the
    engine. Parsing the host as a real IP address and checking
    `.is_loopback` cannot be fooled by text that merely looks like one -
    "127.attacker.example" is not a valid IP literal at all and is rejected.
    "localhost" has no numeric form, so it is still matched by exact string
    equality, never a prefix/substring test.
    """
    h = (host or "").strip().strip("[]").lower()
    if h in ("", "0.0.0.0", "::", "*"):
        return False
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def engine_bind_is_safe(argv=None, env=None, auth_on=None):
    """A server nobody else can reach may run open. One anyone can reach may not.

    🔴 WHY THIS EXISTS. viewer/server.py has had this guard for a while. The
    ENGINE never did - and the engine is the process that runs backtests and
    reads the ledger. Measured before this was added:

        launch  python -m uvicorn main:app --app-dir ...viewer/api --port 8810
        bind    127.0.0.1:8810
        gate    OFF by default -> /families answers HTTP 200, no credential

    Safe only because of the default of a flag nobody passed. Add
    `--host 0.0.0.0`, or point a tunnel at 8810, and an unauthenticated API is
    on the internet. handoff/TV-GAP.md already carried the rule "8810 MUST
    STAY BOUND TO LOOPBACK AND MUST NEVER BE PUBLISHED" with nothing enforcing
    it, and this project's own standard is that a rule with no mechanism is a
    promise.

    🔴 WHAT THIS GUARD DOES NOT COVER, stated because the reasoning above
    mentions tunnels and this check cannot see one:

      - A TUNNEL OR REVERSE PROXY forwarding to 127.0.0.1:8810 changes neither
        the bind address nor this verdict. Loopback with the gate off is
        deliberately allowed, so a tunnel aimed at the engine publishes an
        ungated API and NOTHING HERE FIRES. "8810 must never be published"
        remains a deployment rule that this code does not enforce; what
        enforces the viewer's publication is deploy/publish.py, and it points
        at the VIEWER's port, not this one.
      - --fd and --uds bypass host entirely.
      - uvicorn.run(host=...) called from code does not go through argv.

    Returns (host, ok). Kept as a pure function so the allow-cases can be
    asserted WITHOUT binding a real public socket - a test must not be the
    thing that exposes the API.
    """
    host = _bind_host(argv, env)
    on = _AUTH_ON if auth_on is None else auth_on


    return host, bool(_is_loopback(host) or on)


def _supervised(argv=None, env=None):
    """--reload and --workers put a SUPERVISOR in front of this import.

    MEASURED: with --workers 2 or --reload and an unsafe bind, no connection
    was ever accepted - but the supervisor stayed alive, restarting the child
    that keeps exiting. So the refusal below is not a clean stop in those
    modes, and the parent may already hold a bound (not yet listening) socket
    before this module is imported at all. Saying so beats implying this
    module can prevent it.
    """
    argv = list(sys.argv if argv is None else argv)
    env = os.environ if env is None else env
    out = []
    for i, a in enumerate(argv):
        if a == "--reload":
            out.append("--reload")
        elif a == "--workers" and i + 1 < len(argv):


            try:
                if int(argv[i + 1]) > 1:
                    out.append("--workers %s" % argv[i + 1])
            except ValueError:
                out.append("--workers %s" % argv[i + 1])
        elif a.startswith("--workers="):
            try:
                if int(a.split("=", 1)[1]) > 1:
                    out.append(a)
            except ValueError:
                out.append(a)

    for name in ("UVICORN_RELOAD", "UVICORN_WORKERS", "WEB_CONCURRENCY"):
        v = (env.get(name) or "").strip()
        if not v:
            continue
        if name == "UVICORN_RELOAD":
            if v.lower() not in ("0", "false", "no"):
                out.append(name)
        else:
            try:
                if int(v) > 1:
                    out.append("%s=%s" % (name, v))
            except ValueError:
                out.append("%s=%s" % (name, v))
    return out


_BIND_HOST, _BIND_OK = engine_bind_is_safe()
if not _BIND_OK:
    _sup = _supervised()
    _extra = ""
    if _sup:
        _extra = (
            "\n  NOTE: %s puts a supervisor in front of this process. It may\n"
            "  remain alive and retain a bound socket after this child exits.\n"
            "  Stop it explicitly."
            % ", ".join(_sup))
    sys.exit(
        "FATAL: refusing to serve the engine on %s with the auth gate OFF.\n"
        "  This API runs backtests and reads the ledger, and with the gate off\n"
        "  it answers /families with no credential. Binding anything but\n"
        "  loopback CAN EXPOSE IT BEYOND THIS MACHINE.\n"
        "  Set --host 127.0.0.1 explicitly - dropping --host is NOT enough if\n"
        "  UVICORN_HOST is set - or enable the gate first with\n"
        "  PINELAB_AUTH_MODE=on plus this project's trust root."
        "%s" % (_BIND_HOST, _extra))


_ENGINE_ACCESS_TOKEN = os.environ.get("PINELAB_ENGINE_ACCESS_TOKEN", "").strip()
_ENGINE_ACCESS_TOKEN_HEADER = "x-pinelab-engine-token"


def _host_header_name(host_header):
    """The Host header with any :port stripped, bracketed IPv6 kept intact
    for _is_loopback (above) to unwrap - same shape _bind_host's callers
    already rely on, just applied to a header instead of argv/env."""
    h = (host_header or "").strip()
    if h.startswith("["):
        return h.split("]", 1)[0] + "]"
    if h.count(":") == 1:
        return h.rsplit(":", 1)[0]
    return h


async def engine_access_dependency(request: Request):
    'engine_access_dependency helper.'
    if not _is_loopback(_host_header_name(request.headers.get("host"))):
        raise HTTPException(403, "Host header must name 127.0.0.1 or localhost")
    if _ENGINE_ACCESS_TOKEN:
        presented = request.headers.get(_ENGINE_ACCESS_TOKEN_HEADER) or ""


        if not hmac.compare_digest(presented, _ENGINE_ACCESS_TOKEN):
            raise HTTPException(401, "missing or wrong engine access token")


_DOCS_OFF = _AUTH_ON or bool(_ENGINE_ACCESS_TOKEN)
app = FastAPI(
    title="pine-lab backtest API",
    dependencies=([Depends(engine_access_dependency)] +
                  ([Depends(auth.identity_dependency)] if _AUTH_ON else [])),
    docs_url=None if _DOCS_OFF else "/docs",
    redoc_url=None if _DOCS_OFF else "/redoc",
    openapi_url=None if _DOCS_OFF else "/openapi.json",
)


_LOOPBACK_ORIGIN = r"^http://(localhost|127\.0\.0\.1)(:\d+)?$"
_ORIGINS = [o.strip() for o in (os.environ.get("PINELAB_CORS_ORIGINS") or "").split(",")
            if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_ORIGINS,
    allow_origin_regex=_LOOPBACK_ORIGIN,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


_FAMILY_KEY = "__family__"


_SPEC_SHA_KEY = "__spec_sha256__"
_COMPILER_VERSION_KEY = "__compiler_version__"
_BARS_SHA_KEY = "__bars_sha256__"
_PROVENANCE_KEYS = (_FAMILY_KEY, _SPEC_SHA_KEY, _COMPILER_VERSION_KEY, _BARS_SHA_KEY)
_db_combo_for = db.combo_for


def _combo_for(symbol: str, params: dict) -> str:
    family = params.get(_FAMILY_KEY)
    if family is None:
        return _db_combo_for(symbol, params)
    rest = {k: v for k, v in params.items() if k not in _PROVENANCE_KEYS}


    body = ";".join(f"{k}={rest[k]}" for k in sorted(rest))
    prefix = f"family={family};"
    for k, label in ((_SPEC_SHA_KEY, "spec"), (_COMPILER_VERSION_KEY, "compiler"),
                     (_BARS_SHA_KEY, "bars")):
        if k in params:
            prefix += f"{label}={params[k]};"
    return f"{prefix}symbol={symbol};{body}"


db.combo_for = _combo_for


def _assert_ledger_seams():
    first = db.combo_for("DEMO", {"value": 1, _FAMILY_KEY: "user_probe_v1"})
    other = db.combo_for("DEMO", {"value": 1, _FAMILY_KEY: "user_other_v1"})
    if first == other:
        raise RuntimeError("strategy identities collide in the ledger key")


_assert_ledger_seams()


def _record_run_for_family(symbol: str, params: dict, result: dict, family: str,
                           history: "dict | None" = None) -> "str | None":
    """Retain the saved specification identity, exact input and effective parameters."""
    ledger_params = dict(params)
    ledger_params[_FAMILY_KEY] = family
    history = history if history is not None else {}
    spec = strategy_registry.load_spec(family)
    ledger_params[_SPEC_SHA_KEY] = strategy_spec.spec_sha256(spec)
    ledger_params[_COMPILER_VERSION_KEY] = strategy_compiler.COMPILER_VERSION
    history.update(spec=spec, spec_sha256=ledger_params[_SPEC_SHA_KEY],
                   compiler_version=strategy_compiler.COMPILER_VERSION)
    bars_sha = result.get("bars_sha256")
    if bars_sha:
        ledger_params[_BARS_SHA_KEY] = bars_sha
    return db.record_run(symbol, ledger_params, result, bars_sha256=bars_sha,
                         family=family, history=history, script_path=engine.family_path(family))


def _finite_safe(obj):
    """Recursively replace non-finite floats with a LABELLED STRING.

    `json.dumps` inside Starlette's JSONResponse runs with allow_nan=False, so
    an inf or a nan anywhere in a response body raises ValueError *while the
    response is being rendered* - after the handler has returned, where no
    try/except in this file can see it. The client gets a bare HTTP 500
    "Internal Server Error" and the real cause never reaches a log line.

    Non-finite request parameters can also occur in an engine error receipt.
    Sanitize those values before constructing an HTTP error response so that
    reporting the original error does not cause a second serialization error.

    The value is kept as text ("non-finite:inf") rather than dropped or turned
    into null, because which non-finite value arrived is the whole diagnosis.
    """
    if isinstance(obj, float) and not math.isfinite(obj):
        return f"non-finite:{obj!r}"
    if isinstance(obj, dict):
        return {k: _finite_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_finite_safe(v) for v in obj]
    return obj


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    """422 with a body that always renders.

    FastAPI's own handler would be correct here except for one thing: a
    pydantic error carries the REJECTED INPUT in it, so rejecting inf produces
    an error payload containing inf - and rendering that hits the same
    allow_nan=False wall, turning a clean 4xx back into a bare 500. Sanitised
    through _finite_safe so the 4xx survives being sent.
    """
    return JSONResponse(status_code=422,
                        content={"detail": _finite_safe(jsonable_encoder(exc.errors()))})


class BacktestRequest(BaseModel):
    """A saved specification plus validated numeric overrides."""
    model_config = {"extra": "forbid"}
    symbol: str
    family: str | None = None
    params: dict[str, Any] | None = None

    def submitted_params(self) -> dict:
        return dict(self.params or {})


@app.get("/symbols")
def get_symbols():
    return {"symbols": engine.list_symbols()}


@app.get("/bars")
def get_bars(symbol: str = Query(...)):
    try:
        return engine.read_bars(symbol)
    except engine.BadSymbol:
        raise HTTPException(400, f"bad symbol: {symbol!r}")
    except engine.NoData:
        raise HTTPException(404, f"no cached bars for {symbol!r}")


@app.get("/decode-probe")
def get_decode_probe():
    """Read-only: does the .ohlcv decoder actually refuse what it claims to?

    Synthesises containers in a temp directory and decodes them. Nothing in the
    data directory is read or written, so this is safe to call at any time.
    """
    return engine.decode_probe()


@app.get("/families")
def get_families():
    """The strategies this API will run, and the tunables each one DECLARES.

    Discovered from each family's own source on every call rather than served
    from a hand-maintained table, so an edited `input.` line cannot leave this
    endpoint describing a strategy that no longer exists.
    """
    out = {}
    for name in engine.list_families():
        try:
            out[name] = {"file": engine.family_path(name).name,
                         "params": engine.family_spec(name)}
        except (engine.BadFamily, engine.BadParams, OSError) as exc:


            out[name] = {"error": f"{type(exc).__name__}: {exc}"}
    return {"default": engine.default_family(), "families": out,
            "community_mode": engine.COMMUNITY_MODE}


@app.post("/backtest")
async def post_backtest(req: BacktestRequest):
    if req.family is None:
        raise HTTPException(400, "backtests require an explicit saved strategy family")


    family = engine.DEFAULT_FAMILY if req.family is None else req.family
    try:
        result = await engine.run_backtest(req.symbol, req.submitted_params(), family)
    except engine.BadFamily as exc:


        raise HTTPException(400, {"error": str(exc), "known": engine.list_families()})
    except engine.BadParams as exc:
        raise HTTPException(400, {"error": str(exc), "family": family})
    except engine.BadSymbol:
        raise HTTPException(400, f"bad symbol: {req.symbol!r}")
    except engine.NoData:
        raise HTTPException(404, f"no cached data for {req.symbol!r}")


    if result.get("failed", True):


        raise HTTPException(502, _finite_safe({
            "error": "engine run failed - no result, not a zero-trade result",
            "reason": result.get("reason"),
            "symbol": result.get("symbol"),
            "params": result.get("params"),
            "execution": result.get("execution"),
        }))


    history: dict = {}
    overlay = result.pop("_overlay", None)
    if overlay:
        history["chart"] = {
            "plot": overlay["plot"].encode("utf-8"),
            "manifest": json.dumps(overlay["manifest"], sort_keys=True,
                                   separators=(",", ":")).encode("utf-8")}
    try:
        run_id = _record_run_for_family(result["symbol"], result["params"], result, family,
                                        history)
    except db.LedgerOwnershipError as exc:


        result["history_logged"] = False
        result["history_error"] = str(exc)
        result["history_refused_reason"] = "owned_by_another_actor"
    except Exception as exc:
        result["history_logged"] = False
        result["history_error"] = str(exc)
    else:
        result["history_logged"] = True
        result["run_id"] = run_id

        result["run_history"] = history.get("out")
    result.pop("_bars_snapshot", None)
    if overlay:


        try:
            result["overlays"] = overlays.payload(
                history["chart"]["manifest"], history["chart"]["plot"],
                result.get("trade_list") or [], result.get("open_trade_list") or [])
        except Exception as exc:
            result["overlays_error"] = str(exc)

    return result


@app.get("/ledger")
def get_ledger():
    """The resolved ledger path this process writes to. server.py fetches this
    at boot and refuses to start if it disagrees with its own - the silent
    split-ledger failure is the reason this route exists."""
    return {"db": engine.ledger_realpath(),
            "exists": os.path.isfile(engine.ledger_realpath())}


async def _strategy_request(request: Request) -> tuple[str, str | None]:
    """PART 2 P2: strict JSON parse of the RAW HTTP body, before anything
    reconstructs a dict from it. The old StrategySpecRequest(BaseModel) with
    `spec: dict[str, Any]` let FastAPI/pydantic run the ordinary (duplicate-
    key-COLLAPSING) json.loads on the body FIRST, then `_spec_text()`
    re-serialised the already-deduped dict and fed THAT string into
    strategy_spec.parse_json_strict() - by which point any duplicate key
    (e.g. two `max_bars` values) had already silently become "keep the
    last", so R4's "duplicate keys rejected" rule never saw the wire bytes
    that actually contained the duplicate. Parsing the raw body here, before
    any model construction, means parse_json_strict's object_pairs_hook (it
    runs recursively, for every nested object, including inside `spec`) sees
    every key exactly as it appeared on the wire."""
    body = await request.body()
    try:
        envelope = strategy_spec.parse_json_strict(body)
    except strategy_spec.SpecError as exc:
        raise HTTPException(400, {"error": str(exc)})
    spec_doc = envelope.get("spec")
    if not isinstance(spec_doc, dict):
        raise HTTPException(400, {"error": "$.spec: must be a JSON object"})
    display_name = envelope.get("display_name")
    if display_name is not None and not isinstance(display_name, str):
        raise HTTPException(400, {"error": "$.display_name: must be a string"})
    import json as _json
    return _json.dumps(spec_doc), display_name


@app.post("/strategy-preview")
async def post_strategy_preview(request: Request):
    """Validate + compile WITHOUT saving (S2's preview card). Same validator
    as save/restore/execution (R4) - a spec that would be refused at Save is
    refused here too, with the same reason."""
    spec_text, _ = await _strategy_request(request)
    try:
        return strategy_registry.preview(spec_text)
    except strategy_spec.SpecError as exc:
        raise HTTPException(400, {"error": str(exc)})
    except strategy_compiler.CompileError as exc:
        raise HTTPException(500, {"error": f"internal compiler error: {exc}"})


@app.post("/strategy-save")
async def post_strategy_save(request: Request):
    """Validate, compile, AST-check and register the next version. Returns
    the family name to backtest with via the EXISTING /backtest?family=...
    path - no separate execution route exists for a user strategy."""
    spec_text, display_name = await _strategy_request(request)
    try:
        res = strategy_registry.save_spec(spec_text, display_name=display_name)
    except strategy_spec.SpecError as exc:
        raise HTTPException(400, {"error": str(exc)})
    except strategy_compiler.CompileError as exc:
        raise HTTPException(500, {"error": f"internal compiler error: {exc}"})
    return {"family": res["family"], "spec": res["spec"], "tunables": res["tunables"],
            "spec_sha256": strategy_spec.spec_sha256(res["spec"]),
            "execution_contract": strategy_compiler.execution_contract()}


@app.get("/strategy-list")
def get_strategy_list():
    """Every saved user strategy, newest version first within each slug -
    the Assistant panel's version list."""
    out = {}
    for name in strategy_registry.list_user_families():
        m = strategy_registry.NAME_RE.match(name)
        slug, ver = m.group(1), int(m.group(2))
        out.setdefault(slug, []).append({"family": name, "version": ver})
    for slug in out:
        out[slug].sort(key=lambda r: -r["version"])
    return {"strategies": out}


@app.get("/strategy-get")
def get_strategy_get(name: str = Query(...)):
    """One saved version's canonical spec + tunable map, re-validated now
    (R4: restore runs the same validator, not a cached pass from save time)."""
    if not strategy_registry.is_user_name(name):
        raise HTTPException(400, {"error": f"not a user strategy name: {name!r}"})
    try:
        spec = strategy_registry.load_spec(name)
    except strategy_registry.RegistryError as exc:
        raise HTTPException(404, {"error": str(exc)})
    return {"family": name, "spec": spec, "tunables": strategy_registry.tunable_map(name),
            "spec_sha256": strategy_spec.spec_sha256(spec),
            "execution_contract": strategy_compiler.execution_contract()}


@app.get("/engine-ready")
def get_engine_ready():
    """Round-2 review finding: `/ledger` alone cannot tell the caller WHICH
    engine process answered - a stale/unrelated process already listening on
    the port and writing the SAME ledger path passes the old check even
    though it is not the candidate this launch just spawned. pinelab_runtime's
    supervisor-side child passes a per-launch nonce to its engine via the
    PINELAB_ENGINE_NONCE env var; this route echoes it back together with
    this process's own pid, so the caller can bind the health receipt to
    "the exact process I just spawned", not "something on this port"."""
    return {"nonce": os.environ.get("PINELAB_ENGINE_NONCE") or "",
            "db": engine.ledger_realpath(),
            "pid": os.getpid()}


def _run_history_read(fn, *args):
    """Run one run_history reader inside ONE read transaction (a concurrent GC cannot
    take a blob away between the row and its blobs). Runs are install-shared, so no
    actor filter; the session gate is the app-level dependency. A ledger that has
    never recorded a run has no run_history table: that is "no runs", not an error."""
    con = db._connect()
    con.isolation_level = None
    try:
        con.execute("BEGIN")
        return fn(con, *args)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return None
    finally:
        con.close()


@app.get("/run-history")
def get_run_history(symbol: str = Query(...), limit: int = 50, offset: int = 0):
    'get_run_history helper.'
    try:
        sym = engine.validate_symbol(symbol)
    except engine.BadSymbol:
        raise HTTPException(400, f"bad symbol: {symbol!r}")
    return _run_history_read(run_history.history, sym, limit, offset) or {
        "symbol": sym, "total": 0, "limit": limit, "offset": offset, "holdout_hidden": 0, "runs": []}


@app.get("/leaderboard")
def get_leaderboard(timeframe: str = Query(...), cohort: str | None = None):
    return _run_history_read(run_history.leaderboard, timeframe, cohort) or {
        "filters": {"timeframe": timeframe, "min_trades": run_history.MIN_LB_TRADES,
                    "holdout": "excluded"}, "cohort": None, "cohorts": [], "rows": []}


@app.get("/runs/{run_id}/replay")
def get_run_replay(run_id: int):
    """W2: a retained run redrawn from its stored bytes. Never starts the engine."""
    out = _run_history_read(run_history.replay, run_id)
    if out is None:
        raise HTTPException(404, "no such run")
    return _finite_safe(out)


@app.post("/runs/{run_id}/star")
def post_run_star(run_id: int):
    """Toggle keep-chart-data. The only write W2 makes, and the only column it changes."""
    con = db._connect()
    try:
        con.isolation_level = None
        con.execute("BEGIN IMMEDIATE")
        out = run_history.set_star(con, run_id)
        con.execute("COMMIT")
    except sqlite3.OperationalError as exc:
        raise HTTPException(404, "no such run") if "no such table" in str(exc) else exc
    finally:
        con.close()
    if out is None:
        raise HTTPException(404, "no such run")
    return out


@app.get("/history")
def get_history(symbol: str = Query(...), limit: int = 50,
                generation: str | None = Query(None)):
    """Runs for a symbol, from ONE generation, and it says which.

    🔴 THIS USED TO RETURN A BARE LIST. The endpoint filters to a single
    exec_generation and excludes the sealed W3 holdout, and it told the caller
    NOTHING about either - so a user whose runs live in an older generation
    received [] that was indistinguishable from "you have no runs". A filter
    the caller cannot see is a filter the caller cannot work around, and an
    empty result that means "wrong generation" is a lie by omission.

    `generation` names one explicitly. An unknown value is a 400 rather than
    an empty list, for the same reason.
    """
    try:
        sym = engine.validate_symbol(symbol)
    except engine.BadSymbol:
        raise HTTPException(400, f"bad symbol: {symbol!r}")
    try:


        meta = db.generation_info(generation)
        runs = db.history(sym, limit, generation=meta["used"])
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"symbol": sym, "runs": runs, "generation": meta}
