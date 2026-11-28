---
name: pinelab-strategies
description: Create, validate, version, backtest, and inspect Pine Lab JSON strategies through its existing compiler and app APIs. Use for strategy authoring or changes that must render correctly on Pine Lab charts.
---

# Build a Pine Lab strategy

Read repository instructions and `docs/AGENT-WORKFLOW.md`. Use the running app's actual catalog and the checkout's `viewer/api/strategy_spec.py` as truth. Do not substitute a different engine, run a web tutorial's Python inside Pine Lab, or promise arbitrary Pine Script support.

Translate the request into direction, observable signal timing, entry, exits, session and selected dataset. Ask only for material missing rules; clearly stated assumptions can resolve routine choices. Identify unsupported behavior before changing its meaning. The chart display interval is not the engine execution timeframe: this source workflow uses five-minute RTH input.

Read schema details only when needed in `strategy_spec.py`, the compiler and `viewer/assistant_codex.py`'s schema prompt. Spec v1 supports named indicators, comparisons/crosses/trends, bounded boolean/sequence rules and supported exits; current constants define the limits. All preview/save/execution paths must use the existing validator. `examples/ema-cross.json` is an executable format example with invented demonstration rules, not a selected profitable strategy.

Use the viewer API, with the same Origin as its base URL for writes:

1. `GET /api/engine/families` and `/api/engine/strategy-list` identify real strategy IDs. Do not invent IDs or assume a personal legacy family exists.
2. `POST /api/engine/strategy-preview` with `{"spec": <document>}` validates/compiles without saving. Inspect canonical rules and tunables; resolve validator errors.
3. `POST /api/engine/strategy-save` with that envelope creates a version. Retain returned `family`, canonical `spec` and `spec_sha256`.
4. `POST /api/engine/backtest` with `{"symbol":"DEMO","family":<returned family>,"params":{}}`. `params` requires `family`; never mix legacy top-level parameter fields into this request.
5. Inspect success/failure, actual trades, execution/data provenance and `run_history.id`; use `GET /api/history?symbol=DEMO` and `/api/runs/<id>/replay` to read the retained run. The API recipe in `docs/AGENT-WORKFLOW.md` shows exact local calls.

Then use the UI to confirm the intended symbol/version, strategy overlays, signal/fill timing, stops/targets, results and replay agree. Direct HTTP execution does not paint the user's browser automatically. A model suggestion or a Run button is not an executed backtest. A zero-trade result can be valid; a failed subprocess is a failure.

Describe the actual compiler/execution model, including next-bar fills, end-of-day handling, cost assumptions and intrabar ambiguity where relevant. Keep synthetic/imported/provider data distinct. The compiler currently emits zero percentage commission and two ticks slippage; this is not a complete realistic-cost model. Verify source/runtime assumptions before comparing runs.

For source extensions, trace the primitive through validator, compiler, Assistant schema text, browser preview/overlays and execution tests. Use meaningful synthetic timing/negative controls. The existing AST gate checks generated templates; it is not an OS sandbox for arbitrary Python. Custom trusted source development is a separate contributor workflow.

Run relevant bounded checks after changes: `tools/pinelab_strategy_spec_test.py` for validator/registry, `tools/pinelab_strategy_execution_model_test.py` for real-engine timing, and the local smoke/browser gates when their behavior is affected. Record skipped cached-data/live gates separately.

For research conclusions or parameter search, load `../pinelab-research/SKILL.md`. Keep the experiment, version/data hashes, attempted variants and run IDs outside the public source tree; report exploratory evidence without claiming future performance.
