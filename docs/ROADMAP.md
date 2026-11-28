# Roadmap

The primary desktop agent route uses your own coding agent and the portable
skills. The optional embedded Assistant gives the same computer-hosted app a
conversational interface, including from a phone browser. Provider capability,
device verification and app-tool coverage remain separate.

Conversation search, rename and reversible archive/restore are implemented.
The [history and memory guide](HISTORY-AND-MEMORY.md) describes external private
notes and the optional Lastknown workflow. An opt-in, project-scoped embedded
Lastknown adapter remains planned; it must preserve source/freshness receipts
and function without exposing a user's entire personal vault.

1. **Local core:** source launcher, isolated profile, activation-free local use, CSV import UI, synthetic demo and dependency lock are implemented. Validate on an independent clean Windows machine and CI; extend instrument metadata and packaging separately.
2. **Workflow verification:** bounded app tools, SQLite conversation/event history, visible prompts/receipts, export, draft continuity, retained-run buttons and Stop are implemented. Offline workflow/HTTP checks and browser transport regressions are distinct from real ChatGPT evaluations. Preserve failures and post-fix regressions in [validation](VALIDATION.md), alongside successful synthetic-data workflows. Continue independent-PC, actual Serve/phone and packaged checks.
3. **Public release:** Apache-2.0 is selected and recorded in LICENSE, NOTICE and package metadata. Exact vendored chart asset correspondence is verified in [third-party notices](../THIRD_PARTY_NOTICES.md). Remaining work includes independent clean Windows installation, CI, reviewed collaborator attribution, applicable distribution notices, required user-facing attribution and a clean versioned source candidate. A packaged installer has separate acceptance work.
4. **Optional services:** user-configured self-hosted sync/backup/accounts; explicit data-sharing choices; implemented encryption/restore proof; signed releases and rollback with independent maintainer keys.
5. **Extended agent/clients:** add a tested Claude adapter with supported authentication, online primary-source research tools, richer experiment/trial records, cross-restart reconciliation and a portable CLI/MCP interface. Optional identity-gated Tailscale Serve mode is implemented; actual phone/reconnect testing remains. Rigorous unseen-data evaluation needs a real data-window/exposure contract. Keep local SQLite authoritative and tracing optional; see [agent workflow](AGENT-WORKFLOW.md) and [observability choices](OBSERVABILITY.md).

The [source setup](SETUP.md) is available. Remaining limitations include the legacy activation-based packaged path, Windows-focused process/credential integration, limited CSV instrument metadata, pending physical-device/package checks, and incomplete collaborator attribution and distribution-notice review. Default access is loopback-only; optional Tailscale mode admits exactly one configured identity. The current agent operates supported local specs and retained results; autonomous web research and general coding remain planned.

The source candidate was selected from legacy commit `f0da6ab5b6a34fe3c233ec84efa08293f50c09aa`. Private discussions, user data, historical market exports, mirrored upstream documentation, screenshots and the legacy Git history are intentionally outside this repository.
