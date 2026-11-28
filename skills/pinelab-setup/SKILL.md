---
name: pinelab-setup
description: Set up or diagnose Pine Lab by detecting the host/client device and choosing the tested Windows path, an experimental native host, or computer-plus-phone access. Use for onboarding, prerequisite checks and agent connection.
---

# Set up Pine Lab

Locate the repository containing `pinelab_app.py` and `pyproject.toml`; read its `AGENTS.md`, `docs/SETUP.md` and `docs/VALIDATION.md`. Resolve paths from that checkout rather than assuming the developer's filesystem.

Detect OS and architecture, and determine whether this device will host compute
or only open the browser UI. Read `docs/DEVICES.md` and infer desktop-only versus
computer-plus-phone mode from the request. Windows is locally tested. Treat
macOS/Linux/ARM native setup as compatibility work in scratch state, with real
checks and retained failures; do not equate dependency installation with support.
The tested embedded Codex executable pin is Windows x64. A phone/tablet/browser-only
device connects to a separate running host rather than installing the engine.

Use `uv sync --frozen --no-dev` and `uv run --frozen --no-dev python pinelab_app.py` for normal use. `Start Pine Lab.cmd` runs this workflow on Windows. Git and uv are prerequisites; uv can supply Python. Keep the exact PyneCore commit and locked Typer dependency. Do not independently upgrade a package to fix an import error before checking the lock/environment.

For testing, use `uv sync --frozen` and a separate profile, for example:

```powershell
uv run --frozen python pinelab_local.py --home "$env:TEMP\PineLab-agent-check" --port 8788 --no-browser
```

Choose an unused profile path/port; the example profile persists after the command. The launcher refuses concurrent use of a profile. Keep the launch process available for Ctrl+C, then verify both services stopped when testing shutdown.

Verify observable behavior: `/api/session` reports `local_mode`, DEMO is explicitly synthetic, bars render, a supported example/spec runs through PyneCore, markers/results agree, History replays that run, and restart retains saved work. HTTP 200 or a startup log alone is not completion. `uv run --frozen python -X utf8 tools/local_smoke_test.py` already exercises a bounded real-service path with temporary synthetic state; do not recreate it with mocks and call that equivalent evidence.

The optional Assistant uses the installed official Codex CLI. Follow `docs/SETUP.md` for the app-specific ChatGPT sign-in, keeping the human in control of verification codes. Check sign-in presence, then one actual answer before reporting model access. Never inspect/copy credentials or import a general Codex home. Charts/manual backtests work without an agent account.

Windows default state is `%LOCALAPPDATA%\PineLabCommunity`; resolve the launcher's actual profile on another host. Never silently point this workflow at a legacy profile. For CSV input, use the current importer: timestamped, ordered five-minute weekday RTH OHLCV, with explicit timezone offsets. Report its USD/$0.01 tick/point-value-one assumptions and unknown adjustment status.

For desktop plus phone, read `docs/AGENT-WORKFLOW.md` and the current optional Tailscale instructions in `docs/SETUP.md`. Default mode accepts direct loopback only. An explicitly configured `--tailscale-host` / `--tailscale-user` pair admits the intended Serve identity while keeping the backend loopback-only; enabling Serve alone does not authorize access. Do not weaken checks, use Funnel or expose the engine port. Report actual Serve and physical-phone checks separately from guard tests.

Finish with the launch command/profile, evidence actually observed, and any remaining model/provider/package/device checks. Keep credentials, real bars, logs and private research outside the source repository.
