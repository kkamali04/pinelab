# Reviewed research and skill sources

Reviewed on 2026-11-20 using Exa search and retrieval of the source pages below. These are references for research discipline, not evidence that a Pine Lab strategy is profitable. Links describe the content reviewed; upstream branches and documentation can change. No external skill scripts were installed or executed, and no third-party skill text/code is bundled here. The Pine Lab skills are original instructions tied to this repository's interfaces and limitations.

## Primary references

| Source | How to use it |
|---|---|
| Bailey, Borwein, López de Prado and Zhu, [The Probability of Backtest Overfitting](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf) | Understand selection across tried configurations and CSCV/PBO assumptions. Record trials; PBO cannot repair an invalid simulator/data/cost model and must not become the optimization objective. |
| Bailey and López de Prado, [The Deflated Sharpe Ratio](https://davidhbailey.com/dhbpapers/deflated-sharpe.pdf) | Study selection bias, return-distribution assumptions and trial counts before interpreting an impressive selected Sharpe. It is not a blanket pass certificate. |
| QuantConnect, [Research Guide](https://www.quantconnect.com/docs/v2/cloud-platform/backtesting/research-guide) | Read concrete overfitting and out-of-sample controls. Its illustrative backtest-count gauge is not a universal statistical threshold for Pine Lab. |
| Alpaca, [Historical Stock Data](https://docs.alpaca.markets/us/docs/historical-stock-data-1) and [Historical bars API](https://docs.alpaca.markets/us/reference/stockbars) | Record feed, timeframe, corporate-action adjustment, symbol mapping and pagination. IEX and consolidated SIP describe different information sets; check actual account access rather than assuming a feed. |
| Alpaca, [Market Data FAQ](https://docs.alpaca.markets/us/docs/market-data-faq) | Check bar timestamp/aggregation conventions and why provider results can differ. Do not substitute a chart timestamp for signal information availability. |
| PyneSys, [pinned PyneCore source](https://github.com/PyneSys/pynecore/tree/45bc81038422fe093457e5dca6d83c9883254b46) | Inspect the runtime actually used by Pine Lab. Current upstream docs or a matching version number do not prove identical execution behavior. |

For Pine Lab's maintained execution contract, prefer the local validator/compiler and `tools/pinelab_strategy_execution_model_test.py`. Cross-platform comparisons require matched data and execution settings; the cited sources do not establish TradingView parity.

## External skills considered

The entrypoint content and linked license were inspected. Dependencies, referenced scripts, statistical implementations and all repository files were not exhaustively audited. These links are optional reading; importing one is a separate decision after reviewing its current version and requirements.

| Candidate and license | Review conclusion |
|---|---|
| QuantSkills [quant-research SKILL.md](https://github.com/quantskills/skill-quant-research/blob/main/SKILL.md), [GPL-3.0-only license](https://github.com/quantskills/skill-quant-research/blob/main/LICENSE) | Broad point-in-time, execution and reporting workflow. Useful external checklist; not copied into this Apache-2.0 skill set and not a Pine Lab adapter. It expects its own references/scripts. |
| Arthera [backtest-validation SKILL.md](https://github.com/artherahq/skills/blob/main/skills/backtest-validation/SKILL.md), [Apache-2.0 license](https://github.com/artherahq/skills/blob/main/LICENSE) | Requires a separate gauntlet and point-in-time skill. Its PASS/WARN vocabulary and fixed statistical claims require careful interpretation; do not translate its verdict into a Pine Lab certification. |
| Jimmy7892 [quant-research SKILL.md](https://github.com/Jimmy7892/quant-research-skill/blob/master/skills/quant-research/SKILL.md), [MIT license](https://github.com/Jimmy7892/quant-research-skill/blob/master/LICENSE) | Focuses on parameter regions/pooling and external analysis scripts/engine. Its compulsory large searches and broad numeric rules are unsuitable defaults for Pine Lab's bounded app workflow. Review the underlying method and implementation before optional use. |

Pine Lab therefore ships a smaller setup/spec/research set with executable format examples, current API calls and explicit unsupported capabilities. This avoids presenting an unrelated framework or a marketplace description as an installed, tested integration.

## Selecting more skills

Find the maintained source, read the complete entrypoint and relevant dependencies, verify license/provenance, identify required services/permissions and test a realistic bounded task in scratch state. Prefer a primary-method link to a copied methodology. Do not adopt profitability claims, universal numeric gates or new account/network permissions merely because a skill uses professional terminology. Preserve the user's actual project objective and existing tool/data boundaries.
