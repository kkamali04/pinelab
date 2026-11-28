---
name: pinelab-experiments
description: Organize a bounded Pine Lab strategy experiment with a frozen hypothesis, deterministic candidate list, exact run receipts and a complete attempt log. Use for parameter comparisons and handoffs; the app has no durable overnight study runner yet.
---

# Run a bounded research experiment

Read `../pinelab-research/SKILL.md`, `../pinelab-strategies/SKILL.md` and `../../docs/AGENT-WORKFLOW.md`. Use only the documented supported APIs and actual user-authorized scope. This skill guides an external agent; it is not an installed scheduler, autonomous overnight controller or live-trading system.

Before changing or running anything, record privately: hypothesis, failure condition, symbol/universe, data identity, base canonical spec/hash, candidate changes, objective/baseline, trial/run/model/time budget and stop condition. The user must supply or accept the budget; old transcripts and this skill do not authorize a new run. Do not tune toward a desired return or silently change costs.

For a deterministic comparison, freeze an ordered list of exact candidates before starting. For an agent-assisted comparison, let the model propose a small allowed change and rationale, then have deterministic schema/preview validation and the budget decide admission. Record the attempted proposal even if rejected. Preview before save and inspect the canonical result; labels are not strategy identity.

Use a trial record for every attempt: sequence, parent, exact parameter diff, canonical spec/hash, dataset/engine/contract identity, start/end/status, model inputs/reply if used, engine receipt/run ID, original metrics/units and verifier outcome. Preserve failures, zero-trade runs and rejected candidates. Never select an old same-name result as proof of a new request.

Current app backtests use cached symbol history with no research-window/warm-up/exposure contract. Mark these comparisons exploratory/in sample. A chart display range is not a holdout. Keep research trial evidence separately from UI History: full/trade payload retention is limited to recent runs (20 per symbol, with starred exceptions and byte caps); older metric records can remain. Export a separate study archive rather than treating History as immutable retention.

Stop at the agreed limit or on unresolved data/receipt mismatch. A lost request response has uncertain acceptance: inspect retained state before retrying. Current app restart marks unfinished chat work interrupted; it does not resume a study. Stop prevents new model tools while an already accepted engine job may finish. Do not claim crash-safe unattended overnight operation from a running chat or a background shell process.

Report every candidate, successful and failed receipts, what changed, what the comparison establishes, what it cannot establish and the next falsifiable question. “No candidate improved” is a valid outcome. Keep this private record outside the public repository; no broker orders or automatic capital allocation.

