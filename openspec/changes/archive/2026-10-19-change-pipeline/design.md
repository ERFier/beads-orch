# Design

## Context

- A planned change has a record `s["specs"][key]` with `epic`, `tickets`, `integration_branch` and `done`; `gitops` logs `change <name> merged into <db>/<base>` when the epic merges, and `sync_specs` then sets `done`.
- `gitops.merge_into` builds a merge commit without a working copy and moves a target by compare-and-swap; `movable(db, target, s)` allows only the base branch and orch's integration branches (ADR-0019).
- Processor kinds are registered in `hooks.KINDS`; the gate runs through the gate shell with `gate_setup` (ADR-0011); `orch plan --change` creates a plan ticket for a folder.
- `state["candidates"]` holds the stored ranking with pins (ADR-0025).

## Goals / Non-Goals

**Goals:**
- One generic mechanism (ordered steps, a registry of step kinds) that fits orch itself and other projects.
- Keep the existing invariants: no push, base branches move only through `merge_into`, no ticket text in commands, hooks never stop the loop.

**Non-Goals:**
- Deploy and review-environment steps (a later change; they register as step kinds).
- Agent-written statistics snapshots.
- Pipelines across repos in a multi-repo workspace (each repo has its own).

## Decisions

### 1. A per-repo state machine

`s["pipeline"][db] = {"change", "steps", "index", "state": "running|waiting|held|done", "ticket", "batch", "proposal", "version", "tag"}`. A new run starts when a change record of `db` gets `done` after its change merge and no pipeline of `db` is active. Each loop pass calls `pipeline.tick(s)` once before dispatching: it advances at most one step per repo, and a waiting step only checks its condition. The state is saved under the state lock.

*Alternative:* pipeline steps as tickets in Beads. Rejected for the deterministic steps (they need no agent and must not wait in the dispatch order); the steps that need an agent (`propose`) or a human (`human:`, `approve-proposal`) create tickets.

### 2. Step registry

`pipeline.register(kind, fn)`; `fn(ctx) -> Outcome(state, message)` with `done`, `wait` or `fail`. Built-ins register at import; plugins through their entry point. `command:` and `human:` are prefixes resolved by the registry. Every call is wrapped: an exception becomes `fail`.

### 3. Holds through a pipeline ticket

A failure creates (once) a ticket `Pipeline of <db> held at <step>` labeled `needs-human`, `human-task`, with the error tail; no role, so it is never dispatched. `resume` clears the hold and retries; closing the ticket counts as `resume`.

### 4. Commands

Configured strings are run like the gate: `gate_setup` then the command, through the gate shell, cwd an orch-owned detached worktree of the base branch at the change's merge commit, timeout `timeout_s`. Placeholders are replaced with `str.format_map` over a fixed dict (`version`, `tag`, `change`, `repo` = the repo path); unknown placeholders fail validation at load. Output is logged and journaled as a `pipeline` line (`runs.jsonl`, ADR-0022).

### 5. Release

- Version: `version_command` output (fullmatch `\d+\.\d+\.\d+`) or the towncrier rule: any `removed`/`changed`/`added` fragment → minor (0.x) or as configured, else patch.
- In an orch-owned worktree on `chore/release-<version>` from the base branch: run the full gate (`test_command`), `towncrier build --yes --version <v> --date <today>`, commit `Release <v>`.
- `merge_into(db, "chore/release-<v>", release_branch)` and then `merge_into(db, release_branch, base)`. `movable` gains the configured `release_branch` for calls from the release step only.
- `git tag -a v<v> -m "<project> <v>" <release merge commit>` only if `refs/tags/v<v>` does not exist; never `-f`, never push.

### 6. restart-self

When idle, orch saves state and calls `os.execv(sys.executable, [sys.executable, *sys.argv])` (on Windows a new process and exit 0). The lock is released by the exec closing the descriptor; the new process takes it again. An install step before it changes the installed package, so the install check (REQ-19) is told about the pipeline's own install and does not hold a ticket.

### 7. propose and plan

`propose` creates a ticket `Propose <batch>` with role `propose` (kind `propose`, a bundled prompt `proposer.md` that follows the OpenSpec propose workflow: proposal, specs, design, tasks, validate) on a `docs/` branch, labeled with the batch's candidates as data in its description. It is dispatched with stage priority above new work, reviewed and merged like a ticket; the pipeline waits until it is merged. `approve-proposal` labels it `ready-to-merge` before its merge when present (the merge waits for `orch approve`). `plan` calls the plan entry point for the merged folder and notes the plan ticket on the candidates.

## Risks / Trade-offs

- [A release created by orch is outward-facing] → opt-in step; tags only created, never pushed; the ADR records it and AGENTS.md is updated narrowly.
- [restart-self loses an in-flight step] → restart only when idle and after saving state; the pipeline resumes from its saved index.
- [A wrong proposal from the agent] → it goes through review and the merge gate like code; `approve-proposal` is on by default.

## Migration Plan

No pipeline without the new section. For this repo, the release step enables a configured pipeline with `close-candidates, release, command:install, restart-self, propose, approve-proposal, plan` (whether `approve-proposal` stays is the user's decision).
