"""Local Pine Lab runtime and service integration."""
import getpass
import json
import os
import secrets
import sys
from pathlib import Path

import pinelab_build
import pinelab_http as http
import pinelab_runtime as runtime

IDENTITY_SECRET_NAME = "identity"


class IdentityUnreadable(Exception):
    """The identity store EXISTS but cannot be read/decrypted/parsed."""


def load_identity_strict(home: Path) -> "dict | None":
    """None ONLY when sync was never set up (no store file). An existing but
    unreadable store raises IdentityUnreadable, so record_run rolls the run
    back instead of saving it without its sync obligation."""
    try:
        (Path(home) / "secrets" / (IDENTITY_SECRET_NAME + ".dpapi")).stat()
    except FileNotFoundError:
        return None                       
    except OSError as exc:                
        raise IdentityUnreadable("saved PineLab key could not be read - run setup again") from exc
    raw = runtime.read_secret(Path(home), IDENTITY_SECRET_NAME)
    try:
        data = json.loads(raw) if raw else None
    except Exception:
        data = None
    if not isinstance(data, dict) or not all(k in data for k in ("key", "person_id", "name")):
        raise IdentityUnreadable("saved PineLab key could not be read - run setup again")
    return data


def load_identity(home: Path) -> "dict | None":
    """{'key', 'person_id', 'name'} from the DPAPI-sealed store, or None if
    never set up or the blob fails to decrypt/parse. Never raises (onboarding
    re-prompts, the updater pauses)."""
    try:
        return load_identity_strict(home)
    except IdentityUnreadable:
        return None


def _save_identity(home: Path, key: str, person_id: str, name: str) -> None:
    runtime.write_secret(home, IDENTITY_SECRET_NAME,
                          json.dumps({"key": key, "person_id": person_id, "name": name}))


def _validate_key(key: str):
    """GET /me with this key. Returns ((person_id, name), None) on success,
    or (None, status) - status is None on a network failure, else the HTTP
    status (401/403/other)."""
    hwid = http.machine_hwid()
    try:
        status, body = http.api("me", key=key, hwid=hwid)
    except Exception:
        return None, None
    if status == 200 and isinstance(body, dict) and body.get("person_id"):
        return (body["person_id"], body.get("name") or ""), None
    return None, status


def _read_line(prompt: str) -> str:
    sys.stdout.write(prompt)
    sys.stdout.flush()
    return sys.stdin.readline().rstrip("\n")


def _lab_accounts_module():
    if str(runtime.TOOLS_DIR) not in sys.path:
        sys.path.insert(0, str(runtime.TOOLS_DIR))
    import lab_accounts  
    return lab_accounts


def _read_secret_line(prompt: str) -> str:
    """fix-review-2.txt finding 3 (P1): the person key is a bearer credential
    and _read_line() echoed it to the console in plaintext - visible to
    anyone looking at the screen or a terminal capture/screenshot. DPAPI
    sealing it AFTER collection does not undo that. getpass.getpass() does
    not echo; it falls back to an echoed builtins.input() only when stdin is
    not a real terminal (e.g. the test harness), which this app's own test
    seam (PINELAB_TEST_SETUP) already bypasses entirely."""
    return getpass.getpass(prompt).strip()


def _pending_outbox_count(home: Path, person_id: str) -> int:
    """0 on any problem - this is advisory text for a console confirmation
    prompt, never a correctness gate. Deferred import: pinelab_sync.py
    imports this module too, so importing it at module load time here would
    be circular."""
    try:
        import pinelab_sync
        return pinelab_sync.pending_outbox_count(home, person_id)
    except Exception:
        return 0


def _collect_person_key(home: Path) -> None:
    """Prompt for the pl_... key (not echoed - finding 3). 401/403 ->
    re-prompt with the plain reason (R4/R5). Blank or a network failure ->
    finish setup without sync/updates ('sharing and updates paused'), never
    block first run on connectivity."""
    print("PineLab person key (pl_..., from your administrator) - sharing results and "
          "updates need it.")
    while True:
        key = _read_secret_line("  person key (blank to skip for now): ")
        if not key:
            print("Skipping - sharing and updates paused. Run onboarding "
                  "again later to add it.")
            return
        info, status = _validate_key(key)
        if info is not None:
            person_id, name = info
            _save_identity(home, key, person_id, name)
            print("Key accepted for %r." % name)
            return
        if status in (401, 403):
            msg = "key not recognised" if status == 401 else "key is locked to another PC"
            print("  %s - try again." % msg)
            continue
        print("Could not reach PineLab's server right now - sharing and "
              "updates paused until you retry.")
        return


def _collect_replacement_key(home: Path, old_identity: dict) -> None:
    """Local Pine Lab runtime and service integration."""
    while True:
        key = _read_secret_line(
            "  replacement person key (blank to keep the saved one, unchanged): ")
        if not key:
            print("Keeping the saved key - sharing and updates stay paused "
                  "until it is replaced.")
            return
        info, status = _validate_key(key)
        if info is None:
            if status in (401, 403):
                msg = "key not recognised" if status == 401 else "key is locked to another PC"
                print("  %s - try again." % msg)
                continue
            print("  Could not reach PineLab's server right now - try again, "
                  "or leave blank to keep the saved key.")
            continue
        person_id, name = info
        if person_id != old_identity["person_id"]:
            pending = _pending_outbox_count(home, old_identity["person_id"])
            if pending:
                print("  That key belongs to %r, not %r - and %r still has "
                      "%d run(s) queued to sync." % (name, old_identity["name"],
                                                       old_identity["name"], pending))
            else:
                print("  That key belongs to %r, not %r." % (name, old_identity["name"]))
            confirm = _read_line(
                "  type YES to switch this PC to %r: " % name).strip()
            if confirm != "YES":
                continue
        _save_identity(home, key, person_id, name)
        print("Key accepted for %r." % name)
        return


def _ensure_identity(home: Path) -> None:
    """Local Pine Lab runtime and service integration."""
    identity = load_identity(home)
    if identity is None:
        _collect_person_key(home)
        return
    info, status = _validate_key(identity["key"])
    if info is not None:
        person_id, name = info
        if person_id != identity["person_id"] or name != identity["name"]:
            _save_identity(home, identity["key"], person_id, name)
        return  
    if status not in (401, 403):
        reason = "offline" if status is None else "server error HTTP %s" % status
        print("Could not reach PineLab's server to check your saved key "
              "(%r, %s) - keeping it; sharing and updates paused until the "
              "next successful check." % (identity["name"], reason))
        return
    if status == 401:
        print("Your saved PineLab key (%r) is no longer valid." % identity["name"])
    else:  
        print("Your saved PineLab key (%r) is locked to another PC." % identity["name"])
    _collect_replacement_key(home, identity)


def _collect_alpaca_credentials(home: Path, header: str, clear_if_blank: bool = False) -> None:
    print(header)
    alpaca_key = _read_line("  ALPACA_API_KEY (blank to skip): ")
    alpaca_secret = (getpass.getpass("  ALPACA_SECRET_KEY (not echoed): ")
                      if alpaca_key else "")
    if alpaca_key:
        runtime.write_secret(home, "alpaca_key", alpaca_key)
        runtime.write_secret(home, "alpaca_secret", alpaca_secret)
    elif clear_if_blank:


        (home / "secrets" / "alpaca_key.dpapi").unlink(missing_ok=True)
        (home / "secrets" / "alpaca_secret.dpapi").unlink(missing_ok=True)


def _ensure_alpaca_credentials(home: Path) -> None:
    """fix-review-2.txt finding 5 (P2): a corrupted or partially-written
    Alpaca credential pair had no repair path - onboarding only ever
    collected it once, at account creation, and skipped that step forever
    after. Checked on EVERY run: both sealed files must be present AND
    decrypt, or NEITHER is present (a deliberate, silent skip - that is the
    normal "never configured" state, stated once at setup already).
    Anything in between - one file missing, or either fails to decrypt - is
    treated as broken and re-prompted (blank allowed = skip, stated again)."""
    key_file = home / "secrets" / "alpaca_key.dpapi"
    secret_file = home / "secrets" / "alpaca_secret.dpapi"
    if not key_file.exists() and not secret_file.exists():
        return
    broken = (not key_file.exists() or not secret_file.exists()
              or runtime.read_secret(home, "alpaca_key") is None
              or runtime.read_secret(home, "alpaca_secret") is None)
    if not broken:
        return
    _collect_alpaca_credentials(
        home,
        "Your saved Alpaca credentials could not be read back (corrupted, "
        "partially saved, or from a different machine) - enter them again:",
        clear_if_blank=True)


def ensure(home: Path) -> bool:
    """Local Pine Lab runtime and service integration."""
    accounts = _lab_accounts_module()
    store = accounts.SqliteAccountStore(str(home / "pine-lab-accounts.db"))
    local_done = bool(store.identities())

    test_setup = os.environ.get("PINELAB_TEST_SETUP")
    if test_setup:


        if not (pinelab_build.ALLOW_TEST_KEY or not getattr(sys, "frozen", False)):
            print("REFUSING: PINELAB_TEST_SETUP is set but this is a PROD build "
                  "(pinelab_build.ALLOW_TEST_KEY is False) - it seeds throwaway "
                  "accounts/keys for test builds only, unset it.", file=sys.stderr)
            raise SystemExit(2)
        if os.environ.get("PINELAB_ENV") != "test":
            print("REFUSING: PINELAB_TEST_SETUP is set but PINELAB_ENV is not "
                  "'test'. It seeds throwaway accounts/keys for tests only - "
                  "unset it.", file=sys.stderr)
            raise SystemExit(2)
        cfg = json.loads(test_setup)
        if not local_done:
            sub = secrets.token_hex(16)
            store.enrol(cfg["username"], sub, cfg["password"])
            alpaca_key = cfg.get("alpaca_key", "")
            if alpaca_key:
                runtime.write_secret(home, "alpaca_key", alpaca_key)
                runtime.write_secret(home, "alpaca_secret", cfg.get("alpaca_secret", ""))
        if load_identity(home) is None and cfg.get("person_key"):
            info, _status = _validate_key(cfg["person_key"])
            if info is not None:
                _save_identity(home, cfg["person_key"], info[0], info[1])
        return True

    if not local_done:
        print("First run: create your PineLab login.")
        username = _read_line("  username: ")
        password = getpass.getpass("  password (>=12 chars, not echoed): ")
        sub = secrets.token_hex(16)
        store.enrol(username, sub, password)
        print("Account %r created." % username)
        _collect_alpaca_credentials(
            home, "Alpaca market-data key (optional, leave blank to add later):")
    else:
        _ensure_alpaca_credentials(home)

    _ensure_identity(home)
    return True
