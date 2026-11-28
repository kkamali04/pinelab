# Learn through evidence

Pine Lab's current embedded Assistant can discuss supported strategies and retained results. The portable [mentor skill](../skills/pinelab-mentor/SKILL.md) adds a source-informed teaching workflow for an external agent; it does not install a persona picker or web retrieval in the app. The [experiment skill](../skills/pinelab-experiments/SKILL.md) guides a bounded comparison; a durable overnight controller remains future work.

## Four useful perspectives

Use a business-owner lens for cash generation, competition and valuation; a risk/cycle lens for adverse scenarios and market expectations; a behavioral coach for decision habits; and a skeptical quant for data, timing, costs and overfitting. These are educational roles with cited influences, not simulated endorsements or the current opinions of famous investors.

For example, a share-price decline can prompt four different checks: did earning power change, what risks are unresolved, am I reacting to fear or a written plan, and what evidence supports my proposed trading rule? Different horizons can produce different answers. A stock held for days and a business investment held for years need different hypotheses.

## Curated starting notes

| Original source | Lesson to investigate | Limitation |
|---|---|---|
| [Buffett1996 letter](https://berkshirehathaway.com/letters/1996.html) | Know which businesses you can evaluate and where your knowledge ends. | Does not validate intraday signals. |
| [Buffett2013 letter](https://www.berkshirehathaway.com/letters/2013ltr.pdf) | Separate productive business ownership from price speculation; consider costs and diversification. | Its examples are not a universal allocation prescription. |
| [Marks: Taking the Temperature](https://www.oaktreecapital.com/insights/memo/taking-the-temperature) | Examine investor psychology and what consensus may have overlooked. | Sentiment is not a dependable turning-point clock. |
| [SEC behavioral bulletin](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins-72) | Journal noise trading, concentration and reluctance to acknowledge losses. | Tendencies are not an individual diagnosis. |
| [Barber and Odean2000](https://faculty.haas.berkeley.edu/odean/Papers%20current%20versions/Individual_Investor_Performance_Final.pdf) | Compare gross and net outcomes when trading more frequently. | Historical US household sample and fee environment. |
| [Deflated Sharpe Ratio](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf) and [PBO](https://davidhbailey.com/dhbpapers/backtest-prob.pdf) | Record search effort and selection effects. | These methods cannot repair a faulty backtest. |
| [Time Series Momentum](https://www.aqr.com/Insights/Research/Journal-Article/Time-Series-Momentum) | Distinguish own-price trends from cross-sectional rankings. | Monthly futures evidence is not five-minute stock evidence. |
| [TradingView look-ahead explanation](https://www.tradingview.com/support/solutions/43000614705-strategy-produces-unrealistically-good-results-by-peeking-into-the-future/) | Ask when information and tradeable prices were available. | Pine Lab requires its own engine-specific verification. |

Reviewed 2026-11-22 using Exa discovery, original-source retrieval and selected passages. These are short original paraphrases with links; no books or source libraries are mirrored. The [source cards](../skills/pinelab-mentor/references/source-cards.json) preserve locators, evidence types and limitations. This is a starting curriculum rather than a claim to have read every author's books or identified the world's best traders.

## Research-paper intake

Use [arXiv](https://arxiv.org/) for discovery, then retrieve the exact paper/version and any code/data license. A preprint is not peer-review certification or a proven live strategy. Record the universe, date range, availability timestamps, target, costs, tuning/search procedure, evaluation split, benchmark, uncertainty, negative findings and reproduction gaps.

Distinguish source claims from independently reproduced results. Reject a paper's marketing conclusion when its actual metric or benchmark does not support it. Prefer a small reproducible baseline over a complicated system that cannot be audited. Do not execute downloaded scripts or copy third-party strategies without inspecting their code, dependencies and license.

A useful learning sequence is: prices/returns and orders; risk and position size; transaction costs and data timing; company fundamentals and valuation; one explicit strategy hypothesis; controlled comparison; selection bias and genuinely unseen evaluation. A no-trade decision and a failed hypothesis are legitimate learning outcomes.

## Try it with your agent

```text
Read skills/pinelab-mentor/SKILL.md and docs/LEARNING.md.
Teach me the difference between a short-term trading rule and a long-term
business investment. Use one small hypothetical example and one cited source.
Then help me write a paper-trade journal entry. Do not place orders or start
a backtest until we have agreed on rules, data and a small experiment budget.
```

For current news, prices or broker rules the agent needs fresh sources. For actual Pine Lab runs, use recorded tool receipts. Neither an educational persona nor a paper's reputation supplies missing execution evidence.

## Practice with a tutor

Use the [tutor skill](../skills/pinelab-tutor/SKILL.md) when you want a short lesson or quiz. It places a few concrete subskills on an evidence-based 0–5 map, asks one question at a time, corrects specific misunderstandings, revisits earlier concepts and closes with a small assessment. The ratings describe what was demonstrated in the lesson; they are not a financial qualification or a validated measure of a person's ability. A simple definition still gets a direct answer.

```text
Read skills/pinelab-tutor/SKILL.md. Give me a short beginner lesson on
signal timing, fills and simulation costs. Ask one question at a time,
adapt to my answers and finish with a small check. Use hypothetical
prices unless I provide a retained run. Do not start a backtest or place
orders. Keep progress in this chat until I choose a private ledger path.
```

A model's context is not durable learning memory. The skill provides an [invented ledger format](../skills/pinelab-tutor/references/learning-ledger.example.json), which an authorized file-capable agent can maintain at a user-chosen private path. Without a confirmed file write, it can offer a saved-state block for the learner to keep. At resume, load that record and check recall rather than inventing prior knowledge. Neither a date in a ledger nor these instructions schedule a reminder or install an app learning database.

The procedure is informed by Jane Street's general [socratic-tutor](https://github.com/janestreet/agent_skills/blob/469868f4489cbdbe178c775a0af05bb6bef63689/socratic-tutor/SKILL.md), read with its MIT license at commit `469868f4489cbdbe178c775a0af05bb6bef63689` on 2026-11-22. Pine Lab uses original wording and finance/app examples and preserves the [upstream notice](../skills/pinelab-tutor/references/UPSTREAM-LICENSE.md). This is tutoring methodology, not Jane Street trading infrastructure, investment advice or endorsement. No whole book was read or copied to create this skill, and no model teaching-efficacy evaluation is claimed.

