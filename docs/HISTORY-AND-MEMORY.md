# History and research memory

Pine Lab keeps the record of what happened locally. Your coding agent can keep
reviewed research notes separately, using plain Markdown or an optional memory
tool such as Lastknown. Provider sign-in does not import ChatGPT memories.

## Manage conversations

In **Assistant → Manage chats**, search titles and user/assistant messages,
rename the current chat, or archive it. Switch to **Archived chats** to open,
export or restore a chat. Archived chats are read-only until restored. Archive
preserves all turns, tool receipts and run links; it does not delete them.
Finish or stop an active turn before archiving. Search returns the newest 200
matches; refine the query for older material. Tool-event payloads are retained
in exports but are not part of message search.

**Export logs** downloads the actual application record. Inspect it before
sharing: pattern-based credential filtering cannot find every private value.
Search and metadata edits use the verified local/remote identity. They require
no model request. The current UI exposes these controls when the optional
Assistant is connected; its authenticated app API can manage history without a
ChatGPT connection. The [API contract](AGENT-WORKFLOW.md) documents the routes.

There are two databases under your selected private profile:

| Record | Purpose |
|---|---|
| `assistant.sqlite3` | Chats, turns, exact sanitized model inputs/replies and app-tool events. |
| `pine-lab.db` | Engine runs, trades and retained replay evidence. |

Use app exports or a SQLite online backup for a live database; WAL sidecars may
contain recent transactions. Neither database belongs in the source repository.
Chat archive does not remove retained engine runs or copies previously exported.

## Work with your own agent

Use the [agent setup prompt](AGENT-BOOTSTRAP.md) and load the
[memory skill](../skills/pinelab-memory/SKILL.md) when you want continuity across
research sessions. A useful private project folder is:

```text
my-pine-lab-research/
  notes/          Reviewed decisions, hypotheses and lessons
  experiments/    Every attempted variant and its assumptions
  evidence/       Selected chat exports and retained-run receipts
```

An agent with local file/API tools can research, code and work with Pine Lab's
validated APIs using its own provider and tools. It does not need to sign in to
the embedded Assistant. A regular ChatGPT conversation can help write rules;
without local tools it needs a manual handoff of those rules and actual results.

## Optional Lastknown workflow

[Lastknown](https://github.com/kkamali04/lastknown) is an optional, separately
installed notes/retrieval system. Its public repository includes an
[agent setup guide](https://github.com/kkamali04/lastknown/blob/main/INSTALL_FOR_AGENTS.md),
skill and MCP instructions. Pine Lab does not depend on it. Use the installed
version's own CLI/MCP instructions. Do not
copy a maintainer's binary paths, settings or personal vault into this project.

1. Select a private Pine Lab notes area in the user's existing memory setup.
   Check its actual vault/profile and permissions; preserve other projects.
2. Retrieve relevant prior notes through the agent's existing Lastknown tools.
   Read the source and freshness information; a search excerpt can be stale or
   omit the answer. A past hypothesis remains a hypothesis.
3. Inspect current Pine Lab specifications and retained results. Tie conclusions
   to the profile, conversation/turn/run IDs, spec/input hashes, engine version
   and execution assumptions when those are available. Missing evidence stays
   unknown; a memory hit does not prove a run happened.
4. Draft a short note using the skill's template. Distinguish user decisions,
   observed results, untested hypotheses, failed attempts and next actions.
   Store it in the user-selected private area when requested. Use the owner's
   existing indexing process; do not reset or reconfigure a personal index.

The delivered integration is an external-agent workflow. The embedded Assistant
does **not** currently query Lastknown, write memory notes, browse the web or run
general coding tools. Pine Lab has no automatic access to a personal vault.

## Next embedded memory step

Add an opt-in, project-scoped retrieval adapter to the same app-tool contract.
It should return bounded note IDs, excerpts, sources and freshness, record each
retrieval in the chat logs, and treat retrieved text as reference material.
Let users preview the exact note before saving it. Keep live chart/run evidence
authoritative when memory conflicts with it. Exposing a whole personal memory
store over a phone connection would defeat that project boundary.

Before describing this as supported, test retrieval/freshness, cross-project
isolation, unavailable-service behavior, note review/save, restart and deletion
semantics with a disposable memory profile. The app must keep working with the
adapter disabled or unavailable. No live Lastknown integration test is claimed.
