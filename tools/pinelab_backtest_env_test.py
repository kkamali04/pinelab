"""Real synthetic execution, child environment and final-artifact AST guards.

Uses an isolated profile and original generic example. Planted credentials are
fake. These checks establish defense in depth, not an OS sandbox boundary.
"""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FAKE = {name: "planted-test-value" for name in (
    "ALPACA_API_KEY", "ALPACA_SECRET_KEY", "PINELAB_ENGINE_ACCESS_TOKEN",
    "PINELAB_ENGINE_NONCE", "PINELAB_JWT_SECRET", "PINELAB_VIEWER_TOKEN",
    "PINELAB_SYNC_KEY", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_URL")}

STUB = '''import os, subprocess, sys
from pathlib import Path
Path(sys.argv[1]).write_text("\\n".join(sorted(os.environ)), encoding="utf-8")
sys.exit(subprocess.run(sys.argv[2].split("\\x1f") + sys.argv[3:], env=dict(os.environ)).returncode)
'''

def check(name, condition):
    if not condition:
        raise AssertionError(name)
    print("PASS " + name, flush=True)

def main():
    import pinelab_local as local
    with tempfile.TemporaryDirectory(prefix="pinelab-execution-security-") as td:
        home = Path(td)
        local.write_dataset(home, "DEMO", local.demo_rows(), synthetic=True)
        work = home / "bot-workdir"
        (work / "scripts").mkdir()
        os.environ.update(FAKE)
        os.environ.update({"PINELAB_HOME": td, "PINELAB_WORKDIR": str(work),
            "PINELAB_DB": str(home / "test.db"), "PINELAB_TMP_DIR": str(home / "tmp"),
            "PINELAB_COMMUNITY_MODE": "1"})
        sys.path.insert(0, str(ROOT / "viewer/api"))
        import engine
        family = engine.default_family()
        stub, keys_file = home / "env_probe.py", home / "keys.txt"
        stub.write_text(STUB, encoding="utf-8")
        real_cmd = list(engine.PYNE_CMD)
        engine.PYNE_CMD = [sys.executable, str(stub), str(keys_file), "\x1f".join(real_cmd)]
        allowed = set(engine.PYNE_ENV_ALLOW) | {"PYTHONIOENCODING"}
        def run(params=None):
            keys_file.unlink(missing_ok=True)
            result = asyncio.run(engine.run_backtest("DEMO", params or {}, family))
            keys = set(keys_file.read_text(encoding="utf-8").splitlines()) if keys_file.exists() else set()
            return result, keys
        result, keys = run()
        check("real generic example executes under allowlist", result.get("failed") is False and result["trades"] > 0)
        check("child environment contains only allowed names", bool(keys) and keys <= allowed)
        check("no planted credential names reach execution", not keys.intersection(FAKE))
        check("Windows interpreter receives system root", os.name != "nt" or "SYSTEMROOT" in keys)
        declared = engine.family_spec(family)
        length = next(name for name in declared if name.endswith("length"))
        overridden = declared[length]["default"] + 1
        result, keys = run({length: overridden})
        check("effective tunable is recompiled and executed", result.get("failed") is False and result["params"][length] == overridden)
        check("override retains environment boundary", bool(keys) and keys <= allowed and not keys.intersection(FAKE))
        original = engine.build_script
        def tampered(params, dest, selected=engine.DEFAULT_FAMILY):
            original(params, dest, selected)
            with dest.open("a", encoding="utf-8") as stream:
                stream.write("\nimport os\n")
        engine.build_script = tampered
        try:
            result, keys = run()
        finally:
            engine.build_script = original
        check("tampered final artifact is refused by AST gate", result.get("failed") and "AST" in result.get("reason", ""))
        check("tampered artifact never launches child", not keys_file.exists())
        check("rejected variant scripts are cleaned", not list((work / "scripts").glob("api_*")))
        import pinelab_runtime as runtime
        seen = {}
        original_popen, original_read = subprocess.Popen, runtime.read_alpaca_secrets
        def capture(argv, env=None, **kwargs):
            seen["keys"] = set(env or {})
            raise RuntimeError("captured fake launch")
        subprocess.Popen = capture
        runtime.read_alpaca_secrets = lambda home: ("fake-key", "fake-secret")
        try:
            try:
                runtime.spawn_fetch_symbol(home, "DEMO", str(home / "bars"))
            except RuntimeError:
                pass
        finally:
            subprocess.Popen, runtime.read_alpaca_secrets = original_popen, original_read
        check("separate fetch process still receives explicit provider credentials",
              {"ALPACA_API_KEY", "ALPACA_SECRET_KEY"} <= seen.get("keys", set()))
    print("Execution security checks passed (real engine; synthetic data).")

if __name__ == "__main__":
    main()