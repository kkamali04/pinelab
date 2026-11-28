# Local validation

## November 27 history and mobile-layout update

The history migration/management gate passes 31 checks over actual SQLite and
the loopback HTTP handler: v1 record preservation, owner/Origin checks, literal
message search, rename, archive/restore, active-turn refusal and restart integrity.
The browser adds 14 checks using real history APIs/UI with only provider status
scripted: title escaping, filtering, archive/restore, export, reload recovery,
390×844 layout and zero model requests. These are software/transport checks,
not new authenticated model evaluations or physical-device proof.

The existing 81-check harness, 81-check context HTTP gate, 48-check access gate,
real-engine source smoke and 61-check community browser regression also pass
on this Windows host. The broader browser gate scripts Assistant transport;
its engine execution and retained replay remain real and use synthetic prices.
Eight skill metadata validators pass. Those validators do not establish model
behavior, teaching outcomes or live Lastknown compatibility.

Three new README screenshots show actual historical NVDA chart/results and the
signed-out Assistant at that viewport. No mock conversation is used in public
images. [Capture notes](assets/ASSET-SOURCES.md) retain the input/replay boundary.
The external memory skill is workflow guidance; a live Lastknown adapter has
not been implemented or evaluated. Clean-machine/CI, rights/notices and the
authenticated native-tool isolation release gates remain open.

## November 20 baseline

The Windows source candidate has real-service, synthetic-engine, offline protocol and browser evidence. These are different test layers. Independent real-model evaluation found substantive failures, which remain part of the record alongside fixes and labeled regressions. This is evidence from one Windows host and isolated profiles, not a universal release certification.

| Area | Evidence |
|---|---|
| Installation | Two fresh virtual environments, including one installed with `uv sync --frozen --no-dev`. Python 3.14.4 and a separately selected 3.14.3 interpreter. Exact pinned PyneCore Git commit retained; Typer compatibility pinned in the lock. Dependency downloads used the local package cache where available. |
| Source launch | Standard entry point and Windows launcher; no owner account, activation key, private dataset or backend required. Separate community data profile and concurrent-profile refusal. |
| Real-service smoke | Saved-spec catalog/default, rejection of unknown or omitted strategy and old unstructured request fields, CSV import/refusals, compiled strategy execution/overlays, retained history/star/replay, provenance, restart and process cleanup. Uses real local services and PyneCore with generated prices. |
| Browser transport regression | The current community gate passed 58 checks with scripted Assistant/auth/conversation/turn transport and zero actual model/auth requests. Real app/engine APIs supply canonical preview/save/backtest/replay fixtures. Checks include exact retained trades/stats/input/contract and markers across portrait, landscape and desktop tiers, cross-symbol reload persistence, actual mobile trade selection in Assistant context and selection clearing after navigation, draft persistence/clear, safe log rendering, export, delayed responses, readiness ownership and recovered-turn Stop dispatch. This does not establish model interpretation or actual process cancellation. |
| Strategy execution | Hand-calculated synthetic execution fixtures, signal/fill timing, future invariance and a sabotage negative control. New regressions cover constant/session trend references, the first dataset session's opening range and unsupported session settings. |
| Manual UI path | Browser CSV chooser → imported symbol → real backtest → 17 closed trades / 34 markers. No browser console errors. Desktop and 390×844 viewport inspected; this is not a physical-phone test. |
| Agent harness and HTTP | Offline harness checks cover strict tool protocol, authorization scope, preview-before-save, bounded work, owner-scoped SQLite records, recent workflow/run references, restart interruption and real contained-child cancellation. Real HTTP Handler tests cover request guards/validation, ownership and route wiring with mocked model/engine calls. Passing these fixtures is separate from a real model choosing correct rules/tools. |
| Real-model evaluation | User-controlled ChatGPT sign-in and actual synthetic chart/spec/run workflows are established. First attempts exposed unspecified execution restrictions, guessed rules/unapproved save/run and missing retained-run discovery. Fixes and labeled regressions cover those cases. Actual current-runtime checks also cover comparison, selected-trade facts and restart/replay without duplicate runs. Separate live tests cover clarification, unsupported features, symbol authority, stale context, provenance and pre-tool Stop. No aggregate blind-pass or profitable-strategy claim is made. |
| Compiler 5 contract | The active declarative compiler is version 5. Fresh results disclose structured execution/cost/liquidation assumptions; retained replay preserves the original contract. An older run without that record remains unknown rather than receiving today's assumptions. An unrequested entry cutoff found during live review was removed; preserve first failures separately from corrected regressions. |
| Multi-run memory | A first real three-variant turn completed its backtests but lost early metrics in bounded model context. It is retained as an incomplete comparison. A server-built all-run fact ledger and compact comparison projection fix that loss; 16 focused checks cover large receipts/rolling context and original-only metadata retention. The actual repeated three-variant turn stopped after three successful runs and compared every result. Its data is synthetic; this is workflow evidence. |
| Assistant layout | Independent read-only desktop, 390×844 portrait and 844×390 landscape reviews used existing conversations/results without model requests. A collapsed mobile preview was fixed. Picker/New chat/Export/Save measure at least 44 px on both phone viewports; rules, logs and composer are reachable through the relevant scroll regions. These checks do not cover a physical phone or its keyboard. |
| CLI capability pin and isolation | The source transport checks the exact measured Windows x64 native CLI0.169.0 bytes and frozen catalog, explicitly requests gpt-6.1-sol and refuses mismatches/fallback. 24 identity/argv checks and eight real-CLI zero-inference registry checks pass; the loopback fixture exposes zero tools under the pin and two in an unpinned control. Real authenticated chat works after activation. Authenticated-provider registry/file-read isolation remains inconclusive: the earlier read-only positive controls never read the canary. This is configuration-drift protection, not a universal native-tool or OS sandbox guarantee. |
| Windows conversion/cleanup | A scoped source adapter replaces the pinned engine's faulty Windows file publication only for unique private conversion directories. Ordinary and deep profile paths run real conversions. Shutdown waits on actual descendant process handles so job accounting cannot report completion before file locks release. |
| Exact execution input | Supported fresh CSV runs retain the actual converted OHLCV bytes and a receipt from the pinned engine reader, including tick snapping. Independent real-engine plots verify the reported closes. Browser matching covers timestamps and closes; an additional OHLCV values hash records the input. Replay uses retained bytes/receipt. Lossy-reader, subsecond or unsupported cases remain explicitly unverified. |
| Optional remote guard | 48 real HTTP checks cover explicit Serve host/user identity, forwarding metadata, exact Origins, duplicate/spoofed/underscore trust headers, Funnel refusal and direct-local coexistence. Actual Tailscale transport/phone is a separate pending check. |
| Agent skills | Seven portable skills guide external agents. The bundled EMA example passes the parser/compiler/AST gate and its documented API recipe passed a real synthetic backtest/history/replay. Tutor/demo guidance was added with pinned source attribution; teaching efficacy is untested. External scripts were not installed. |
| Additional checks | Offline strategy validation, retained records, HTTP guards, runtime, backup recovery, sync, manifest/channel verification, updater and fake-child supervisor checks passed. These legacy service checks use fixtures/mocks, not a deployed backend. |

Repeat the local smoke check from the repository:

```powershell
uv sync --frozen
uv run --frozen python -X utf8 tools/local_smoke_test.py
uv run --frozen python -X utf8 tools/pinelab_strategy_execution_model_test.py
uv run --frozen python -X utf8 tools/pinelab_history_test.py
uv run --frozen python -X utf8 tools/pinelab_backtest_env_test.py
uv run --frozen python -X utf8 tools/assistant_harness_test.py
uv run --frozen python -X utf8 tools/assistant_context_route_test.py
uv run --frozen python -X utf8 tools/assistant_summary_test.py
uv run --frozen python -X utf8 tools/assistant_cli_pin_test.py
uv run --frozen python -X utf8 tools/assistant_cli_registry_test.py
uv run --frozen python -X utf8 tools/local_access_test.py
uv run --frozen python -X utf8 tools/pinelab_source_conversion_test.py
uv run --frozen python -X utf8 tools/pinelab_execution_input_test.py
uv run --frozen python -X utf8 scripts/check_public_tree.py
```

The history check uses synthetic records and stored input containers. The local smoke check independently covers real-engine restart/replay using generated data. The execution environment gate runs the generic example in the real engine, checks the child environment and rejects a tampered final artifact before execution. Historical researched strategies, market-data goldens and their browser/oracle suites are outside the public source tree.

## Run the browser transport regression

Install the locked browser tools with `npm ci` and `npx playwright install chromium`. In one console, launch a fresh scratch profile on an unused viewer port:

```powershell
$labGateProfile = Join-Path $env:TEMP ('PineLab-browser-' + [guid]::NewGuid().ToString('N'))
uv run --frozen --no-dev python pinelab_local.py --home $labGateProfile --port 18895 --no-browser
```

Keep that console running. In another console at the repository root:

```powershell
$env:PINELAB_URL = 'http://127.0.0.1:18895'
$env:PINELAB_REPORT = Join-Path $env:TEMP ('PineLab-browser-' + [guid]::NewGuid().ToString('N') + '.json')
npm run test:screen
```

The [community gate](../tools/community_browser_gate.mjs) creates real synthetic strategy/run fixtures in this scratch profile. Assistant conversation/turn/auth transport is scripted. The engine operation is test-driven; a mocked answer containing its receipt is not evidence that a model chose or executed that operation. Native export checks download a real empty scratch conversation; full mocked turn/tool export is checked separately. Stop here verifies UI dispatch/recovery; [the harness test](../tools/assistant_harness_test.py) separately checks an actual contained process stopping. Stop the scratch app with Ctrl+C afterward.

Real-model tasks run separately; this gate has no live mode. Keep model prompts and evaluator rubrics outside the tested agent's tools/context. Preserve first attempts, then classify repairs as regressions and use a new unseen case for a fresh blind claim. Check exact canonical semantics, executed tool receipts and retained run identity rather than substring counts or any-old markers. Source-correct knowledge without a search/fetch event is not online research.

Private chat exports, transcripts, evaluation prompts/rubrics, screenshots and full receipts are intentionally outside this public tree. Public checks and [workflow documentation](AGENT-WORKFLOW.md) describe reproducible contracts without linking to private evidence or exposing answer keys. [Observability guidance](OBSERVABILITY.md) distinguishes application history, tracing and evaluation datasets; a tracing platform does not enforce blinding by itself.

## Workflow picker and repository review, 2026-11-22

Five versioned built-in prompt starters now fill the Assistant composer for
review. They preserve the existing bounded harness and current chart context;
selection never sends a message, saves rules or starts a backtest. External skills
and planned features have separate labels. Signed-out, loading and busy states
guard the action.

The focused checks passed 44 offline catalog/controller assertions and 29 real
source-app browser assertions with scripted Assistant transport. The community
browser regression passed all 61 assertions after adding checks that filling a starter
preserves an actual canonical spec, retained run, trades and inputs. These are
zero-model-inference regressions, not evidence of new teaching/model capability.

Seven existing bounded suites were rerun successfully: run actions (61 checks),
run history (91), lockdown gate policy (5), harness (81), real HTTP context routes
(81), local access (48), and real-engine synthetic smoke (42). The policy suite
uses negative fixtures and does not resolve authenticated provider isolation.

The README's [screenshot grid](../README.md) shows actual Windows app captures
using historical NVDA prices: chart, generic-example results, retained replay and
signed-out Assistant workflow picker. There is no simulated model response.
[Capture provenance](assets/ASSET-SOURCES.md) is recorded separately; raw market
exports stay outside the repository. DEMO remains the reproducible test fixture.

A pinned [Windows CI definition](../.github/workflows/source-checks.yml) is
provided for manual dispatch. It has not run on GitHub; workflow dispatch becomes
available once that definition is on the repository's default branch. A private
review branch does not establish the independent-runner or public-release gate.

Still required before a broad public release: independent clean-PC/CI verification, conclusive authenticated CLI isolation, packaged builds, actual Serve/physical-phone/reconnect tests, provider-data checks with the user's credentials, full dependency/vendor and collaborator attribution review. Online research tools, general coding, a tested Claude adapter and validated cloud services remain separate work. Current app tools do support bounded local strategy workflows. Cached market/TradingView parity is not established by synthetic software tests.
