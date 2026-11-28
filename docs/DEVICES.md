# Choose a device setup

Only the Windows source path has local end-to-end test evidence. A browser UI
does not establish that the backend or Assistant runs on every operating system.

| Device / goal | Agent route | Verified boundary |
|---|---|---|
| Windows computer | Install Git and uv; use the locked source launcher. | Local chart, engine, history and ChatGPT workflows tested; independent clean-PC and CI gates remain. |
| macOS or Linux computer | Inspect OS/architecture and prerequisites; attempt an isolated native source check when requested. | Native app and provider integration unverified. The tested embedded Codex executable pin is Windows x64. |
| iPhone, iPad, Android phone/tablet | Use the browser as a client of the running host computer. | Narrow desktop-browser layouts and HTTP guards tested; actual phone/transport/reconnect testing remains open. |
| Browser-only device / Chromebook | Connect to a user-controlled host. A Linux development environment is an experimental native-host route. | No native mobile/browser-only engine installation is provided. |
| Remote computer or ARM device | Treat browser-client use and native hosting as separate tasks; inspect compatibility. | No independent OS/architecture verification beyond the recorded Windows path. |

## Host computer

Read [Setup](SETUP.md) and preserve the locked Python 3.14/PyneCore environment.
The source command is the same entry point for compatibility investigations:

```sh
uv sync --frozen --no-dev
uv run --frozen --no-dev python pinelab_app.py
```

Windows also has `Start Pine Lab.cmd`. On another OS, run initial checks in a
scratch profile, retain errors and verify actual service shutdown. Do not
describe dependency installation alone as a working app. Check chart loading,
one synthetic engine result, retained replay and restart. Check optional
provider access separately; do not bypass the Windows CLI pin to claim success.

## Computer and phone

The host keeps data and performs computation. Use the explicit identity-gated
[Tailscale setup](SETUP.md#optional-computer-and-phone-setup), preserving existing
Serve mappings. The phone needs a browser and its own authenticated tailnet
connection; keep the host on and reachable. Expose only the viewer through the
documented private route, not the engine or public Funnel.

Test the actual client: chart, backtest, History, optional Assistant, background /
reconnect and host sleep. Record the client/device and transport checked. A small
desktop viewport is layout evidence only.

## Agent handover

Report host OS/architecture, client device, local/remote URL, persistent profile,
launch/stop commands, actual checks and blockers. Keep source installation,
provider sign-in and device/transport verification separate. The portable
[skills](../skills/README.md) can be read by any coding agent with file access;
their availability does not establish native application support on that device.
