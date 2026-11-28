"""Local Pine Lab runtime and service integration."""
import base64
import ctypes
import hashlib
import http.server
import json
import os
import pathlib
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser

import pinelab_build

PRODUCT = "PineLab"
HEALTH_TIMEOUT_S = 90.0
STATE_FILENAME = "state.json"


_VERSION_RE = re.compile(r"^[0-9A-Za-z.\-]{1,32}$")


PROD_PUBKEY_HEX = "f0584f4ec33219f03a510cb51f588f697266cf87973f1ebde3273334ae168ace"


TEST_PUBKEY_HEX = (
    getattr(pinelab_build, "TEST_PUBKEY_HEX", None)
    or (os.environ.get("PINELAB_TEST_PUBKEY_OVERRIDE")
        if not getattr(sys, "frozen", False) else None)
) if pinelab_build.ALLOW_TEST_KEY else None


class CorruptJournalError(Exception):
    """state.json exists but could not be parsed as a JSON object. Must
    never be treated the same as "no journal at all" - see read_state()."""


class ActivationUnsafeError(Exception):
    """A candidate was terminated but its Job Object never confirmed zero
    ActiveProcesses (or its ports never freed) within the deadline. The
    caller must go straight to the recovery screen - NEVER launch a
    fallback concurrently with whatever the dead candidate may still be
    doing to the database/ports."""


def install_dir():
    override = os.environ.get("PINELAB_HOME")
    if override:
        return override
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "PineLab")


def app_dir(home=None):
    return os.path.join(home or install_dir(), "app")


def staging_dir(home, release_no):
    """Keyed by `release_no` (a plain non-negative int) ONLY, never by any
    client-controlled string, so this path can never be escaped regardless
    of what a manifest's `version` field says (finding 1)."""
    return os.path.join(app_dir(home), "staging", str(int(release_no)))


def versioned_exe_path(home, release_no):
    """A1: keyed by `release_no`, never by `version` - release numbers are
    the plan's unique key (R1.1/R2.9), version STRINGS are not: nothing
    stops two different releases from sharing one version string, and a
    version-keyed path let a higher release's verified bytes overwrite the
    file backing the currently-active or last_good candidate before its own
    activation was even journaled (round-3 finding 1)."""
    return os.path.join(app_dir(home), "%s-r%s.exe" % (PRODUCT, int(release_no)))


def stage0_exe_path(home):
    return os.path.join(app_dir(home), "%s.exe" % PRODUCT)


def _state_path(home):
    return os.path.join(app_dir(home), STATE_FILENAME)


LOG_MAX_BYTES = 1024 * 1024


def _log_path(home, name):
    d = os.path.join(home or install_dir(), "logs")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name)
    try:
        if os.path.getsize(path) > LOG_MAX_BYTES:
            os.replace(path, path + ".1")
    except OSError:
        pass
    return path


def append_log(home, name, line):
    """Never raises - a log write must never break the thing being logged."""
    try:
        with open(_log_path(home, name), "a", encoding="utf-8") as f:
            f.write(line.rstrip("\r\n") + "\n")
            f.flush()
    except Exception:
        pass


def _redactor():
    try:
        from pinelab_activity import redact
        return redact
    except Exception:
        return lambda _s: "[line withheld: redactor unavailable]"


class _Tee(object):
    """stdout -> console AND <home>/logs/supervisor.log, flushed on every
    write, so the log survives a hard kill (the r3->r4 evidence run lost all
    supervisor output to block buffering). The file copy is redacted."""

    def __init__(self, stream, home):
        self.stream = stream
        self.redact = _redactor()
        self.file = open(_log_path(home, "supervisor.log"), "a", encoding="utf-8")

    def write(self, s):
        for target, text in ((self.stream, s), (self.file, self.redact(s))):
            try:
                target.write(text)
                target.flush()
            except Exception:
                pass
        return len(s)

    def flush(self):
        for target in (self.stream, self.file):
            try:
                target.flush()
            except Exception:
                pass

    def __getattr__(self, name):
        return getattr(self.stream, name)


def _pump_child_output(home, pipe):
    redact = _redactor()
    try:
        for raw in iter(pipe.readline, b""):
            append_log(home, "app.log", redact(raw.decode("utf-8", "replace")))
    except Exception:
        pass


def canonical_manifest_bytes(manifest):
    """Deterministic bytes signed/verified. Any extra key (e.g. a future
    'signature' field someone appends to the same dict) is excluded so
    signing is idempotent over the manifest's own fields only. This is also
    the EXACT byte layout tools/release.py writes as manifest.json, so a
    client that verifies the raw downloaded bytes (verify_manifest_bytes)
    and a caller re-deriving them from a parsed dict (verify_manifest) are
    checking the same signature over the same bytes."""
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")


_ED25519_P = 2 ** 255 - 19
_ED25519_D = -121665 * pow(121666, _ED25519_P - 2, _ED25519_P) % _ED25519_P
_ED25519_IDENTITY = (0, 1)


def _ed25519_point_add(P, Q):
    x1, y1 = P
    x2, y2 = Q
    inv = lambda v: pow(v, _ED25519_P - 2, _ED25519_P)
    x3 = (x1 * y2 + x2 * y1) * inv(1 + _ED25519_D * x1 * x2 * y1 * y2) % _ED25519_P
    y3 = (y1 * y2 + x1 * x2) * inv(1 - _ED25519_D * x1 * x2 * y1 * y2) % _ED25519_P
    return (x3, y3)


def _ed25519_point_mul(s, P):
    Q = _ED25519_IDENTITY
    while s > 0:
        if s & 1:
            Q = _ed25519_point_add(Q, P)
        P = _ed25519_point_add(P, P)
        s >>= 1
    return Q


def _ed25519_decode_point(key_bytes):
    """Decode a 32-byte RFC 8032 compressed point, or None if the bytes do
    not decode to a point on the curve at all."""
    if len(key_bytes) != 32:
        return None
    y = int.from_bytes(key_bytes, "little") & ((1 << 255) - 1)
    sign = (key_bytes[31] >> 7) & 1
    if y >= _ED25519_P:
        return None
    x2 = (y * y - 1) * pow(_ED25519_D * y * y + 1, _ED25519_P - 2, _ED25519_P) % _ED25519_P
    if x2 == 0:
        if sign:
            return None
        x = 0
    else:
        x = pow(x2, (_ED25519_P + 3) // 8, _ED25519_P)
        if (x * x - x2) % _ED25519_P != 0:
            x = x * pow(2, (_ED25519_P - 1) // 4, _ED25519_P) % _ED25519_P
        if (x * x - x2) % _ED25519_P != 0:
            return None
        if (x % 2) != sign:
            x = _ED25519_P - x
    return (x, y)


def pubkey_hex_is_degenerate(key_hex):
    """H1 (security audit 2026-10-08): True if `key_hex` is the all-zero
    key, an invalid encoding, or ANY of the curve's 8 small-order (torsion)
    points - the family the all-zero key belongs to (order 4). A point P is
    in that 8-element subgroup iff 8*P is the identity; the main signing
    subgroup has prime order L (not dividing 8), so a real signing key
    never trips this. This is a decode-and-classify check only - it never
    replaces or re-implements signature verification itself, which still
    goes through `cryptography`'s own Ed25519PublicKey.verify()."""
    try:
        key_bytes = bytes.fromhex(key_hex)
    except (TypeError, ValueError):
        return True
    point = _ed25519_decode_point(key_bytes)
    if point is None:
        return True
    return _ed25519_point_mul(8, point) == _ED25519_IDENTITY


def verify_manifest_bytes(manifest_bytes, signature_bytes, pubkeys=None):
    """True only if `signature_bytes` (raw ed25519 signature bytes) verifies
    over the EXACT `manifest_bytes` given, by the compiled-in key for the
    parsed manifest's channel. Fails CLOSED: unparseable JSON, unknown
    channel, no compiled key for it, a degenerate/small-order key (H1), or
    a malformed signature all return False rather than raising past the
    caller. This is the one place the actual crypto check happens -
    verify_manifest() below is a thin compatibility wrapper over this."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature

    try:
        manifest = json.loads(manifest_bytes)
    except Exception:
        return False
    if not isinstance(manifest, dict):
        return False
    channel = manifest.get("channel")
    if pubkeys is None:


        if channel != pinelab_build.CHANNEL:
            return False
        pubkeys = {"prod": PROD_PUBKEY_HEX, "test": TEST_PUBKEY_HEX}
    key_hex = pubkeys.get(channel)
    if not key_hex or len(key_hex) != 64:
        return False
    if pubkey_hex_is_degenerate(key_hex):


        return False
    try:
        pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key_hex))
        pub.verify(bytes(signature_bytes), bytes(manifest_bytes))
    except (InvalidSignature, ValueError, TypeError):
        return False
    return True


def verify_manifest(manifest, signature_hex, pubkeys=None):
    """Back-compat form for callers that already hold a parsed manifest
    dict and a hex signature (tools/release.py's own publish self-check,
    and the manifest test suite). Re-derives canonical bytes from the dict
    and delegates the actual verification to verify_manifest_bytes() -
    never a second copy of the crypto check."""
    try:
        signature_bytes = bytes.fromhex(signature_hex)
    except (TypeError, ValueError):
        return False
    return verify_manifest_bytes(canonical_manifest_bytes(manifest), signature_bytes, pubkeys)


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _schema_compat_ok(manifest, home=None):
    """Schema-compatibility gate (R binding #4): fails CLOSED, always. A
    manifest with a missing or malformed min_schema/max_schema is rejected
    outright - never treated as "compatible" for lack of information.
    pinelab_runtime.current_schema_version(home) is owned by the RUN MODE
    builder and does not exist in this tree yet; until it lands, calling it
    raises AttributeError, which every caller here treats as a rejection
    (promote_staged's per-release try/except, and
    _candidate_manifest_still_valid's own try/except) - "missing accessor"
    fails closed exactly like "incompatible version" would, never open.
    Tests stub pinelab_runtime.current_schema_version directly (see
    tools/pinelab_update_test.py) rather than this function special-casing
    its absence."""
    lo, hi = manifest.get("min_schema"), manifest.get("max_schema")
    if not isinstance(lo, int) or isinstance(lo, bool) or \
       not isinstance(hi, int) or isinstance(hi, bool) or lo < 0 or lo > hi:
        return False
    import pinelab_runtime
    try:
        current = pinelab_runtime.current_schema_version(pathlib.Path(home or install_dir()))
    except Exception:
        return False                      
    return lo <= current <= hi


def _abort_if(name):
    """Test-only crash injection. PINELAB_ABORT_AT is never set in
    production; when it names this step the process hard-exits right here,
    simulating 'supervisor killed after pointer write' etc. (R2.9 gate)."""
    if os.environ.get("PINELAB_ABORT_AT") == name:
        sys.stdout.flush()
        os._exit(9)


def _journal_shape_ok(data):
    """A3: EVERY required field must already be present with the right
    type - never silently defaulted in when the file exists. `active`,
    `last_good` and `pending` are each either a dict (a candidate record)
    or exactly `None` - nothing else. `max_accepted_release` is an int
    >= 0. `rejected` is a list. Anything that does not match this shape is
    corrupt, full stop - this is the only gate that decides "existing
    journal, trust it" vs "recovery screen"; a journal missing the replay
    floor, or shaped any other way, must never reach that decision by
    falling back to a default (round-3 finding 3)."""
    for key in ("active", "last_good", "pending"):
        if key not in data:
            return False
        if data[key] is not None and not isinstance(data[key], dict):
            return False
    if "max_accepted_release" not in data:
        return False
    mar = data["max_accepted_release"]
    if not isinstance(mar, int) or isinstance(mar, bool) or mar < 0:
        return False
    if "rejected" not in data or not isinstance(data["rejected"], list):
        return False


    if data.get("previous_good") is not None and not isinstance(data["previous_good"], dict):
        return False
    return True


def read_state(home):
    """FileNotFoundError (no journal at all - a genuinely fresh install) and
    "a journal file exists but is unusable" are deliberately NOT the same
    case (finding 2/5): only the first is safe to bootstrap from the
    running exe. The second must raise so the caller shows a recovery
    screen instead of silently re-bootstrapping over whatever happens to
    already be on disk. A3: the absent-file case is the ONLY bootstrap
    path - any file that exists must pass _journal_shape_ok() in full, or
    it is corrupt; there is no partial-defaulting of individual fields."""
    path = _state_path(home)
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except FileNotFoundError:
        return {"active": None, "last_good": None, "previous_good": None, "pending": None,
                "max_accepted_release": 0, "rejected": []}

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CorruptJournalError("state.json is corrupt: %s" % exc) from exc
    if not isinstance(data, dict):
        raise CorruptJournalError("state.json does not contain a JSON object")
    if not _journal_shape_ok(data):
        raise CorruptJournalError(
            "state.json exists but does not have the required shape (active/last_good/"
            "pending each dict-or-null, max_accepted_release int>=0, rejected list) - "
            "not a genuinely fresh install")
    return data


def write_state_atomic(home, state):
    """os.replace + fsync (R2.3). A crash mid-write of the tmp file never
    corrupts the live state.json: os.replace only runs after the tmp file is
    fully flushed and fsynced."""
    ad = app_dir(home)
    os.makedirs(ad, exist_ok=True)
    path = _state_path(home)
    tmp = path + ".tmp-%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    _abort_if("mid_write_tmp")
    os.replace(tmp, path)


def _is_rejected(state, release_no, manifest_sha256):
    return any(r[0] == release_no and r[1] == manifest_sha256 for r in state["rejected"])


def _append_rejected(state, candidate):
    if not _is_rejected(state, candidate["release_no"], candidate["manifest_sha256"]):
        state["rejected"].append([candidate["release_no"], candidate["manifest_sha256"]])


def recover_interrupted(state):
    """A pending stuck in 'activating' with no commit on disk means the
    previous run was killed between the activating-write and the health
    commit: treat it as failed (R2.3). Mutates state in place."""
    pending = state.get("pending")
    if pending and pending.get("state") == "activating":
        _append_rejected(state, pending)
        state["pending"] = None
        return True
    return False


def mark_pending(home, candidate, predecessor=None):
    """The ONLY path that journals a pending release. Called exclusively by
    promote_staged() below, after its own full re-verification - never by
    the updater directly (single-writer, finding 4). Refuses a replay
    (release_no at or below the floor, or a previously-rejected release)
    before it is ever given a chance to run (R2.9, defense in depth #1 -
    run() re-checks this again at promotion time)."""
    state = read_state(home)
    if candidate["release_no"] <= state.get("max_accepted_release", 0):
        raise ValueError("release_no %s <= max_accepted_release %s (replay refused)" %
                          (candidate["release_no"], state.get("max_accepted_release")))
    if _is_rejected(state, candidate["release_no"], candidate["manifest_sha256"]):
        raise ValueError("release %s/%s was already rejected, not retried" %
                          (candidate["release_no"], candidate["manifest_sha256"]))
    rec = dict(candidate)
    rec["state"] = "staged"
    rec["predecessor"] = predecessor
    state["pending"] = rec
    write_state_atomic(home, state)
    return state


def _candidate_record(version, release_no, manifest_sha256, channel, arch,
                       manifest_b64=None, sig_b64=None, exe_size=None):
    rec = {"version": version, "release_no": release_no, "manifest_sha256": manifest_sha256,
           "channel": channel, "arch": arch}
    if manifest_b64 is not None:
        rec["manifest_b64"] = manifest_b64
    if sig_b64 is not None:
        rec["sig_b64"] = sig_b64
    if exe_size is not None:
        rec["exe_size"] = exe_size
    return rec


def _commit_candidate(home, state, candidate):
    """R binding #2: builds a PROPOSED state, durably writes IT first, and
    only mutates the caller's `state` dict after that write has actually
    succeeded. If write_state_atomic() raises, `state` - and therefore
    active/last_good/max_accepted_release - is completely untouched: a
    failed journal write can never make the predecessor unreachable
    (finding 2). The exception still propagates, so the health handler's
    on_commit() never tells the child {"commit": true} for a write that
    didn't happen."""
    clean = {k: v for k, v in candidate.items() if k not in ("state", "predecessor")}
    proposed = dict(state)
    proposed["active"] = clean
    proposed["last_good"] = clean


    prev = state.get("last_good")
    if not prev or prev.get("release_no") == clean["release_no"] or \
       _is_rejected(state, prev["release_no"], prev["manifest_sha256"]):
        prev = state.get("previous_good")
    if prev and (prev.get("release_no") == clean["release_no"] or
                 _is_rejected(state, prev["release_no"], prev["manifest_sha256"])):
        prev = None
    proposed["previous_good"] = prev
    proposed["pending"] = None
    proposed["max_accepted_release"] = max(state.get("max_accepted_release", 0), clean["release_no"])
    proposed["rejected"] = list(state.get("rejected", []))
    write_state_atomic(home, proposed)
    state["active"] = proposed["active"]
    state["last_good"] = proposed["last_good"]
    state["previous_good"] = proposed["previous_good"]
    state["pending"] = proposed["pending"]
    state["max_accepted_release"] = proposed["max_accepted_release"]
    state["rejected"] = proposed["rejected"]


def _fail_candidate(home, state, candidate):
    """Same propose-write-adopt order as _commit_candidate, applied to the
    (lower-stakes, but no reason to treat differently) rejection path."""
    proposed = dict(state)
    proposed["rejected"] = list(state.get("rejected", []))
    if not _is_rejected(proposed, candidate["release_no"], candidate["manifest_sha256"]):
        proposed["rejected"].append([candidate["release_no"], candidate["manifest_sha256"]])
    pending = proposed.get("pending")
    if pending and pending.get("release_no") == candidate.get("release_no") and \
       pending.get("manifest_sha256") == candidate.get("manifest_sha256"):
        proposed["pending"] = None
    else:
        proposed["pending"] = pending
    write_state_atomic(home, proposed)
    state["rejected"] = proposed["rejected"]
    state["pending"] = proposed["pending"]


def _list_staged_dirs(home):
    staging_root = os.path.join(app_dir(home), "staging")
    if not os.path.isdir(staging_root):
        return []
    out = []
    for name in os.listdir(staging_root):
        if not name.isdigit():
            continue
        p = os.path.join(staging_root, name, "staged.json")
        if os.path.isfile(p):
            out.append((int(name), p))
    return out


def _verify_staged_release(home, state, release_no, sdir, staged, expected_channel, expected_arch):
    """Full re-verification of one staged release, ENTIRELY WITHIN THE
    STAGING DIRECTORY - nothing is moved into app/ here (finding 1/7: parse
    + authenticate the signed manifest FIRST, derive every path from the
    VALIDATED release_no/version, verify the exe bytes while still in
    staging; only a caller that sees this function return successfully may
    ever move anything). Raises ValueError naming exactly what failed; the
    caller discards the whole staging dir on any failure, so rejected bytes
    never reach app\\. Returns (candidate, staged_exe_path, size) - the
    candidate includes manifest_b64/sig_b64/exe_size so every future launch
    of it (including a much-later fallback launch) can re-verify the full
    signed manifest again and bind it to the exact file being run, not just
    trust an exe hash copied once at promotion time (finding 3)."""
    try:
        manifest_bytes = base64.b64decode(staged["manifest_b64"])
        sig_bytes = base64.b64decode(staged["sig_b64"])
    except Exception as exc:
        raise ValueError("staged.json is corrupt: %s" % exc)
    if not verify_manifest_bytes(manifest_bytes, sig_bytes):
        raise ValueError("bad or missing signature")
    try:
        manifest = json.loads(manifest_bytes)
    except Exception as exc:
        raise ValueError("manifest is not valid JSON: %s" % exc)
    if manifest.get("product") != PRODUCT:
        raise ValueError("wrong product")
    if manifest.get("channel") != expected_channel:
        raise ValueError("wrong channel")
    if manifest.get("arch") != expected_arch:
        raise ValueError("wrong arch")
    if manifest.get("release_no") != release_no:
        raise ValueError("release_no mismatch between staging directory and signed manifest")
    version = manifest.get("version")
    if not isinstance(version, str) or not _VERSION_RE.match(version):
        raise ValueError("invalid version field in signed manifest")
    if staged.get("version") != version:
        raise ValueError("staged.json version disagrees with the signed manifest")
    if release_no <= state.get("max_accepted_release", 0):
        raise ValueError("release_no %s <= max_accepted_release %s (replay refused)" %
                          (release_no, state.get("max_accepted_release")))
    if _is_rejected(state, release_no, manifest.get("exe_sha256")):
        raise ValueError("release already rejected, not retried")
    if not _schema_compat_ok(manifest, home):
        raise ValueError("schema %s-%s incompatible with the running database" %
                          (manifest.get("min_schema"), manifest.get("max_schema")))


    staged_exe = os.path.join(sdir, "%s-%s.exe" % (PRODUCT, version))
    if not os.path.exists(staged_exe):
        raise ValueError("staged exe missing on disk at %s" % staged_exe)
    size = os.path.getsize(staged_exe)
    if size != manifest.get("exe_size"):
        raise ValueError("size mismatch (%s != %s)" % (size, manifest.get("exe_size")))
    digest = _sha256_file(staged_exe)
    if digest != manifest.get("exe_sha256"):
        raise ValueError("sha256 mismatch - tampered exe")

    candidate = _candidate_record(version, release_no, digest, manifest.get("channel"),
                                   manifest.get("arch"), manifest_b64=staged["manifest_b64"],
                                   sig_b64=staged["sig_b64"], exe_size=size)
    return candidate, staged_exe, size


def _in_use_release_nos(state):
    """release_no values the journal currently depends on for a successful
    launch or a rollback - active, last_good, pending (A1: "never overwrite
    a file referenced by active/last_good/pending"). With release_no-keyed
    paths (A1) two DIFFERENT releases can never collide on one path by
    construction - this is the defense-in-depth backstop for the residual
    case of a corrupt re-promotion attempt under a release_no that is
    already in use."""
    nos = set()
    for key in ("active", "last_good", "previous_good", "pending"):
        rec = state.get(key)
        if rec and rec.get("release_no") is not None:
            nos.add(rec["release_no"])
    return nos


_VERSIONED_EXE_RE = re.compile(r"^%s-r(\d+)\.exe$" % PRODUCT)


def _prune_old_exes(home, state):
    """After a commit: delete app/PineLab-r<N>.exe for every release the
    journal no longer references (active/last_good/previous_good/pending) -
    the fallback's exe is never deleted while it is the fallback. Stage-0
    (app/PineLab.exe) never matches the pattern. Best effort, never raises."""
    keep = _in_use_release_nos(state)
    try:
        names = os.listdir(app_dir(home))
    except OSError:
        return
    for name in names:
        m = _VERSIONED_EXE_RE.match(name)
        if m and int(m.group(1)) not in keep:
            try:
                os.remove(os.path.join(app_dir(home), name))
                print("[supervisor] pruned old release exe %s" % name)
            except OSError as exc:
                print("[supervisor] could not prune %s: %s" % (name, exc))


def _install_verified_exe(home, state, release_no, staged_exe, expected_sha256):
    """Moves an ALREADY FULLY VERIFIED staged exe into its final app/
    destination, atomically, and never before verification (finding 1/7).
    An existing file at that destination is left alone only if its bytes
    already equal the verified hash. If it differs AND this release_no is
    currently referenced by active/last_good/pending, the move is REFUSED
    (A1) rather than destroying a file the journal still depends on;
    otherwise (an orphaned leftover under a release_no nothing references
    any more) it is replaced atomically - a previously-rejected or corrupt
    file sitting at that exact path can no longer permanently block a good
    release (finding 7's "rejected staging poisons the destination
    forever")."""
    dest = versioned_exe_path(home, release_no)
    os.makedirs(app_dir(home), exist_ok=True)
    if os.path.exists(dest):
        if _sha256_file(dest) == expected_sha256:
            return dest
        if release_no in _in_use_release_nos(state):
            raise ValueError(
                "refusing to overwrite %s - release_no %s is referenced by active/last_good/"
                "pending and its on-disk bytes do not match the verified hash" % (dest, release_no))
    os.replace(staged_exe, dest)
    return dest


def promote_staged(home, state, channel=None, arch=None):
    """Scans app/staging/<release_no>/, fully re-verifies every staged
    release found WITHOUT touching app/ (see _verify_staged_release), moves
    only the ones that passed every check, and journals the HIGHEST valid
    one as pending via mark_pending() (which re-checks the replay floor
    itself). Invalid or stale entries are logged and their staging dir
    removed so they are never retried. `state` is read-only here - every
    write goes through mark_pending()'s own fresh read+write.

    channel/arch default to this BUILD's own compiled constants
    (pinelab_build.CHANNEL), never an environment variable (finding 6) - a
    packaged exe's promotion target cannot be redirected by anything set in
    its process environment."""
    channel = channel or pinelab_build.CHANNEL
    arch = arch or os.environ.get("PINELAB_ARCH", "win_amd64")
    best = None
    for release_no, staged_path in sorted(_list_staged_dirs(home)):
        sdir = os.path.dirname(staged_path)
        try:
            with open(staged_path, "r", encoding="utf-8") as f:
                staged = json.load(f)
            candidate, staged_exe, _size = _verify_staged_release(
                home, state, release_no, sdir, staged, channel, arch)
            _install_verified_exe(home, state, release_no, staged_exe,
                                   candidate["manifest_sha256"])
        except Exception as exc:
            print("[supervisor] staged release %s rejected: %s" % (release_no, exc))
            shutil.rmtree(sdir, ignore_errors=True)
            continue
        if best is None or release_no > best[0]:
            best = (release_no, candidate, sdir)

    if best is None:
        return
    release_no, candidate, sdir = best
    try:
        mark_pending(home, candidate, predecessor=state.get("active"))
    except ValueError as exc:
        print("[supervisor] staged release %s not promoted: %s" % (release_no, exc))
    shutil.rmtree(sdir, ignore_errors=True)


def _bootstrap_still_valid(candidate, stage0_exe):
    """A2: the unsigned-bootstrap exception is accepted ONLY if the
    candidate's bytes equal STAGE-0's OWN currently-running bytes (sha256
    of `stage0_exe` - the running exe in production, or the test-supplied
    `source_exe` under test) AND its release_no/channel equal THIS BUILD's
    compiled pinelab_build constants. The journal's `bootstrap: True` flag
    by itself grants nothing any more (round-3 finding 2): a modified
    journal record cannot select a different executable, or a different
    release_no/channel, just by also setting that flag - every one of
    these three independent facts must hold."""
    if candidate.get("release_no") != pinelab_build.RELEASE_NO:
        return False
    if candidate.get("channel") != pinelab_build.CHANNEL:
        return False
    if not stage0_exe or not os.path.exists(stage0_exe):
        return False
    try:
        digest = _sha256_file(stage0_exe)
    except OSError:
        return False
    return candidate.get("manifest_sha256") == digest


def _candidate_manifest_still_valid(candidate, home=None, stage0_exe=None):
    """Re-verifies the FULL signed manifest before every single launch
    attempt, including a fallback to last_good, and binds it to the EXACT
    executable this candidate will launch - not just the journal's own
    copy of version/hash (finding 3). Only a candidate explicitly flagged
    `bootstrap: True` may skip signature verification, and even then only
    if it also passes _bootstrap_still_valid() above (A2) - any OTHER
    candidate missing manifest_b64/sig_b64 is a REJECTION, never a free
    pass (previously any candidate lacking signed metadata was accepted,
    which a tampered journal entry could exploit)."""
    manifest_b64 = candidate.get("manifest_b64")
    sig_b64 = candidate.get("sig_b64")
    if not manifest_b64 or not sig_b64:
        if not candidate.get("bootstrap"):
            return False
        return _bootstrap_still_valid(candidate, stage0_exe)
    try:
        manifest_bytes = base64.b64decode(manifest_b64)
        sig_bytes = base64.b64decode(sig_b64)
        manifest = json.loads(manifest_bytes)
    except Exception:
        return False
    if not verify_manifest_bytes(manifest_bytes, sig_bytes):
        return False
    if manifest.get("product") != PRODUCT:
        return False
    if manifest.get("channel") != candidate.get("channel"):
        return False
    if manifest.get("arch") != candidate.get("arch"):
        return False
    if manifest.get("release_no") != candidate.get("release_no"):
        return False


    if manifest.get("version") != candidate.get("version"):
        return False
    if manifest.get("exe_sha256") != candidate.get("manifest_sha256"):
        return False
    if manifest.get("exe_size") != candidate.get("exe_size"):
        return False
    try:
        return _schema_compat_ok(manifest, home)
    except Exception:
        return False


def _run_onboarding(home):
    try:
        import pinelab_onboarding
    except ImportError:
        print("[supervisor] cannot start: onboarding module missing")
        return False
    try:
        import pathlib
        ok = bool(pinelab_onboarding.ensure(pathlib.Path(home)))
    except Exception as exc:
        print("[supervisor] cannot start: onboarding failed: %s" % exc)
        return False
    if not ok:
        print("[supervisor] cannot start: onboarding declined")
    return ok


if os.name == "nt":
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")
    _k32.CreateMutexW.restype = wintypes.HANDLE
    _k32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    _k32.SetInformationJobObject.restype = wintypes.BOOL
    _k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int,
                                              wintypes.LPVOID, wintypes.DWORD)
    _k32.QueryInformationJobObject.restype = wintypes.BOOL
    _k32.QueryInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID,
                                                wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    _k32.AssignProcessToJobObject.restype = wintypes.BOOL
    _k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _k32.TerminateJobObject.restype = wintypes.BOOL
    _k32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _ntdll.NtResumeProcess.restype = ctypes.c_long
    _ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)

    _JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1

    class _BasicAccounting(ctypes.Structure):
        _fields_ = [("TotalUserTime", ctypes.c_int64),
                    ("TotalKernelTime", ctypes.c_int64),
                    ("ThisPeriodTotalUserTime", ctypes.c_int64),
                    ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                    ("TotalPageFaultCount", wintypes.DWORD),
                    ("TotalProcesses", wintypes.DWORD),
                    ("ActiveProcesses", wintypes.DWORD),
                    ("TotalTerminatedProcesses", wintypes.DWORD)]


def _active_process_count(job):
    """None = could not be determined (treated as "still active" by the
    caller, never as "empty"). Windows-only; POSIX has no Job Object."""
    if os.name != "nt" or not job:
        return None
    info = _BasicAccounting()
    needed = wintypes.DWORD(0)
    ok = _k32.QueryInformationJobObject(
        job, _JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION, ctypes.byref(info),
        ctypes.sizeof(info), ctypes.byref(needed))
    if not ok:
        return None
    return info.ActiveProcesses


def _wait_job_empty(job, timeout_s=15.0):
    """Polls QueryInformationJobObject(JobObjectBasicAccountingInformation)
    until ActiveProcesses == 0, or `timeout_s` elapses (finding 11). POSIX
    has no equivalent API; terminate_and_wait()'s os.killpg + proc.wait()
    is the whole story there, so this returns True immediately."""
    if os.name != "nt" or not job:
        return True
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        count = _active_process_count(job)
        if count == 0:
            return True
        time.sleep(0.1)
    return _active_process_count(job) == 0


def _default_mutex_name(home):
    return "PineLab-Supervisor-" + hashlib.sha256(os.path.abspath(home).encode()).hexdigest()[:24]


if os.name == "nt":
    _ERROR_ALREADY_EXISTS = 183

    def _acquire_single_instance(name):
        ctypes.set_last_error(0)
        handle = _k32.CreateMutexW(None, True, name)
        err = ctypes.get_last_error()
        if not handle:
            raise ctypes.WinError(err)
        if err == _ERROR_ALREADY_EXISTS:
            _k32.CloseHandle(handle)
            return None
        return handle

    def _release_single_instance(handle):
        if handle:
            _k32.CloseHandle(handle)
else:
    import fcntl

    def _acquire_single_instance(name):
        path = os.path.join(tempfile.gettempdir(), name + ".lock")
        fh = open(path, "w")
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return None
        return fh

    def _release_single_instance(fh):
        if fh:
            fh.close()


if os.name == "nt":

    class _BasicLimit(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class _ExtendedLimit(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _BasicLimit),
                    ("IoInfo", _IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    _JOB_EXTENDED_LIMIT_INFO = 9
    _JOB_KILL_ON_CLOSE = 0x2000
    _CREATE_SUSPENDED = 0x4
    _PROC_ACCESS = 0x0001 | 0x0100 | 0x0800  

    def _new_job_for(pid):
        """Kill-on-close Job Object holding `pid`, spawned SUSPENDED so it
        has no descendants yet, then resumed. Raises OSError on any failure
        (caller must then kill the suspended process itself)."""
        job = _k32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        hproc = None
        try:
            info = _ExtendedLimit()
            info.BasicLimitInformation.LimitFlags = _JOB_KILL_ON_CLOSE
            if not _k32.SetInformationJobObject(job, _JOB_EXTENDED_LIMIT_INFO,
                                                 ctypes.byref(info), ctypes.sizeof(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            hproc = _k32.OpenProcess(_PROC_ACCESS, False, pid)
            if not hproc:
                raise ctypes.WinError(ctypes.get_last_error())
            if not _k32.AssignProcessToJobObject(job, hproc):
                raise ctypes.WinError(ctypes.get_last_error())
            if _ntdll.NtResumeProcess(hproc) < 0:
                raise OSError("NtResumeProcess failed")
            return job
        except BaseException:
            _k32.CloseHandle(job)  
            raise
        finally:
            if hproc:
                _k32.CloseHandle(hproc)


def _launch_argv(exe_path, run_args):
    """PINELAB_TEST_LAUNCH_PREFIX lets tests launch a fake `.py` child via
    the current interpreter instead of a real frozen exe. Never set in
    production; absent, argv[0] is the exe itself."""
    prefix = os.environ.get("PINELAB_TEST_LAUNCH_PREFIX")
    base = [prefix, exe_path] if prefix else [exe_path]
    return base + run_args


class _Job(object):
    """One supervised child and every process it spawns, inside a
    kill-on-close Job Object (Windows) / its own session (POSIX)."""

    def __init__(self, argv, home=None):
        self.job = None


        out = subprocess.PIPE if home else subprocess.DEVNULL
        err = subprocess.STDOUT if home else subprocess.DEVNULL
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        if os.name == "nt":
            flags = (subprocess.CREATE_NEW_PROCESS_GROUP
                     | getattr(subprocess, "CREATE_NO_WINDOW", 0) | _CREATE_SUSPENDED)
            self.proc = subprocess.Popen(argv, creationflags=flags, env=env,
                                          stdin=subprocess.DEVNULL, stdout=out, stderr=err)
            try:
                self.job = _new_job_for(self.proc.pid)
            except BaseException:
                try:
                    self.proc.kill()
                    self.proc.wait(timeout=5)
                except Exception:
                    pass
                raise
        else:
            self.proc = subprocess.Popen(argv, start_new_session=True, env=env,
                                          stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        if home:
            import threading
            threading.Thread(target=_pump_child_output, args=(home, self.proc.stdout),
                             name="pinelab-app-log", daemon=True).start()

    def poll(self):
        return self.proc.poll()

    def terminate_and_wait(self, timeout=15):
        if os.name == "nt" and self.job:
            try:
                _k32.TerminateJobObject(self.job, 1)
            except Exception:
                pass
        else:
            import signal
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, AttributeError):
                pass
        try:
            self.proc.kill()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=timeout)
        except Exception:
            pass

    def close(self):
        try:
            self.terminate_and_wait()
        finally:
            if os.name == "nt" and self.job:
                try:
                    _k32.CloseHandle(self.job)
                finally:
                    self.job = None


def _free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _wait_ports_free(ports, timeout_s=5.0):
    """Best-effort: polls until nothing accepts a connection on `ports`.
    Returns True only if every port was confirmed free within the deadline -
    the caller (finding 11) must be able to tell "freed" from "gave up"."""
    deadline = time.monotonic() + timeout_s
    all_free = True
    for port in ports:
        freed = False
        while time.monotonic() < deadline:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.2)
            try:
                s.connect(("127.0.0.1", port))
            except (ConnectionRefusedError, socket.timeout, OSError):
                s.close()
                freed = True
                break
            else:
                s.close()
                time.sleep(0.1)
        if not freed:
            print("[supervisor] port %d still answering after %.0fs" % (port, timeout_s))
            all_free = False
    return all_free


class _HealthState(object):
    def __init__(self, nonce, manifest_sha256):
        self.nonce = nonce
        self.manifest_sha256 = manifest_sha256
        self.committed = False


class _HealthHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        if self.path != "/health":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", 0) or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            self.send_response(400)
            self.end_headers()
            return
        st = self.server.health_state
        ok = (isinstance(body, dict)
              and body.get("nonce") == st.nonce
              and body.get("manifest_sha256") == st.manifest_sha256)
        status = 403
        if ok and not st.committed:


            try:
                self.server.on_commit()
                st.committed = True
                status = 200
            except Exception as exc:
                print("[supervisor] commit journal write failed, refusing receipt: %s" % exc)
                status = 500
        elif ok and st.committed:
            status = 200
        payload = json.dumps({"commit": bool(st.committed and ok)}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def wait_for_health(port, nonce, manifest_sha256, job, timeout_s, on_commit):
    """Blocks until a matching health receipt arrives AND `on_commit()` has
    durably persisted it, the child exits, or `timeout_s` elapses. Returns
    True only once the journal write is already on disk. A mismatched
    receipt (stale listener, wrong nonce) never counts as a commit and
    never aborts early."""
    state = _HealthState(nonce, manifest_sha256)
    srv = http.server.HTTPServer(("127.0.0.1", port), _HealthHandler)
    srv.health_state = state
    srv.on_commit = on_commit
    srv.timeout = 1.0
    deadline = time.monotonic() + timeout_s
    try:
        while time.monotonic() < deadline:
            if job.poll() is not None:
                return False
            srv.handle_request()
            if state.committed:
                return True
        return False
    finally:
        srv.server_close()


def _running_exe_path():
    if getattr(sys, "frozen", False):
        return sys.executable
    return os.path.abspath(sys.argv[0])


def _copy_unless_same_file(src, dest):
    """A4: skips the copy when `src` and `dest` already name the SAME FILE
    (os.path.samefile - device+inode, not just an equal path string).
    Restarting stage-0 through its own Start-menu shortcut after an
    install was interrupted AFTER that shortcut (and app/PineLab.exe) were
    created but BEFORE the journal was ever written makes this literally
    true: the shortcut launches app/PineLab.exe, whose own
    _running_exe_path() then resolves to that SAME app/PineLab.exe, and
    first_run_install() is reached again with source_exe == dest.
    shutil.copy2() would raise SameFileError in that case, which must
    never escape bootstrap (round-3 finding 4). This changes nothing about
    REJECTING genuinely different pre-existing bytes (finding 5) - a
    planted file at this path is never the same file as `src` by inode,
    so the copy still runs and still overwrites it. Verification (the
    caller's own hash/size checks, run after this returns) still applies
    either way."""
    if os.path.exists(dest):
        try:
            if os.path.samefile(src, dest):
                return
        except OSError:
            pass
    shutil.copy2(src, dest)


def first_run_install(home, source_exe, version, release_no):
    """Only ever called for a genuinely fresh install (run()'s bootstrap
    branch, reached exclusively when read_state() found NO journal file at
    all). Always copies from `source_exe` unless it is already literally
    the destination file (A4) - it must never trust DIFFERENT bytes that
    happen to already sit at this exact versioned path (finding 5): on a
    truly fresh install there is no prior release to preserve, and a
    leftover or planted file there is not an authority over what this
    process is about to bootstrap-trust. Destination is keyed by
    `release_no`, never `version` (A1)."""
    ad = app_dir(home)
    os.makedirs(ad, exist_ok=True)
    versioned = versioned_exe_path(home, release_no)
    _copy_unless_same_file(source_exe, versioned)
    stage0 = stage0_exe_path(home)
    _copy_unless_same_file(source_exe, stage0)
    if not os.environ.get("PINELAB_HOME") or os.environ.get("PINELAB_FORCE_SHORTCUTS"):
        _create_shortcuts_best_effort(stage0)
    return versioned


def _create_shortcuts_best_effort(target):
    """Start-menu + desktop shortcuts to the stage-0 launcher. Best-effort:
    a shortcut failure must never block the app from starting. Skipped by
    default whenever PINELAB_HOME is set (test/dev mode) so automated runs
    never touch a real Desktop."""
    try:
        ps = (
            "$s=(New-Object -COM WScript.Shell);"
            "foreach($d in @([Environment]::GetFolderPath('Desktop'),"
            "[Environment]::GetFolderPath('StartMenu'))){"
            "$l=$s.CreateShortcut((Join-Path $d 'PineLab.lnk'));"
            "$l.TargetPath='%s';$l.Save()}" % target.replace("'", "''")
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                        check=True, capture_output=True, timeout=20)
    except Exception as exc:
        print("[supervisor] shortcut creation skipped: %s" % exc)


def _print_recovery_message(home, reason=None):
    print("PineLab could not start: no verified version is available in %s.%s "
          "Reinstall from a trusted source; your data in %s is untouched." %
          (app_dir(home), (" (%s)" % reason) if reason else "", home))


def _try_launch(home, state, candidate, health_timeout_s, ports, stage0_exe=None):
    exe_path = versioned_exe_path(home, candidate["release_no"])
    expected_size = candidate.get("exe_size")
    size_ok = expected_size is None or (
        os.path.exists(exe_path) and os.path.getsize(exe_path) == expected_size)
    if not os.path.exists(exe_path) or not size_ok or \
       _sha256_file(exe_path) != candidate["manifest_sha256"]:
        print("[supervisor] %s/%s failed integrity check before launch" %
              (candidate["version"], candidate["release_no"]))
        _fail_candidate(home, state, candidate)
        return False


    if not _candidate_manifest_still_valid(candidate, home, stage0_exe):
        print("[supervisor] %s/%s failed manifest re-verification before launch" %
              (candidate["version"], candidate["release_no"]))
        _fail_candidate(home, state, candidate)
        return False

    sup_port, probe_port = ports or (_free_port(), _free_port())
    nonce = secrets.token_hex(16)
    run_args = ["--run", "--nonce", nonce, "--manifest-sha256", candidate["manifest_sha256"],
                "--supervisor-port", str(sup_port), "--probe-port", str(probe_port)]


    try:
        job = _Job(_launch_argv(exe_path, run_args), home=home)
    except Exception as exc:
        print("[supervisor] %s/%s failed to launch (process/job setup): %s" %
              (candidate["version"], candidate["release_no"], exc))
        _fail_candidate(home, state, candidate)
        return False

    try:
        committed = wait_for_health(
            sup_port, nonce, candidate["manifest_sha256"], job, health_timeout_s,
            on_commit=lambda: _commit_candidate(home, state, candidate))
        if not committed:
            job.terminate_and_wait()


            job_empty = _wait_job_empty(job.job, timeout_s=15.0)
            ports_free = _wait_ports_free([probe_port], timeout_s=15.0)
            if not (job_empty and ports_free):
                _fail_candidate(home, state, candidate)
                raise ActivationUnsafeError(
                    "%s/%s did not confirm zero processes / free ports within the deadline "
                    "(job_empty=%s, ports_free=%s)" %
                    (candidate["version"], candidate["release_no"], job_empty, ports_free))
            print("[supervisor] rejected %s/%s (no valid health receipt within %.0fs)" %
                  (candidate["version"], candidate["release_no"], health_timeout_s))
            _fail_candidate(home, state, candidate)
            return False


        print("[supervisor] committed %s/%s" % (candidate["version"], candidate["release_no"]))
        _prune_old_exes(home, state)
        uninstall_close_sync = _install_close_sync(home)
        try:
            job.proc.wait()
        finally:
            uninstall_close_sync()
        return True
    finally:
        job.close()


def _install_close_sync(home):
    """Owner, 2026-10-09: sync on app close, best effort, bounded. Closing
    this console window IS closing the app (the child dies with the Job
    Object when this process exits), and Windows gives a console process
    ~5 s after CTRL_CLOSE_EVENT - so the handler runs ONE bounded cycle
    (pinelab_sync.run_close_cycle, <= CLOSE_BUDGET_S) and then lets the
    default handling end the process. Anything unfinished stays queued for
    the next start. Returns the uninstaller."""
    if os.name != "nt" or os.environ.get("PINELAB_TEST_SKIP_CLOSE_SYNC"):
        return lambda: None
    import ctypes
    handler_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

    def on_event(ctrl_type):

        if ctrl_type in (0, 2, 5, 6):
            try:
                import pinelab_sync
                pinelab_sync.run_close_cycle(home)
            except Exception:
                pass
        return 0   

    callback = handler_type(on_event)
    k32 = ctypes.windll.kernel32
    k32.SetConsoleCtrlHandler(callback, True)

    def uninstall():
        k32.SetConsoleCtrlHandler(callback, False)
    uninstall.callback = callback   
    return uninstall


def run(source_exe=None, version=None, release_no=None, channel=None, arch=None,
        health_timeout_s=HEALTH_TIMEOUT_S, ports=None, mutex_name=None,
        open_browser=True):
    """Full supervisor lifecycle. Returns a process exit code (0 = a version
    is running or the browser was opened for an already-running instance;
    1 = recovery - no verified version could be started)."""
    home = install_dir()


    channel = channel or pinelab_build.CHANNEL
    arch = arch or os.environ.get("PINELAB_ARCH", "win_amd64")


    stage0_exe = source_exe or _running_exe_path()

    print("[supervisor] start %s pid=%d build=r%s/%s home=%s" % (
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), os.getpid(),
        pinelab_build.RELEASE_NO, pinelab_build.VERSION, home))
    lock = _acquire_single_instance(mutex_name or _default_mutex_name(home))
    if lock is None:
        if open_browser and not os.environ.get("PINELAB_NO_BROWSER"):
            try:
                webbrowser.open("http://127.0.0.1:%s" % os.environ.get("PINELAB_PORT", "8787"))
            except Exception:
                pass
        print("[supervisor] already running; opened the browser")
        return 0

    try:
        os.makedirs(app_dir(home), exist_ok=True)


        if not os.environ.get("PINELAB_TEST_SKIP_ONBOARDING"):
            if not _run_onboarding(home):
                return 1


        if not os.environ.get("PINELAB_TEST_SKIP_RESTORE"):
            try:
                import pathlib as _pathlib
                import pinelab_backup


                auto_yes = True if os.environ.get("PINELAB_TEST_AUTO_RESTORE") else None
                pinelab_backup.apply_pending_replica_restore(_pathlib.Path(home))
                pinelab_backup.offer_restore_if_needed(_pathlib.Path(home), auto_yes=auto_yes)
            except ImportError:
                pass
            except Exception as exc:
                print("[supervisor] restore failed: %s - rolling back" % exc)
                try:
                    pinelab_backup.resume_or_rollback_pending_restore(_pathlib.Path(home))
                except Exception as exc2:
                    print("[supervisor] rollback also failed: %s - refusing to start" % exc2)
                    return 1
                print("[supervisor] rolled back the failed restore - restart PineLab to continue")
                return 1

        try:
            state = read_state(home)
        except CorruptJournalError as exc:
            _print_recovery_message(home, reason=str(exc))
            return 1

        changed = recover_interrupted(state)

        if state["active"] is None:


            ver = version or pinelab_build.VERSION
            rel_no = release_no if release_no is not None else pinelab_build.RELEASE_NO
            versioned = first_run_install(home, stage0_exe, ver, rel_no)
            digest = _sha256_file(versioned)
            candidate = _candidate_record(ver, rel_no, digest, channel, arch,
                                           exe_size=os.path.getsize(versioned))
            candidate["bootstrap"] = True
            state["active"] = candidate
            state["last_good"] = candidate
            state["max_accepted_release"] = max(state["max_accepted_release"], rel_no)
            changed = True

        if changed:
            write_state_atomic(home, state)

        promote_staged(home, state, channel=channel, arch=arch)
        state = read_state(home)  

        pending = state.get("pending")
        if pending and pending.get("state") == "staged":


            if pending["release_no"] <= state.get("max_accepted_release", 0) or \
               _is_rejected(state, pending["release_no"], pending["manifest_sha256"]):
                print("[supervisor] dropping stale/replayed pending %s/%s" %
                      (pending.get("version"), pending.get("release_no")))
                _append_rejected(state, pending)
                state["pending"] = None
                write_state_atomic(home, state)
                candidate = state["active"] or state["last_good"]
            else:
                pending["state"] = "activating"
                write_state_atomic(home, state)
                _abort_if("activating_write")
                candidate = pending
        else:
            candidate = state["active"] or state["last_good"]

        tried = set()
        while candidate is not None:
            key = (candidate["release_no"], candidate["manifest_sha256"])
            if key in tried:
                candidate = None
                break
            tried.add(key)
            try:
                if _try_launch(home, state, candidate, health_timeout_s, ports, stage0_exe):
                    return 0
            except ActivationUnsafeError as exc:
                _print_recovery_message(home, reason=str(exc))
                return 1


            candidate = None
            for fallback in (state.get("last_good"), state.get("previous_good")):
                if fallback and (fallback["release_no"], fallback["manifest_sha256"]) not in tried:
                    candidate = fallback
                    break

        _print_recovery_message(home)
        return 1
    finally:
        _release_single_instance(lock)


def _print_build_info():
    """B1: the embedded pinelab_build constants, verbatim - release.py
    verifies these against the manifest it is about to sign BEFORE signing,
    so a build.ps1 invocation that silently embedded the wrong channel/
    version/release_no (round-3 finding 1 on the publisher side) is caught
    before publication, not after."""
    print(json.dumps({
        "release_no": pinelab_build.RELEASE_NO,
        "version": pinelab_build.VERSION,
        "channel": pinelab_build.CHANNEL,
        "allow_test_key": pinelab_build.ALLOW_TEST_KEY,
    }))
    return 0


def _print_assistant_argv():
    """B2/B3: prints the EXACT codex invocation the packaged assistant
    would use - {codex_path, argv, cwd, env_names} - by calling the RUN
    MODE builder's own pinelab_runtime.wire_assistant_codex() +
    viewer/assistant_codex.py's chat_argv(), never a second copy of that
    logic here. codex_path comes from their own verified resolver
    (pinelab_runtime.ensure_codex(), re-hashed on every call, R1.10) - this
    function never guesses a path or falls back to PATH itself. The workdir
    used to build argv is a throwaway temp dir, deleted before this
    returns; nothing is launched, and no credential is read or written."""
    import pathlib as _pathlib
    import tempfile as _tempfile

    try:
        import pinelab_runtime
    except ImportError as exc:
        print(json.dumps({"error": "pinelab_runtime not available: %s" % exc}))
        return 1
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "viewer"))
    try:
        import assistant_codex
    except ImportError as exc:
        print(json.dumps({"error": "assistant_codex not available: %s" % exc}))
        return 1

    home = install_dir()
    pinelab_runtime.wire_assistant_codex(_pathlib.Path(home))
    workdir = _tempfile.mkdtemp(prefix="pinelab-argv-probe-")
    try:
        argv = assistant_codex.chat_argv(workdir)
        env_names = sorted(assistant_codex.child_env(home).keys())
    except Exception as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    print(json.dumps({"codex_path": argv[0], "argv": argv, "cwd": workdir,
                      "env_names": env_names}))
    return 0


def main():
    argv = sys.argv[1:]
    if "--build-info" in argv:
        return _print_build_info()
    if "--assistant-argv" in argv:
        return _print_assistant_argv()
    if sys.stdout is not None:
        try:
            sys.stdout = _Tee(sys.stdout, install_dir())
        except Exception as exc:
            print("[supervisor] supervisor.log unavailable: %s" % exc)
    return run()


if __name__ == "__main__":
    sys.exit(main())
