"""Local Pine Lab runtime and service integration."""
import base64
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

import pinelab_build
import pinelab_http as http
import pinelab_onboarding as onboarding
import pinelab_supervisor as sup


VERSION_RE = re.compile(r"^[0-9A-Za-z.\-]{1,32}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class UpdateError(Exception):
    pass


def _write_json_atomic(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp-%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _write_bytes_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp-%d" % os.getpid()
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load_person_key(home):
    """The ONE identity store (pinelab_onboarding.py, DPAPI-sealed via
    pinelab_runtime.read_secret - R1.7/R4.6), not a second copy of the same
    secret. None on any problem - never onboarded, corrupt blob, wrong
    machine. The caller's only recourse is "run onboarding again"; the app
    keeps running either way."""
    identity = onboarding.load_identity(Path(home))
    return identity.get("key") if identity else None


def _validate_manifest_fields(manifest, expected_channel, expected_arch):
    """Raises UpdateError naming exactly what is wrong. Called BEFORE any
    filesystem use of any of these fields (finding 1). Returns
    (version, release_no) once everything required is present and shaped
    correctly."""
    if not isinstance(manifest, dict):
        raise UpdateError("manifest is not a JSON object")
    if manifest.get("product") != sup.PRODUCT:
        raise UpdateError("wrong product")
    if manifest.get("channel") != expected_channel:
        raise UpdateError("wrong channel")
    if manifest.get("arch") != expected_arch:
        raise UpdateError("wrong arch")
    version = manifest.get("version")
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise UpdateError("invalid version field %r" % (version,))
    release_no = manifest.get("release_no")
    if not isinstance(release_no, int) or isinstance(release_no, bool) or release_no <= 0:
        raise UpdateError("invalid release_no field %r" % (release_no,))
    digest = manifest.get("exe_sha256")
    if not isinstance(digest, str) or not HEX64_RE.match(digest):
        raise UpdateError("invalid exe_sha256 field")
    size = manifest.get("exe_size")
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise UpdateError("invalid exe_size field")


    min_schema = manifest.get("min_schema")
    max_schema = manifest.get("max_schema")
    if not isinstance(min_schema, int) or isinstance(min_schema, bool) or \
       not isinstance(max_schema, int) or isinstance(max_schema, bool) or \
       min_schema < 0 or min_schema > max_schema:
        raise UpdateError("invalid min_schema/max_schema fields")
    return version, release_no


def stage_release(home, manifest_bytes, sig_bytes, exe_bytes, expected_channel, expected_arch):
    """Validates fields, verifies the signature over the EXACT manifest
    bytes received, checks size+hash, and writes ONLY into
    app/staging/<release_no>/ - keyed by the validated integer release_no,
    never by the version string (finding 1's containment fix). Never calls
    pinelab_supervisor.mark_pending() or writes state.json (finding 4's
    fix - the supervisor is the sole journal writer and re-verifies this
    from scratch at its own next start)."""
    try:
        manifest = json.loads(manifest_bytes)
    except Exception as exc:
        raise UpdateError("manifest is not valid JSON: %s" % exc)
    version, release_no = _validate_manifest_fields(manifest, expected_channel, expected_arch)

    if not sup.verify_manifest_bytes(manifest_bytes, sig_bytes):
        raise UpdateError("bad or missing signature")


    state = sup.read_state(home)
    if release_no <= state.get("max_accepted_release", 0):
        raise UpdateError("release_no %s <= max_accepted_release %s (replay refused)" %
                           (release_no, state.get("max_accepted_release")))

    size = len(exe_bytes)
    if size != manifest.get("exe_size"):
        raise UpdateError("size mismatch (%s != %s)" % (size, manifest.get("exe_size")))
    digest = hashlib.sha256(exe_bytes).hexdigest()
    if digest != manifest.get("exe_sha256"):
        raise UpdateError("sha256 mismatch - tampered exe")

    sdir = sup.staging_dir(home, release_no)
    exe_path = os.path.join(sdir, "%s-%s.exe" % (sup.PRODUCT, version))
    _write_bytes_atomic(exe_path, exe_bytes)
    staged = {
        "release_no": release_no, "version": version,
        "manifest_b64": base64.b64encode(manifest_bytes).decode(),
        "sig_b64": base64.b64encode(sig_bytes).decode(),
    }
    _write_json_atomic(os.path.join(sdir, "staged.json"), staged)
    return staged


def _check_once(home, channel, arch):
    """One check-and-stage cycle. Never raises: returns {"paused", "reason",
    "staged", "outcome", "latest"} - outcome is one of up_to_date /
    staged / paused-no-identity / rejected / http_error / sha_mismatch /
    error, latest the server's newest release_no (None if never reached).
    Any auth or network failure pauses updates; the app keeps running (R4.6)."""
    def out(outcome, reason=None, paused=True, staged=None, latest=None):
        return {"paused": paused, "reason": reason, "staged": staged,
                "outcome": outcome, "latest": latest}

    key = load_person_key(home)
    if not key:
        return out("paused-no-identity", "no person key - enter one to resume updates")

    latest = None
    try:
        hwid = http.machine_hwid()

        status, resp = http.api("release/latest?channel=%s" % channel, method="GET",
                                 key=key, hwid=hwid)
        if status == 401:
            return out("rejected", "person key rejected (401)")
        if status == 403:
            return out("rejected", "key locked to another PC (403)")
        if status != 200:
            return out("http_error", "release/latest http %s" % status)

        manifest_bytes = base64.b64decode(resp["manifest_b64"])
        sig_bytes = base64.b64decode(resp["sig_b64"])
        release_no = latest = resp["release_no"]
        manifest = json.loads(manifest_bytes)
        if manifest.get("release_no") != release_no:
            raise UpdateError("release/latest manifest release_no disagrees with the envelope")

        state = sup.read_state(home)
        if release_no <= state.get("max_accepted_release", 0):
            return out("up_to_date", "no new release", paused=False, latest=latest)

        status2, resp2 = http.api("release/url?channel=%s&release_no=%d" % (channel, release_no),
                                   method="GET", key=key, hwid=hwid)
        if status2 == 401:
            return out("rejected", "person key rejected (401)", latest=latest)
        if status2 == 403:
            return out("rejected", "key locked to another PC (403)", latest=latest)
        if status2 != 200:
            return out("http_error", "release/url http %s" % status2, latest=latest)


        exe_bytes = http.fetch_signed(resp2["url"])

        staged = stage_release(home, manifest_bytes, sig_bytes, exe_bytes, channel, arch)
        return out("staged", None, paused=False, staged=staged, latest=latest)
    except UpdateError as exc:
        msg = str(exc)
        bad_bytes = "sha256 mismatch" in msg or "size mismatch" in msg
        kind = "sha_mismatch" if bad_bytes else "rejected"
        return out(kind, msg, latest=latest)
    except OSError as exc:      
        return out("http_error", "%s: %s" % (type(exc).__name__, exc), latest=latest)
    except (ValueError, KeyError) as exc:
        return out("error", "%s: %s" % (type(exc).__name__, exc), latest=latest)


_ERROR_OUTCOMES = ("rejected", "http_error", "sha_mismatch", "error")
_URL_QUERY_RE = re.compile(r"\?\S*")


def _scrub(text):
    text = _URL_QUERY_RE.sub("?[REDACTED]", str(text or ""))
    try:
        import pinelab_activity
        return pinelab_activity.redact(text)
    except Exception:
        return "[reason withheld: redactor unavailable]"


def _log_check(home, result):
    outcome = result["outcome"]
    if outcome == "staged":
        outcome = "staged %s" % result["staged"]["release_no"]
    reason = _scrub(result.get("reason"))
    current = "r%s/%s" % (pinelab_build.RELEASE_NO, pinelab_build.VERSION)
    latest = result.get("latest")
    sup.append_log(home, "update.log", "%s current=%s latest=%s outcome=%s%s" % (
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), current,
        "r%s" % latest if latest is not None else "?", outcome,
        (" reason=%s" % reason) if reason else ""))

    last_path = os.path.join(str(home), "logs", "update-last-outcome.txt")
    try:
        with open(last_path, "r", encoding="utf-8") as f:
            last = f.read().strip()
    except OSError:
        last = None
    if outcome == last and result["outcome"] not in _ERROR_OUTCOMES:
        return
    try:
        import pinelab_activity
        pinelab_activity.record("update_check", {
            "current": current, "latest": latest, "outcome": outcome, "reason": reason},
            db_path=os.path.join(str(home), "pine-lab.db"))
        with open(last_path, "w", encoding="utf-8") as f:
            f.write(outcome)
    except Exception as exc:
        print("[update] activity not recorded: %s" % type(exc).__name__, flush=True)


def check_for_update(home, channel=None, arch=None):
    """One check-and-stage cycle, logged (see _log_check). Never raises."""


    channel = channel or pinelab_build.CHANNEL
    arch = arch or os.environ.get("PINELAB_ARCH", "win_amd64")
    result = _check_once(home, channel, arch)
    try:
        _log_check(home, result)
    except Exception as exc:
        print("[update] check not logged: %s" % type(exc).__name__, flush=True)
    return result


def start_periodic_checks(home, channel=None, arch=None, interval_s=6 * 60 * 60,
                           stop_event=None):
    """Background thread: checks immediately, then every `interval_s`. Any
    exception from a single cycle is swallowed (check_for_update already
    catches its own) so one bad cycle never kills the loop or the app."""
    stop_event = stop_event or threading.Event()

    def loop():
        while not stop_event.is_set():
            try:
                check_for_update(home, channel, arch)
            except Exception as exc:
                print("[update] periodic check crashed: %s" % exc, flush=True)
            if stop_event.wait(interval_s):
                return

    t = threading.Thread(target=loop, name="pinelab-update-checker", daemon=True)
    t.start()
    return stop_event
