"""Known source-Assistant CLI capability configuration, checked before launch.

This is a drift guard for one measured runtime/model combination, not an OS
sandbox or a general native-tool denylist. Do not add compatibility fallbacks.
"""
import hashlib
import json
import os
import platform
from pathlib import Path

VERSION = "0.169.0"
MODEL = "gpt-6.1-sol"
HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "assistant_cli_pin.json"
CATALOG = HERE / "assistant_model_catalog.json"
INSTALL = "npm install -g @openai/codex@" + VERSION
DISABLED_FEATURES = (
    "shell_tool", "unified_exec", "unified_exec_tty", "apps", "browser_use",
    "browser_use_external", "browser_use_full_cdp_access", "computer_use",
    "code_mode_host", "plugins", "remote_plugin", "memories", "multi_agent",
    "image_generation", "view_image", "hooks", "skill_search",
    "skill_mcp_dependency_install", "tool_suggest", "in_app_local_automation",
    "worktrees", "workspace_dependencies", "goals", "mentions_v2",
    "in_app_browser")


class PinError(Exception):
    """Refuse an unmeasured CLI installation before it can start."""


def _fail(reason):
    raise PinError("Assistant CLI check failed: " + reason + ". Install the tested "
                   "Windows x64 CLI with `" + INSTALL + "`, then restart Pine Lab. "
                   "See docs/SETUP.md. No alternate CLI or model was started.")


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _platform_key():
    return "win32-x64" if os.name == "nt" and platform.machine().lower() in ("amd64", "x86_64") else None


def checked_pin():
    """Check the installed source's manifest and frozen one-model catalog."""
    try:
        pin = json.loads(MANIFEST.read_text(encoding="utf-8"))
        if (set(pin) != {"schema", "version", "model", "catalog_sha256", "native", "provenance"}
                or pin["schema"] != 1 or pin["version"] != VERSION or pin["model"] != MODEL):
            _fail("the capability manifest does not match this source version")
        if _sha256(CATALOG) != pin["catalog_sha256"]:
            _fail("the frozen model catalog changed")
        catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
        models = catalog["models"]
        if (set(catalog) != {"models"} or len(models) != 1
                or models[0]["slug"] != MODEL
                or models[0]["tool_mode"] != "code_mode_only"
                or models[0]["experimental_supported_tools"] != []):
            _fail("the frozen model catalog has an unexpected capability configuration")
        native = pin["native"]["win32-x64"]
        if (set(native) != {"sha256", "size"} or not isinstance(native["size"], int)
                or native["size"] <= 0 or len(native["sha256"]) != 64
                or any(c not in "0123456789abcdef" for c in native["sha256"])):
            _fail("the native executable pin is invalid")
        return pin
    except PinError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        _fail("the capability manifest or frozen catalog is missing or invalid")


def resolve_native(entrypoint):
    """Resolve one PATH/npm install to verified native bytes; never run a wrapper.

    The native digest identifies the exact version, so no unverified executable
    is launched merely to ask it for a version string. Both standard nested and
    hoisted npm optional-package layouts are supported within the same install.
    """
    pin = checked_pin()
    if _platform_key() != "win32-x64":
        _fail("this source Assistant has only been validated on Windows x64")
    if not entrypoint:
        _fail("Codex was not found on PATH")
    try:
        entry = Path(entrypoint).resolve(strict=True)
        if entry.suffix.lower() == ".exe":
            native = entry
        else:
            if entry.name.lower() not in ("codex", "codex.cmd", "codex.ps1"):
                _fail("the Codex entry point is not a recognized npm installation")
            package = entry.parent / "node_modules" / "@openai" / "codex"
            metadata = json.loads((package / "package.json").read_text(encoding="utf-8"))
            if metadata.get("name") != "@openai/codex" or metadata.get("version") != VERSION:
                _fail("the npm Codex package is not version " + VERSION)
            relative = Path("@openai") / "codex-win32-x64"
            packages = [package / "node_modules" / relative,
                        entry.parent / "node_modules" / relative]
            # An existing but invalid nested package is a mismatch, not a reason
            # to try a second installation or execute a different model/runtime.
            native_package = next((p for p in packages if p.exists()), None)
            if native_package is None:
                _fail("the npm Windows x64 native dependency is missing")
            metadata = json.loads((native_package / "package.json").read_text(encoding="utf-8"))
            if metadata.get("version") != VERSION + "-win32-x64":
                _fail("the npm native dependency is not version " + VERSION)
            native = native_package / "vendor" / "x86_64-pc-windows-msvc" / "bin" / "codex.exe"
        native = native.resolve(strict=True)
        expected = pin["native"]["win32-x64"]
        if native.stat().st_size != expected["size"] or _sha256(native) != expected["sha256"]:
            _fail("the native Codex executable does not match the tested " + VERSION + " bytes")
        return str(native)
    except PinError:
        raise
    except (OSError, ValueError, TypeError, AttributeError):
        _fail("the npm installation or native executable could not be verified")


def model_args():
    checked_pin()
    return ["-m", MODEL, "-c", 'model_provider="openai"',
            "-c", "model_catalog_json=" + json.dumps(str(CATALOG))]
