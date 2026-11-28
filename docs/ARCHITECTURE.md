# Architecture

```text
Browser UI
  → Python viewer: static assets, local session handling, Assistant routes
  → FastAPI engine: bars, validated strategies, backtests, retained history
  → pinned PyneCore child process
  → local SQLite and user-owned bar cache

Assistant: Codex/ChatGPT → bounded app-tool harness → validated engine APIs
           ↘ local SQLite conversations, prompts, replies and tool/run receipts
Optional future services: user-configured sync, encrypted backup and releases
```

`pinelab_local.py` starts the source app with its own profile and two loopback services. It creates the ledger, generates synthetic demo bars, imports validated CSVs, protects the engine with a per-launch token and contains child processes. This source includes validated user specs and an original untuned EMA example; trader-specific strategy implementations are excluded. Local mode admits one OS-user profile and requires the app origin for writes. Optional explicit Tailscale host/user settings admit one authenticated Serve identity; default proxy requests are refused. No cloud worker or owner-issued account starts.

`viewer/` is the JavaScript/HTML chart UI and Python viewer. `viewer/api/` holds validation, compilation, execution and run history. `bot/` contains data/runtime helpers. `db/schema.sql` is the schema, not a user database. `tools/` contains runtime account helpers and selected tests. Other root `pinelab_*.py` files retain prototype Windows and cloud-client components outside the source-launch path.

Core state must become independent of any maintainer service. Do not automatically import an existing prototype identity or use another project's environment file. Preserve the distinction between chart interval display, execution timeframe, data feed/version, strategy source and execution assumptions in result provenance.

Fresh supported CSV runs capture the unique converted OHLCV artifact before cleanup. The pinned reader supplies execution values, the receipt records container/value hashes, and history retains the actual binary input plus receipt. Browser comparison covers timestamps/closes. Unsupported/lossy readers remain unverified. `pinelab_pyne.py` scopes Windows publication compatibility (`windows-private-publication-v2`) to that private conversion directory; the installed upstream package and engine pin stay unchanged.

`viewer/assistant_harness.py` coordinates up to 12 model steps/six backtest attempts per turn through named catalog/spec/run/compare tools. Model/engine calls do not hold SQLite transactions. `viewer/assistant_store.py` keeps owner-scoped chat, event and execution references in the profile's `assistant.sqlite3`; it is never served as a static file. The browser polls status/events and lets the user explicitly open a retained result. Stop interrupts model work and prevents later tools; an already accepted engine request can finish and retain its receipt. Restart marks unfinished turns interrupted rather than resuming a process that no longer exists.

Current model context is bounded recent server-held history, workflow references and screen/draft facts. Complete application-visible prompts, replies and tool receipts remain locally inspectable/exportable. Provider-neutral model adapters, web research tools, general coding, richer experiment memory and optional remote tracing are separate work. See [agent workflow](AGENT-WORKFLOW.md) and [observability](OBSERVABILITY.md).
