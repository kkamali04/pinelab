# Contributor instructions

Read `README.md`, `docs/DEVICES.md`, `docs/SETUP.md` and `docs/ROADMAP.md`. Detect the requested host/client device and OS/architecture before setup. Only the Windows source path is locally tested; native macOS/Linux/ARM and actual mobile transport need separate verification. Use the local source launcher; legacy packaged supervisor/cloud modules have separate requirements.

Prefer synthetic fixtures and scratch state. Never commit credentials, account state, transcripts, database files, real market exports, browser profiles or signing keys. `scripts/check_public_tree.py` checks planned files; `--staged` checks the exact index blobs. Neither is a complete security audit.

For setup, read `skills/pinelab-setup/SKILL.md`; for supported strategy work, read `skills/pinelab-strategies/SKILL.md`; for research/backtesting methodology, read `skills/pinelab-research/SKILL.md`. These portable skills use the actual app contract. `docs/AGENT-WORKFLOW.md` describes the implemented bounded app-tool Assistant and remaining provider/research work. SQLite app history is authoritative; optional tracing is separate.

For bounded trial organization use `skills/pinelab-experiments/SKILL.md`; for source-informed explanation use `skills/pinelab-mentor/SKILL.md`. For an explicitly requested lesson, quiz or practice with a progress map, use `skills/pinelab-tutor/SKILL.md`; answer one-off definitions normally. `skills/README.md` routes these workflows and `docs/LEARNING.md` describes the learning/source boundary. These portable instructions do not by themselves install an overnight controller, web tools, a persona selector or a learning ledger in the embedded Assistant. Preserve this distinction in demonstrations and documentation.

For requested research continuity, read `skills/pinelab-memory/SKILL.md` and `docs/HISTORY-AND-MEMORY.md`. Lastknown remains optional and external; no automatic personal-vault access or embedded retrieval is implemented. The history UI supports search, rename and reversible archive, preserving original turns/events/run links.

For affected core changes, the existing bounded offline checks are:

```text
python -X utf8 -B tools/assistant_run_action_test.py
python -X utf8 -B tools/pinelab_run_history_test.py
python -X utf8 -B tools/assistant_lockdown_gate_test.py
python -X utf8 -B tools/assistant_harness_test.py
python -X utf8 -B tools/assistant_history_test.py
python -X utf8 -B tools/assistant_context_route_test.py
node --check viewer/app.js
uv run --frozen python -X utf8 tools/local_smoke_test.py
```

For request-access changes run `tools/local_access_test.py`; for conversion/process changes run `tools/pinelab_source_conversion_test.py`. Browser setup, the mock transport gate and separate real-model evaluation are documented in `docs/VALIDATION.md`. Public fixtures use generated data and validated specifications.

`npm run test:screen` runs the community browser regression against `PINELAB_URL` for a disposable source profile. It scripts only Assistant/auth transport, keeps app/engine calls real and makes zero real model requests. It is separate from independent real-model tasks; do not feed private prompts, rubrics or expected answers to the tested model. Preserve failed first attempts and label post-fix reruns as regressions.

Label browser, cached-data, provider, model, packaged-executable and real-device checks separately. A skip or mock is not live proof. Retain the pinned engine commit and execution/data provenance. Do not execute arbitrary model-written Python under the assumption that the existing compiler checks provide an OS sandbox.
