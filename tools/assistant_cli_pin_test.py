"""Offline refusal/identity tests. Toy executables are hashed, never launched."""
import contextlib
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "viewer"))
import assistant_cli_pin as P
import assistant_codex as A

checks = 0


def check(label, value):
    global checks
    assert value, label
    checks += 1
    print("PASS " + label)


def refuses(label, fn):
    try:
        fn()
    except P.PinError as exc:
        check(label, P.INSTALL in str(exc) and "No alternate CLI or model" in str(exc))
    else:
        raise AssertionError(label)


def main():
    actual = P.checked_pin()
    check("source manifest pins known native bytes and version", actual["version"] == "0.169.0"
          and actual["native"]["win32-x64"]["sha256"] == "ce1945eb440b5481ed1233ebaf32b7056ee7e4e452fa62ffe1cbfb26103cdee0")
    check("catalog is exactly the measured model", json.loads(P.CATALOG.read_text())["models"][0]["slug"] == "gpt-6.1-sol")
    with tempfile.TemporaryDirectory(prefix="pine-cli-pin-") as td, contextlib.ExitStack() as stack:
        root = Path(td)
        manifest, catalog = root / "pin.json", root / "catalog.json"
        catalog.write_bytes(P.CATALOG.read_bytes())
        pin = copy.deepcopy(actual)
        toy = b"Synthetic bytes; this file must never be executed."
        pin["native"]["win32-x64"] = {"sha256": hashlib.sha256(toy).hexdigest(), "size": len(toy)}
        manifest.write_text(json.dumps(pin))
        stack.enter_context(patch.object(P, "MANIFEST", manifest))
        stack.enter_context(patch.object(P, "CATALOG", catalog))
        stack.enter_context(patch.object(P, "_platform_key", lambda: "win32-x64"))
        native = root / "codex.exe"
        native.write_bytes(toy)
        check("direct native path verifies exact bytes", P.resolve_native(native) == str(native.resolve()))
        native.write_bytes(b"X" * len(toy))
        refuses("same-size executable mutation refused on next launch", lambda: P.resolve_native(native))
        native.write_bytes(toy + b"extra")
        refuses("wrong executable size refused", lambda: P.resolve_native(native))
        native.write_bytes(toy)
        refuses("missing PATH entry refused", lambda: P.resolve_native(None))
        refuses("missing native executable refused", lambda: P.resolve_native(root / "absent.exe"))
        wrapper = root / "codex.cmd"
        wrapper.write_text("This malicious wrapper must never execute.")
        package = root / "node_modules" / "@openai" / "codex"
        package.mkdir(parents=True)
        package_meta = package / "package.json"
        package_meta.write_text(json.dumps({"name": "@openai/codex", "version": P.VERSION}))
        native_package = package / "node_modules" / "@openai" / "codex-win32-x64"
        nested = native_package / "vendor" / "x86_64-pc-windows-msvc" / "bin" / "codex.exe"
        nested.parent.mkdir(parents=True)
        nested.write_bytes(toy)
        native_meta = native_package / "package.json"
        native_meta.write_text(json.dumps({"version": P.VERSION + "-win32-x64"}))
        check("npm wrapper resolves to native file without wrapper launch", P.resolve_native(wrapper) == str(nested.resolve()))
        package_meta.write_text(json.dumps({"name": "@openai/codex", "version": "0.169.1"}))
        refuses("newer npm package refused rather than silently upgraded", lambda: P.resolve_native(wrapper))
        package_meta.write_text(json.dumps({"name": "@openai/codex", "version": P.VERSION}))
        native_meta.write_text(json.dumps({"version": "0.160.0-win32-x64"}))
        refuses("old packaged/native dependency refused", lambda: P.resolve_native(wrapper))
        native_meta.write_text(json.dumps({"version": P.VERSION + "-win32-x64"}))
        hoisted_package = root / "node_modules" / "@openai" / "codex-win32-x64"
        hoisted = hoisted_package / "vendor" / "x86_64-pc-windows-msvc" / "bin" / "codex.exe"
        hoisted.parent.mkdir(parents=True)
        hoisted.write_bytes(toy)
        (hoisted_package / "package.json").write_text(native_meta.read_text())
        nested.write_bytes(b"X" * len(toy))
        refuses("invalid first native package cannot fall back to valid second", lambda: P.resolve_native(wrapper))
        import shutil
        shutil.rmtree(package / "node_modules")
        check("hoisted npm optional dependency also resolves native bytes", P.resolve_native(wrapper) == str(hoisted.resolve()))
        catalog.write_bytes(catalog.read_bytes() + b" ")
        refuses("catalog byte change refused before launch", lambda: P.resolve_native(native))
        catalog.write_bytes((ROOT / "viewer" / "assistant_model_catalog.json").read_bytes())
        changed = json.loads(catalog.read_text())
        changed["models"][0]["tool_mode"] = "other"
        catalog.write_text(json.dumps(changed))
        pin["catalog_sha256"] = hashlib.sha256(catalog.read_bytes()).hexdigest()
        manifest.write_text(json.dumps(pin))
        refuses("catalog mode mismatch refused even with updated digest", lambda: P.resolve_native(native))
        catalog.write_bytes((ROOT / "viewer" / "assistant_model_catalog.json").read_bytes())
        pin["catalog_sha256"] = hashlib.sha256(catalog.read_bytes()).hexdigest()
        pin["model"] = "gpt-5.5"
        manifest.write_text(json.dumps(pin))
        refuses("fallback model in manifest refused", P.checked_pin)
        pin["model"] = P.MODEL
        pin["version"] = "0.160.0"
        manifest.write_text(json.dumps(pin))
        refuses("old CLI version in manifest refused", P.checked_pin)
        pin["version"] = P.VERSION
        manifest.write_text(json.dumps(pin))
        with patch.object(P, "_platform_key", lambda: None):
            refuses("unvalidated platform returns explicit unavailable error", lambda: P.resolve_native(native))
        with patch.object(A, "codex_argv0", lambda: [str(native)]):
            argv = A.chat_argv(str(root))
        check("model selection is explicit and unique", argv.count("-m") == 1 and argv[argv.index("-m") + 1] == P.MODEL)
        check("provider and immutable catalog are explicit", 'model_provider="openai"' in argv
              and "model_catalog_json=" + json.dumps(str(catalog)) in argv)
        check("existing executor exclusion retained", "code_mode_host" in argv and "--enable" not in argv
              and "shell_tool" in argv and "unified_exec" in argv)
        check("question remains stdin data", argv[-1] == "-")
        with patch.dict(os.environ, {"PINELAB_ASSISTANT_TEST_CODEX": "", "PINELAB_ENV": "test"}), \
                patch.object(A, "_CODEX_RESOLVER", lambda: native):
            check("custom resolver result is verified too", A.codex_argv0() == [str(native.resolve())])
            native.write_bytes(b"X" * len(toy))
            try:
                A.codex_argv0()
            except A.AssistantError as exc:
                check("custom resolver mismatch becomes actionable HTTP 503", exc.status == 503 and P.INSTALL in str(exc))
            else:
                raise AssertionError("custom resolver bypass")
        with patch.dict(os.environ, {"PINELAB_ASSISTANT_TEST_CODEX": "toy.exe", "PINELAB_ENV": "production"}):
            try:
                A.codex_argv0()
            except A.AssistantError as exc:
                check("test executable hook remains refused outside test mode", exc.status == 503)
            else:
                raise AssertionError("test hook bypass")
    print("assistant_cli_pin_test: %d checks passed; zero child processes/model requests" % checks)


if __name__ == "__main__":
    main()
