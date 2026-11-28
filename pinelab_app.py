
"""Local Pine Lab runtime and service integration."""
import multiprocessing
import os
import sys

multiprocessing.freeze_support()


for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


def _exit_with_onefile_parent():
    """PyInstaller onefile = bootloader parent + this Python child. Killing
    only the bootloader orphans this process, which keeps the Job Object (and
    so the whole app) alive (e2e 2026-10-07, step e; pyinstaller#2533).
    Watch the parent and exit with it; our job handle then closes and
    KILL_ON_JOB_CLOSE takes every child down."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    import ctypes
    import threading
    from ctypes import wintypes

    class PE32(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PE32))
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)          
    entries, e = {}, PE32()
    e.dwSize = ctypes.sizeof(PE32)
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        entries[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile)
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    parent = entries.get(os.getpid(), (0, ""))[0]
    if not parent or entries.get(parent, (0, ""))[1].lower() != os.path.basename(sys.executable).lower():
        return                                            
    h = k32.OpenProcess(0x00100000, False, parent)        
    if not h:
        return

    def watch():
        k32.WaitForSingleObject(h, 0xFFFFFFFF)
        os._exit(1)
    threading.Thread(target=watch, name="pinelab-parent-watch", daemon=True).start()


def _arg_value(argv, flag):
    if flag in argv:
        i = argv.index(flag)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def main() -> int:
    argv = sys.argv[1:]

    if "--engine" in argv:
        import pinelab_runtime
        pinelab_runtime.run_engine_mode()
        return 0

    if "--pyne" in argv:
        import pinelab_runtime
        i = argv.index("--pyne")
        return pinelab_runtime.run_pyne_mode(argv[i + 1:])

    if "--fetch-symbol" in argv:
        import pinelab_runtime
        i = argv.index("--fetch-symbol")
        symbol = argv[i + 1] if i + 1 < len(argv) else None
        bars_dir = _arg_value(argv, "--bars-dir")
        if not symbol or not bars_dir:
            print("--fetch-symbol requires a symbol and --bars-dir", file=sys.stderr)
            return 2
        return pinelab_runtime.run_fetch_symbol_mode(symbol, bars_dir)

    if "--run" in argv:
        import pinelab_runtime
        nonce = _arg_value(argv, "--nonce")
        manifest_sha256 = _arg_value(argv, "--manifest-sha256")
        supervisor_port = _arg_value(argv, "--supervisor-port")
        probe_port = _arg_value(argv, "--probe-port")
        missing = [name for name, val in (
            ("--nonce", nonce), ("--manifest-sha256", manifest_sha256),
            ("--supervisor-port", supervisor_port), ("--probe-port", probe_port))
            if val is None]
        if missing:
            print("--run requires %s" % ", ".join(missing), file=sys.stderr)
            return 2
        return pinelab_runtime.run_mode(
            nonce=nonce, manifest_sha256=manifest_sha256,
            supervisor_port=int(supervisor_port), probe_port=int(probe_port))

    if not getattr(sys, "frozen", False):


        import pinelab_local
        return pinelab_local.main()


    _exit_with_onefile_parent()
    try:
        import pinelab_supervisor
    except ImportError as exc:
        print("PineLab cannot start: pinelab_supervisor is not available "
              "(%s). This build is missing the supervisor component." % exc,
              file=sys.stderr)
        return 3
    return pinelab_supervisor.main()


if __name__ == "__main__":
    sys.exit(main())
