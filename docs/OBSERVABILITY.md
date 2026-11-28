# Chat history, tracing and evaluation

Pine Lab should keep its local SQLite conversation/tool/run records as the application source of truth and offer a separate, optional tracing adapter. Tracing is useful for understanding what an agent did; it should not be required to reopen a chat, recover a saved strategy or use the chart. This is an architecture recommendation, not a claim that a tracing service is already integrated.

The likely intended tracing product is **Langfuse**. Of the candidates reviewed on 2026-11-20, it is the first optional dashboard worth evaluating for Pine Lab. Its traces, conversation grouping, experiments and evaluations fit the workflow; its self-hosted deployment is substantially larger than this single-user app.

## Practical comparison

Features and licensing below come from current upstream source/docs, not a local installation benchmark. No service was deployed, account created or chat uploaded for this review. Pin and recheck a specific release before integration.

| Product | License and local deployment | Fit for Pine Lab |
|---|---|---|
| [Langfuse](https://github.com/langfuse/langfuse) | MIT outside specified `ee` directories. Web/worker, PostgreSQL, Redis/Valkey, ClickHouse and object storage; the sample stack uses MinIO. Optional AI gateway is separate. [License](https://github.com/langfuse/langfuse/blob/main/LICENSE), [architecture](https://langfuse.com/self-hosting). | First optional trace/eval dashboard to evaluate. Keep the app usable with it disabled or unreachable. |
| [Phoenix](https://github.com/Arize-ai/phoenix) | Current server source uses Elastic License 2.0, including a hosted-service restriction. Local SQLite is supported; PostgreSQL is recommended for production. [License](https://github.com/Arize-ai/phoenix/blob/main/LICENSE), [architecture](https://arize.com/docs/phoenix/self-hosting/architecture). | Convenient local trace/experiment sandbox, but evaluate its actual license separately from permissive SDK/instrumentation components. |
| [OpenLIT](https://github.com/openlit/openlit) | Apache-2.0. Current sample Compose includes the app, ClickHouse and NATS, with local SQLite app storage. [License](https://github.com/openlit/openlit/blob/main/LICENSE), [Compose](https://github.com/openlit/openlit/blob/main/docker-compose.yml). | OTel-focused alternative when infrastructure metrics/guardrails matter; still an additional service stack. |
| [LangWatch](https://github.com/langwatch/langwatch) | Apache-2.0 core, commercial `enterprise/` modules, MIT SDKs. Full Compose includes app/workers, NLP/evaluators, PostgreSQL, Redis and ClickHouse. Its standalone Node route currently names macOS/glibc Linux. [Licensing](https://langwatch.ai/docs/self-hosting/licensing), [deployment](https://langwatch.ai/docs/self-hosting/deployment/docker-compose). | Broad agent simulations/evaluations; test Windows setup and feature boundaries before recommending it to every user. |
| [LangSmith](https://github.com/langchain-ai/langsmith-sdk) | SDK is MIT; that does not make the whole platform a freely self-hostable MIT service. Self-hosted platform is an Enterprise add-on with a licensed multi-service deployment. [SDK license](https://github.com/langchain-ai/langsmith-sdk/blob/main/LICENSE), [self-hosting](https://docs.langchain.com/langsmith/self-hosted). | Useful if a team already uses it; a poor mandatory dependency for an account-free community install. |

Self-hosting still needs hardware, storage, maintenance and backups. Hosted plans, retention and paid features vary; model-based evaluators can incur their own inference charges. None of these tools validates a trading edge merely by tracing it.

## Application history remains distinct

Use app-owned IDs and transactional records for conversations, turns, validated strategy versions, accepted tool operations, engine runs and replay. Store exact execution/data provenance with the result. Recovery and UI state must not depend on a trace exporter completing successfully. A tracing record is a diagnostic copy that may be sampled, redacted, dropped or retained for a different period.

Langfuse sessions group traces for replay and analysis; LangSmith's tracing-thread example explicitly maintains conversation history in an application store. Their larger platforms also offer agent/state services, but adopting those is a separate architecture decision. [Langfuse sessions](https://langfuse.com/docs/observability/features/sessions), [LangSmith tracing threads](https://docs.langchain.com/langsmith/threads).

## Proposed optional adapter

Create one trace per user turn and one session per app conversation. Child spans should represent model requests, validation/repair, app-tool dispatch, engine acceptance/completion and history replay. Correlate with opaque conversation/turn/operation/run IDs, schema/engine versions, status, duration and actual reported usage. Missing usage or unknown subscription cost must remain unknown.

Start with metadata only. Raw questions, answers, strategy rules, bars, tool arguments/results and private file paths need an explicit content-capture setting. Never record credentials, device codes, cookies, authorization headers or credential-store files. Redact before export, including third-party auto-instrumentation, and make configured destinations/retention visible. Keep a bounded queue, short exporter deadlines and observable drop/error counts; an unavailable dashboard must not block a backtest.

Langfuse documents client-side masking and warns that separate exporters need their own filtering. Self-hosted OSS deployment telemetry can be disabled; self-hosting does not automatically mean no outbound connection. LangWatch also documents usage/hosted-service switches. [Langfuse masking](https://langfuse.com/docs/observability/features/masking), [Langfuse telemetry](https://langfuse.com/self-hosting/security/telemetry), [LangWatch outbound data](https://langwatch.ai/docs/self-hosting/data-and-telemetry).

Trace the application-owned boundary around Codex subprocess/app-server calls. A Python OpenAI-client wrapper does not automatically instrument another executable's internal calls. Provider-reported events can add detail after a version-specific test. Claude Agent SDK has a documented OTel integration, but still needs privacy and tool-inventory checks. [Claude SDK tracing example](https://langfuse.com/integrations/frameworks/claude-agent-sdk). A tracing gateway is not a reason to relay subscription tokens or change model authentication; provider rules in [the agent workflow](AGENT-WORKFLOW.md) still apply.

## Evaluation and blind testing

Trace/evaluation platforms can organize datasets, experiments, code scores and human feedback. They do not automatically conceal answer keys, prohibit test-set reuse or stop a model reading its evaluation database. Keep evaluator-only prompts/rubrics and expected facts outside model tools/context. Separate development examples, regression cases and genuinely unseen tests. [Langfuse datasets](https://langfuse.com/docs/evaluation/experiments/overview).

For this app, deterministic checks should validate exact canonical rules, actual tool effects, data/version identity, fill timing, retained replay, cancellation/idempotency and stale chart behavior. A real-model browser task verifies interpretation and workflow; mocked responses verify plumbing/races. Report these separately. Model-as-judge prose scores are secondary to engine/application receipts.

Agent behavior tests and strategy market holdouts are two different evaluations. A well-behaved agent may still overfit a strategy. Chronological data windows, warm-up, frozen objectives and durable exposure/trial records need their own implementation and checks before out-of-sample claims.

## Existing chart and strategy platforms

Comparable systems already exist. [Jesse](https://github.com/jesse-ai/jesse) combines a self-hosted strategy dashboard, research/backtest tools and [agent MCP workflows](https://docs.jesse.trade/docs/mcp/). [Freqtrade/FreqUI](https://www.freqtrade.io/en/stable/freq-ui/) provides browser backtesting and retained-result comparison. [Vela](https://github.com/LuxAlgo/Vela) has a chart workspace, with [Vela-pinets](https://github.com/LuxAlgo/Vela-pinets) connecting a separate Pine runtime and strategy-fill markers; their licenses differ.

Pine Lab's specific direction is its PyneCore-backed, stock-data-oriented chart/spec/agent workflow and local provenance. Those systems are useful references or alternative products to evaluate. They are not proof of matching execution semantics, and switching an engine or importing their code requires separate compatibility/licensing work.
