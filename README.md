![Pine Lab — Research. Test. Understand.](docs/assets/pinelab-header.png)

<p align="center">
  <a href="docs/AGENT-BOOTSTRAP.md">Set up with an agent</a> ·
  <a href="docs/SETUP.md">Install yourself</a> ·
  <a href="skills/README.md">Skills</a> ·
  <a href="#see-it-work">Screenshots</a> ·
  <a href="LICENSE">Apache 2.0</a>
</p>

Pine Lab is a local workspace for building, backtesting and understanding trading
strategies. Use interactive charts, inspect individual trades and reopen saved
results. Work with your own coding agent or the optional in-app ChatGPT Assistant.

**Windows source alpha.** Charting and manual backtests require no account.

## Why Pine Lab?

- **See the rules and the result.** Preview supported strategy specifications,
  run them through PyneCore and inspect trades, metrics and overlays.
- **Keep the evidence.** Reopen a retained run with its original bars and results.
  Search, rename, archive or export Assistant conversations and tool logs.
- **Bring your own agent.** Eight portable skills guide setup, strategy work,
  research, comparisons, learning and private research memory.
- **Keep the workspace local.** Your computer hosts the engine and data. A phone
  browser can connect through an optional private route.

## Get started

Give your coding agent this prompt:

> Set up https://github.com/kkamali04/pinelab for me. Read AGENTS.md,
> docs/AGENT-BOOTSTRAP.md and skills/pinelab-setup/SKILL.md. Detect my device,
> verify a DEMO backtest and saved replay, then give me the app URL and stop
> command. Keep my data private and leave optional provider sign-in to me.

Codex, Claude Code, Cursor and other agents with local tools can operate Pine Lab
without the embedded ChatGPT connection. A regular chat without those tools needs
a manual handoff of rules and results. [Full agent setup →](docs/AGENT-BOOTSTRAP.md)

### Install yourself

Install [Git](https://git-scm.com/downloads) and
[uv](https://docs.astral.sh/uv/getting-started/installation/), then:

```sh
git clone https://github.com/kkamali04/pinelab.git
cd pinelab
uv sync --frozen --no-dev
uv run --frozen --no-dev python pinelab_app.py
```

On Windows, you can double-click **Start Pine Lab.cmd** after cloning instead.
Open the printed URL (normally `http://127.0.0.1:8787/`), choose **DEMO** or
**Import CSV**, then **Run Backtest**. Use **History** to reopen a result.
[Setup and troubleshooting →](docs/SETUP.md)

### Connect your workflow

| Goal | Start here |
|---|---|
| Install or connect a phone | [Setup skill](skills/pinelab-setup/SKILL.md) · [Device routes](docs/DEVICES.md) |
| Build and compare strategies | [Strategies](skills/pinelab-strategies/SKILL.md) · [Research](skills/pinelab-research/SKILL.md) · [Experiments](skills/pinelab-experiments/SKILL.md) |
| Learn and get feedback | [Mentor](skills/pinelab-mentor/SKILL.md) · [Tutor](skills/pinelab-tutor/SKILL.md) |
| Keep research continuity | [Memory](skills/pinelab-memory/SKILL.md) · [History and optional Lastknown workflow](docs/HISTORY-AND-MEMORY.md) |
| Capture a walkthrough | [Screenshot skill](skills/pinelab-demo/SKILL.md) |

The optional embedded Assistant has bounded Pine Lab tools. The desktop agent's
web, coding and memory tools remain separate. Automatic Lastknown retrieval
inside the app is planned; signing in does not import provider memories.

## See it work

<table width="100%">
<tr>
<td width="50%" valign="top">
<a href="docs/assets/screenshots/charts.png"><img src="docs/assets/screenshots/charts.png" width="100%" alt="NVDA candles and a moving average"></a><br>
<strong>Charts</strong><br>Inspect price action, indicators and drawings.
</td>
<td width="50%" valign="top">
<a href="docs/assets/screenshots/backtests.png"><img src="docs/assets/screenshots/backtests.png" width="100%" alt="Actual backtest metrics and trade list"></a><br>
<strong>Backtests</strong><br>Read the metrics and individual trades.
</td>
</tr>
<tr>
<td width="50%" valign="top">
<a href="docs/assets/screenshots/history.png"><img src="docs/assets/screenshots/history.png" width="100%" alt="History restoring a saved NVDA run"></a><br>
<strong>Saved runs</strong><br>Restore original bars, trades and overlays.
</td>
<td width="50%" valign="top">
<a href="docs/assets/screenshots/assistant.png"><img src="docs/assets/screenshots/assistant.png" width="100%" alt="Optional ChatGPT connection and workflow picker"></a><br>
<strong>Assistant</strong><br>Build rules and inspect runs through app tools.
</td>
</tr>
</table>

Actual app views using historical NVDA data from November 16–20, 2026.
[Capture notes →](docs/assets/ASSET-SOURCES.md)

### Phone layout

<table width="100%">
<tr>
<td width="33%" valign="top"><a href="docs/assets/screenshots/mobile-chart.png"><img src="docs/assets/screenshots/mobile-chart.png" width="100%" alt="Phone-width NVDA chart"></a><br><strong>Chart</strong></td>
<td width="33%" valign="top"><a href="docs/assets/screenshots/mobile-results.png"><img src="docs/assets/screenshots/mobile-results.png" width="100%" alt="Phone-width saved backtest results"></a><br><strong>Results</strong></td>
<td width="33%" valign="top"><a href="docs/assets/screenshots/mobile-assistant.png"><img src="docs/assets/screenshots/mobile-assistant.png" width="100%" alt="Phone-width Assistant connection"></a><br><strong>Assistant</strong></td>
</tr>
</table>

Desktop-browser captures at 390×844; physical-phone and Tailscale transport
testing remain pending. The engine runs on the host computer.

## Status and limits

The Windows chart, engine, retained replay and bounded Assistant workflows have
local test evidence. Independent clean-PC/CI checks remain open. Native
macOS/Linux, physical phones and packaged installers are unverified.

The optional ChatGPT integration is experimental: the authenticated native-tool
isolation check remains inconclusive. Supported rule specifications are the
strategy input; arbitrary Pine Script import, embedded web research, Claude and
durable overnight studies are not implemented. Backtests are research results,
not proof of a trading edge. [Validation](docs/VALIDATION.md) · [Roadmap](docs/ROADMAP.md)

## Built with

- [PyneCore](https://github.com/PyneSys/pynecore) by PyneSys — execution and backtesting with Pine Script-style semantics.
- [Lightweight Charts](https://github.com/tradingview/lightweight-charts) by TradingView — interactive financial charts.
- [FastAPI](https://github.com/fastapi/fastapi) — Python API; [Codex CLI](https://github.com/openai/codex) — optional ChatGPT integration.
- [Jane Street agent_skills](https://github.com/janestreet/agent_skills) — tutor workflow inspiration, with its MIT notice preserved.

An [Alpaca](https://docs.alpaca.markets/) adapter remains in the legacy runtime;
source onboarding uses DEMO/CSV. Pine Lab is independent of TradingView.

[Architecture](docs/ARCHITECTURE.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Apache 2.0](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
