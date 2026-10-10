# Proposal

## Why

Running orch on its own repo showed that agents can step outside the contract between orch and the agent. When they do, orch breaks or throws away finished work:

- **Agents broke the dispatcher's own install.** `$ORCH` expands to `<dispatcher python> -m beads_orch`, and agents inherit orch's environment unchanged, including an activated venv's `PATH` and `VIRTUAL_ENV`. Agents reused that interpreter, found the installed orch lacked their branch's code, and "repaired" it with `pip install -e`. This happened in `beads-orch-6rs.18` and `6rs.20`; the first one crashed the running orch.
- **An agent ran a second real dispatcher.** Every agent gets `ORCH_CONFIG=<real orch.toml>`, and `ORCH_CONFIG` takes precedence over the working directory. The agent of `beads-orch-782.21` ran `python -m beads_orch run --once` in a temp workspace while debugging a test. That started a real dispatcher against the real workspace for about 18 minutes: it dispatched tickets and merged two, then died with the agent session. It left four approved but unmerged tickets and lost state writes.
- **Agents closed their own tickets.** Beads workflow text (the `bd prime` session hook and the Beads block in `AGENTS.md`) tells agents to `bd update --claim` and `bd close`. The agent of `beads-orch-7gh.21` closed its ticket at the end of its run. orch then gated and committed the work, but `orch pending` lists only open tickets, so the commit was never merged. The early close also unblocked dependent tickets too early.
- **Valid work was lost to an invalid result file.** Two runs of `beads-orch-6rs.6` finished green but wrote `\x00` inside the summary. orch logged "agent run failed", counted two attempts and handed the ticket to a human with its work uncommitted.
- **Runs ended while tests still ran.** The agent of `beads-orch-782.23` started the test suite as a background command and ended its turn to "wait for the notification". A headless run exits at the end of its turn, so no result file was written. The attempt was counted and the ticket escalated to a replan although the work was nearly done.
- **An agent left a dispatcher running.** The agent of `beads-orch-782.33` started `python -m beads_orch run` in a temp workspace while exercising the loop by hand. The process ran in its own session, so it survived the end of the run and kept polling for about an hour until a human found and killed it. Today orch kills an agent's process group only on timeout or interrupt, and never looks for processes that left the group.

Each of these turns finished work into lost attempts or human cleanup. Every later change is built by this loop, so these fixes come first.

## What Changes

- **An agent-facing command, `orch-agent`.** `$ORCH` in prompts becomes `orch-agent`, a small command orch puts on the agent's `PATH`. It has three subcommands: `ask`, `backlog` and `result`. Prompts no longer contain the dispatcher's interpreter or install path. The command finds its workspace through a variable that only it reads. The existing `$ORCH ask` and `$ORCH backlog` lines in custom prompts keep working unchanged.
- **A clean agent environment.** orch removes its own interpreter's scripts directory from the agent's `PATH`. It also unsets `VIRTUAL_ENV`, `PYTHONHOME` and `PYTHONPATH`, and stops passing `ORCH_CONFIG` to agents.
- **Dispatcher commands refuse to run inside an agent run.** When `orch` runs inside an agent run and resolves to that run's own workspace, it refuses the commands that act on the workspace: `run`, `plan`, `approve`, `answer`, `notify` and `spec`. Read-only commands and `orch` in other workspaces (for example a test's temp workspace) are unaffected.
- **orch checks its own install after every agent run.** orch records a fingerprint of its installed package before each agent run. If the fingerprint changed afterwards, orch logs which part changed, notifies the human and stops the loop gracefully. It does not crash later on missing files.
- **`orch-agent result` writes the result file.** The agent passes the result as JSON on stdin or as `--status`/`--summary` options. The command validates the input before writing. Invalid input exits non-zero with the parser's message (line, column, excerpt), so the agent fixes it within the same run. A result file written by hand is still accepted.
- **Invalid result files are named.** When a result file exists but does not parse, orch logs `result file invalid: <parser error>` instead of `agent run failed`. It records the same text in the ticket's history so the next attempt sees it. How such a run is retried belongs to the planned agent-strategies change (`beads-orch-w0w`).
- **Ticket lifecycle guard.** orch records the worked ticket's status, assignee and orch-owned labels before an agent run. If the agent changed them, orch restores them afterwards, logs the change and records it in the ticket's history. Labels a role's prompt tells the agent to change are exempt: the replanner swaps its role label.
- **Orphans become visible.** `orch pending` and `orch status` also list closed tickets that still carry `ready-to-merge` or `awaiting-review`. Previously, closed tickets disappeared from both.
- **orch ends processes an agent run leaves behind.** After every agent run, orch terminates the processes the run started that are still running, including detached ones on Linux, and logs each one.
- **Prompt rules.** Every bundled agent prompt tells the agent:
  - never claim, close, reopen or relabel the ticket it works on;
  - never install or change packages, venvs or tools outside its worktree;
  - run tests and the gate in the foreground;
  - end the run only after `$ORCH result` succeeded.
- **Fake agent.** It calls `orch-agent` from `PATH` instead of parsing an interpreter out of the prompt, and it writes its result through `orch-agent result`.

Out of scope: classifying and retrying failed runs (protocol, unfinished, quota), which belongs to agent-strategies (`beads-orch-w0w`). Also out of scope: OS-level sandboxing of agent CLIs and running agents in containers (`beads-orch-yjj`), and the gate's environment (`beads-orch-edl`). Ending leftover processes on macOS and Windows beyond the agent's process tree is also left to `beads-orch-yjj`.

## Capabilities

### New Capabilities

- `agent-confinement`: what an agent run can reach of the dispatcher. Covers the agent-facing command and how it finds its workspace, the agent environment, refusing dispatcher commands inside an agent run, and the install check after each run.
- `agent-result`: how an agent hands its result to orch. Covers the result command and its validation, how orch reports a result file that exists but is invalid, and the prompt rule that a run ends only after its result is written.
- `ticket-lifecycle-guard`: orch alone changes the lifecycle of the ticket being worked. Covers the snapshot and restore of status, assignee and orch-owned labels around an agent run, and listing closed tickets that still carry hold labels.

### Modified Capabilities

None. The test harness requirements stay as they are; only the fake agent's internals change.

## Impact

- **Code:**
  - `config.py`: `orch_cmd`, plus how the agent command finds its workspace.
  - `agents.py`: the run environment, the install fingerprint around runs, reading the result file.
  - `util.py`: environment scrubbing, and ending leftover processes after a run.
  - `cli.py`: the refusal guard, and `pending`/`status` listing orphans.
  - New module `agentcli.py`: the `orch-agent` subcommands.
  - `kinds.py`/`loop.py`: lifecycle guard hooks, stopping the loop on a changed install.
  - `beads.py`: reading closed tickets with labels.
- **Prompts:** all bundled agent prompts. `$ORCH` changes meaning, results are written through `$ORCH result`, and the new rules are added. Workspace prompt copies keep working because `$ORCH ask`/`backlog` keep their syntax.
- **Tests and fakes:** the fake agent calls `orch-agent` from `PATH` and writes its result through it. New tests cover the env scrubbing, the refusal guard, the install check, the result command, the lifecycle guard and the orphan listing.
- **Contracts:**
  - The result-file fields are unchanged.
  - `orch.toml` is unchanged.
  - The `$ORCH` placeholder's value changes, documented in `docs/extending.md`.
  - Agents no longer receive `ORCH_CONFIG`, a documented environment change.
  - One ADR records the agent-facing command and the agent environment contract.
  - Changelog fragments: `changed` for `$ORCH`/the environment, `fixed` for the lost-work bugs and leftover processes, `security` for confinement.
- **Docs:** `docs/architecture.md` (security model, agent run), `docs/extending.md` (placeholders, environment), `docs/security/threat-model.md`.
- **Dependencies:** none. The command is stdlib-only and ships inside `beads_orch` (ADR-0004).
