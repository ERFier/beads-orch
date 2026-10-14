# Proposal

## Why

After `agent-strategies` (part 1 of candidate `beads-orch-w0w`), a usage limit no longer costs attempts, but a role still has exactly one tool. When Anthropic's weekly limit is hit, every role waits for days, even though `orch.toml` already defines a `codex` tool that could do the same work. The codex tool itself is in poor shape:

- **The bundled template is broken (`beads-orch-32o`).** It still uses `codex exec --full-auto`, which codex-cli 0.160 removed. Two runs of `7gh.5` failed within a second with `error: unexpected argument --full-auto`, so every new workspace inherits a broken `impl-codex` role.
- **Codex has never run on Linux.** This workspace's `orch.toml` uses `--dangerously-bypass-approvals-and-sandbox` (the user's decision of 2026-10-07: the same trust level as the Claude tools). Both earlier spikes ran on Windows. Since 2026-10-10 orch runs in a Linux devcontainer.
- **orch does not know which model family a tool uses.** Later candidates need it: cross-model review (`beads-orch-afi`), the role catalogue for the planner (`beads-orch-0ys`) and usage reports by provider (`beads-orch-8m8`).

This is part 2 of `beads-orch-w0w`. It depends on `agent-strategies`: it uses the strategies, the provider pause and the session id, and it is built on that change without a release in between.

## What Changes

**Several tools per role**

- A role can name an ordered list of equivalent tools, `tools = ["claude-opus", "codex"]`, preferred tool first. `tool = "x"` keeps working as a list of one. Setting both is a configuration error.
- **Selection:** orch starts a run with the first tool in the list whose provider is not paused.
  - The ticket waits only when every tool of its role is paused.
  - Other roles keep running, as in part 1.
- **Within a ticket orch stays with the tool of its last session** while that tool's provider is available, so a continuation can resume the same session.
  - A switch to another tool is a fresh run in the same worktree and does not count as an attempt.
  - The switch is logged with both tool names.
- **The commit trailer and `orch status`** name the tool that actually ran, not the role's first tool.
- **`escalate_to` stays role-level:** escalation moves to a higher tier, while the tool list holds alternatives at the same tier.
- **Preflight** checks the program of every tool in every role's list, as it checks single tools today.

**Model family and model**

- **Two optional informational tool keys:**
  - `family`, the model family, for example `claude`, `gpt` or `qwen`. Claude Fable, Opus, Sonnet and Haiku are one family; GPT Astra, Sol, Terra and Luna are one family.
  - `model`, for example `opus`, `astra` or `qwen3.8-27b`.
- **Where they appear:** in the run's start log line and in `orch status`.
- **Defaults:** `family` defaults from the strategy (`claude` for `claude-code`, `gpt` for `codex`); `model` has no default.
- No behaviour depends on them in this change. `beads-orch-afi` and `beads-orch-0ys` build on them.

**Codex**

- **A built-in `codex` strategy:** default provider `openai`, default family `gpt`, and the default for commands whose program is `codex` or `codex.exe`.
  - It has no message patterns yet: the only observed codex failure, the usage error, is already classified as `tool`.
  - It has no session resume: `codex exec` cannot take a session id from orch, and `codex exec resume --last` could pick a human's interactive session. A continuation is therefore a fresh run.
- **The bundled template's codex tool** becomes `codex exec --dangerously-bypass-approvals-and-sandbox {prompt}`.
  - The docs state the minimum codex-cli version and the trust model: no codex sandbox, worktree isolation only, like the Claude tools.
  - Workspaces must update their own `orch.toml`, so a `fixed` fragment carries a migration note.
- **Linux check before the codex work:** a short spike in the devcontainer is a human task, because it runs a real agent. It covers the template command, `bd` and `orch-agent ask` from the agent, and writes in the worktree.

**Records**

- ADR-0016: tool lists and selection, the family and model keys, and the codex trust model.
- `docs/` and the template `orch.toml` are updated, with changelog fragments.

## Capabilities

### New Capabilities

- `tool-selection`:
  - ordered tool lists per role;
  - the choice of tool per run;
  - staying with a ticket's tool;
  - the switch without an attempt;
  - the trailer and status naming the tool that ran;
  - preflight over all listed tools.

### Modified Capabilities

- `agent-strategies` (introduced by `agent-strategies`):
  - the default strategy and provider for `codex` commands;
  - the new `family` and `model` keys.
- `agent-failure-handling` (introduced by `agent-strategies`): tickets wait only when every tool of their role is paused.

## Impact

- **Code:**
  - `config.py`: the `tools` role key, the `family` and `model` tool keys, validation, and `role_tools(rc)`;
  - `strategies.py`: the `codex` strategy and the `family` defaults;
  - `agents.run_agent` callers in `kinds.py`: tool choice per run, which replaces `rc["tool"]`;
  - `loop.next_ticket`: a role waits only when all its tools are paused;
  - `gitops.commit_body`: the trailer of the tool that ran;
  - `preflight.py`: check every listed tool;
  - `cli.cmd_status`;
  - the template `orch.toml`.
- **State:** `st["session"]["tool"]` from part 1 decides the tool to stay with. Nothing new.
- **Config contract:** additive. `tools`, `family` and `model` are optional, and `tool` keeps working. The fixed template is a `fixed` fragment with a migration note.
- **Tests:** the fake agent is reused under two tool names with different providers. No new fake.
- **Out of scope:**
  - an opencode strategy, because opencode has never run (it stays `generic`);
  - codex session resume and codex message patterns, which are added once observed;
  - `throttled` and `auth` classes;
  - pausing all remote providers on a network error;
  - cross-model review (`beads-orch-afi`) and the role catalogue (`beads-orch-0ys`).
