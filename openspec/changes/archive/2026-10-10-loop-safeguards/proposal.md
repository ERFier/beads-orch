# Proposal

## Why

Running orch on its own repo over two days showed that the dispatcher cannot yet be left alone:

- **An unbounded loop.** `beads-orch-6rs.1` cycled impl-complex → replan → impl-complex for about 5 hours (15 replans, ~45 agent runs). A successful replan resets the attempt counter, and nothing counts replans, so `needs_human` was never reached.
- **Environment faults counted as agent failures.** All of these were counted as failed attempts and escalated:
  - a gate that could not start (wrong bash, `~` in MSYS2, `uname` missing, venv not found);
  - a tool with a broken command line (`codex --full-auto`);
  - a command orch could not find (`openspec` is `openspec.cmd` on Windows).

  Agents, replanners and answerers spent tokens on problems they could not fix. At `orch approve`, the same faults sent finished tickets back to the implementer.
- **Interruptions leave debris.** Ctrl+C left tickets `in_progress`, which blocked everything that depended on them. Two orch processes (`run` and `approve`) overwrote each other's state, which duplicated an archive ticket. A running loop kept an outdated `orch.toml` until restart.

These are the first things to fix: every later change is built and gated by this loop.

## What Changes

- **Replans are bounded.** orch counts replans per ticket, and the count survives the attempt reset. When the limit is reached (new optional key `[general] max_replans`, default 1), an escalation to replan goes to `needs_human` instead.
- **Environment failures are not agent failures.** orch classifies a failed gate or agent run as an *environment failure* when:
  - the shell or a tool cannot be started;
  - the command exits with 126 or 127;
  - the shell reports a missing file or command before running anything;
  - a tool rejects its own command line.

  An environment failure:
  - counts no attempt and triggers no escalation;
  - labels the ticket `needs-human` with the cause;
  - at merge time, keeps the ticket `ready-to-merge` instead of sending it back. This also covers a main checkout that is on the wrong branch or has uncommitted tracked changes.
- **Preflight on start of `orch run`:**
  - checks that every command the configured roles need can be resolved (agent tools, `bd`, `git`, `bash`, the OpenSpec commands);
  - checks that the gate shell starts in the given working directory;
  - logs the resolved bash once.

  Missing pieces stop the run with a clear message instead of failing ticket by ticket.
- **Commands are resolved like a shell would.** orch resolves the program name through PATH including `PATHEXT`, so `openspec.cmd` and other npm shims work by their bare name on Windows.
- **Graceful shutdown.**
  - The first Ctrl+C lets the current ticket finish, then orch stops.
  - A second Ctrl+C aborts: orch stops the agent, sets the ticket back to `open` without counting an attempt, saves state and exits.
  - Agents no longer receive the console's Ctrl+C themselves.
- **One dispatcher per workspace.** `orch run` takes an instance lock in the data directory. A second `orch run` refuses to start, and a stale lock left by a dead process is taken over with a warning.
- **Recovery after crashes.** orch records which ticket it is processing. On start it reopens a ticket left behind by a dead run, without counting an attempt. It reports, without changing them, other `in_progress` tickets that carry a role but no hold label.
- **No lost state updates.** State changes from `orch run`, `approve`, `answer` and `plan` are merged into the current file under a short lock and written atomically. A command no longer overwrites another's changes.
- **Config changes take effect.**
  - `orch run` reloads `orch.toml` when the file changed, at the start of a loop pass. An invalid file is reported and the old config is kept.
  - Tickets held `ready-to-merge` are merged when the approval rule no longer requires a human.
- **An agent tool that cannot be started** (`FileNotFoundError`) no longer crashes the loop.

## Capabilities

### New Capabilities

- `escalation`: how failed attempts, review rounds and replans move a ticket between roles, and when a ticket goes to a human instead.
- `environment-failures`: how orch tells environment and tool faults from agent failures: preflight on start, classification of gate and agent results, command resolution, and treatment at merge time.
- `dispatcher-lifecycle`: start, stop and recovery of the dispatcher: instance lock, graceful shutdown, crash recovery, consistent state across concurrent commands, and config reload.

### Modified Capabilities

None. The only main spec, `test-harness`, is unaffected.

## Impact

- **Code:**
  - `kinds.py`: `fail`, `escalate`, `_process_meta`, `process_work` and the review path
  - `gitops.py`: `run_gate`, `do_merge`, `merge_or_hold`, `reopen_after_merge_failure`
  - `agents.py`: `run_agent`
  - `util.py`: `sh`, plus a new command resolution
  - `loop.py`: `run`, startup, signal handling, config reload
  - `state.py`: locked, merging, atomic save
  - `cli.py`: the state-writing commands use the same save
  - `config.py`: reload
- **Config:** new optional key `[general] max_replans` (default 1). It is documented in `docs/extending.md` and the template `orch.toml`. Existing workspaces keep working unchanged.
- **Data:** new files in the data directory (`orch.lock`, a state lock). `state.json` gains a per-ticket `replans` counter and a `running` marker. Both are additive, so older state files load.
- **Unchanged:** result-file fields, bundled prompts and hook events. `needs_human` is reused for the new cases.
- **Tests:** new flow tests with the fake agent and fake tools:
  - an always-red gate ends in `needs-human` after the replan limit;
  - a gate that cannot start, and a missing tool, count no attempt;
  - an environment failure at approve keeps `ready-to-merge`;
  - recovery reopens an orphaned ticket;
  - concurrent state writes keep both changes;
  - a config change is picked up.
- **Docs:** `docs/architecture.md` (loop lifecycle, failure classes, instance lock). Changelog fragments: `changed` (escalation, environment failures, approve) and `added` (`max_replans`, preflight, graceful shutdown).
- **Interaction:** `single-repo-mode` also edits `kinds.py`. Whichever lands second rebases. Later changes that build on this one:
  - `state-in-beads` (beads-orch-1t6) will replace the state locking;
  - `gate-environment` (beads-orch-edl) will make the gate's setup part explicit, which sharpens the classification here;
  - `orch-doctor` (beads-orch-cz3) will reuse the preflight checks.
