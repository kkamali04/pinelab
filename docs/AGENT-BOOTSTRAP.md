# Give Pine Lab to your agent

Paste the repository link or checkout path with this request:

```text
Set up Pine Lab for me on this device.
Repository or checkout: <PINE_LAB_REPOSITORY>

Read AGENTS.md, docs/DEVICES.md, docs/SETUP.md and
skills/pinelab-setup/SKILL.md. Detect OS and architecture. Determine
whether I need a local host or a browser client, and desktop-only
or computer-plus-phone access from my request.

Use an isolated profile and unused port for initial checks. Preserve
existing projects and services. Install locked dependencies, verify
the chart, run the bundled EMA example on synthetic DEMO data once,
and reopen that retained result without rerunning it. Check markers
visually if browser control is available; otherwise say so.

Windows is the tested host path. Treat other native hosts as
compatibility work and report blockers. Phones/tablets connect to
a running host; follow the private Tailscale route when requested.
Do not claim physical-device verification from viewport emulation.

Leave GitHub/provider sign-in and login codes to me. Keep private
data outside the repository. No overnight search or brokerage action
is part of setup. Explain the optional ChatGPT Assistant after the
chart/engine work. External Claude agents can read the skills; an
embedded Claude provider is not implemented.

Leave the verified app available and report the URL, profile path,
launch/stop commands, retained run ID and actual checks/limitations.
```

## Use your existing desktop agent

Codex, Claude Code, Cursor and similar coding agents can read the checkout's
skills and operate the documented local APIs with their own tools. No embedded
ChatGPT login is required. Read only the skills relevant to the task, and keep
actual run receipts with your research. A regular chat without file/API tools
needs you to transfer rules and results manually.

The embedded Assistant is optional on desktop and useful for a phone browser
connected to the same computer. It currently has bounded Pine Lab operations;
the external agent's web, coding and memory tools remain separate. For continuity,
use [history and memory](HISTORY-AND-MEMORY.md) and the memory skill.

## Get the public source

```sh
git clone https://github.com/kkamali04/pinelab.git
cd pinelab
```

Use that local path in the prompt. The public source starts from an audited
snapshot; legacy installation history and private research are outside it.

[Device routes](DEVICES.md) · [Skills](../skills/README.md) · [App tools](AGENT-WORKFLOW.md) · [Validation](VALIDATION.md)
