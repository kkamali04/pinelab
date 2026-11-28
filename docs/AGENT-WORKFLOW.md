# Work with Pine Lab through an agent

Pine Lab combines its own chart UI and application workflow with the open-source [PyneCore engine](https://github.com/PyneSys/pynecore) and a third-party chart library. The tested community source paths use synthetic DEMO and imported CSV data. An Alpaca bar adapter exists in the legacy runtime; its credential/download path is not wired into the source launcher or validated as source onboarding. Pine Lab is independent of TradingView, and a similar chart interface does not establish Pine Script or execution parity.

There are two useful ways to work: use the embedded Assistant to build and test supported rules through bounded app tools, or let your normal coding agent work in this repository and call the same validated APIs. Core chart/backtest use is independent of the Assistant.

## Curated project skills

These original skills are included under the project's Apache-2.0 license:

| Skill | Use it for |
|---|---|
| [pinelab-setup](../skills/pinelab-setup/SKILL.md) | Install, launch and diagnose the source app with an isolated profile. |
| [pinelab-strategies](../skills/pinelab-strategies/SKILL.md) | Translate rules into the supported JSON format, preview/save/run and inspect the chart. |
| [pinelab-research](../skills/pinelab-research/SKILL.md) | Source-grounded research, data/execution checks, experiment records and backtest interpretation. |
| [pinelab-experiments](../skills/pinelab-experiments/SKILL.md) | Bounded comparisons, frozen candidate changes and a complete private attempt log; no durable overnight scheduler yet. |
| [pinelab-mentor](../skills/pinelab-mentor/SKILL.md) | Evidence-based fundamentals, psychology and research teaching for an external agent. |
| [pinelab-tutor](../skills/pinelab-tutor/SKILL.md) | Guided lessons, practice and progress review. |
| [pinelab-demo](../skills/pinelab-demo/SKILL.md) | Actual app screenshots with concise captions and provenance. |
| [pinelab-memory](../skills/pinelab-memory/SKILL.md) | Source-linked private research notes and optional external Lastknown retrieval. |

Any coding agent able to read Markdown and run local commands can follow them. For an agent with skill discovery, add these folders through that agent's documented skill-install mechanism, or explicitly ask it to read a path. Copy the whole folder, including examples. Do not assume arbitrary `skills/` folders are auto-loaded by every agent. An instruction such as “Read `skills/pinelab-strategies/SKILL.md` and build an EMA crossover using DEMO; validate it, run it and inspect the retained result” is portable.

No global skill installation, search subscription or external service is required to use these files. The embedded Assistant does not currently auto-load this catalog. [Reviewed online resources](RESEARCH-SOURCES.md) document what informed the curation and which external skills may be useful separately.

## Give this request to your coding agent

Starting from a repository URL or local source folder, use the [one-paste bootstrap](AGENT-BOOTSTRAP.md). It starts with device routing and the setup skill, bounds the initial demonstration and leaves provider sign-in with the user. Load other skills as the task needs them.

Open the repository folder in your coding agent, then paste:

```text
Set up Pine Lab for this device. Read AGENTS.md and
skills/pinelab-setup/SKILL.md, then follow docs/DEVICES.md and docs/SETUP.md.
Detect the host OS/architecture and browser-client needs. Only Windows
has local test evidence; treat other native hosts as compatibility work.
Inspect existing prerequisites and running instances before installing or
starting anything. Use the locked dependencies and keep my existing profiles.
Launch the normal community app, or tell me the exact alternate profile/URL
if a port or profile is already in use. Verify a real DEMO backtest and
History replay in the browser; report the retained run ID and observed result.
If you cannot operate a browser, say which UI checks I must finish myself.
Offer the optional ChatGPT setup after the core works; let me complete login
and keep all verification codes and credentials out of chat and logs.
Leave the app running for me and give me its URL, profile path and stop command.
```

This request authorizes the local demonstration workflow. For your own strategy, next ask the agent to read `skills/pinelab-strategies/SKILL.md`, clarify the rules, preview them and run only the actions you request. For research, add `skills/pinelab-research/SKILL.md`. A coding agent can use its own available research tools; that does not add web browsing to the embedded Assistant.

## Current capability boundary

The source Assistant signs in through an app-specific Codex home and runs a bounded application-tool loop. It can inspect the catalog/specs, preview a canonical spec, save an approved version, run backtests, inspect retained trades and compare compatible results. It receives current screen/strategy/run context, recent server-held messages and previous workflow/run IDs. A completed answer and a successful engine operation remain separate facts.

Material direction, entry and exit/risk choices need clarification before an invented rule set becomes a strategy. Build/create intent alone does not authorize save/run; explicit approval/save permits saving, and a backtest request permits the required bounded workflow. Negative instructions constrain it further. These checks supplement model interpretation, not a proof that arbitrary natural language is unambiguous.

The tools do not include web research, shell commands, arbitrary files, general Python execution or credentials. The current provider is ChatGPT through Codex; Claude and online research adapters are future work. The embedded Assistant does not automatically load the portable coding-agent skills.

Use `viewer/api/strategy_spec.py` as the maintained schema, `strategy_compiler.py` for execution assumptions and `docs/VALIDATION.md` for evidence. Arbitrary Pine Script and model-written Python are not supported strategy inputs. Generated-template AST checks are not an OS sandbox for arbitrary code.

The community path supplies generic demonstration strategies and user-authored versions. Demonstration results describe invented or user-supplied data under explicit assumptions; they are not curated investment recommendations. Data, exact engine commit, strategy version and costs matter when comparing runs.

## A reproducible API workflow

Start a scratch app profile as described in [setup](SETUP.md). Use the viewer's loopback URL (default `http://127.0.0.1:8787`), not the separately protected engine port. The following PowerShell recipe runs from the repository root, saves an example version and performs a real synthetic backtest. It changes only the selected local profile.

```powershell
$labBase = 'http://127.0.0.1:8787'
$labHeaders = @{ Origin = $labBase }
$labSession = Invoke-RestMethod "$labBase/api/session"
if (-not $labSession.local_mode) { throw 'Choose an isolated community profile.' }
Invoke-RestMethod "$labBase/api/engine/families"
$labSpec = Get-Content -Raw -LiteralPath 'skills/pinelab-strategies/examples/ema-cross.json' | ConvertFrom-Json
$labBody = @{ spec = $labSpec } | ConvertTo-Json -Depth 20
$labPreview = Invoke-RestMethod "$labBase/api/engine/strategy-preview" -Method Post -Headers $labHeaders -ContentType 'application/json' -Body $labBody
$labSaved = Invoke-RestMethod "$labBase/api/engine/strategy-save" -Method Post -Headers $labHeaders -ContentType 'application/json' -Body $labBody
$labRunBody = @{ symbol = 'DEMO'; family = $labSaved.family; params = @{} } | ConvertTo-Json -Depth 20
$labRun = Invoke-RestMethod "$labBase/api/engine/backtest" -Method Post -Headers $labHeaders -ContentType 'application/json' -Body $labRunBody
if ($labRun.failed) { throw $labRun.reason }
if (-not $labRun.history_logged -or -not $labRun.run_history.id) { throw 'Run did not retain a history receipt.' }
$labReplay = Invoke-RestMethod "$labBase/api/runs/$($labRun.run_history.id)/replay"
$labHistory = Invoke-RestMethod "$labBase/api/history?symbol=DEMO"
```

Read the preview rules before adapting or running a strategy with your data. Retain `family`, canonical spec/hash, result provenance and `run_history.id`; a different `run_id` field can be absent. `GET /api/engine/bars?symbol=DEMO` returns a bare bar array. `params` requires a named family; do not mix legacy top-level parameter fields with it.

API calls do not automatically paint a browser tab. Open the saved strategy/result in the UI and verify its symbol, overlays, markers, summary and History replay. Next-bar execution and intrabar path assumptions must be assessed separately from chart display. A real zero-trade run is different from an engine failure.

For a meaningful regression, use the existing real-service smoke test and execution-model tests instead of testing only JSON response shapes. [Validation](VALIDATION.md) distinguishes synthetic engine checks, mocked model/browser gates, real model requests, provider data, packaged builds and physical-device evidence.

## Research organization

Store experiments in a user-chosen private directory outside this repository. Keep the hypothesis, data/feed/adjustment/hash, rule/spec/version/hash, pinned engine identity, cost/execution assumptions, attempted variants, commands and retained run IDs together. Record unsuccessful trials as well as selected ones. Never commit account state, real market exports, chats or private research to the public source tree.

Current backtests use the symbol's cached history. The engine API does not yet offer a research date-window/warm-up/split contract or durable exposure tracking. Chart panning and display-range summaries do not create a holdout. Repeated tuning against those runs remains exploratory/in sample. Rigorous out-of-sample claims need additional implemented and tested data-window/exposure controls, or a clearly separate controlled experiment.

The current spec compiler's zero percentage commission and two ticks slippage are explicit engine assumptions, not a complete spread, impact, financing or borrow model. Use sensitivity tests and appropriate data before economic conclusions. Synthetic fixtures can prove software timing and failure behavior; they cannot establish a trading edge.

## Embedded agent contract and remaining work

`viewer/assistant_harness.py` accepts only named app operations: `catalog`, `get_strategy`, `preview_strategy`, `save_strategy`, `run_backtest`, `list_runs`, `get_run` and `compare_runs`. Exact specs must pass preview before save. A turn is fixed to its starting chart symbol; switch the chart and send a new request to use another symbol. Comparison checks retained input/runtime identities and reports incompatibility; it does not establish a trading edge. Completed turns expose retained run buttons. Choosing **Show run on chart** opens that result without rerunning it or replacing a newer chart automatically.

`list_runs` discovers existing retained IDs in a fresh chat without rerunning. Its only optional arguments are `limit` (1..50, default20) and `offset` (0..5000, default0); the server fixes the symbol to the starting chart. It uses the existing authenticated history route, returns bounded identity/runtime/input-hash metadata newest first, and reports hidden holdout counts and upstream errors explicitly. It cannot select a different symbol, path or file. Listing metadata alone does not establish compatible execution or performance; `get_run`/`compare_runs` inspect original retained evidence.

`viewer/assistant_store.py` keeps owner-scoped conversations, turns and events in `<profile>/assistant.sqlite3`, outside the served tree. It records actual sanitized prompts, model output/protocol requests, app-tool receipts, timing, errors and retained run IDs. The UI offers saved chats, per-turn logs and JSON export. These records survive a page reload; the prompt only includes bounded recent context. Credential-pattern filtering is not a reason to put secrets into chat. Provider sign-in does not import ChatGPT/Claude memories.

Within a turn, a separate server-built ledger preserves compact actual facts for every successful backtest and bounded failure receipts, independently of the six recent tool observations. Comparisons project each retained run's actual metrics, units and provenance before trimming large chart payloads. Full application tool receipts stay in SQLite. Fresh runs also retain their original metric units/exposure/benchmark metadata for replay; older missing metadata remains unknown.

The asynchronous routes below use the verified app session, not a browser-provided owner. All writes require the app Origin. The legacy synchronous chat route remains compatibility code; new UI uses the turn workflow.

| Route | Contract |
|---|---|
| `GET/POST /api/assistant/conversations` | List active chats or create one (`{"title":"optional title"}`). GET accepts literal substring search `q` (max 200 characters), `archived=0/1`, `limit=1..200` (default 50) and `offset=0..100000`. Search covers titles/questions/answers; results include turn counts. |
| `GET /api/assistant/conversations/<id>` | Read the conversation, turns and events. Appending `/export` returns the same JSON record for download. |
| `POST /api/assistant/conversations/<id>` | Rename with `{"title":"..."}` (nonempty, max 160 characters) and/or archive/restore with `{"archived":true/false}`. Existing evidence is retained. Archive changes are refused during active turns; restore before sending a new message. |
| `POST /api/assistant/turns/start` | `{"conversation_id":"optional existing id","question":"...","context":{}}` →202 with conversation/turn IDs, status and limits. |
| `GET /api/assistant/turns/<id>?after_event=0` | Poll turn status and new events; advance with `next_event_id`. |
| `POST /api/assistant/turns/<id>/cancel` | Send `{}` to stop model/future tool work. `engine_cancel_supported:false` is explicit. |

Limits are 12 model steps, six backtest attempts and 360 seconds for model/new-tool dispatch. An accepted engine operation may finish later, within its own deadline; Stop retains that receipt instead of claiming an engine kill. A viewer restart marks unfinished turns interrupted and does not automatically resume them. A lost start response is uncertain acceptance: recover saved chats/history before retrying. Cross-restart execution reconciliation, richer experiment/trial memory, a public MCP facade and token streaming remain future work.

Application history remains authoritative if a future tracing exporter is unavailable. [Observability options](OBSERVABILITY.md) compares Langfuse and alternatives; no remote tracing backend is currently required or integrated. A general coding sandbox is a separate feature.

The source CLI transport pins Codex 0.169.0 native Windows x64 bytes in `viewer/assistant_cli_pin.json`, selects `gpt-6.1-sol` explicitly and verifies `viewer/assistant_model_catalog.json`. The catalog preserves selected bundled metadata, supplies application-owned transport instructions and excludes experimental tools. Existing feature exclusions, including `code_mode_host`, remain disabled. The first PATH/npm installation is resolved to its native executable without executing its wrapper; its bytes are checked before every launch. There is no compatibility/model fallback. The legacy packaged resolver's older CLI does not satisfy this source capability pin and needs separate validation.

`python -X utf8 -B tools/assistant_cli_pin_test.py` tests mismatch refusal without launching a child. With the pinned CLI installed, `python -X utf8 -B tools/assistant_cli_registry_test.py` uses fresh empty homes and a fake loopback Responses provider, with zero inference requests. Its real CLI request has no native tools; an intentionally unpinned legacy-model/bundled-catalog control exposes `apply_patch` and `request_user_input`, establishing registry-test sensitivity. No tool is dispatched. This is a configuration drift guard, not a general native-tool denylist or OS sandbox. Authenticated OpenAI-provider registration, managed requirements/catalog precedence and a working real file-read positive control remain separate validation boundaries. Do not describe older inconclusive canaries as passed, or extend this result to fallback models/CLI upgrades.

OpenAI recommends app-server for custom interfaces with conversation/history/approval events. Its dynamic tools are experimental, so pin a tested protocol/runtime and verify actual tool availability. [Codex integration docs](https://learn.chatgpt.com/docs/app-server). The newer [Sign in with ChatGPT plan-usage flow](https://developers.openai.com/siwc/token-sharing-open-source) targets open-source/local apps; paid/remotely hosted use has a separate approval path. Existing app-server login must not be repurposed as a hosted subscription relay.

Claude support is a planned provider adapter, using user API or supported cloud credentials for this embedded product. Anthropic does not permit a third-party custom Claude.ai subscription login flow. Hosting the unmodified Claude Code binary is a separate documented arrangement. [Anthropic credential rules](https://code.claude.com/docs/en/legal-and-compliance), [Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview). Do not show a working Claude option until real compatibility/auth/tool/cancellation checks pass.

## Desktop and optional phone

The PC hosts Python, PyneCore, datasets, agent processes and credentials. A phone is an optional remote screen/controller, not a second compute installation. The same setup/strategy/research skills can guide a coding agent configuring the PC; users operate the web UI on either screen.

Default community mode is direct loopback. Optional Tailscale access needs an explicitly configured, tested authentication gate and the exact HTTPS Serve hostname/user. Follow [setup](SETUP.md) for the current implemented flags and evidence; do not bypass guards or expose the engine port. An invitation to the tailnet/shared node is not by itself authorization to use a person's Pine Lab profile.

Tailscale Serve strips supplied identity headers and sets the requesting user's identity for user-owned devices, including invited shared users. Funnel is public and has no such identity; tagged source devices lack user identity. Keep the backend loopback-only, allow the configured identity exactly and require correct HTTPS Origin for writes. Other local processes remain within the trusted host boundary. [Official Serve identity documentation](https://tailscale.com/docs/features/tailscale-serve#identity-headers).

Real phone tests must cover chart/Assistant/results, background/lock, reconnect, authentication expiry and host sleep/restart. A narrow viewport is layout evidence only. A future autonomous agent also needs explicit desktop/phone controller transfer and reconciliation of work that finishes while the screen is disconnected. A centrally hosted service is a different deployment with separate provider, tenancy and operating requirements.
