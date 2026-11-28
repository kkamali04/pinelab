# Choose a Pine Lab workflow

These repository-oriented Markdown skills guide an agent that can read this checkout. Start with the task you want to accomplish; they do not all need to load together. Read repository instructions first and resolve app behavior from the current schema, APIs and validation record.

| Skill | Use it when | Status and evidence boundary |
|---|---|---|
| [Setup](pinelab-setup/SKILL.md) | Install, launch, diagnose prerequisites or connect your own agent. | Source launch/DEMO path has local Windows evidence; independent-PC, packaged and physical-phone gates remain. |
| [Strategies](pinelab-strategies/SKILL.md) | Clarify, preview, save and run a supported declarative strategy. | Uses the existing validated API/compiler and retained replay; arbitrary Pine/Python execution is unsupported. |
| [Research](pinelab-research/SKILL.md) | Find sources or assess data, timing, costs, selection and generalization claims. | Method instructions; does not install search tools or a research-window/exposure contract. |
| [Experiments](pinelab-experiments/SKILL.md) | Organize a bounded parameter comparison with complete trial records. | External-agent procedure; not a durable overnight scheduler or immutable study archive. |
| [Mentor](pinelab-mentor/SKILL.md) | Get a source-informed explanation or critique using relevant financial perspectives. | Curated source notes and a prompt; no celebrity endorsement, current-opinion simulation or demonstrated teaching outcome. |
| [Tutor](pinelab-tutor/SKILL.md) | Learn through placement, one question at a time, practice and review. | New adaptive teaching instructions and a synthetic progress-record example; no automatic learning database or validated mastery claim. |
| [Screenshots](pinelab-demo/SKILL.md) | Capture real app views and write short explanatory captions. | External-agent capture procedure; distinguish historical provider prices from synthetic fixtures. |
| [Memory](pinelab-memory/SKILL.md) | Resume research and keep reviewed, source-linked private notes. | Plain Markdown or an existing Lastknown setup; automatic embedded retrieval is not implemented. |

The embedded Assistant's actual tools and integration status are documented in [Agent workflow](../docs/AGENT-WORKFLOW.md). A file in this directory is not proof that the embedded Assistant has loaded it or gained a new tool. External agents may have their own search/file capabilities; those capabilities do not transfer into Pine Lab automatically.

For every setup task, use [device routing](../docs/DEVICES.md): detect the host OS
and architecture, distinguish a host from a phone/browser client, and report
actual platform verification. These Markdown workflows are portable instructions;
the application itself has local Windows testing only.

The app's reviewed [workflow catalog](../viewer/assistant_workflows.js) contains five built-in prompt starters. Choosing one fills the composer for review; it does not send the message or execute a tool. The catalog labels setup/research/tutor files as external-agent guidance and overnight/extra-provider capabilities as planned. Pressing Send later uses the normal bounded Assistant and its then-current chart context. Catalog implementation and model/teaching outcomes have separate validation requirements.

For agent-specific installation, follow that agent's skill documentation. Keep required sibling skills, references and repository docs available; copying a single `SKILL.md` can break its dependencies. Reading these files directly from the checkout is sufficient for an agent that lacks automatic skill discovery.

## Small demonstrations

Run these as separate tasks at the repository root. A suggested prompt is a recipe, not a receipt that the task has run.

| Goal | Copyable request | Verify |
|---|---|---|
| First synthetic run | Read `skills/pinelab-setup/SKILL.md` and `skills/pinelab-strategies/SKILL.md`. Launch an isolated source profile and run the bundled EMA example on DEMO. Show the retained result and report its ID and actual limitations. | Real engine success, correct synthetic symbol/spec, chart/markers when browser control exists, retained replay. |
| Understand the result | Read `skills/pinelab-mentor/SKILL.md`. Explain signal versus fill using my actual retained run, or a labeled hypothetical example if no receipt is available. | Specific evidence and simulation assumptions, no invented run or broker transaction. |
| Learn step by step | Read `skills/pinelab-tutor/SKILL.md`. Teach me signal/fill timing and costs in a short lesson, one question at a time. Keep progress in this chat unless I choose a private ledger path. | Learner's actual answers, a small skill map, review and a closing check. |
| Plan a comparison | Read `skills/pinelab-experiments/SKILL.md`. Propose at most three exact candidate changes, a baseline and a small budget; wait for an agreed run scope before execution. | Complete attempts and provenance if execution is later authorized; exploratory labels while no controlled unseen-data contract exists. |
| Explain the app in pictures | Read `skills/pinelab-demo/SKILL.md`. Capture a few actual feature views with one short caption each; retain source/run provenance. | Actual UI, readable focal content, historical/synthetic labels and exact retained-run identity. |

For concepts and source notes, see [Learning](../docs/LEARNING.md). For exact API calls and runtime limits, see [Agent workflow](../docs/AGENT-WORKFLOW.md); for what has actually been exercised, see [Validation](../docs/VALIDATION.md).

## Source attribution

Pine Lab's skills follow the project license. The tutor adapts general instructional ideas from Jane Street's [socratic-tutor at the reviewed commit](https://github.com/janestreet/agent_skills/blob/469868f4489cbdbe178c775a0af05bb6bef63689/socratic-tutor/SKILL.md), with original Pine Lab wording and examples and the [upstream MIT notice](pinelab-tutor/references/UPSTREAM-LICENSE.md) preserved. Jane Street's repository is a general agent-skill collection; it is not the source of Pine Lab's trading engine or research infrastructure and does not endorse this project.
