'Verified per-user JWT identity for the optional authenticated API. Signature, issuer, audience and expiry checks are enforced when key material is configured; local source mode uses its separate launcher/session boundary.'
from __future__ import annotations

import json
import os
from contextvars import ContextVar, Token
from dataclasses import dataclass
from pathlib import Path

import jwt
from jwt import PyJWKClient, PyJWKSet
from starlette.exceptions import HTTPException
from starlette.requests import Request

# The token header is attacker-controlled. It never selects the algorithm.
ALLOWED_ALGS = ("ES256", "RS256")
DEFAULT_AUD = "authenticated"
LEEWAY_SECONDS = 30  # clock skew only; not an expiry extension


class AuthError(Exception):
    """Authentication failed, or cannot be performed.

    `reason` is safe to hand to a client: it names environment VARIABLES and
    failure modes and never contains a token, a key, or an env value.
    """

    def __init__(self, reason: str, status: int = 401):
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass(frozen=True)
class Identity:
    """A verified human. `sub` is the Supabase user uuid - stable across email
    changes, which is why the ledger label is built from it and not from email."""

    sub: str
    email: str | None
    aal: str | None

    @property
    def label(self) -> str:
        """What goes in runs.actor. Prefixed so a human is distinguishable from
        a batch job at a glance and in a GROUP BY."""
        return f"user:{self.sub}"


# ---------------------------------------------------------------- config

def _env(name: str) -> str | None:
    v = os.environ.get(name)
    v = v.strip() if v else ""
    return v or None


def _config() -> dict:
    """Read every call rather than at import: a process that gains configuration
    (or a test that sets it) must not need a restart to see it.

    🔴 PINELAB_SUPABASE_URL IS CHECKED FIRST, AND THAT IS NOT COSMETIC. This
    machine already exports a SUPABASE_URL (present, 40 chars) belonging to an
    unrelated project. A bare SUPABASE_URL is the most inherited env name there
    is - a shell, a compose file, a CI runner or a sibling service will hand one
    down without anyone deciding to. Because the JWKS URL *and* the expected
    issuer are both derived from it, inheriting the wrong one does not error:
    it quietly makes this API trust a DIFFERENT PROJECT'S users, consistently
    and invisibly, which is the worst possible shape for an auth failure.
    The PINELAB_-prefixed name has to be set on purpose, so it cannot be
    inherited by accident. config_status()["origin"] reports which name won.
    """
    base = (_env("PINELAB_SUPABASE_URL") or _env("SUPABASE_URL") or "").rstrip("/")
    return {
        "jwks_url": _env("PINELAB_SUPABASE_JWKS_URL") or _env("SUPABASE_JWKS_URL")
        or (f"{base}/auth/v1/.well-known/jwks.json" if base else None),
        "jwks_file": _env("PINELAB_JWKS_FILE"),
        "issuer": _env("SUPABASE_JWT_ISS") or (f"{base}/auth/v1" if base else None),
        "aud": _env("SUPABASE_JWT_AUD") or DEFAULT_AUD,
        "allow_aal1": _env("PINELAB_ALLOW_AAL1") == "1",
        "origin": next((n for n in ("PINELAB_JWKS_FILE", "PINELAB_SUPABASE_JWKS_URL",
                                    "PINELAB_SUPABASE_URL", "SUPABASE_JWKS_URL",
                                    "SUPABASE_URL") if _env(n)), None),
    }


def config_status() -> dict:
    """PRESENCE AND LENGTH ONLY - never a value. Safe to expose on a health
    route so a deploy can prove it is configured without leaking what with."""
    names = ("PINELAB_SUPABASE_URL", "PINELAB_SUPABASE_JWKS_URL", "PINELAB_JWKS_FILE",
             "SUPABASE_URL", "SUPABASE_JWKS_URL",
             "SUPABASE_JWT_ISS", "SUPABASE_JWT_AUD", "PINELAB_ALLOW_AAL1")
    cfg = _config()
    return {
        "env": {n: {"set": _env(n) is not None, "length": len(_env(n) or "")}
                for n in names},
        "key_material": bool(cfg["jwks_url"] or cfg["jwks_file"]),
        # Which VARIABLE NAME supplied the trust root. Deploy check: if this
        # says "SUPABASE_URL", the value was probably inherited rather than set.
        "origin": cfg["origin"],
        "source": "file" if cfg["jwks_file"] else ("jwks_url" if cfg["jwks_url"] else None),
        "issuer_checked": bool(cfg["issuer"]),
        "algorithms": list(ALLOWED_ALGS),
        "require_aal2": not cfg["allow_aal1"],
    }


# ---------------------------------------------------------------- key lookup

_JWKS_CLIENTS: dict[str, PyJWKClient] = {}


def _jwks_client(url: str) -> PyJWKClient:
    client = _JWKS_CLIENTS.get(url)
    if client is None:
        client = PyJWKClient(url, cache_keys=True, lifespan=600)
        _JWKS_CLIENTS[url] = client
    return client


def _signing_key(token: str, cfg: dict):
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise AuthError(f"malformed token: {type(exc).__name__}") from None

    alg = header.get("alg")
    if alg not in ALLOWED_ALGS:
        # Checked here, before any key is touched, so alg="none" and the
        # HS256-with-the-public-key confusion attack die on the doorstep.
        raise AuthError(f"unsupported token algorithm {alg!r}; allowed: {list(ALLOWED_ALGS)}")

    kid = header.get("kid")
    if not kid:
        raise AuthError("token header carries no kid; cannot select a verification key")

    if cfg["jwks_file"]:
        path = Path(cfg["jwks_file"])
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            # The PATH is named (it is configuration, not a secret); the
            # CONTENTS never are.
            raise AuthError(
                f"PINELAB_JWKS_FILE unreadable: {type(exc).__name__}", status=503
            ) from None
        for key in PyJWKSet.from_dict(data).keys:
            if key.key_id == kid:
                return key.key
        raise AuthError("token kid is not in the configured JWKS")

    if cfg["jwks_url"]:
        try:
            return _jwks_client(cfg["jwks_url"]).get_signing_key_from_jwt(token).key
        except jwt.PyJWTError as exc:
            raise AuthError(f"no verification key for token: {type(exc).__name__}") from None

    raise AuthError(
        "auth is not configured: none of SUPABASE_JWKS_URL, SUPABASE_URL or "
        "PINELAB_JWKS_FILE is set - refusing to authenticate",
        status=503,
    )


# ---------------------------------------------------------------- verify

def verify_token(token: str) -> Identity:
    """Verify a Supabase access token's SIGNATURE and claims. Raises AuthError."""
    if not isinstance(token, str) or not token.strip():
        raise AuthError("no bearer token presented")

    cfg = _config()
    key = _signing_key(token, cfg)

    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=list(ALLOWED_ALGS),
            audience=cfg["aud"],
            issuer=cfg["issuer"],
            leeway=LEEWAY_SECONDS,
            options={
                "require": ["exp", "iat", "sub"],
                "verify_signature": True,
                "verify_exp": True,
                "verify_aud": True,
                "verify_iss": bool(cfg["issuer"]),
            },
        )
    except jwt.PyJWTError as exc:
        # PyJWT's messages are fixed strings and contain no token material.
        raise AuthError(f"token rejected: {type(exc).__name__}: {exc}") from None
    except (TypeError, ValueError) as exc:
        # NOT defensive padding - found by mutation testing. Widening
        # ALLOWED_ALGS to an HMAC algorithm makes PyJWT raise TypeError
        # ("Expected a string value") from force_bytes, which is not a
        # PyJWTError, so it escaped verify_token and surfaced as HTTP 500.
        # A verifier whose failure mode is a 500 has stopped being fail-closed:
        # the caller cannot tell "rejected" from "the auth layer fell over".
        # Every exit from here is a refusal.
        raise AuthError(f"token rejected: {type(exc).__name__}") from None

    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise AuthError("token has no usable sub claim")

    aal = claims.get("aal")
    if aal != "aal2" and not cfg["allow_aal1"]:
        raise AuthError(
            f"second factor not satisfied: aal={aal!r}, need 'aal2'",
            status=403,
        )

    email = claims.get("email")
    return Identity(sub=sub.strip(),
                    email=email if isinstance(email, str) and email else None,
                    aal=aal if isinstance(aal, str) else None)


def bearer_from_header(value: str | None) -> str:
    if not value:
        raise AuthError("missing Authorization header")
    parts = value.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AuthError("Authorization header is not a Bearer token")
    return parts[1].strip()


# ---------------------------------------------------------------- request scope

# Why a ContextVar and not a parameter: db.record_run() is four call frames down
# from the route and is also reached by batch code that has no request at all.
# A ContextVar is per-task, so two concurrent requests cannot read each other's
# identity, and code with no request simply sees None - which is precisely the
# distinction db.actor() needs to draw.
_CURRENT: ContextVar[Identity | None] = ContextVar("pinelab_identity", default=None)


def current_identity() -> Identity | None:
    return _CURRENT.get()


def set_identity(identity: Identity | None) -> Token:
    return _CURRENT.set(identity)


def reset_identity(token: Token) -> None:
    _CURRENT.reset(token)


async def identity_dependency(request: Request):
    """FastAPI dependency: verify the bearer token and bind it for this request.

    ASYNC ON PURPOSE. A *sync* generator dependency is entered by FastAPI in a
    worker thread (contextmanager_in_threadpool), which gets a COPY of the
    context - the ContextVar set there would be invisible to the endpoint and
    actor() would silently fall back to the batch label. An async generator is
    entered in the request's own task, so the binding is visible to the endpoint
    and to any sync helper FastAPI runs from it. This is measured, not assumed:
    see the TestClient case in the verification script.

    Raises HTTPException so it needs no extra handler wiring in main.py.
    """
    try:
        identity = verify_token(bearer_from_header(request.headers.get("authorization")))
    except AuthError as exc:
        raise HTTPException(exc.status, exc.reason) from None
    token = set_identity(identity)
    try:
        yield identity
    finally:
        reset_identity(token)
