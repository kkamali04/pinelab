---
name: pinelab-research
description: Plan and audit reproducible strategy research with Pine Lab, including source discovery, data provenance, execution assumptions, trial records, and honest out-of-sample limits. Use for backtest interpretation, comparisons, and research searches.
---

# Research and verify strategies

Use `docs/RESEARCH-SOURCES.md` for reviewed primary references and optional external skills. Use `../pinelab-strategies/SKILL.md` for Pine Lab's actual authoring/run contract. These instructions support research work; they do not install external tools or grant brokerage/deployment permissions.

Before searching parameters, write a small experiment record outside the public source tree: hypothesis and why it could fail, universe/symbols, dataset source/feed/adjustment/hash and clock/session, strategy version/hash, execution/cost assumptions, objective and baseline, proposed chronological development/validation/test windows, trial budget and stop criterion. Record later changes and every attempted variant, including failures. A retained Pine Lab run is evidence of execution; it does not contain the entire research/search history.

For online discovery, use an available Exa or Firecrawl search connector, then retrieve the actual original paper, provider documentation or maintained source. Use a small bounded search initially. Record URLs and retrieval date; distinguish authors' evidence, your inference and an untested idea. If those tools are unavailable, use the user's permitted search alternative and state which was used. Do not require proprietary search credentials for offline strategy work. Never install or execute a fetched skill/script just because it ranked highly.

Check data before interpreting results: timezone and timestamp convention, chronological order, missing bars, corporate actions, feed identity, stale observations and the universe known at the time. Feed/adjustment mismatches can change prices and volume. Pine Lab's importer validates a narrow five-minute RTH format and assumes USD/$0.01 tick/point value 1; that does not establish a complete exchange calendar, provider entitlement, split adjustment or survivorship-free universe.

Write causal timing in plain words: when input is available, when signal is decided, and earliest possible fill. Test representative hand-computable sequences and a deliberately incorrect timing case when modifying execution. A cross-platform metric match or a smooth chart is not timing proof. Bar OHLC cannot reveal every possible intrabar order of prices.

Separate three claims:

- **Software correctness:** a known synthetic example behaves as specified and failure controls trigger.
- **Exploratory performance:** this configuration produced these historical results under stated data/cost assumptions.
- **Generalization evidence:** a frozen selection process survived genuinely unexposed data with disclosed trials and uncertainty.

Current Pine Lab backtests consume the symbol's cached history; the API has no research date-window/split contract or durable exposure ledger. Panning the chart or looking at a shorter results window does not reserve a holdout. Do not label a run out of sample because the UI is showing a subrange. If the task needs temporal evaluation, first implement and test a dataset-window/warm-up/exposure contract, or perform a clearly separate external experiment with controlled datasets. Until then, mark in-app optimization exploratory/in sample.

Use a simple baseline, parameter-neighborhood and cost/delay sensitivity, relevant regimes and adequate effective information for the claim. Count correlated/overlapping returns carefully; number of trades is not automatically sample size. Keep gross, engine-assumed and realistically net costs distinct. Zero commission plus two ticks slippage in the current compiler is not spread/impact/financing/borrow coverage. Do not silently rewrite an existing strategy's assumptions to improve its result.

For statistical claims, use primary-method references, disclose assumptions and total search effort, and choose corrections/resampling suited to dependence. DSR/PBO can diagnose selection effects; they do not repair look-ahead, bad costs or invalid data. Avoid arbitrary universal trade-count, Sharpe or backtest-count pass thresholds and avoid optimizing the diagnostic itself.

Report exact configuration/data/engine identity and run IDs, failed/skipped checks, observed metrics with units/conventions, relevant sensitivity/uncertainty, and the next falsifiable experiment. Rejection or insufficient evidence is a useful result. Automated strategy exploration must stop at the agreed budget and must not convert in-sample ranking into a recommendation or future-return guarantee.
