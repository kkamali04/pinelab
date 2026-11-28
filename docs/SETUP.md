# Set up Pine Lab on Windows

The source app runs locally in a browser. It does not require an invitation, Pine Lab account, activation key, Supabase project or paid market-data account. Internet access is needed for the first dependency installation and for the optional ChatGPT Assistant. This source workflow is separate from the legacy packaged executable.

Start with [device setup routes](DEVICES.md) if you are using macOS, Linux, a
phone/tablet or a separate host computer. The instructions below are the tested
Windows host path. Phones use a running host; native non-Windows setup and actual
physical-device/transport checks remain unverified. Agents should begin with
[the bootstrap request](AGENT-BOOTSTRAP.md) and the setup skill.

## First launch

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Git](https://git-scm.com/downloads/win). Restart your terminal after installation. uv can install the required Python 3.14 interpreter automatically.
2. Put the source repository in a folder you can write to. Paths with spaces are supported.
3. Double-click **Start Pine Lab.cmd**. Keep its console open. It installs the locked dependencies, starts both services and opens the UI.
4. The **DEMO** symbol contains generated, synthetic prices. Click **Run Backtest** to try the generic EMA crossover example. Results open in the Strategy Tester. Use **History** to open retained runs. The community catalog contains this untuned example and your saved strategies, without the prototype's trader-specific families.
5. Click **Assistant** to connect ChatGPT and build a supported strategy in plain language. You can use the charts and backtests without connecting an agent.

The default address is **http://127.0.0.1:8787/**. If the browser did not open automatically, open that address while the launch console is running. A custom `--port` changes this address. For agent-led installation, use the [copyable setup request](AGENT-WORKFLOW.md#give-this-request-to-your-coding-agent).

From a terminal in the repository, the equivalent commands are:

```powershell
uv sync --frozen --no-dev
uv run --frozen --no-dev python pinelab_app.py
```

The first backtest can take longer while the engine converts its input. Keep the page open until it finishes. A failed engine run is reported as an error, rather than a successful result with zero trades.

## Connect the Assistant

1. On Windows x64, install [Node.js](https://nodejs.org/) if npm is not available, then install the tested CLI: `npm install -g @openai/codex@0.169.0`. This exact command is listed in the [official OpenAI changelog](https://learn.chatgpt.com/docs/changelog). Pine Lab verifies the native executable's pinned SHA256 before launching it and explicitly selects `gpt-6.1-sol`; it does not silently accept another CLI or model. Newer versions need separate validation.
2. Restart Pine Lab so it can find the newly installed CLI.
3. In the UI, click **Assistant → Sign in with ChatGPT**. Open the displayed verification link and enter the code there yourself. Never paste the code into a chat or issue. Some accounts require device-code authentication to be enabled in their security settings; follow the [official authentication guide](https://developers.openai.com/codex/auth/).
4. After the panel confirms sign-in, try **Preview a long-only strategy: the 9 EMA of close crosses above the 21 EMA of close, 1% stop, 2% target, regular hours only, end-of-day flat, no extra filters**. Resolve any clarification, review the displayed rules, then choose **Save & backtest**.
5. The Assistant records each tool operation. When the backtest finishes, choose **Show run on chart** to open its retained result. Ask about that result or compare compatible retained runs. Background work does not automatically replace the chart you are viewing.

Pine Lab gives the CLI its own per-profile home and uses the OS credential store. It does not copy a login from your existing Codex configuration. Signing out of ChatGPT in the Assistant affects this app's login. Questions and selected chart/run context go to ChatGPT when you send a message; local activity records stay in this profile. No legacy cloud sync/update worker starts through this launcher.

The Assistant can inspect the local catalog/specs, validate and save a version, run bounded backtests, discover existing retained runs on the selected chart, inspect retained trades and compare compatible runs. It asks for material missing rules. Asking to build an idea alone does not grant save/backtest permission; approve the draft or explicitly request those actions when ready. Those app operations do not include general web, shell or arbitrary-code execution.

The CLI transport additionally checks the exact Windows x64 native binary, frozen one-model catalog and feature exclusions before model launch. An installation/catalog mismatch returns setup guidance; charts and manual backtests remain available. Its zero-inference loopback test observes an empty native tool registry for the pinned configuration and native tools in an intentionally unpinned control. That custom-provider check is separate from authenticated OpenAI-provider registry verification: the real file-read positive control remains inconclusive. This pin prevents known configuration drift; it is not a universal native-tool or OS file-access guarantee. See the [agent contract](AGENT-WORKFLOW.md) for the boundary.

Use **Chats** to reopen a conversation, **New chat** for a separate discussion and **Export logs** for its JSON record. Expand a turn's **Prompts, replies and tool receipts** to inspect what actually happened. The profile's `assistant.sqlite3` holds full sanitized application-visible prompts/replies, tool receipts, timing and run IDs. Recent context sent to the model is bounded to 12 messages/12,000 characters plus recent workflow IDs/receipts and current chart/draft context. A sign-in does not import your ChatGPT history or memories. Keep exported records outside a public repository.

Each turn permits up to 12 model steps and six backtest attempts, with a 360-second budget for model/new-tool dispatch. **Stop** interrupts model work and prevents later tools; an engine job already accepted may finish and its receipt is retained. Reopening a page recovers a running turn's status. Restarting the viewer marks unfinished turns interrupted rather than pretending the process resumed. If a request loses its response, inspect saved chats/history before retrying. Availability of ChatGPT access depends on your account; verify it with an actual request.

For your usual coding agent, read the portable [agent workflow and skills](AGENT-WORKFLOW.md). These skills cover setup, supported strategy authoring and source-grounded research. Claude is not yet an embedded provider option.

## Import your own CSV

Click **Import CSV** in the header. Enter an unused symbol (1-10 uppercase letters/digits, starting with a letter) and choose a CSV smaller than 9 MB. Importing opens that symbol on the chart. DEMO is reserved for synthetic data; existing symbols are never overwritten.

Required columns:

```csv
time,open,high,low,close,volume
2026-01-05T14:30:00+00:00,100,101,99,100.5,1000
2026-01-05T14:35:00+00:00,100.5,102,100,101.5,1200
```

These sample prices are invented. `timestamp` or `timestamp_utc` may replace `time`. Timestamps must include a UTC offset, increase strictly, fall on five-minute boundaries and use weekday US regular-session clock hours (09:30 through 15:55 America/New_York). OHLC values must be finite positive numbers with a valid high/low range; volume must be finite and nonnegative. The importer assumes USD prices, a $0.01 tick and point value 1. Other instrument types/timeframes require additional metadata support. Imported data's split-adjustment status is not assumed.

You can also import when launching:

```powershell
uv run --frozen --no-dev python pinelab_local.py --import-csv "C:\data\bars.csv" --symbol MYDATA
```

Stop the app before using the command-line importer on that profile. In-app import works while the app is open.

## Local data and stopping

Data defaults to `%LOCALAPPDATA%\PineLabCommunity`, separate from the prototype's `%LOCALAPPDATA%\PineLab`. It includes the SQLite ledger, Assistant conversation database, bar caches, saved strategies and app-specific agent state. One app can use a profile at a time. To run an isolated second profile:

```powershell
uv run --frozen --no-dev python pinelab_local.py --home "C:\PineLab Test" --port 8788
```

Press **Ctrl+C** in the launch console to stop both services. Closing only the browser tab leaves the services running. Both services bind only to loopback. Default mode refuses remote/proxy requests; the explicit Tailscale mode below adds access for one configured identity.

## Optional computer and phone setup

The computer runs the engine, datasets and agent. The phone opens the same web UI over your private tailnet. The computer must remain on and reachable. Install a current supported [Tailscale release](https://tailscale.com/download) on both devices, sign in yourself and follow the official [Serve instructions](https://tailscale.com/docs/features/tailscale-serve). Use a user-owned phone/device; tagged client devices do not supply the required user identity.

First inspect `tailscale serve status` and preserve any existing service mapping. This first mode expects the chosen computer's HTTPS Serve endpoint on port 443; do not overwrite an existing application. Obtain that computer's exact `*.ts.net` hostname and your exact Tailscale login from your Tailscale settings. Restart Pine Lab with both explicit flags:

```powershell
uv run --frozen --no-dev python pinelab_app.py --tailscale-host "my-pc.tail123.ts.net" --tailscale-user "you@example.com"
```

These are placeholders. Once the app is ready, publish only its viewer port with Serve on the same computer:

```powershell
tailscale serve --bg --https=443 http://127.0.0.1:8787
tailscale serve status
```

Open `https://my-pc.tail123.ts.net/` on the signed-in phone. Verify chart loading, a synthetic backtest, retained History and an Assistant follow-up. Verify that a different tailnet/shared user's identity is refused. Test lock/background, reconnect and host sleep/restart before relying on mobile use. To remove this mapping, use the matching Serve port's `off` command from the current CLI help; preserve other mappings.

The app requires the exact configured host and authenticated Serve identity, HTTPS forwarding metadata, and the correct Origin for writes. It refuses missing/other identities, public Funnel requests and ambiguous trust headers. Keep both backends on loopback and expose only the viewer. Local programs on this computer remain trusted. This is a single user's profile, not a multi-user hosting mode. See [Serve identity headers](https://tailscale.com/docs/features/tailscale-serve#identity-headers).

The request guard has automated HTTP coverage. An actual Serve connection and physical-phone run have not yet been verified for this community source mode. A desktop browser with a small viewport proves only layout behavior.

## Troubleshooting

| Symptom | Action |
|---|---|
| `uv` or `git` is not recognized | Install the prerequisite and restart the terminal. If Python is already installed, `python -m pip install uv` is another uv installation route. |
| Dependency download fails | Check network/Git access and retry the launcher. The engine is pinned to a Git commit, so its source must be reachable during installation. |
| `typer._types` import error | Run `uv sync --frozen`; use this repository's virtual environment and lockfile. Avoid independently upgrading Typer. |
| Port already in use | Stop the earlier app or use `--port 8788`. The launcher refuses to reuse an unrelated listening service. |
| Profile already open | Use the existing window or choose a different `--home`. |
| No bars | Leave the demo enabled or import a supported CSV. Do not point this source app at a legacy installation. |
| Codex not installed | Install the official CLI and restart Pine Lab. |
| Codex version, executable or model-catalog mismatch | Follow the exact `@openai/codex@0.169.0` installation above and restart Pine Lab. If another CLI installation is earlier on PATH, have your agent locate it and correct the selection. Do not bypass the pin or change the catalog to suppress the error. |
| Agent sign-in fails | Check account/device-code access using the official guide. Cancel and retry in the panel. Charts and manual backtests remain usable. |

For contributors, run `uv sync --frozen` to include test dependencies, then `uv run --frozen python -X utf8 tools/local_smoke_test.py`. This uses synthetic data and real local services/engine, without a model login.
