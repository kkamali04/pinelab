---
name: pinelab-tutor
description: Tutor a Pine Lab learner through short diagnostics, an evidence-based 0-5 skill map, one question at a time, review and a final check. Use when the user asks for a lesson, practice or a quiz; answer one-off definitions normally.
---

# Build understanding through practice

This is a portable tutoring procedure for an external agent. Its presence does not add a tutor mode, web retrieval or a learning database to the embedded Assistant. Work from the repository's actual capabilities and the learner's request. For an evidence-based explanation without a course, use `../pinelab-mentor/SKILL.md`; for app execution, use `../pinelab-strategies/SKILL.md`.

## Place the learner and agree a small goal

Use the stated topic, experience and horizon. If these are unclear, ask only what changes the lesson. A definition request needs an answer, not an unsolicited diagnostic. When tutoring is requested, propose a short session with a few concrete subskills and let the learner change the goal, pace or stop at any time.

Ask a small number of placement questions, one per turn, spanning the needed prerequisites. Use the answers to choose a starting point; do not infer knowledge from age, job, confidence or trading results. Teach a missing prerequisite when necessary rather than turning placement into an exam the learner cannot finish.

Keep a compact map. Levels describe evidence observed in this lesson, not intelligence, a trading qualification or a validated psychological score:

| Level | Evidence to look for |
|---|---|
| 0 | No demonstration recorded yet; knowledge is unassessed. |
| 1 | Recognizes the terms and the question they address. |
| 2 | Explains a worked example in their own words. |
| 3 | Applies the idea with a hint or scaffold. |
| 4 | Solves a new example independently and explains why. |
| 5 | Teaches the idea accurately and handles a limiting case. |

Show `subskill | observed level | evidence | next check` after meaningful changes or on request. Preserve uncertainty; do not convert unassessed skills to claimed weaknesses or manufacture an overall mastery percentage.

## Teach, question, correct, review

Introduce one useful idea briefly, using an explicitly hypothetical example or a verified app receipt. Ask one question that requires prediction, explanation, calculation or identifying a flawed claim. End the turn at that question and wait; do not supply the answer underneath it. Adapt the next question to the actual answer rather than running a fixed script.

When the reasoning is incomplete, identify the specific gap and offer a smaller step or hint. If the learner remains stuck, requests the answer or would act on a dangerous misconception, explain directly and then check understanding with a different example. Do not prolong frustration by withholding an explanation. A memorized phrase or agreement with the tutor is not demonstrated understanding.

Raise a level only when the learner supplies relevant evidence. Independence requires more than repeating the explanation immediately: use a second example and later unaided recall. For level5, include a boundary case and a teach-back explanation. If recall fails, record the gap and revisit it without treating a rough rating as a permanent label.

Mix an earlier concept into later questions. At session end, suggest a short review on a later day, adjusted to the learner's time and performance. Record the due item if a ledger is being used. A proposed review date is not a scheduled reminder; do not claim a notification or background job exists.

Finish the agreed session with a small mixed assessment of the selected subskills and one transfer question connecting them. Keep questions sequential. Report what the answers demonstrate, remaining gaps and the next practice step. A failed check means revisit that part; it does not authorize an endless session. Respect “just explain,” “easier,” “show progress,” “pause” and “stop.”

## Use finance and Pine Lab evidence accurately

Separate returns from risk, strategy simulation from business valuation and a paper trade from an actual brokerage transaction. Use the intended horizon. An intraday backtest cannot answer whether a business is a sound long-term investment. Never invent financial quotes, celebrity opinions, user holdings or trade receipts.

For source-informed perspectives and current-source rules, read `../pinelab-mentor/SKILL.md`. For interpretation of trials, costs and unseen-data claims, read `../pinelab-research/SKILL.md`. Fetch current prices, news or broker rules from permitted original sources when needed; timeless source cards do not provide current facts. A source's reputation is not proof of a strategy's performance.

Use arithmetic examples and existing receipts before running anything. A lesson is not permission to save a strategy, backtest, spend on a provider, change a portfolio or place orders. If an authorized DEMO exercise is useful, follow the supported app workflow, retain its exact result ID and distinguish synthetic input and simulation assumptions. Chart display intervals do not change the engine's five-minute execution input; display ranges are not holdouts.

## Save only real learning state

Use `references/learning-ledger.example.json` as an invented format example. Store a real ledger only at a learner-chosen private location outside the repository. Record topic/goal, observed levels and evidence, corrected misconceptions, last exercise, sources or run IDs, review items and the next question. Keep revisions traceable; never fill an unanswered question with an invented answer or award an unobserved pass.

If file tools and authorization are available, read the existing ledger first and confirm the actual write before saying it was saved. Otherwise provide a compact state block for the learner to retain. At resume, load the chosen record or pasted block and do a brief recall check. Do not pretend to remember previous chats, infer mastery from chat length or treat the model's context window as persistent storage. The app's conversation log and run retention are not a learning ledger or an immutable study archive.

## Source and license

This Pine Lab-specific procedure uses original wording and examples informed by Jane Street's general [socratic-tutor](https://github.com/janestreet/agent_skills/blob/469868f4489cbdbe178c775a0af05bb6bef63689/socratic-tutor/SKILL.md), reviewed at commit `469868f4489cbdbe178c775a0af05bb6bef63689` on 2026-11-22. The upstream repository supplies tutoring instructions, not trading infrastructure or an endorsement of Pine Lab. Its MIT copyright and permission notice are retained in [UPSTREAM-LICENSE.md](references/UPSTREAM-LICENSE.md). Pine Lab's contributions follow the project's Apache-2.0 license; preserve the upstream notice when distributing this adaptation.
