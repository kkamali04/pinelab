"""Local Pine Lab runtime and service integration."""
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import threading
import urllib.error
import zlib
from datetime import datetime, timezone
from pathlib import Path

import pinelab_http as http
import pinelab_onboarding as onboarding
import pinelab_runtime as runtime

BACKUP_STATE_FILE = "backup_state.json"
MAX_PART_BYTES = 8 * 1024 * 1024          


LEDGER_COMPRESSION = "zlib-parts-v1"
RAW_PART_BYTES = MAX_PART_BYTES - 64 * 1024
REDOWNLOAD_FILE = "redownload_symbols.json"
LEASE_RENEW_INTERVAL_S = 60               
RESTORE_DIR = "restore"
PRE_RESTORE_DIR = "pre-restore"
JOURNAL_FILE = "restore.json"

RESTORE_STEPS = ("staging_download", "verifying", "rebuilding_bars",
                  "restoring_ledger", "activating", "done")
_SCHEMA_MIN, _SCHEMA_MAX = 0, 1            
REPLICA_PENDING_FILE = "replica_restore_pending.json"


RESTORE_DECISION_FILE = "restore_decision.json"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp-%d" % os.getpid())
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _load_json(path: Path) -> "dict | None":
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None


def _write_journal(home: Path, attempt_id: str, n: int, step: str) -> None:
    assert step in RESTORE_STEPS
    _write_atomic(Path(home) / RESTORE_DIR / attempt_id / JOURNAL_FILE,
                   json.dumps({"n": n, "attempt_id": attempt_id, "step": step}).encode("utf-8"))


def _new_attempt_id(n: int) -> str:
    """PART 4 finding #5 (round 2 review): a bare manifest number n is NOT
    a unique attempt identity. A retry of the SAME n reused
    pre-restore/<n>/ directly; a later attempt's own predecessor-write for
    file type A (say bars) could leave an EARLIER attempt's stale
    predecessor for file type B (say the ledger, saved only on its last
    step) sitting there unrefreshed. If THIS attempt then fails before
    reaching B, its own rollback blindly used that stale leftover - erasing
    runs saved since the earlier attempt. Every perform_restore() call now
    gets its own id, so a later attempt can never see an earlier, already-
    resolved attempt's predecessors at all."""
    return "%d-%s" % (n, secrets.token_hex(8))


def restore_decision_made(home: "Path | None" = None) -> bool:
    """True once this home has either restored or explicitly chosen to
    start empty (Q1). backup_once() refuses to publish until this is true -
    see its own check for why."""
    home = Path(home or runtime.data_dir())
    return _load_json(home / RESTORE_DECISION_FILE) is not None


def _record_restore_decision(home: Path, decision: str) -> None:
    assert decision in ("restored", "start_empty")


    _write_atomic(Path(home) / RESTORE_DECISION_FILE, json.dumps({
        "decision": decision,
        "at": datetime.now(timezone.utc).isoformat(),
        "ledger_empty_at_decision": _local_ledger_is_empty(home),
    }).encode("utf-8"))


def _read_yes_no() -> bool:
    """One console answer, read defensively. EOF (stdin=DEVNULL, a closed
    pipe), an unreadable stream, or any answer other than y/yes is False -
    never treated as consent. Used by offer_restore_if_needed() so neither
    restore step can be more lenient than the other."""
    try:
        answer = sys.stdin.readline().strip().lower()
    except Exception:
        return False
    return answer in ("y", "yes")


def _local_generation_fingerprint(home: Path, include_bars: bool = True) -> list:
    """A cheap, good-enough fingerprint of "has the local dataset changed" -
    (label, mtime_ns, size) for every file a restore can replace: the
    ledger, bars, strategy specs, and settings. Used to bind a retained
    replica-update marker to the generation it was requested against.

    PART 4 finding #6 (round 3 review): a fingerprint of the ledger ALONE
    missed a symbol refresh that changes bars without touching the ledger
    (viewer/server.py's refresh_symbol_if_stale) - a retained marker still
    matched and auto-restored stale remote bars over that fresh local
    refresh. Deterministic order (sorted glob); a file that does not
    exist is simply not an entry, so "nothing exists yet" fingerprints
    identically every time and this never raises.

    include_bars=False is the "is there anything new to BACK UP" view used
    by the sync status line - price files are no longer backed up, so a
    symbol refresh must not read as "sync pending"."""
    home = Path(home)
    entries = []

    def add(path: Path, label: str) -> None:
        try:
            st = path.stat()
        except OSError:
            return
        entries.append([label, st.st_mtime_ns, st.st_size])

    add(home / "pine-lab.db", "pine-lab.db")
    if not include_bars:
        add(home / "pine-lab.db-wal", "pine-lab.db-wal")
    add(home / "settings.json", "settings.json")
    bars_dir = home / "bars"
    if include_bars and bars_dir.is_dir():
        for p in sorted(bars_dir.glob("*_5m.csv")):
            add(p, "bars/%s" % p.name)
    strategies_dir = home / "strategies"
    if strategies_dir.is_dir():
        for p in sorted(strategies_dir.glob("*.json")):
            add(p, "strategies/%s" % p.name)
    return entries


_SETTINGS_ALLOWED_FIELDS = frozenset({
    "theme", "default_symbol", "default_timeframe", "chart_layout",
    "session_ttl",   
})


def _filter_settings(data) -> dict:
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if k in _SETTINGS_ALLOWED_FIELDS}


def _split_header_and_body(data: bytes) -> "tuple[bytes, bytes]":
    nl = data.find(b"\n")
    if nl == -1:
        return data, b""
    return data[:nl + 1], data[nl + 1:]  


def _strip_chart_payload(con: sqlite3.Connection) -> None:
    """Release 5 export filter, applied ONLY to the disposable snapshot copy
    (never the live ledger): chart payload (plot/manifest blobs and bar
    snapshots) is too big to upload, so drop it and rewrite `payload` full ->
    trades_only so a restored run says exactly what it lacks. Trades blobs,
    run rows and legacy rows are kept as they are. VACUUM returns the space."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='run_history'").fetchone():
        return   
    con.execute("DELETE FROM run_blobs WHERE kind IN ('plot','manifest')")
    con.execute("DELETE FROM bar_snapshots")
    con.execute("UPDATE run_history SET payload='trades_only' WHERE payload='full'")
    con.commit()
    con.execute("VACUUM")


def freeze_ledger_snapshot(home: Path, staging: Path) -> "Path | None":
    """sqlite3 backup API (checkpointed, no -wal/-shm) into `staging`,
    chart payload stripped from that copy, VACUUMed, PRAGMA integrity_check=ok
    required. None if there is no ledger yet (a genuinely fresh install with
    nothing to back up)."""
    db_path = Path(home) / "pine-lab.db"
    if not db_path.exists():
        return None
    staging.mkdir(parents=True, exist_ok=True)
    out_path = staging / "ledger-snapshot.db"
    reader = sqlite3.connect(str(db_path))
    dest = sqlite3.connect(str(out_path))
    try:
        reader.backup(dest)
        _strip_chart_payload(dest)
        check = dest.execute("PRAGMA integrity_check").fetchone()
    finally:
        dest.close()
        reader.close()
    if not check or check[0] != "ok":
        out_path.unlink(missing_ok=True)
        raise RuntimeError("ledger snapshot failed integrity_check (%r) - backup refused" % (check,))
    return out_path


def current_schema_version_of(db_path: Path) -> int:
    con = sqlite3.connect(
        "file:%s?mode=ro" % str(db_path).replace("\\", "/"), uri=True, timeout=5)
    try:
        row = con.execute("PRAGMA user_version").fetchone()
        return int(row[0]) if row else 0
    finally:
        con.close()


def split_into_parts(path: Path, max_bytes: int = MAX_PART_BYTES) -> list:
    """[(sha256, size, bytes)] in order - never guesses a size that would
    make a part exceed the 8 MB verify bound (V3)."""
    parts = []
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(max_bytes)
            if not chunk:
                break
            parts.append((_sha256_bytes(chunk), len(chunk), chunk))
    return parts


def compress_ledger_snapshot(path: Path) -> dict:
    """The ledger entry (minus schema/bar_symbols) plus each part's bytes.

    Split the RAW snapshot into RAW_PART_BYTES pieces, zlib-compress each
    piece on its own, and content-address the COMPRESSED bytes - that is
    what is uploaded, verified by the server and named in the manifest, so
    the server's own check (part sizes sum to snapshot_size) holds with
    snapshot_sha256/snapshot_size describing the concatenated compressed
    parts. raw_sha256/raw_size (whole file and per part) let a restore
    prove the decompressed result is byte-identical to the original db.
    zlib output is deterministic for the same input and level, so an
    unchanged raw part keeps the same address and is never re-uploaded."""
    raw_hash, cat_hash = hashlib.sha256(), hashlib.sha256()
    raw_size = cat_size = 0
    parts = []
    for raw_sha, size, chunk in split_into_parts(path, RAW_PART_BYTES):
        packed = zlib.compress(chunk, 6)
        raw_hash.update(chunk)
        cat_hash.update(packed)
        raw_size += size
        cat_size += len(packed)
        parts.append({"sha256": _sha256_bytes(packed), "size": len(packed),
                      "raw_sha256": raw_sha, "raw_size": size, "data": packed})
    return {"type": "ledger", "format": "sqlite-snapshot-v1",
            "compression": LEDGER_COMPRESSION,
            "snapshot_sha256": cat_hash.hexdigest(), "snapshot_size": cat_size,
            "raw_sha256": raw_hash.hexdigest(), "raw_size": raw_size,
            "parts": parts}


def _inflate_part(data: bytes, raw_size: int) -> bytes:
    """Decompress one ledger part, refusing anything that inflates past its
    declared raw_size (a hostile or corrupt part must not be able to blow
    up memory) or leaves trailing junk."""
    d = zlib.decompressobj()
    out = d.decompress(data, raw_size + 1)
    if len(out) != raw_size or d.unconsumed_tail or d.unused_data or not d.eof:
        raise RuntimeError("ledger part did not decompress to its declared size")
    return out


def upload_and_verify(key: str, hwid: str, sha256: str, data: bytes,
                      stats: "dict | None" = None) -> "dict | None":
    """PART 4 finding #1 (round 2 review): the object store is content-
    addressed and immutable. Supabase's signed-upload-url issuance does its
    OWN existence check, and the gatekeeper today maps that conflict to a
    plain 503 - never reaching verification at all - so a retry after a
    prior upload whose manifest publish never landed (an unchanged part,
    or one uploaded-but-never-verified) used to hard-fail before this
    function's own 409 handling could even run.

    Fix: reuse verified hashes FIRST. Call /mydata/verify before ever
    requesting an upload URL - a 200 means this exact sha256 is already
    there and verified (nothing to upload), a 404 means it genuinely does
    not exist yet and falls through to the normal upload-url + PUT path.
    A 409 from either remaining step (once the gatekeeper's mapping is
    fixed to answer that way) still means the bytes are already there -
    verified as success, never treated as a failure."""
    status, body = http.api("mydata/verify", "POST", {"sha256": sha256}, key=key, hwid=hwid)
    if status == 200:
        return body
    if status != 404:
        return None  

    status, body = http.api("mydata/upload-url", "POST",
                             {"sha256": sha256, "size": len(data)}, key=key, hwid=hwid)
    if status == 403:
        return {"error": "quota full"}
    if status == 409:
        pass  
    elif status == 200:
        put_status = http.upload_signed(body["url"], data)
        if put_status not in (200, 201, 409):
            return None
        if stats is not None and put_status in (200, 201):
            stats["uploaded_bytes"] = stats.get("uploaded_bytes", 0) + len(data)
    else:
        return None

    status, body = http.api("mydata/verify", "POST", {"sha256": sha256}, key=key, hwid=hwid)
    if status != 200:
        return None
    return body


def _local_bar_symbols(home: Path) -> list:
    """Symbols this PC has price files for, plus any a restore listed for
    re-download that have not been fetched yet - so a backup taken BEFORE
    the user re-downloads never forgets them."""
    syms = set()
    bars_dir = home / "bars"
    if bars_dir.is_dir():
        for p in bars_dir.glob("*_5m.csv"):
            syms.add(p.name[:-len("_5m.csv")])
    syms.update((_load_json(home / REDOWNLOAD_FILE) or {}).get("symbols") or [])
    return sorted(s for s in syms if isinstance(s, str) and _SYMBOL_RE.match(s))


def _plan_entries(home: Path, staging: Path) -> "tuple[list, dict]":
    """(manifest entries, {sha256: bytes}) for everything that is backed
    up - built entirely locally, no network. Strategy specs (Q7: only the
    validated .json, never the regenerated .py), allowlisted settings, and
    the compressed ledger snapshot."""
    entries, blobs = [], {}
    strategies_dir = home / "strategies"
    if strategies_dir.is_dir():
        for spec_path in sorted(strategies_dir.glob("user_*.json")):
            family = spec_path.stem
            if not _STRATEGY_FAMILY_RE.match(family):
                continue   
            data = spec_path.read_bytes()
            sha = _sha256_bytes(data)
            blobs[sha] = data
            entries.append({"type": "strategy", "family": family,
                            "sha256": sha, "size": len(data)})
    settings_path = home / "settings.json"
    if settings_path.is_file():
        try:
            raw = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = None
        if raw is not None:
            data = json.dumps(_filter_settings(raw), sort_keys=True).encode("utf-8")
            sha = _sha256_bytes(data)
            blobs[sha] = data
            entries.append({"type": "settings", "sha256": sha, "size": len(data)})
    snapshot_path = freeze_ledger_snapshot(home, staging)
    if snapshot_path is not None:
        ledger = compress_ledger_snapshot(snapshot_path)
        for part in ledger["parts"]:
            blobs[part["sha256"]] = part.pop("data")
        ledger["schema_version"] = current_schema_version_of(snapshot_path)
        ledger["bar_symbols"] = _local_bar_symbols(home)
        entries.append(ledger)
    return entries, blobs


def _backup_failed(home: Path, state: dict, reason: str) -> dict:
    _write_atomic(home / BACKUP_STATE_FILE, json.dumps(
        {**state, "last_error": reason,
         "last_attempt_at": datetime.now(timezone.utc).isoformat()}).encode("utf-8"))
    return {"error": reason}


def backup_once(home: "Path | None" = None, force: bool = False) -> dict:
    """Back up whatever changed. Makes ZERO network calls when nothing that
    is backed up changed since the last successful publish (same plan
    digest, no error pending) - `force` skips only that shortcut, never the
    restore-decision gate or the empty-ledger backstop below."""
    home = Path(home or runtime.data_dir())
    identity = onboarding.load_identity(home)
    if identity is None:
        return {"skipped": "sync not set up"}


    if not restore_decision_made(home):
        return {"skipped": "no restore decision yet"}

    state = _load_json(home / BACKUP_STATE_FILE) or {}


    fingerprint = _local_generation_fingerprint(home, include_bars=False)
    staging = home / "backup-staging"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        entries, blobs = _plan_entries(home, staging)
    except (RuntimeError, OSError, sqlite3.Error) as exc:
        return _backup_failed(home, state, "could not read local data: %s" % exc)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    if not entries:
        return {"skipped": "nothing to back up yet"}

    digest = _sha256_bytes(json.dumps(entries, sort_keys=True).encode("utf-8"))
    if not force and state.get("last_plan_digest") == digest and not state.get("last_error"):
        if state.get("last_backup_fingerprint") != fingerprint:
            _write_atomic(home / BACKUP_STATE_FILE, json.dumps(
                {**state, "last_backup_fingerprint": fingerprint}).encode("utf-8"))
        return {"skipped": "nothing changed"}

    key, hwid = identity["key"], http.machine_hwid()
    try:
        return _publish(home, state, key, hwid, entries, blobs, digest, fingerprint)
    except (urllib.error.URLError, OSError) as exc:
        return _backup_failed(home, state, "no connection to the backup server (%s)"
                              % type(exc).__name__)


def _publish(home, state, key, hwid, entries, blobs, digest, fingerprint) -> dict:
    status, existing = http.api("mydata/manifest", key=key, hwid=hwid)
    if status == 200:
        expected_parent, existing_entries = existing["n"], existing["manifest"]["entries"]
    elif status == 404:
        expected_parent, existing_entries = 0, []
    else:
        return _backup_failed(home, state, "could not read current manifest (HTTP %s)" % status)


    if _local_ledger_is_empty(home) and any(e.get("type") == "ledger" for e in existing_entries):
        return {"skipped": "local ledger is empty but the remote backup has "
                            "a populated ledger - refusing to publish over it"}


    known = set()
    for e in existing_entries:
        known.add(e.get("sha256"))
        known.update(p.get("sha256") for p in e.get("parts") or [])
    stats = {"uploaded_bytes": 0}
    for sha, data in blobs.items():
        if sha in known:
            continue
        result = upload_and_verify(key, hwid, sha, data, stats)
        if result is None:
            return _backup_failed(home, state, "upload failed - will retry")
        if result.get("error") == "quota full":
            return _backup_failed(home, state, "quota full")

    status, body = http.api("mydata/manifest", "POST",
                             {"expected_parent": expected_parent, "entries": entries},
                             key=key, hwid=hwid)
    if status == 409:


        status2, existing2 = http.api("mydata/manifest", key=key, hwid=hwid)
        if status2 != 200:
            return _backup_failed(home, state, "stale publish and could not refresh (HTTP %s)"
                                  % status2)
        status, body = http.api("mydata/manifest", "POST",
                                 {"expected_parent": existing2["n"], "entries": entries},
                                 key=key, hwid=hwid)
    now = datetime.now(timezone.utc).isoformat()
    if status == 403:


        _write_atomic(home / BACKUP_STATE_FILE, json.dumps({
            **state, "last_error": None, "last_attempt_at": now,
            "last_plan_digest": digest, "last_backup_fingerprint": fingerprint,
            "note": "only the main PC publishes backups"}).encode("utf-8"))
        return {"skipped": "only the main PC publishes backups"}
    if status != 200:
        return _backup_failed(home, state, "publish failed (HTTP %s)" % status)

    _write_atomic(home / BACKUP_STATE_FILE, json.dumps({
        "last_backup_at": now, "last_n": body["n"],
        "last_manifest_sha256": body["manifest_sha256"], "last_error": None,
        "last_plan_digest": digest, "last_backup_fingerprint": fingerprint,
        "last_uploaded_bytes": stats["uploaded_bytes"],
    }).encode("utf-8"))
    return {"backed_up": True, "n": body["n"], "uploaded_bytes": stats["uploaded_bytes"]}


class RestoreLeaseRenewer:
    """Background thread that renews a restore lease every 60 s for as long
    as a restore is in progress (Revision 2 V2)."""

    def __init__(self, key, hwid, manifest_sha256):
        self._key, self._hwid, self._sha = key, hwid, manifest_sha256
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def __enter__(self):
        http.api("mydata/lease", "POST", {"manifest_sha256": self._sha},
                  key=self._key, hwid=self._hwid)
        self._thread.start()
        return self

    def _loop(self):
        while not self._stop.wait(LEASE_RENEW_INTERVAL_S):
            try:
                http.api("mydata/lease", "POST", {"manifest_sha256": self._sha},
                          key=self._key, hwid=self._hwid)
            except Exception:
                pass

    def __exit__(self, *exc):
        self._stop.set()


def _download_and_verify(key, hwid, sha256, expected_size) -> "bytes | None":
    status, body = http.api("mydata/url?sha256=%s" % sha256, key=key, hwid=hwid)
    if status != 200:
        return None
    data = http.fetch_signed(body["url"])
    if len(data) != expected_size or _sha256_bytes(data) != sha256:
        return None
    return data


def _free_bytes(path: Path) -> int:
    return shutil.disk_usage(str(path)).free


_SYMBOL_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


_STRATEGY_FAMILY_RE = re.compile(r"^user_[a-z0-9]+(?:_[a-z0-9]+)*_v[1-9][0-9]*$")


def _validate_strategy_family(family) -> str:
    if not isinstance(family, str) or not _STRATEGY_FAMILY_RE.match(family):
        raise RuntimeError("manifest entry has an invalid strategy family: %r" % (family,))
    return family


def _validate_symbol(symbol) -> str:
    if not isinstance(symbol, str) or not _SYMBOL_RE.match(symbol):
        raise RuntimeError("manifest entry has an invalid symbol: %r" % (symbol,))
    return symbol


def _validate_month(month) -> str:
    if not isinstance(month, str) or not _MONTH_RE.match(month):
        raise RuntimeError("manifest entry has an invalid month: %r" % (month,))
    return month


def _safe_join(base: Path, name: str) -> Path:
    """base / name, but refuses to return anything outside `base` -
    defense in depth on top of _validate_symbol/_validate_month above: a
    resolved path must stay inside the staging/bars directory regardless
    of how `name` was built, not only when its inputs look well-formed."""
    base = base.resolve()
    candidate = (base / name).resolve()
    if candidate != base and base not in candidate.parents:
        raise RuntimeError("manifest-derived path escaped its directory: %r" % (name,))
    return candidate


def _engine_data_dir(home: Path) -> Path:
    """Same construction pinelab_runtime.common_engine_env() sets as
    PINELAB_WORKDIR for the spawned engine child (<home>/bot-workdir/data),
    so a restore writes engine-ready CSVs to the exact directory the engine
    actually reads from. An explicit PINELAB_WORKDIR override (test seam)
    wins, matching viewer/server.py's own ENGINE_DATA_DIR resolution."""
    workdir = os.environ.get("PINELAB_WORKDIR")
    return (Path(workdir) / "data") if workdir else (Path(home) / "bot-workdir" / "data")


def _backup_predecessor_ledger(home: Path, attempt_id: str) -> None:
    """PART 4 finding #5 round 1 (sqlite API, never raw copy) + round 2
    (attempt-scoped path): preserve the pre-restore ledger via the sqlite3
    backup API, never a raw byte copy - shutil.copy2 can read a live WAL
    mid-write, or leave a truncated file on a crash/disk-full partway
    through the copy, and recovery would then trust that truncated file as
    "known good". Integrity-checked before the copy is usable at all;
    written to a temp name and renamed into place atomically only once it
    passes - same discipline as freeze_ledger_snapshot(). Keyed by this
    call's own attempt_id, never a bare manifest number, so a later retry
    can never see (or overwrite) an earlier attempt's predecessor."""
    dest = home / "pine-lab.db"
    if not dest.exists():
        return
    pre = home / PRE_RESTORE_DIR / attempt_id
    pre.mkdir(parents=True, exist_ok=True)
    tmp = pre / ("pine-lab.db.tmp-%d" % os.getpid())
    reader = sqlite3.connect(str(dest))
    out = sqlite3.connect(str(tmp))
    try:
        reader.backup(out)
        check = out.execute("PRAGMA integrity_check").fetchone()
    finally:
        out.close()
        reader.close()
    if not check or check[0] != "ok":
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            "pre-restore ledger backup failed integrity_check (%r) - "
            "refusing to proceed with restore" % (check,))
    os.replace(tmp, pre / "pine-lab.db")


def _preserve_predecessor(src: Path, dest: Path) -> None:
    """Copy `src` to `dest` (a predecessor slot under pre-restore/) via a
    temp file, hash-verified, then renamed into place atomically - never a
    direct shutil.copy2 into the trusted predecessor filename (PART 4
    finding #4, round 2 review): a crash or disk-full partway through that
    copy leaves a truncated predecessor, and a later rollback would
    blindly trust it over the still-intact original it exists to protect."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp-%d" % os.getpid())
    digest = hashlib.sha256()
    with open(src, "rb") as rf, open(tmp, "wb") as wf:
        while True:
            chunk = rf.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
            wf.write(chunk)
    if hashlib.sha256(tmp.read_bytes()).hexdigest() != digest.hexdigest():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            "predecessor copy of %s failed verification - refusing to proceed" % src)
    os.replace(tmp, dest)


def _convert_bars_to_engine(home: Path, symbols) -> None:
    """Rebuild the engine-ready CSV for each symbol from whatever is
    CURRENTLY at home/bars/<SYM>_5m.csv, via the SAME bot/make_rth.py
    convert() add-symbol uses, and drop any stale .ohlcv/.ohlcvv cache so
    PyneCore reconverts. Shared by perform_restore() (after a fresh
    restore activates new bars) and resume_or_rollback_pending_restore()
    (PART 4 finding #3, round 2 review: a rollback used to restore the raw
    bars CSV but leave engine data on the generation it just discarded, so
    charts showed the old bars while backtests still ran on the new ones -
    both call sites now go through this one conversion, keeping engine
    data consistent with whichever bars generation ends up actually live)."""
    symbols = sorted(set(symbols))
    if not symbols:
        return
    bars_dir = home / "bars"
    bot_dir = str(runtime.BOT_DIR)
    if bot_dir not in sys.path:
        sys.path.insert(0, bot_dir)
    import make_rth  
    engine_data_dir = _engine_data_dir(home)
    engine_data_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = home / "engine-data-rebuild-tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        for symbol in symbols:
            if not (bars_dir / ("%s_5m.csv" % symbol)).exists():
                continue
            converted = make_rth.convert(symbol, src_dir=str(bars_dir), dst_dir=str(tmp_dir))
            if not converted:
                continue
            converted = Path(converted)
            for junk in engine_data_dir.glob(converted.stem + ".*"):
                junk.unlink(missing_ok=True)
            os.replace(converted, engine_data_dir / converted.name)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def perform_restore(home: Path, key: str, hwid: str, n: int, manifest: dict) -> dict:
    """Downloads every entry into <home>/restore/<attempt_id>/, verifies
    everything, THEN moves atomically into place, journaling the step
    before each transition (Q6). Each call gets its OWN attempt_id (PART 4
    finding #5, round 2 review) so a retry of the same manifest number n
    never reuses - and can never clobber or be confused by - an earlier
    attempt's predecessor directory. Raises on any failure that must not
    silently proceed; the caller (offer_restore_if_needed /
    resume_or_rollback_pending_restore) decides what to tell the user."""
    home = Path(home)
    attempt_id = _new_attempt_id(n)
    manifest_sha256 = manifest["manifest_sha256"] if "manifest_sha256" in manifest else None
    entries = manifest["manifest"]["entries"] if "manifest" in manifest else manifest["entries"]

    total_bytes = sum(
        (e.get("raw_size") or e.get("size") or e.get("snapshot_size") or 0) for e in entries
    ) * 2  
    staging = home / RESTORE_DIR / attempt_id
    if _free_bytes(home) < total_bytes + 100 * 1024 * 1024:
        raise RuntimeError("not enough free disk space to restore (need ~%d MB)" %
                            (total_bytes // (1024 * 1024)))

    with RestoreLeaseRenewer(key, hwid, manifest_sha256 or ""):
        _write_journal(home, attempt_id, n, "staging_download")
        staging.mkdir(parents=True, exist_ok=True)
        bars_staged: dict = {}   
        bar_symbols: list = []   
        settings_staged_path = None
        ledger_staged_path = None
        strategies_staged: list = []   

        for e in entries:
            if e["type"] == "bars_month":
                symbol = _validate_symbol(e["symbol"])
                month = _validate_month(e["month"])
                data = _download_and_verify(key, hwid, e["sha256"], e["size"])
                if data is None:
                    raise RuntimeError("download/verify failed for %s %s" % (symbol, month))
                p = _safe_join(staging, "bars-%s-%s.csv" % (symbol, month))
                p.write_bytes(data)
                bars_staged.setdefault(symbol, []).append((month, p))
            elif e["type"] == "settings":
                data = _download_and_verify(key, hwid, e["sha256"], e["size"])
                if data is None:
                    raise RuntimeError("download/verify failed for settings")


                try:
                    parsed = json.loads(data.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise RuntimeError("restored settings are not valid JSON: %s" % exc)
                settings_staged_path = staging / "settings.json"
                settings_staged_path.write_bytes(
                    json.dumps(_filter_settings(parsed), sort_keys=True).encode("utf-8"))
            elif e["type"] == "strategy":
                family = _validate_strategy_family(e["family"])
                data = _download_and_verify(key, hwid, e["sha256"], e["size"])
                if data is None:
                    raise RuntimeError("download/verify failed for strategy %s" % family)
                p = _safe_join(staging, "strategy-%s.json" % family)
                p.write_bytes(data)
                strategies_staged.append((family, p))
            elif e["type"] == "ledger":
                compression = e.get("compression")
                if compression not in (None, LEDGER_COMPRESSION):
                    raise RuntimeError("ledger backup uses an unsupported compression %r - "
                                       "update PineLab and try again" % (compression,))
                bar_symbols = e.get("bar_symbols") or []


                cat_hash, cat_size = hashlib.sha256(), 0
                ledger_staged_path = staging / "pine-lab.db"
                with open(ledger_staged_path, "wb") as out:
                    for part in e["parts"]:
                        data = _download_and_verify(key, hwid, part["sha256"], part["size"])
                        if data is None:
                            raise RuntimeError("download/verify failed for a ledger part")
                        cat_hash.update(data)
                        cat_size += len(data)
                        if compression:
                            raw_size = part.get("raw_size")
                            if not isinstance(raw_size, int) or not 0 < raw_size <= MAX_PART_BYTES:
                                raise RuntimeError("ledger part has an invalid raw_size")
                            data = _inflate_part(data, raw_size)
                            if _sha256_bytes(data) != part["raw_sha256"]:
                                raise RuntimeError("ledger part sha256 mismatch after decompression")
                        out.write(data)
                if cat_hash.hexdigest() != e["snapshot_sha256"] or cat_size != e["snapshot_size"]:
                    raise RuntimeError("ledger snapshot sha256/size mismatch after reassembly")
                if compression:
                    whole = ledger_staged_path.read_bytes()
                    if _sha256_bytes(whole) != e["raw_sha256"] or len(whole) != e["raw_size"]:
                        raise RuntimeError("restored ledger is not byte-identical to the original")

        _write_journal(home, attempt_id, n, "verifying")


        expected_header_text = "timestamp_utc,timestamp_et,open,high,low,close,volume,session"
        header_bytes_by_symbol: dict = {}
        for symbol, chunks in bars_staged.items():
            for month, p in chunks:
                head, _ = _split_header_and_body(p.read_bytes())
                if head.decode("utf-8", "replace").strip() != expected_header_text:
                    raise RuntimeError("bad CSV header in staged %s %s" % (symbol, month))
                header_bytes_by_symbol.setdefault(symbol, head)
        if ledger_staged_path is not None:
            con = sqlite3.connect(str(ledger_staged_path))
            try:
                check = con.execute("PRAGMA integrity_check").fetchone()
            finally:
                con.close()
            if not check or check[0] != "ok":
                raise RuntimeError("staged ledger failed integrity_check (%r)" % (check,))
            schema = current_schema_version_of(ledger_staged_path)
            if not (_SCHEMA_MIN <= schema <= _SCHEMA_MAX):
                raise RuntimeError("staged ledger schema %d outside supported range %d-%d" %
                                    (schema, _SCHEMA_MIN, _SCHEMA_MAX))


        if strategies_staged:
            sys.path.insert(0, str(runtime.API_DIR))
            import strategy_spec as _ss
            for family, p in strategies_staged:
                try:
                    doc = _ss.parse_json_strict(p.read_text(encoding="utf-8"))
                    _ss.validate(doc, mode="restore")
                except _ss.SpecError as exc:
                    raise RuntimeError(
                        "restored strategy %s no longer validates: %s" % (family, exc))

        _write_journal(home, attempt_id, n, "rebuilding_bars")


        final_bars: dict = {}      
        merged_bars_staging = staging / "merged-bars"
        merged_bars_staging.mkdir(parents=True, exist_ok=True)
        for symbol, chunks in sorted(bars_staged.items()):


            tmp = _safe_join(merged_bars_staging, "%s_5m.csv" % symbol)
            with open(tmp, "wb") as out:
                out.write(header_bytes_by_symbol[symbol])
                for month, p in sorted(chunks, key=lambda t: t[0]):
                    _, body = _split_header_and_body(p.read_bytes())
                    out.write(body)
            final_bars[symbol] = tmp

        _write_journal(home, attempt_id, n, "restoring_ledger")


        pre = home / PRE_RESTORE_DIR / attempt_id
        bars_dir = home / "bars"
        settings_dest = home / "settings.json"
        strategies_dir = home / "strategies"
        strategy_dests = {family: _safe_join(strategies_dir, "%s.json" % family)
                           for family, _ in strategies_staged}


        for symbol in final_bars:
            final_csv = _safe_join(bars_dir, "%s_5m.csv" % symbol)
            if final_csv.exists():
                _preserve_predecessor(final_csv, pre / "bars" / final_csv.name)
        if settings_staged_path is not None and settings_dest.exists():
            _preserve_predecessor(settings_dest, pre / "settings.json")
        for family, p in strategies_staged:
            dest = strategy_dests[family]
            if dest.exists():
                _preserve_predecessor(dest, pre / "strategies" / dest.name)
        if ledger_staged_path is not None:
            _backup_predecessor_ledger(home, attempt_id)


        bars_dir.mkdir(parents=True, exist_ok=True)
        for symbol, tmp in final_bars.items():
            os.replace(tmp, _safe_join(bars_dir, "%s_5m.csv" % symbol))


        _convert_bars_to_engine(home, final_bars.keys())

        if settings_staged_path is not None:
            os.replace(settings_staged_path, settings_dest)

        if strategies_staged:
            strategies_dir.mkdir(parents=True, exist_ok=True)
            for family, p in strategies_staged:
                os.replace(p, strategy_dests[family])

        if ledger_staged_path is not None:
            dest = home / "pine-lab.db"
            for suffix in ("-wal", "-shm"):
                (home / ("pine-lab.db" + suffix)).unlink(missing_ok=True)
            os.replace(ledger_staged_path, dest)

        _write_journal(home, attempt_id, n, "activating")
        _write_journal(home, attempt_id, n, "done")

    shutil.rmtree(staging, ignore_errors=True)


    have = {p.name[:-len("_5m.csv")] for p in (home / "bars").glob("*_5m.csv")} \
        if (home / "bars").is_dir() else set()
    redownload = sorted({s for s in bar_symbols if isinstance(s, str) and _SYMBOL_RE.match(s)}
                        - have)
    if redownload:
        _write_atomic(home / REDOWNLOAD_FILE, json.dumps(
            {"symbols": redownload, "at": datetime.now(timezone.utc).isoformat()}).encode("utf-8"))
    return {"restored": True, "n": n, "symbols": sorted(final_bars),
            "ledger_restored": ledger_staged_path is not None,
            "strategies_restored": [f for f, _ in strategies_staged],
            "redownload_symbols": redownload}


def pending_redownloads(home: "Path | None" = None) -> list:
    """Symbols a restore listed for re-download that still have no price
    file on this PC. Read-only; a fetched symbol drops off by itself."""
    home = Path(home or runtime.data_dir())
    listed = (_load_json(home / REDOWNLOAD_FILE) or {}).get("symbols") or []
    return [s for s in listed if isinstance(s, str) and _SYMBOL_RE.match(s)
            and not (home / "bars" / ("%s_5m.csv" % s)).exists()]


def resume_or_rollback_pending_restore(home: "Path | None" = None) -> "dict | None":
    """Crash recovery (Q6 gate). Called BEFORE offering a new restore.
    `restore.json` names the last step that was durably journaled, keyed
    by this attempt's own attempt_id (never a bare manifest number n -
    finding #5, round 2 review: a retry reusing a bare-n directory could
    see an EARLIER, already-resolved attempt's stale predecessor and
    restore IT instead, erasing runs saved since):
      - before "restoring_ledger"  -> nothing destructive happened yet;
        discard the staging dir, original data is untouched.
      - "restoring_ledger"/"activating" with no "done" -> a move MAY have
        completed for any of bars/ledger/settings/strategies; roll back
        every one of them to ITS OWN attempt's pre-restore copy (finding
        #4 - this used to roll back only the ledger), or treat it as
        already-completed and just finish the journal when nothing was
        ever preserved (a genuinely fresh install had nothing to protect).
        Engine data is then rebuilt from whichever bars end up live
        (finding #3: a rollback used to leave engine data on the
        generation it just discarded).
    Never raises; returns a short report dict, or None if there was nothing
    pending."""
    home = Path(home or runtime.data_dir())
    root = home / RESTORE_DIR
    if not root.is_dir():
        return None
    pending = None  
    for child in sorted(root.iterdir()):
        if not child.is_dir():
            continue
        journal = _load_json(child / JOURNAL_FILE)
        if not journal or journal.get("step") == "done":
            continue
        n = journal.get("n")
        attempt_id = journal.get("attempt_id") or child.name
        if not isinstance(n, int):
            continue
        if pending is None or n > pending[0]:
            pending = (n, attempt_id, journal, child)
    if pending is None:
        return None
    n, attempt_id, journal, staging = pending
    step = journal.get("step")
    step_idx = RESTORE_STEPS.index(step) if step in RESTORE_STEPS else -1
    restoring_idx = RESTORE_STEPS.index("restoring_ledger")

    if step_idx < restoring_idx:
        shutil.rmtree(staging, ignore_errors=True)
        return {"recovered": "rolled_back_before_any_move", "n": n, "step": step}


    pre = home / PRE_RESTORE_DIR / attempt_id
    any_predecessor = pre.is_dir()

    pre_ledger = pre / "pine-lab.db"
    if pre_ledger.exists():
        for suffix in ("-wal", "-shm"):
            (home / ("pine-lab.db" + suffix)).unlink(missing_ok=True)
        shutil.copy2(pre_ledger, home / "pine-lab.db")

    restored_symbols = []
    pre_bars = pre / "bars"
    if pre_bars.is_dir():
        bars_dir = home / "bars"
        bars_dir.mkdir(parents=True, exist_ok=True)
        for f in pre_bars.iterdir():
            shutil.copy2(f, bars_dir / f.name)
            if f.name.endswith("_5m.csv"):
                restored_symbols.append(f.name[:-len("_5m.csv")])

    pre_settings = pre / "settings.json"
    if pre_settings.exists():
        shutil.copy2(pre_settings, home / "settings.json")

    pre_strategies = pre / "strategies"
    if pre_strategies.is_dir():
        strategies_dir = home / "strategies"
        strategies_dir.mkdir(parents=True, exist_ok=True)
        for f in pre_strategies.iterdir():
            shutil.copy2(f, strategies_dir / f.name)


    _convert_bars_to_engine(home, restored_symbols)

    if any_predecessor:
        _write_journal(home, attempt_id, n, "done")
        shutil.rmtree(staging, ignore_errors=True)
        return {"recovered": "rolled_back_to_pre_restore", "n": n, "step": step}


    _write_journal(home, attempt_id, n, "done")
    shutil.rmtree(staging, ignore_errors=True)
    return {"recovered": "marked_done_no_prior_data_at_risk", "n": n, "step": step}


def _local_ledger_is_empty(home: Path) -> bool:
    db_path = home / "pine-lab.db"
    if not db_path.exists():
        return True
    try:
        con = sqlite3.connect(
            "file:%s?mode=ro" % str(db_path).replace("\\", "/"), uri=True, timeout=5)
        try:
            row = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='runs'").fetchone()
            if not row:
                return True
            return con.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
        finally:
            con.close()
    except Exception:
        return False  


def offer_restore_if_needed(home: "Path | None" = None, auto_yes: "bool | None" = None) -> "dict | None":
    """Called by the supervisor BEFORE the engine/viewer ever open anything
    (Q6). Resumes/rolls back any crashed restore first.

    PART 3 #1 / PART 4 finding #2 (round 2 review): "start_empty" is
    recorded ONLY on an explicit, DEDICATED confirmation - never inferred
    from the local ledger already having runs, from a 404 (nothing
    remote), from EOF, an unrecognised answer, or simply declining the
    restore offer. Every one of those falls through to one dedicated
    question at the end of this function; anything short of an explicit
    "yes" there leaves the decision UNRESOLVED, and backup_once() keeps
    refusing to publish until it is. `auto_yes` is a test seam: None drives
    both real console prompts; True/False answers both non-interactively
    (mirrors what a human explicitly typing "y"/"n" to every prompt would
    produce - never a stand-in for silence) and is also how
    apply_pending_replica_restore() below drives this.

    PART 4 NEW P1 (round 3 review): an existing decision used to short-
    circuit everything below unconditionally - including the case where
    the local ledger has since gone missing/empty (disk issue, deleted
    AppData, a freshly re-created empty ledger). That silently bypassed
    recovery, and the empty ledger then went on to get auto-published
    over the populated remote (see backup_once()'s own guard against
    that). A decision now only short-circuits when it does NOT contradict
    the ledger's current state - recorded with data and still has data,
    or recorded as genuinely empty and still is. A "restored"/populated
    decision whose ledger has since become empty re-runs this whole
    lookup/offer exactly as if nothing had ever been decided."""
    home = Path(home or runtime.data_dir())
    recovered = resume_or_rollback_pending_restore(home)
    if recovered:
        print("[restore] recovered from an interrupted restore: %s" % recovered)

    decision = _load_json(home / RESTORE_DECISION_FILE)
    ledger_empty = _local_ledger_is_empty(home)
    if decision is not None:
        ledger_lost_since_decision = (
            not decision.get("ledger_empty_at_decision", False) and ledger_empty)
        if not ledger_lost_since_decision:
            return recovered
        print("[restore] local ledger is empty although the recorded decision "
              "was made with data present - re-checking for a restore")

    identity = onboarding.load_identity(home)
    if identity is None:
        return recovered  

    key, hwid = identity["key"], http.machine_hwid()


    manifest = None
    if ledger_empty:
        try:
            status, body = http.api("mydata/manifest", key=key, hwid=hwid)
            if status == 200:
                manifest = body
        except (urllib.error.URLError, OSError):
            return recovered  

    offerable = manifest is not None
    if offerable:
        if auto_yes is None:
            m_entries = manifest["manifest"]["entries"]
            n_syms = len({e["symbol"] for e in m_entries if e["type"] == "bars_month"}
                         | {s for e in m_entries if e["type"] == "ledger"
                            for s in (e.get("bar_symbols") or []) if isinstance(s, str)})
            has_ledger = any(e["type"] == "ledger" for e in m_entries)
            print("Restore your data (%d symbol(s)%s)? [y/N] " %
                  (n_syms, ", with your run ledger" if has_ledger else ""), end="")
            wants_restore = _read_yes_no()
        else:
            wants_restore = bool(auto_yes)
        if wants_restore:
            result = perform_restore(home, key, hwid, manifest["n"], manifest)
            _record_restore_decision(home, "restored")
            print("[restore] done: %s" % result)
            if result.get("redownload_symbols"):
                print("[restore] price data is not backed up - re-download it in the "
                      "app (Re-download button): %s" % ", ".join(result["redownload_symbols"]))
            return result


    if auto_yes is None:
        print("No backup will be restored on this install. Start empty - "
              "use this machine's own local data as the backup from now "
              "on? [y/N] ", end="")
        wants_start_empty = _read_yes_no()
    else:
        wants_start_empty = bool(auto_yes)

    if wants_start_empty:
        _record_restore_decision(home, "start_empty")
    return recovered


def mark_replica_restore_pending(home: "Path | None" = None) -> None:
    """PART 4 finding #6 (round 2 review): bind the request to the local
    generation it was made against, so a LATER apply can tell whether
    anything local changed since (a new run saved, a crash-recovery
    rollback landing somewhere else) and must re-confirm instead of
    silently restoring over it."""
    home = Path(home or runtime.data_dir())
    _write_atomic(home / REPLICA_PENDING_FILE, json.dumps({
        "requested_at": datetime.now(timezone.utc).isoformat(),
        "local_generation": _local_generation_fingerprint(home),
    }).encode("utf-8"))


def apply_pending_replica_restore(home: "Path | None" = None) -> "dict | None":
    """Called once at startup, before offer_restore_if_needed()'s own
    empty-ledger gate - a replica update is explicit and may overwrite a
    non-empty local ledger (the pre-restore copy still protects it).

    PART 4 P2 finding (round 1): the marker used to be deleted BEFORE
    identity loading, manifest retrieval or a successful restore - a
    transient failure anywhere in that sequence silently lost the
    requested update. The marker now survives everything except a
    restore that actually completes, so the next startup retries
    automatically.

    PART 4 finding #6 (round 2): but "retries automatically" is itself
    unsafe if local data changed in the meantime - a user who saved new
    runs after the failed attempt would have them silently discarded by
    an old request finally succeeding. The marker is bound to the local
    generation at request time (mark_replica_restore_pending); if that
    fingerprint no longer matches, this stale request is refused rather
    than auto-applied - the button must be clicked again to confirm."""
    home = Path(home or runtime.data_dir())
    marker_path = home / REPLICA_PENDING_FILE
    marker = _load_json(marker_path)
    if marker is None:
        return None

    recovered = resume_or_rollback_pending_restore(home)

    current = _local_generation_fingerprint(home)
    if marker.get("local_generation") != current:
        print("[replica-update] local data changed since this update was "
              "requested - not auto-restoring; click Update again to confirm.")
        marker_path.unlink(missing_ok=True)
        return recovered

    identity = onboarding.load_identity(home)
    if identity is None:
        return recovered  
    key, hwid = identity["key"], http.machine_hwid()
    try:
        status, manifest = http.api("mydata/manifest", key=key, hwid=hwid)
    except (urllib.error.URLError, OSError):
        return recovered  
    if status != 200:
        return recovered  
    result = perform_restore(home, key, hwid, manifest["n"], manifest)
    _record_restore_decision(home, "restored")
    marker_path.unlink(missing_ok=True)  
    print("[replica-update] done: %s" % result)
    return result
