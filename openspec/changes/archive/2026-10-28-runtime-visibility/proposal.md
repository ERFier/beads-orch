# Proposal

## Why

- **Long silences on the console.** On 2026-10-20 the console of `orch run` printed `pipeline <repo>: rank done` at 20:32:52 and then nothing for 13 minutes, until `release done: released v0.19.0` at 20:45:47. The release step ran its full gate the whole time. The same run had 53 s of silence before `command:install ... done` (candidate `beads-orch-6fmj`).
- **The code has no start line for steps or release phases.**
  - `pipeline._step_once` logs only the outcome of a step (`<step> done`, `<step> waiting: …`, `held at <step>: …`).
  - `_release_steps` logs nothing between its sub-steps: version, release gate and towncrier, merge into the release branch, tag, merge back. The one exception is the wait for the merge queue (ADR-0052).
  - `gitops.release_gate` and `run_command` (the `command:` steps and `version_command`) log no start line. Attempt and merge gates log `<tid>: <stage> gate started`, and agent runs log `<tid> (<db>): starting <tool>`.
  - Nothing is logged while a phase runs, however long it takes.
- **`orch status` cannot show what `orch run` is doing.**
  - The Jobs block reads `runs` from `state.json`. Only ticket jobs write a `runs` entry, and the entry's `step` and `what` fields are written only around a merge (`kinds._merge_with_marker`).
  - A pipeline job that runs a release, or a merge job that runs a merge gate, does not show up at all (filed as `beads-orch-95aq`).
  - The journal (`runs.jsonl`) has the durations of past gates, agent runs and pipeline steps. No view uses them for the run that is in progress.
- **No view shows the dispatch queue** (candidate `beads-orch-clsm`, 2026-10-22).
  - `orch status` prints stage counts, but not which ticket starts next or why another one waits.
  - `bd ready` does not know orch's own filters, which live in `loop.dispatchable`, `loop.next_ticket` and `flow.order`: hold labels, open sub-tickets, change holds, paused providers, the dispatch pause, the WIP limit, expedite marks and stages.
  - A supervisor answers "what runs next" and "why has X not started" by reading the console and the code.

This change takes the candidates `beads-orch-6fmj` and `beads-orch-clsm`.

Candidates: beads-orch-6fmj, beads-orch-clsm

## What Changes

- **Phases.** A new module `progress.py` keeps the phases that run in the `orch run` process, per thread and nested. The phases are pipeline steps, release sub-steps, gates and agent runs. A phase that has no start line today logs one: `<subject>: <what> started`, plus `(usually <d>)` when the journal gives an estimate. The existing start lines of gates and agent runs stay as they are.
- **Heartbeats.** While jobs run, the scheduler thread logs the innermost phase of each job every 5 minutes (`progress.HEARTBEAT_S = 300`): `<subject>: <what> still running after <d> (since <HH:MM:SS>, usually <d>)`, or `no estimate` in place of `usually <d>`.
- **Expected durations.** An estimate is the median duration of the last ten matching journal lines, and needs at least three of them:
  - pipeline steps: `pipeline` lines with the same repo and step and the outcome `done`;
  - gates: `gate` lines with the same repo and stage and the outcome `passed`;
  - agent runs: `agent` lines with the same repo, kind and tool.
  The journal is reread only when its size or mtime changed, through the cache that `pool.Estimates` already uses.
- **Pipeline start lines.**
  - Each step logs `pipeline <db>: <step> started` when it is entered, and again when it resumes after a hold.
  - The release step logs a start line for each of its sub-steps: `release: version`, `release: release gate and changelog on <branch>`, `release: merge into <release_branch>`, `release: tag v<version>`, `release: merge back into <base>`.
  - When the release gate starts, orch sends one notification through `notify`: `pipeline <db>: release <version> started: running the release gate`. A failed notification is logged and never stops the step.
- **`orch status` shows the current activity.**
  - `orch run` writes its phases to the local file `<data>/activity.json`. The file holds the pid and, for each phase, its subject, what, depth, start time and estimate. It is rewritten atomically at each phase start and end, emptied when `orch run` starts and removed when it ends.
  - `orch status` prints an `Activity:` block from the file, one line per phase with its start time, elapsed time, estimate and expected end. It reads the file only while the pid it names is alive.
  - The block is left out when the file is missing, belongs to a process that has ended, or lists no phase.
- **`orch queue [--repo DB] [--all] [--json]`.** A new read-only command that prints, per repo and in dispatch order, the tickets `orch run` would start next. Each line has the role, the tool `kinds.pick_tool` would choose, and the reason for the position: expedite mark, stage, and position in `bd ready`.
  - With `--all` it also prints every open ticket with a role of the repo's level that orch does not start now, with one reason: a hold label, open sub-tickets, change held, provider paused, held by the WIP limit, in progress (with its job when one runs), waiting for an answer, blocked by open tickets, or not ready in Beads.
  - A dispatch pause or a schedule hold on `tickets` is printed as a header line above the order.
  - The command uses the loop's own selection code: `dispatchable` and the order of `next_ticket`, refactored into one lazy generator `loop.dispatch_order` that `next_ticket` and `orch queue` share.
  - It writes no state, takes no lock that `orch run` needs, changes no log-once memo, and starts only `bd` reads.
- **Docs.** ADR-0057, its line in `docs/decisions.md`, the module map, the data-file table and the loop section of `docs/architecture.md`, the status and queue sections of `docs/extending.md`, the threat model (Requirement index; the paragraph on `<data>/pool.json` extended to `<data>/activity.json`), and one `added` fragment.

**Added contract surface:**
- the CLI command `orch queue` with the options `--repo`, `--all` and `--json`, and its JSON document (`"v": 1`);
- the local file `<data>/activity.json`, which is not a state field;
- the module `progress.py`;
- the log lines described above.

No new `orch.toml` key, `machine.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label or dependency. This is not BREAKING for `orch.toml`, `state.json`, result files or the journal. Existing log lines and the existing `orch status` blocks keep their text.

Out of scope:
- ETA estimates for whole tickets, epics or changes (`beads-orch-esx`); this change only estimates the phase that is running.
- Typed notification events and per-event settings (`beads-orch-qdz1`); only the release start is notified.
- `runs` entries for merge, summary and pipeline jobs (`beads-orch-95aq`).
- A machine-readable `orch status --json` and an event stream for a UI (`beads-orch-izs`).
- A configurable heartbeat interval.

## Capabilities

### New Capabilities

- `progress-lines`: long phases log their start and heartbeats with an estimate from the journal (REQ-294, REQ-295, REQ-296).
- `dispatch-queue`: `orch queue` shows the dispatch order and why tickets wait, using the loop's own selection (REQ-300, REQ-301).

### Modified Capabilities

- `change-pipeline`: steps and release sub-steps log their start, and the release start is notified (REQ-297, REQ-298, added).
- `status-report`: the current activity of `orch run` is shown (REQ-299, added).

## Impact

- **Code:**
  - new `progress.py`: phase registry, heartbeats, estimates and the activity file;
  - `pool.py`: `Estimates.lines()`;
  - `loop.py`: `progress.install` and `uninstall` around the run, `progress.beat()` in `collect`, `dispatch_order`, the `skipped` collector of `dispatchable`, and `next_ticket` built on `dispatch_order`;
  - `agents.py` and `gitops.py`: phases around agent runs and `_gate_once`;
  - `pipeline.py`: step phases, release sub-step phases and the notification;
  - `cli.py`: the `Activity:` block and `cmd_queue` with its parser, help and completion.
- **Tests:** all offline, with the fakes. New: `tests/unit/test_progress.py` and `tests/integration/test_queue_cli.py`. Extended: `tests/unit/test_pool.py`, `tests/integration/test_pool_loop.py`, `tests/integration/test_pipeline_release.py`, `tests/integration/test_pipeline_command.py`, `tests/integration/test_req_status_text.py`, `tests/unit/test_req_flow_order.py` and `tests/unit/test_cli_help.py`. No existing expectation changes; `tests/fakes/` is unchanged; no new e2e test.
- **Docs:** ADR-0057, `docs/decisions.md`, `docs/architecture.md`, `docs/extending.md`, `docs/security/threat-model.md`, `changelog.d/+runtime-visibility.added.md`. No bundled prompt changes, because agents never see these lines.
- **Invariants:**
  - no push, tag, merge or shell;
  - hooks never stop the loop: no hook event is added, and the heartbeat, the activity file and the notification catch their own errors;
  - branches still move only through `merge_into`;
  - ticket and agent text never becomes an argument or a log subject: subjects are ticket ids, repo names, step names and versions that orch has checked.
