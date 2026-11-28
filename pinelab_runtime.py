"""Local Pine Lab runtime and service integration."""
import ctypes
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

APP_VERSION = "0.1.0"


def app_root() -> Path:
    """The bundled tree: _MEIPASS when frozen, this file's own dir in dev."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


ROOT = app_root()
VIEWER_DIR = ROOT / "viewer"
API_DIR = VIEWER_DIR / "api"
TOOLS_DIR = ROOT / "tools"
BOT_DIR = ROOT / "bot"


def data_dir() -> Path:
    """%LOCALAPPDATA%\\PineLab by default; PINELAB_HOME overrides for tests.
    Never next to the exe, never inside the PyInstaller bundle (Design A)."""
    home = os.environ.get("PINELAB_HOME")
    if home:
        return Path(home)
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "PineLab"


def empty_cwd_dir(home: Path) -> Path:
    """A fixed, never-written-into directory to launch external binaries from
    (R2.8). A child's cwd choosing a DLL search order is a real Windows
    footgun; an empty dir cannot resolve anything unintended."""
    p = home / "empty-cwd"
    p.mkdir(parents=True, exist_ok=True)
    return p


_ENV_ALLOW = ("SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "SystemDrive",
              "TEMP", "TMP", "TMPDIR", "NUMBER_OF_PROCESSORS",
              "PROCESSOR_ARCHITECTURE", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY",
              "https_proxy", "http_proxy", "no_proxy", "SSL_CERT_FILE")


def hygienic_env(extra_path_dirs=()) -> dict:
    """A fresh env dict, never a copy of a frozen process's os.environ: the
    PyInstaller bootloader prepends _MEIPASS-adjacent directories to PATH for
    ITSELF, and a child must not inherit a PATH that can shadow a real system
    binary with something bundled for this app's own use. PATH is rebuilt from
    the plain Windows system directories plus whatever this call explicitly
    names (e.g. the dir holding a verified pinned exe)."""
    env = {k: os.environ[k] for k in _ENV_ALLOW if os.environ.get(k)}
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    base = [sysroot, os.path.join(sysroot, "System32"),
            os.path.join(sysroot, "System32", "Wbem"),
            os.path.join(sysroot, "System32", "WindowsPowerShell", "v1.0")]
    env["PATH"] = os.pathsep.join([str(d) for d in extra_path_dirs] + base)
    env["PATHEXT"] = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD")
    return env


def _clear_dll_directory():
    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        except Exception:
            pass


def hygienic_run(argv, home: Path, timeout=20, extra_path_dirs=()):
    """Run an external binary with R2.8 hygiene. argv[0] must already be an
    absolute, verified path - this function does not resolve names on PATH."""
    if not os.path.isabs(argv[0]):
        raise ValueError("hygienic_run requires an absolute path: %r" % (argv[0],))
    _clear_dll_directory()
    return subprocess.run(
        argv, cwd=str(empty_cwd_dir(home)), env=hygienic_env(extra_path_dirs),
        capture_output=True, timeout=timeout, text=True, encoding="utf-8",
        errors="replace")


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _acl_user_only(path: Path) -> None:
    """Strip inherited ACEs and grant Full Control to the current user only.
    Defence in depth under DPAPI, which already scopes decryption to this
    Windows user+machine - this stops another LOCAL account from even
    reading the ciphertext bytes."""
    if os.name != "nt":
        return
    user = os.environ.get("USERNAME")
    if not user:
        return
    try:
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", "%s:(OI)(CI)F" % user],
            capture_output=True, timeout=15, text=True)
    except Exception as exc:
        print("WARNING: could not ACL %s: %s" % (path, exc), file=sys.stderr)


def dpapi_protect(plaintext: bytes) -> bytes:
    if os.name != "nt":
        raise OSError("DPAPI is Windows-only")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    c32 = ctypes.WinDLL("crypt32", use_last_error=True)
    buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    in_blob = _DATA_BLOB(len(plaintext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()
    ok = c32.CryptProtectData(ctypes.byref(in_blob), None, None, None, None,
                              0, ctypes.byref(out_blob))
    if not ok:
        raise OSError("CryptProtectData failed: %d" % ctypes.get_last_error())
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        k32.LocalFree(out_blob.pbData)


def dpapi_unprotect(ciphertext: bytes) -> bytes:
    if os.name != "nt":
        raise OSError("DPAPI is Windows-only")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    c32 = ctypes.WinDLL("crypt32", use_last_error=True)
    buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
    in_blob = _DATA_BLOB(len(ciphertext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()
    ok = c32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None,
                                0, ctypes.byref(out_blob))
    if not ok:
        raise OSError("CryptUnprotectData failed: %d" % ctypes.get_last_error())
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        k32.LocalFree(out_blob.pbData)


def secrets_dir(home: Path) -> Path:
    d = home / "secrets"
    is_new = not d.exists()
    d.mkdir(parents=True, exist_ok=True)
    if is_new:
        _acl_user_only(d)
    return d


def write_secret(home: Path, name: str, plaintext: str) -> None:
    """DPAPI-encrypt and write atomically (os.replace). No plaintext ever
    touches disk - not even transiently: the plaintext only ever exists in
    this process's memory and in the DATA_BLOB passed to CryptProtectData."""
    d = secrets_dir(home)
    blob = dpapi_protect(plaintext.encode("utf-8"))
    tmp = d / (name + ".dpapi.tmp")
    tmp.write_bytes(blob)
    os.replace(tmp, d / (name + ".dpapi"))


def read_secret(home: Path, name: str) -> "str | None":
    """None on ANY failure - missing file, wrong user, wrong machine, a
    corrupted blob. There is deliberately no plaintext fallback path; the
    caller must re-collect the secret from the user."""
    p = home / "secrets" / (name + ".dpapi")
    if not p.exists():
        return None
    try:
        return dpapi_unprotect(p.read_bytes()).decode("utf-8")
    except Exception:
        return None


def ensure_session_secret(home: Path) -> str:
    existing = read_secret(home, "session")
    if existing:
        return existing
    value = secrets.token_urlsafe(32)
    write_secret(home, "session", value)
    return value


def _assistant_codex_module():
    if str(VIEWER_DIR) not in sys.path:
        sys.path.insert(0, str(VIEWER_DIR))
    import assistant_codex  
    return assistant_codex


def spawn_job_contained(argv, env: dict, cwd: str):
    """Spawn argv[0] suspended, put it in a kill-on-close Windows Job Object,
    resume it. Returns (Popen, job_handle_or_None). On POSIX, returns
    (Popen, None) with its own session so a group kill still reaches it."""
    if os.name != "nt":
        proc = subprocess.Popen(argv, env=env, cwd=cwd, start_new_session=True)
        return proc, None
    ac = _assistant_codex_module()
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP
          | getattr(subprocess, "CREATE_NO_WINDOW", 0) | ac._CREATE_SUSPENDED}
    proc = subprocess.Popen(argv, env=env, cwd=cwd, **kw)
    try:
        job = ac._new_job_for(proc.pid)
    except BaseException:
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:
            pass
        raise
    return proc, job


def _job_process_handles(job):
    """Keep synchronization handles to every current descendant before kill.

    Windows job accounting can reach ActiveProcesses=0 before the processes
    finish releasing their files and current directory. Waiting only on the
    venv launcher also misses its real interpreter and nested service jobs.
    """
    from ctypes import wintypes
    import pinelab_supervisor as supervisor
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handles = []
    size = 4096
    while True:
        data = ctypes.create_string_buffer(size)
        needed = wintypes.DWORD()
        if supervisor._k32.QueryInformationJobObject(job, 3, data, size, ctypes.byref(needed)):
            break
        error = ctypes.get_last_error()
        if error != 234 or size >= (1 << 20):  
            raise ctypes.WinError(error)
        size *= 2
    count = (wintypes.DWORD * 2).from_buffer(data)[1]
    for pid in (ctypes.c_size_t * count).from_buffer(data, 8):
        handle = kernel.OpenProcess(0x00100000, False, pid)  
        if handle:
            handles.append(handle)
        else:
            error = ctypes.get_last_error()
            if error != 87:  
                for existing in handles:
                    kernel.CloseHandle(existing)
                raise ctypes.WinError(error)
    return kernel, handles


def kill_job_contained(proc, job) -> None:
    """Stop the tree and wait for actual processes to release their resources."""
    kernel, handles = None, []
    snapshot_error = None
    if job is not None:
        try:
            kernel, handles = _job_process_handles(job)
        except OSError as exc:
            snapshot_error = exc
    try:
        if job is not None:
            ac = _assistant_codex_module()
            if not ac._k32.TerminateJobObject(job, 1):
                raise ctypes.WinError(ctypes.get_last_error())
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        if job is not None:
            import pinelab_supervisor
            deadline = time.monotonic() + 10
            for handle in handles:
                wait_ms = max(0, int((deadline - time.monotonic()) * 1000))
                if kernel.WaitForSingleObject(handle, wait_ms) != 0:
                    raise RuntimeError("A contained process did not finish terminating within 10 seconds")
            if not pinelab_supervisor._wait_job_empty(job, timeout_s=10):
                raise RuntimeError("Child process tree did not terminate within 10 seconds")
            if snapshot_error is not None:
                raise RuntimeError("Could not verify every contained process terminated") from snapshot_error
    finally:
        for handle in handles:
            kernel.CloseHandle(handle)


CODEX_VERSION = "0.160.0"
CODEX_RELEASE_TAG = "rust-v0.160.0"
CODEX_ASSET_NAME = "codex-x86_64-pc-windows-msvc.exe"
CODEX_SHA256 = "fdda5fa3cf3fb3d000b876720742857676293e4315e4b045fae6f8bd7e866d1d"
CODEX_DOWNLOAD_URL = (
    "https://github.com/openai/codex/releases/download/%s/%s"
    % (CODEX_RELEASE_TAG, CODEX_ASSET_NAME))


def _sha256_file(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def codex_exe_path(home: Path) -> Path:
    return home / "codex" / CODEX_ASSET_NAME


_CODEX_PROVISION_LOCK = threading.Lock()


def ensure_codex(home: Path, downloader=None) -> "Path | None":
    """Download codex.exe into PINELAB_HOME\\codex\\ if missing, verify its
    sha256 against the pin above, and re-verify an EXISTING file every call
    (R1.10: "re-hash before every launch"). Returns the verified absolute
    path, or None if no verified binary is available (fail closed - never
    runs an unverified exe). `downloader` is a test seam: a callable
    (url, dest_path) -> None, defaulting to urllib.
    """
    dest = codex_exe_path(home)
    with _CODEX_PROVISION_LOCK:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            if _sha256_file(dest) == CODEX_SHA256:
                return dest
            print("WARNING: %s failed its pinned sha256 re-check; removing it"
                  % dest, file=sys.stderr)
            dest.unlink()
        fetch = downloader or _default_downloader
        fd, tmp_name = tempfile.mkstemp(
            prefix=CODEX_ASSET_NAME + ".", suffix=".download", dir=str(dest.parent))
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            fetch(CODEX_DOWNLOAD_URL, tmp)
        except Exception as exc:
            print("WARNING: codex download failed: %s" % exc, file=sys.stderr)
            tmp.unlink(missing_ok=True)
            return None
        digest = _sha256_file(tmp)
        if digest != CODEX_SHA256:
            print("REFUSING: downloaded codex sha256 %s != pinned %s"
                  % (digest, CODEX_SHA256), file=sys.stderr)
            tmp.unlink(missing_ok=True)
            return None
        os.replace(tmp, dest)
        return dest


def _default_downloader(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"Accept": "application/octet-stream"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)


def wire_assistant_codex(home: Path) -> None:
    """Verify and prepare isolated runtime resources without prompting."""
    ac = _assistant_codex_module()
    ac.set_codex_resolver(lambda: ensure_codex(home))


TAILSCALE_EXE = r"C:\Program Files\Tailscale\tailscale.exe"


def _tailscale_exe() -> "str | None":
    return TAILSCALE_EXE if os.path.isfile(TAILSCALE_EXE) else None


def tailscale_public_origin(home: Path) -> "str | None":
    """https://<tailnet DNS name> from `tailscale status --json`, or None if
    tailscale is absent or the call fails. Never raises."""
    exe = _tailscale_exe()
    if not exe:
        return None
    try:
        res = hygienic_run([exe, "status", "--json"], home, timeout=15,
                            extra_path_dirs=(os.path.dirname(exe),))
    except Exception:
        return None
    if res.returncode != 0:
        return None
    try:
        data = json.loads(res.stdout)
        dns = (data.get("Self") or {}).get("DNSName") or ""
    except Exception:
        return None
    dns = dns.rstrip(".")
    return "https://%s" % dns if dns else None


def tailscale_serve_hint(home: Path, port: int) -> "str | None":
    """None if `tailscale serve` already publishes `port`; else the one
    command to print, per Design A."""
    exe = _tailscale_exe()
    if not exe:
        return None
    try:
        res = hygienic_run([exe, "serve", "status", "--json"], home, timeout=15,
                            extra_path_dirs=(os.path.dirname(exe),))
    except Exception:
        return None
    if res.returncode != 0:
        return "tailscale serve --bg %d" % port
    try:
        data = json.loads(res.stdout) or {}
    except Exception:
        return "tailscale serve --bg %d" % port
    blob = json.dumps(data)
    if (":%d" % port) in blob or ('"%d"' % port) in blob:
        return None
    return "tailscale serve --bg %d" % port


def common_engine_env(home: Path, engine_port: int) -> dict:
    return {
        "PINELAB_DB": str(home / "pine-lab.db"),
        "PINELAB_WORKDIR": str(home / "bot-workdir"),
        "PINELAB_TMP_DIR": str(home / "engine-tmp"),
        "PINELAB_ENGINE_URL": "http://127.0.0.1:%d" % engine_port,
    }


def run_engine_mode() -> None:
    """--engine: this exe serves the FastAPI backtest engine on uvicorn."""
    import uvicorn
    sys.path.insert(0, str(API_DIR))
    port = int(os.environ.get("PINELAB_ENGINE_PORT", "8810"))
    uvicorn.run("main:app", host="127.0.0.1", port=port, log_level="info")


def patch_pynecore_windows_rename() -> None:
    """pynecore 45bc810 sizes its FileRenameInfoEx buffer as offset+name bytes:
    no room for the struct tail or a NUL, so Windows reads past the end and
    appends junk to the new name ("AAPLM_5m.ohlcvऊ؁"; seen as
    "ohlcvv"). Every first-time CSV->.ohlcv conversion then fails with "Data
    file not found". Measured 2026-10-08; this replaces only the buffer size.
    ponytail: drop when the pinned pynecore fixes _replace_file_windows."""
    if sys.platform != "win32":
        return
    import ctypes
    from pynecore.core import _file_io as fio

    def _replace_file_windows(source, destination) -> None:
        handle = fio._kernel32.CreateFileW(
            str(source), fio._DELETE | fio._SYNCHRONIZE,
            fio._FILE_SHARE_READ | fio._FILE_SHARE_WRITE | fio._FILE_SHARE_DELETE,
            None, fio._OPEN_EXISTING, fio._FILE_ATTRIBUTE_NORMAL, None)
        if handle == fio._INVALID_HANDLE_VALUE:
            raise ctypes.WinError(ctypes.get_last_error())
        name = os.path.abspath(str(destination)).encode("utf-16-le")
        offset = fio._FileRenameInfo.file_name.offset
        buf = ctypes.create_string_buffer(ctypes.sizeof(fio._FileRenameInfo) + len(name) + 2)
        info = ctypes.cast(buf, ctypes.POINTER(fio._FileRenameInfo)).contents
        info.flags = fio._FILE_RENAME_REPLACE_IF_EXISTS | fio._FILE_RENAME_POSIX_SEMANTICS
        info.root_directory = None
        info.file_name_length = len(name)
        ctypes.memmove(ctypes.addressof(buf) + offset, name, len(name))
        try:
            if not fio._kernel32.SetFileInformationByHandle(
                    handle, fio._FILE_RENAME_INFO_EX, buf, len(buf)):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            fio._kernel32.CloseHandle(handle)

    fio._replace_file_windows = _replace_file_windows


def run_pyne_mode(argv) -> int:
    """--pyne <args...>: dispatch straight into pynecore's own Typer CLI, so
    the frozen exe needs no separate pyne.exe (engine.py's PYNE_CMD picks this
    branch automatically when sys.frozen is set)."""
    patch_pynecore_windows_rename()
    from pynecore.cli import app as pyne_app
    sys.argv = [sys.argv[0]] + list(argv)
    pyne_app()
    return 0


def wait_for_port(host: str, port: int, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            time.sleep(0.25)
    return False


def port_is_free(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return False
    except OSError:
        return True


def self_exe_argv(mode_flag: str, extra=()) -> list:
    """argv to re-invoke THIS app in another mode. Frozen: sys.executable IS
    PineLab.exe, which dispatches on argv itself. Dev: sys.executable is the
    bare python.exe/py.exe interpreter, which also needs the script path -
    without it this is `python.exe --engine`, which python rejects as an
    unknown interpreter option before pinelab_app.py ever runs."""
    if getattr(sys, "frozen", False):
        return [sys.executable, mode_flag] + list(extra)
    return [sys.executable, str(ROOT / "pinelab_app.py"), mode_flag] + list(extra)


def read_alpaca_secrets(home: Path) -> "tuple[str, str] | tuple[None, None]":
    """Local Pine Lab runtime and service integration."""
    key = read_secret(home, "alpaca_key")
    secret = read_secret(home, "alpaca_secret")
    return (key, secret) if (key and secret) else (None, None)


def run_fetch_symbol_mode(symbol: str, bars_dir: str) -> int:
    """--fetch-symbol <SYM> --bars-dir <dir>: the add-symbol route's actual
    fetch, run as a short-lived CHILD process (self_exe_argv) so its env can
    carry the ONE caller's decrypted Alpaca key without ever mutating this
    (parent) process's os.environ - two concurrent viewer requests on
    different threads must never race over a process-wide credential.

    Reuses bot/data.py's own fetch() unchanged (DEFAULT_FEED, pagination,
    the one-variable credential reader) - no second fetcher. Prints exactly
    one machine-readable line so the parent (viewer/server.py's add-symbol
    job thread, reading this process's stdout) can tell a missing key, a
    rejected key, and an unknown symbol apart without parsing prose."""
    if str(BOT_DIR) not in sys.path:
        sys.path.insert(0, str(BOT_DIR))
    import data as bot_data  
    try:
        path = bot_data.fetch(symbol, bars_dir=bars_dir, raise_errors=True)
    except bot_data.NoCredentials:
        print("FETCH_ERROR no_credentials")
        return 2
    except bot_data.AlpacaRejected as exc:
        print("FETCH_ERROR alpaca_rejected %d" % exc.status)
        return 3
    except bot_data.NoBarsReturned:
        print("FETCH_ERROR no_data")
        return 4
    except Exception as exc:
        print("FETCH_ERROR unknown %s" % type(exc).__name__)
        return 5
    print("FETCH_OK %s" % path)


    return 0


def spawn_fetch_symbol(home: Path, symbol: str, bars_dir: str):
    """Local Pine Lab runtime and service integration."""
    argv = self_exe_argv("--fetch-symbol", [symbol, "--bars-dir", bars_dir])
    env = dict(os.environ)
    alpaca_key, alpaca_secret = read_alpaca_secrets(home)
    if alpaca_key and alpaca_secret:
        env["ALPACA_API_KEY"] = alpaca_key
        env["ALPACA_SECRET_KEY"] = alpaca_secret
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(
            subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(
        argv, env=env, cwd=str(home), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, **kw)


def spawn_engine(home: Path, engine_port: int):
    """R1.9. Returns (proc, job, engine_nonce, engine_token). Caller kills
    with kill_job_contained(). engine_nonce is a per-launch secret handed to
    the child via PINELAB_ENGINE_NONCE and never anywhere else; the engine's
    own GET /engine-ready route echoes it back (viewer/api/main.py), so
    run_mode() can prove the candidate it is about to commit is THIS spawned
    process and not a stale/unrelated one already listening on the port
    (round-2 review finding: /ledger alone cannot distinguish the two).

    engine_token is a SEPARATE per-launch secret (M1, security audit
    2026-10-08): where engine_nonce only ever proves identity to THIS
    function's own health probe, engine_token is the credential every
    caller - the probe below, the viewer's proxy, the boot ledger check -
    must present on every engine request for as long as this launch lives.
    The caller must also set it into ITS OWN os.environ (not just pass it
    along) before importing viewer/server.py, which reads
    PINELAB_ENGINE_ACCESS_TOKEN as a module-level constant at import time."""
    argv = self_exe_argv("--engine")
    env = dict(os.environ)
    env.update(common_engine_env(home, engine_port))
    env["PINELAB_HOME"] = str(home)
    env["PINELAB_ENGINE_PORT"] = str(engine_port)
    engine_nonce = secrets.token_hex(16)
    env["PINELAB_ENGINE_NONCE"] = engine_nonce
    engine_token = secrets.token_hex(32)
    env["PINELAB_ENGINE_ACCESS_TOKEN"] = engine_token


    alpaca_key, alpaca_secret = read_alpaca_secrets(home)
    if alpaca_key and alpaca_secret:
        env["ALPACA_API_KEY"] = alpaca_key
        env["ALPACA_SECRET_KEY"] = alpaca_secret
    (home / "bot-workdir" / "data").mkdir(parents=True, exist_ok=True)
    (home / "bot-workdir" / "scripts").mkdir(parents=True, exist_ok=True)
    ensure_ledger(home / "pine-lab.db")
    proc, job = spawn_job_contained(argv, env, str(home))
    return proc, job, engine_nonce, engine_token


def _assert_engine_is_candidate(mod, proc, engine_nonce: str, db_path: Path,
                                 engine_token: "str | None" = None) -> "str | None":
    """Round-2 review finding: prove the health receipt is about to commit
    for the engine THIS run_mode() call just spawned, not a stale/unrelated
    process already listening on the port with the same ledger path. Returns
    None if the candidate engine is confirmed; else a plain reason string.
    Fails CLOSED - any ambiguity (unreachable, mismatched nonce, mismatched
    db, dead process) is a reason, never a pass."""
    if proc.poll() is not None:
        return "spawned engine process already exited"
    try:
        req = urllib.request.Request(mod.ENGINE_BASE + "/engine-ready")


        if engine_token:
            req.add_header("x-pinelab-engine-token", engine_token)
        with mod._ENGINE_OPENER.open(req, timeout=5) as r:
            payload = json.loads(r.read(mod.ENGINE_MAX_RESPONSE + 1).decode("utf-8"))
    except Exception as exc:
        return "engine-ready probe failed: %s" % exc
    if payload.get("nonce") != engine_nonce:
        return "engine-ready nonce does not match this launch (stale engine on the port)"
    try:
        theirs = os.path.realpath(payload.get("db") or "")
    except Exception:
        theirs = ""
    if os.path.normcase(theirs) != os.path.normcase(os.path.realpath(str(db_path))):
        return "engine-ready reports a different ledger path"
    return None


def _import_viewer_server():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "pinelab_viewer_server", str(VIEWER_DIR / "server.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pinelab_viewer_server"] = mod
    spec.loader.exec_module(mod)
    return mod


def ensure_ledger(db_path: Path) -> None:
    """Create a fresh install's ledger from the bundled db/schema.sql. Built
    in a temp file and moved into place, so an interrupted first run never
    leaves a half-created ledger that later starts would trust."""
    if db_path.exists():
        return
    tmp = db_path.with_name(db_path.name + ".creating")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(str(tmp))
    try:
        con.executescript((app_root() / "db" / "schema.sql").read_text(encoding="utf-8"))
        con.commit()
    finally:
        con.close()
    os.replace(tmp, db_path)


def current_schema_version(home: Path) -> int:
    """Local Pine Lab runtime and service integration."""
    db_path = Path(home) / "pine-lab.db"
    if not db_path.exists():
        return 0


    con = sqlite3.connect(
        "file:%s?mode=ro" % str(db_path).replace("\\", "/"), uri=True, timeout=5)
    try:
        row = con.execute("PRAGMA user_version").fetchone()
        return int(row[0]) if row else 0
    finally:
        con.close()


def _db_opens(path: Path) -> bool:
    try:
        con = sqlite3.connect(str(path), timeout=5)
        try:
            row = con.execute("PRAGMA quick_check").fetchone()
            return bool(row) and row[0] == "ok"
        finally:
            con.close()
    except Exception:
        return False


def _post_health(supervisor_port: int, nonce: str, manifest_sha256: str) -> "dict | None":
    """R2.4 client side: one JSON POST over loopback, no files. Returns the
    parsed body on HTTP 200, else None (never raises past this function)."""
    body = json.dumps({"nonce": nonce, "manifest_sha256": manifest_sha256,
                       "version": APP_VERSION}).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:%d/health" % supervisor_port, data=body, method="POST",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError):
        return None


def running_version() -> str:
    """"<version> (r<release_no>)" compiled into this exe by build.ps1
    (pinelab_build.py); the dev default in an unfrozen run."""
    try:
        import pinelab_build
        return "%s (r%s)" % (pinelab_build.VERSION, pinelab_build.RELEASE_NO)
    except Exception:
        return APP_VERSION


def run_mode(nonce: str, manifest_sha256: str, supervisor_port: int, probe_port: int) -> int:
    """Verify and prepare isolated runtime resources without prompting."""
    home = data_dir()
    home.mkdir(parents=True, exist_ok=True)
    secrets_dir(home)

    jwt_secret = ensure_session_secret(home)
    os.environ["PINELAB_JWT_SECRET"] = jwt_secret
    os.environ["PINELAB_2FA"] = "0"
    os.environ["PINELAB_BIND"] = "127.0.0.1"
    os.environ["PINELAB_ACCOUNTS_DB"] = str(home / "pine-lab-accounts.db")
    os.environ.setdefault("PINELAB_BARS_DIR", str(home / "bars"))
    os.environ.setdefault("PINELAB_TRADES_DIR", str(home / "trades"))
    os.environ.setdefault("PINELAB_CODEX_HOMES", str(home / "codex-homes"))
    origin = tailscale_public_origin(home)
    if origin:
        os.environ["PINELAB_PUBLIC_ORIGIN"] = origin
        hint = tailscale_serve_hint(home, int(os.environ.get("PINELAB_PORT", "8787")))
        if hint:
            print("Run this once to reach PineLab from your phone:\n  %s" % hint)
    wire_assistant_codex(home)


    os.environ.setdefault("PINELAB_APP_VERSION", running_version())

    engine_port = int(os.environ.get("PINELAB_ENGINE_PORT", "8810"))
    common = common_engine_env(home, engine_port)
    os.environ.update(common)

    proc, job, engine_nonce, engine_token = spawn_engine(home, engine_port)


    os.environ["PINELAB_ENGINE_ACCESS_TOKEN"] = engine_token
    committed = False
    probe_server = None
    mod = None
    try:
        if not wait_for_port("127.0.0.1", engine_port, timeout=30):
            print("engine did not come up within 30s", file=sys.stderr)
            return 1

        os.environ["PORT"] = str(probe_port)
        mod = _import_viewer_server()


        mod.configure_add_symbol(home, sys.modules[__name__])
        probe_server = mod._Server((mod.BIND_HOST, probe_port), mod.Handler)
        import threading
        probe_thread = threading.Thread(target=probe_server.serve_forever, daemon=True)
        probe_thread.start()
        if not wait_for_port("127.0.0.1", probe_port, timeout=15):
            print("viewer readiness probe did not come up", file=sys.stderr)
            return 1

        if not _db_opens(Path(common["PINELAB_DB"])):
            print("ledger DB did not open cleanly", file=sys.stderr)
            return 1


        try:
            mod.assert_same_ledger()
        except SystemExit as exc:
            print("ledger check failed before health receipt: %s" % exc, file=sys.stderr)
            return 1


        reason = _assert_engine_is_candidate(
            mod, proc, engine_nonce, Path(common["PINELAB_DB"]), engine_token)
        if reason is not None:
            print("refusing to commit: %s" % reason, file=sys.stderr)
            return 1

        receipt = _post_health(supervisor_port, nonce, manifest_sha256)
        if not receipt or receipt.get("commit") is not True:
            print("supervisor did not commit (nonce/manifest mismatch or no "
                  "response) - refusing to bind the public viewer port",
                  file=sys.stderr)
            return 1
        committed = True
    finally:
        if probe_server is not None:
            try:
                probe_server.shutdown()
                probe_server.server_close()
            except Exception:
                pass
        if not committed:
            kill_job_contained(proc, job)

    final_port = int(os.environ.get("PINELAB_PORT", "8787"))
    if not port_is_free("127.0.0.1", final_port):
        print("port %d already in use" % final_port, file=sys.stderr)
        kill_job_contained(proc, job)
        return 1
    mod.PORT = final_port
    try:
        import pinelab_activity
        pinelab_activity.note_app_start(Path(common["PINELAB_DB"]))
    except Exception as exc:
        print("[activity] start not noted: %s" % type(exc).__name__, file=sys.stderr)
    try:


        import pinelab_update
        pinelab_update.start_periodic_checks(home)
    except Exception as exc:
        print("[update] checker not started: %s" % type(exc).__name__, file=sys.stderr)
    try:


        import pinelab_sync
        pinelab_sync.start_scheduler(home)
    except Exception as exc:
        print("[sync] scheduler not started: %s" % type(exc).__name__, file=sys.stderr)
    try:
        mod.assert_auth_is_safe_for_this_bind()
        mod.print_ledger_scope()
        server = mod._Server((mod.BIND_HOST, final_port), mod.Handler)
        print("Pine-lab chart viewer running at http://localhost:%d/" % final_port)
        if not os.environ.get("PINELAB_NO_BROWSER"):

            import threading, webbrowser
            threading.Timer(1.0, webbrowser.open,
                            ("http://127.0.0.1:%d/" % final_port,)).start()
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        kill_job_contained(proc, job)
    return 0
