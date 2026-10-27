# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADR (task 1.1) assigns the requirement numbers (`REQ-<n>`): the next free numbers after the highest one in `docs/` (REQ-262 at the time of writing, unless a change merged in between takes it), in spec order:
- `n`: Work runs as jobs in a worker pool;
- `n+1`: A job owns its ticket, target branch or pipeline;
- `n+2`: Gates and tools have their own limits;
- `n+3`: Resource needs are estimated from the journal;
- `n+4`: Admission control keeps the machine inside its limits;
- `n+5`: A waiting start is logged once per reason;
- `n+6`: Each reader run has its own snapshot slot;
- `n+7`: orch's bd calls run one at a time per database;
- `n+8`: A ticket whose run changed nothing waits until idle;
- `n+9`: Restarts and job failures wait for running jobs;
- `n+10`: Agent and gate lines record resource use (run-journal);
- `n+11`: Running jobs and waiting starts are shown (status-report).

The modified requirements keep their ids: "Graceful shutdown" (REQ-9) and "Recovery of an interrupted ticket" of `dispatcher-lifecycle`, and "The settings file is checked" and "Status and doctor show the schedule" of `office-hours`. Their existing tests stay and are extended.

Tests use the names `test_req<n>_…` from there. Unit tests inject readings (`/proc` text, load average, journal lines) and fake clocks; integration tests use the fake agent and fake `bd` with temporary repos; one e2e test runs two tickets at once end to end. No assertion on wall-clock time: concurrency is shown by order of events (a marker file the fake agent waits for), never by durations. `tests/fakes/` does not change.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0046-parallel-dispatch.md` (the next free number).
  - Content: design Decisions 1–12, their rejected alternatives, the invariants, the risks, and the requirement numbers.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - Add the twelve requirement ids to the "Requirement index" of `docs/security/threat-model.md` with class `spec` and where `parallel-dispatch`, `run-journal` or `status-report`.
  - Files: `docs/adr/0046-parallel-dispatch.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify: the ADR names the candidate `beads-orch-dxl`, the job kinds and their keys, the state map `runs`, the profile keys `max_parallel`, `max_gates`, `memory_reserve_mb` and `cpu_target`, `[tools.<name>] max_parallel`, the journal fields `peak_rss_mb` and `cpu_s`, the estimate constants (ten lines, 25 % margin), `<data>/pool.json`, what stays with `beads-orch-1t6` and `beads-orch-4bz`, and says the change is not BREAKING for `orch.toml` or result files. Doc checks and the requirement-index guard (unit) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Settings and limits

- [ ] 2.1 Profile keys in `machine.toml` (design Decisions 3 and 10).
  - `schedule.Profile` and `schedule.Active` get `max_parallel`, `max_gates`, `memory_reserve_mb` and `cpu_target`; `load` checks their ranges; `describe` shows them in the `now:` line.
  - Files: `src/beads_orch/schedule.py`, `tests/unit/test_schedule.py`.
  - Verify (unit, `tests/unit/test_schedule.py`): the existing "Unknown profile key" case uses `max_paralel`; new cases "Parallel limits accepted" and "CPU target out of range", plus the bounds of each key, parametrized in the existing check test; "Limits shown" through `describe`.
  - TEST: `python -m pytest -q tests/unit/test_schedule.py`
- [ ] 2.2 `[tools.<name>] max_parallel` in `orch.toml` (design Decision 3).
  - The config check accepts an integer ≥ 1 and rejects every other value (booleans included) naming `tools.<name>.max_parallel`; a reload with a bad value keeps the old config.
  - Files: `src/beads_orch/config.py`, `tests/unit/test_config.py`.
  - Verify (unit, `tests/unit/test_config.py`): `test_req<n+2>_…` "Invalid tool limit", parametrized over `0`, `-1`, `1.5`, `"2"` and `true`; a valid value loads.
  - TEST: `python -m pytest -q tests/unit/test_config.py`

## 3. Resource measurement and estimates

- [ ] 3.1 Measure each agent run and gate (design Decision 4).
  - `util.sh(..., group=True)`: register the started process group in a module registry (removed at the end, also used by the shutdown of task 5.3); reap the leader with `os.wait4` on POSIX and keep its `ru_utime + ru_stime`; one sampler thread sums RSS per process group from `/proc` every 2 s and keeps the peak per run. Return both with the result; null where unavailable.
  - `journal.append_agent` and `journal.append_gate` write `peak_rss_mb` and `cpu_s`; reused gates write neither.
  - Files: `src/beads_orch/util.py`, `src/beads_orch/journal.py`, `src/beads_orch/agents.py`, `src/beads_orch/gitops.py`, `tests/unit/test_journal.py`, `tests/integration/test_process_group.py`, `tests/integration/test_req_gate_journal.py`.
  - Verify:
    - integration (`tests/integration/test_process_group.py`, skipped where `/proc` is missing): `test_req<n+10>_…` "Gate on Linux": a child that allocates about 200 MB gets a `peak_rss_mb` of at least 150, and a busy child a positive `cpu_s`.
    - integration (`tests/integration/test_req_gate_journal.py`): a reused gate's line has no resource fields.
    - unit (`tests/unit/test_journal.py`): "Line from an older orch" and "Platform without readings" (null values written and read).
  - TEST: `python -m pytest -q tests/unit/test_journal.py tests/integration/test_process_group.py tests/integration/test_req_gate_journal.py`
- [ ] 3.2 Estimates from the journal (design Decision 5).
  - New `src/beads_orch/pool.py` with `estimate(work, repo, tool) -> Estimate | None` over the last ten lines with both fields, means times 1.25, cached per pass by the journal's size and mtime.
  - Files: `src/beads_orch/pool.py` (new), `tests/unit/test_pool.py` (new).
  - Verify (unit, `tests/unit/test_pool.py`, journal lines written to a temp data dir): `test_req<n+3>_…` "Estimate from history" (1000/1200/1400 MB → 1500 MB), the window of ten, lines of other keys ignored, "No history"; the cache reads the file once for two calls without a change (count of opens).
  - TEST: `python -m pytest -q tests/unit/test_pool.py`

## 4. The pool

- [ ] 4.1 Limits and admission (design Decisions 3, 6 and 7).
  - `pool.admit(start)` and `pool.release(start)`: the counts `max_parallel` (jobs), `max_gates` and the tool limit; the memory, swap and CPU checks of Decision 6 over injected readers (`/proc/meminfo` text, `os.getloadavg`, `os.cpu_count`); "nothing else runs" admits; unknown estimates wait; waiting starts are served first in, first out; one log line per start and reason; the waiting list written to `<data>/pool.json` when it changes.
  - Files: `src/beads_orch/pool.py`, `tests/unit/test_pool.py`.
  - Verify (unit, `tests/unit/test_pool.py`, no process, a fake clock): `test_req<n+4>_…` "Memory would not fit", "Nothing else runs", "Unknown need waits", "Platform without readings", the CPU check and the swap check; `test_req<n+2>_…` "Second gate waits" and "Tool limit" at the level of `admit`; `test_req<n+5>_…` "Gate waits for memory" (one log line over three checks, a second line when the reason changes) and the first-in-first-out order.
  - TEST: `python -m pytest -q tests/unit/test_pool.py`
- [ ] 4.2 Agents and gates ask the pool (design Decisions 3 and 6).
  - `agents.run_agent` and `gitops._gate_once` call `pool.admit` before the start and `pool.release` after it, with the work, repo and tool of the start. Outside `orch run` (for example `orch doctor --gate`) the pool admits at once.
  - Files: `src/beads_orch/agents.py`, `src/beads_orch/gitops.py`, `tests/integration/test_agents.py`, `tests/integration/test_gate.py`.
  - Verify (integration): a gate and an agent run outside `orch run` start without waiting; with a pool limited to one gate, a second gate started from another thread begins only after the first ended (order of marker files written by the gate commands).
  - TEST: `python -m pytest -q tests/integration/test_agents.py tests/integration/test_gate.py`
- [ ] 4.3 Snapshot slots (design Decision 8).
  - `refresh_snapshot` and `reference_dirs` lease a slot from the pool and return its paths; the lease ends with the run; `specs.snapshot_dir` reads slot 0, and `specs.sync_specs` is skipped for a pass while slot 0 is leased. The answerer's result path follows its slot.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/kinds.py`, `src/beads_orch/specs.py`, `src/beads_orch/pool.py`, `tests/integration/test_gitops.py`.
  - Verify (integration, `tests/integration/test_gitops.py`, temporary repos): `test_req<n+6>_…` "Two readers at once" (two leases get `<snapshot_root>/<repo>` and `<snapshot_root>/.slot-1/<repo>`, a reset of one leaves a file in the other), "Serial paths unchanged".
  - TEST: `python -m pytest -q tests/integration/test_gitops.py`
- [ ] 4.4 `bd` lock, branch lock, hooks, log and question notification (design Decisions 2, 11 and 12).
  - `beads.bd` holds a lock per database; `merge_into` and `sync_integration` hold a lock per `(repo, branch)`; `hooks.emit` and `util.log` hold a lock; `kinds.notify_deferred` claims under the state lock and `cmd_ask` sets and clears the flag under it.
  - Files: `src/beads_orch/beads.py`, `src/beads_orch/gitops.py`, `src/beads_orch/hooks.py`, `src/beads_orch/util.py`, `src/beads_orch/kinds.py`, `src/beads_orch/cli.py`, `tests/integration/test_beads.py`, `tests/unit/test_notify.py`.
  - Verify:
    - integration (`tests/integration/test_beads.py`, fake `bd` with a log of start and end per call): `test_req<n+7>_…` "Two jobs write one database": two threads' calls never overlap in the log; calls to two databases may.
    - unit (`tests/unit/test_notify.py`): "Notification claimed once": two claimers on one question file, one sends.
  - TEST: `python -m pytest -q tests/integration/test_beads.py tests/unit/test_notify.py`

## 5. The loop becomes a scheduler

- [ ] 5.1 Jobs, keys and `runs` (design Decisions 1 and 2).
  - `loop.run` offers merge jobs (one per repo and target branch, in merge-pass order), the summary, pipeline steps per repo and ticket jobs in dispatch order, starting each when its keys are free and `pool` allows; each job runs in a worker thread with its own state copy; `runs` entries are written at start and removed at the end; the old `running` marker is no longer written. With `max_parallel = 1` the scheduler waits for each job before offering the next.
  - Files: `src/beads_orch/loop.py`, `src/beads_orch/state.py`, `src/beads_orch/pool.py`, `tests/integration/test_pool_loop.py` (new), `tests/unit/test_req_flow_order.py`.
  - Verify:
    - integration (`tests/integration/test_pool_loop.py`, fake agent waiting for a marker file): `test_req<n>_…` "Two tickets at once" (B's agent starts while A's waits), "Default stays serial" (no settings file: B starts after A ended), "Limit lowered while jobs run"; `test_req<n+1>_…` "Ticket not started twice", "Merges into one target in order", "Merges into different targets at once".
    - unit (`tests/unit/test_req_flow_order.py`): the order of offered jobs in a pass with `max_parallel = 1` equals the serial loop's order.
    - The existing loop and e2e tests pass unchanged with the default.
  - TEST: `python -m pytest -q tests/integration/test_pool_loop.py tests/unit/test_req_flow_order.py tests/integration/test_manual_pause.py tests/integration/test_wip_hold.py`
- [ ] 5.2 Re-dispatch guard per ticket (design Decision 12).
  - Replace the pass's `pending`/`stalled` pair by a progress mark per finished ticket job; skip a ticket ready with the same mark until the scheduler is idle; log `<id>: run changed nothing, skipped until idle` once.
  - Files: `src/beads_orch/loop.py`, `tests/unit/test_loop_stalled_ticket.py`, `docs/architecture.md`.
  - Verify:
    - unit (`tests/unit/test_loop_stalled_ticket.py`): `test_req<n+8>_…` "Retry without progress"; the existing cases keep their assertions with the new log text.
    - e2e (`tests/e2e/test_flow.py`, existing): `test_run_once_reads_bd_ready_once_per_database_and_pass` keeps its count of `bd show` calls.
  - TEST: `python -m pytest -q tests/unit/test_loop_stalled_ticket.py tests/e2e/test_flow.py -k "stalled or bd_ready_once"`
- [ ] 5.3 Shutdown, recovery, restart and failures (design Decision 9).
  - First interrupt: no new start, log the running tickets, exit when none runs. Second interrupt: stop every registered process group, reopen each job's ticket, remove the `runs` entries, save, exit 130. Startup recovers every `runs` entry and an old `running` marker. A pipeline restart waits for running jobs. An unexpected error in a job is logged, keeps its entry, stops new starts, and makes orch exit 1 after the others ended.
  - Files: `src/beads_orch/loop.py`, `src/beads_orch/util.py`, `tests/e2e/test_flow.py`, `tests/unit/test_pipeline_restart.py`.
  - Verify:
    - e2e (`tests/e2e/test_flow.py`, where the interrupt and recovery tests of a real `orch run` already live, e.g. `test_sigint_two_clears_running_marker` and `test_recovery_skipped_for_closed_ticket`): extend them by parametrizing over one and two running jobs for "Two Ctrl+C with two jobs" and "Killed with two jobs", and add "Marker of an older orch" next to the recovery test; the existing cases keep their assertions.
    - unit (`tests/unit/test_pipeline_restart.py`): `test_req<n+9>_…` "Restart after a release" and "One job crashes" with a fake job runner.
  - TEST: `python -m pytest -q tests/e2e/test_flow.py -k "sigint or recovery or recovered" tests/unit/test_pipeline_restart.py`

## 6. Status and doctor

- [ ] 6.1 Show jobs, waiting starts and limits (design Decisions 7 and 10).
  - `orch status`: the `Jobs` block from `runs` and `<data>/pool.json`, `Jobs: none` without jobs; the `running` marker of an older orch is shown as one job.
  - `orch doctor`'s `machine-settings`: the limits in its text; warnings for `memory_reserve_mb` without `/proc/meminfo` and `cpu_target` without `os.getloadavg`.
  - Both stay read-only (the short-commands guard passes unchanged).
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/doctor.py`, `tests/integration/test_req_status_text.py`, `tests/unit/test_doctor_windows.py`.
  - Verify:
    - integration (`tests/integration/test_req_status_text.py`): `test_req<n+11>_…` "Two jobs and a waiting gate" and "No job runs" from a written `state.json` and `pool.json`; the existing "Older state file" case still passes.
    - unit (`tests/unit/test_doctor_windows.py`): "Memory reserve without readings" with the `/proc` reader monkeypatched; "Limits shown".
  - TEST: `python -m pytest -q tests/integration/test_req_status_text.py tests/unit/test_doctor_windows.py tests/unit/test_short_commands.py`

## 7. End to end and docs

- [ ] 7.1 One e2e flow with two changes at once.
  - Two changes in one repo, each with one ticket, `max_parallel = 2`, `max_gates = 1` through `ORCH_MACHINE_CONFIG`: both tickets are implemented with overlapping agent runs, their gates run one after another, both are reviewed and merged into their integration branches, and `runs` is empty at the end.
  - Files: `tests/e2e/test_flow_parallel.py` (new).
  - Verify (e2e): the overlap and the gate order are read from the journal's start and end times as order of events, not durations.
  - TEST: `python -m pytest -q tests/e2e/test_flow_parallel.py`
- [ ] 7.2 Document parallel dispatch.
  - `docs/architecture.md`: the loop as scheduler and pool (jobs, keys, `runs`, order with `max_parallel = 1`), the re-dispatch guard per ticket, snapshot slots, the `bd` and branch locks, shutdown and recovery, the config-reload risk, and in the security model that resource fields are measured by orch.
  - `docs/extending.md`: under "Office hours" the four profile keys with an example; under `[tools.<name>]` the key `max_parallel`; the journal fields; how to read waiting reasons in `orch status`.
  - `docs/security/threat-model.md`: the assessment of the new keys and of concurrency (design "Risks": an agent raising limits, L2/I2, `Accepted (band)`).
  - `README.md`: one paragraph "Parallel runs" pointing to `docs/extending.md`.
  - Write `changelog.d/+parallel-dispatch.added.md`: `orch run` can run several tickets, merges and pipeline steps at once; `max_parallel`, `max_gates`, `memory_reserve_mb` and `cpu_target` in a `machine.toml` profile and `[tools.<name>] max_parallel` limit them; the journal records peak memory and CPU time; `orch status` shows running jobs and waiting starts.
  - Files: `docs/architecture.md`, `docs/extending.md`, `docs/security/threat-model.md`, `README.md`, `changelog.d/+parallel-dispatch.added.md`.
  - Verify: doc checks and the requirement-index guard (unit) pass.
  - TEST: `python -m pytest -q tests/unit`

## 8. Integration

- [ ] 8.1 Run the merge gate of the change and `openspec validate parallel-dispatch --strict`. Check that:
  - the docs, the ADR, the changelog fragment, `schedule.py`, `config.py` and `pool.py` name the same keys, fields and job kinds;
  - `git grep -n '"running"' src/beads_orch` finds only the reading of the old marker;
  - no file under `tests/fakes/` changed and `pyproject.toml` still has `dependencies = []`;
  - `orch-agent` commands do not import `pool` (`git grep -n "pool" src/beads_orch/agentcli.py` is empty).
  - Files: none beyond fixes the checks find.
  - Verify: the merge gate passes, and the validation passes.
  - TEST: `ruff check . && ruff format --check . && mypy && openspec validate parallel-dispatch --strict && python -m pytest -q -n auto -m "not serial" && python -m pytest -q -m serial`

## Workflow follow-up

- After archive, close `beads-orch-dxl` (done by `close-candidates`).
- Note on `beads-orch-1t6` and `beads-orch-4bz` that ownership within one process is in `runs`, and that several processes per workspace remain theirs.
- File a candidate for allocating ADR, REQ, R- and STRIDE numbers across open branches (notes of `beads-orch-dxl`, conflict of 2026-10-25).
- After the release and the restart, on this machine: keep `max_parallel = 1` for one day and check that the journal lines carry `peak_rss_mb` and `cpu_s`; then set `max_parallel = 2`, `max_gates = 1`, `memory_reserve_mb = 512` and `cpu_target = 90` in the off-hours profile of `~/.config/orch/machine.toml` (ask the user for the office-hours values), and check `orch doctor` and `orch status`.
- Checks after one week at `max_parallel = 2`: span and busy time per change from the journal against the six changes measured on 2026-10-24; the median merge-gate time against the week before; gate runs killed for low memory (none expected); rate-limit failures per provider (if any, file a candidate for a family or provider limit).
