# ADR-0108: Gates report their phases through a file, and orch stops a gate that uses no CPU

Status: Accepted · Date: 2026-11-03 · Candidates `beads-orch-d8nf` and `beads-orch-rfiv` · Spec `openspec/changes/gate-runtime` · Builds on [ADR-0011](0011-gate-setup-and-gate-shell.md) (gate setup, gate shell, gate script), [ADR-0013](0013-gate-stages-reuse-and-rerun.md) (gate stages, reuse fingerprints), [ADR-0028](0028-gate-scope-and-test-debt.md) (gate scope, gate debt), [ADR-0042](0042-per-run-temp-dirs.md) (per-run temp dirs), [ADR-0049](0049-gate-profile-journal.md) (gate profile in the journal, `peak_rss_mb`), [ADR-0079](0079-gate-backends.md) (gate backends, `steps`, REQ-396), [ADR-0086](0086-layered-config.md) (key catalog and trust classes) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0166](0166-debt-framework.md) (D6): gate debt filed as P1 candidate without role; gate_debt_role ignored; REQ-537 modified. Edited in place: 2026-11-05 (beads-orch-210c): a rerun with an estimate is stopped past max(60 s, factor x estimate) (D7).

## Context

Observations (proposal "Why"; the counts were measured on 2026-11-03 over the workspace journal `runs.jsonl`):

- **Two hung gates held a gate slot and a job slot for two hours.** On 2026-11-01 both attempt gates of `beads-orch-78uk.1` (started 16:31 and 17:49 UTC) hung. After 55 minutes all four pytest xdist workers were at 0 % CPU, the main thread in a futex wait, no child processes, a load of about 0.6. The usual attempt gate took 4m47s. Each ran until `timeout_s` 3600: outcome `timeout`, `duration_s` 3603.7 and 3603.8, together 7 207 s, `cpu_s` null. Only the heartbeat lines `still running after N (usually X)` showed the hang, and the agent got a plain "timed out" finding.
- **Timeouts are rare, and both were hangs.** beads-orch has 2 186 non-reused gate lines (1 044 attempt, 912 merge, 216 rerun, 14 release). Exactly 2 have outcome `timeout`: the two hangs above.
- **A time multiple alone cannot tell a hang.** Each gate's duration divided by the median of the 10 earlier passed gates of its repo and stage (the `usually X` estimate) has a median of 1.00 for every stage, but a maximum of 541 for attempt gates (the estimate mixes 0.6 s docs gates with 5-minute test gates), 16.5 for merge and 2.0 for release gates. The signal is the CPU use of the gate's process group, which orch already reads from `/proc` every 2 s for `peak_rss_mb`.
- **The journal cannot say where a gate's time goes.** A gate line has one `duration_s`, plus per-test data from JUnit XML in `$ORCH_GATE_REPORT`. The candidate reports a merge gate of about 1 000 s on 2026-11-02 against about 415 s of pytest test time over 4 workers (`orch metrics --tests`). The 203 passed full merge gates of beads-orch since 2026-10-27 have a median of 755 s. The rest (ruff, mypy, the xdist and serial passes, the Sphinx build, waiting for CPU) has no data, so gate-debt tickets such as `beads-orch-zci3` can only target tests.

**No saving is claimed.** Stopping a hung gate ends a run that would otherwise end at `timeout_s`. How often that happens, and whether healthy gates have long quiet stretches, is measured after the release with the new journal field `idle_max_s` (Workflow follow-up). Phase timing is measurement only.

Code facts this decision fits (develop `8ce1e075`):

- `gatebackends.run_local(backend, request, ...)` runs every local gate process (attempt, rerun, merge, release, pipeline commands through `gitops.run_command`, and `probe_gate`). It creates a per-run temp dir (`make_run_temp(run_root(), "gate")`), sets `TMPDIR`, waits for `pool.admit` when it has a stage, and runs `gitops.sh(argv, group=True, timeout=request.timeout_s, nice=...)`. The temp dir is removed afterwards, also after a timeout.
- `ShellBackend.argv` builds the script with `gitops.gate_script(setup, command, check)`. With a setup or check block the script writes `setup` or `check` into `ORCH_GATE_STATUS` on failure; without both it is exactly the command.
- `util.sh(..., group=True)` polls the leader every 0.1 s until the deadline and raises `subprocess.TimeoutExpired` after `_kill_tree` (SIGTERM to the group, SIGKILL after 5 s). The `rss-sampler` thread calls `util._Run.sample()` every `SAMPLE_INTERVAL_S` (2.0 s); `group_rss(pgid)` scans `/proc/*/stat`. `cpu_s` comes from `wait4`, so a timed-out run has `cpu_s` null.
- `gitops.GateRun` is what `_run_once` and `_execute_gate.once` hand to the `report` callback that writes the journal line. Non-shell backends add `backend` and `steps` (REQ-396); shell-only lines carry neither.
- A timed-out gate gives the finding `Acceptance gate timed out (<cmd>) after <timeout> s; last output: ...` in `gitops._execute_gate` and `gitops._stage_verdict`.
- `progress.estimate("gate", db, {"stage": stage, "outcome": "passed"})` is the median of the last ten passed gates of the repo and stage (at least three, else `None`).
- `loop.gate_debt_text` writes the newest `tests` summary of the window in a fenced JSON block (`json.dumps(..., ensure_ascii=True)`); `journal.debt_window` selects the window's lines.
- `confkeys.Key` registers a key with a trust class; class `exec` allows the machine and workspace layers (ADR-0086).

Goals:
- a gate in any language can report where its time goes, without orch parsing its command;
- the journal, `orch metrics` and the gate-debt ticket show per-phase durations measured by orch's clock;
- a gate whose processes stop using CPU is stopped and reported as a hang, long before `timeout_s`, without a false stop of a busy gate.

Non-goals: named phase lists in `orch.toml`; splitting or parsing the gate command; phases or hang checks for remote gate backends (they keep `steps`, and orch has no process to watch); rerunning a hung gate or a new retry policy; naming the current phase in heartbeat lines; changing the gate-debt role or its pruning rules; writing phase markers into this repo's `test_command` (Workflow follow-up); any saving claim.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/gate-runtime`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/gate-runtime). The ADDED requirements have the reserved ids REQ-533 to REQ-540.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-533 | Every local gate run gets a phase file | gate-phases (new) | ADDED |
| REQ-534 | Phase lines are untrusted, bounded data | gate-phases (new) | ADDED |
| REQ-535 | Gate lines record their phases | run-journal (modified) | ADDED |
| REQ-536 | orch metrics reports gate phases | run-metrics (modified) | ADDED |
| REQ-537 | The debt ticket carries the phase medians | gate-debt (modified) | ADDED |
| REQ-538 | The hang thresholds are configured | gate-hang (new) | ADDED |
| REQ-539 | orch stops a gate whose processes use no CPU | gate-hang (new) | ADDED |
| REQ-540 | A hang is reported as a hang | gate-hang (new) | ADDED |

The new risk is R-206 (see "Consequences and risks"). The security-architecture ticket of this change indexes REQ-533 to REQ-540, adds R-206 to the risk register and writes the threat-model section `## gate runtime (ADR-0108)`.

## Decision

### Decision 1: One phase file, not a phase list in `orch.toml` (REQ-533)

Every local gate run gets `ORCH_GATE_PHASES`, the path of an empty regular file that orch creates in the run's temp dir (outside the worktree, removed with it). The gate appends lines:

- `begin <name>`: phase `<name>` starts now; the open phase, if any, ends now with `rc` null.
- `end <name> <rc>`: the open phase `<name>` ends now with exit status `<rc>`.

The variable is offered to every stage, reruns included, and to non-shell local backends, which may write the same lines. A shell gate opts in with a small helper, for example:

```bash
p() { [ -z "$ORCH_GATE_PHASES" ] || printf 'begin %s\n' "$1" >> "$ORCH_GATE_PHASES"; }; p ruff && ruff check . && p mypy && mypy && p pytest && pytest
```

The guard keeps the command working where orch sets no file, as `${ORCH_GATE_REPORT:+...}` does today.

Rejected:
- **Option (a) of the candidate: an ordered list of `{name, command}` beside the plain string in `test_command`, `integration_test_command` and `attempt_test_command`.** It changes the type of keys that `gate_rules`, `orch config show`, `orch doctor`, reuse fingerprints and the gate-command field all read, and every repo would have to restate its gate to get any data. The file gives the same data for a plain string and costs nothing for a gate that writes nothing.
- **Splitting the command on `&&`.** Shell-specific, and wrong for scripts, Makefiles and test runners; the candidate rules it out.
- **Times written by the gate.** They would be untrusted and need a clock check; orch's own stamp needs none (Decision 2).

### Decision 2: orch stamps each line with its own clock when it reads it (REQ-533)

The `sh` poll loop calls a `watch` callback about once per second: on the first wake-up at least 1 s after the last call (it already wakes every 0.1 s). The phase reader reads the new bytes since its last offset and stamps every complete new line with `journal.now()` and `time.monotonic()`. After the leader ended, a last read stamps the rest with the gate's end. Lines read in one call share one stamp. A phase's time is exact to about one second, enough for phases of tens of seconds and more.

Rejected:
- **Reading in the `rss-sampler` thread.** Its 2 s interval halves the resolution, and that thread serves every registered group, agents included.
- **`inotify`.** Not in the standard library (ADR-0004), and not portable.

### Decision 3: Phases are untrusted, bounded data (REQ-534)

The gate process runs agent-written code, so the file is untrusted (security model in `docs/architecture.md`). The parser:

- opens the file with `O_NONBLOCK | O_NOFOLLOW` and checks `S_ISREG` with `fstat`, like the status file; anything else (missing, unreadable, symlink, FIFO, directory) means no phases;
- reads at most 64 KiB in total and ignores the rest;
- accepts only `begin <name>` and `end <name> <rc>`, single spaces, `<name>` matching `[A-Za-z0-9_.:/-]{1,80}` and `<rc>` an integer from 0 to 255;
- drops an `end` whose name is not the open phase;
- keeps the first 50 phases;
- logs `gate phases: dropped N lines` once per run when it dropped anything.

Phase data never changes the gate's outcome, its reuse fingerprint (ADR-0013) or its recorded command: it reaches the gate only through the environment and comes back only as journal data.

Rejected:
- **Free-form names.** They would reach the metrics table and the debt ticket; the pattern keeps them one-line and shell-inert.
- **Failing the gate on a malformed file.** A measurement must never change a gate result.

### Decision 4: orch marks its own setup and check blocks (REQ-533)

When the script has a setup or a check block, `gate_script` adds `begin setup` / `end setup $?` and `begin check` / `end check $?` around them, written with `printf` into `"$ORCH_GATE_PHASES"` and only when the variable is set. The command's own lines follow. Without a setup and a check, the script stays exactly the command (acceptance-gate, "Gate setup runs before every gate command"). Time outside every phase is shown as `(unmarked)` (Decision 6).

Rejected:
- **A `begin command` marker before the command.** It would hide the command's own first phase behind an orch-named one and make the `(unmarked)` row meaningless.

### Decision 5: The journal field `phases` (REQ-535)

A gate line gets `phases` only when at least one phase was read: a list in `begin` order of `{"name", "start", "end", "duration_s", "rc"}`, with `start` and `end` in the journal's time form, `duration_s` rounded to 0.1 and `rc` an integer or null. A phase still open when the gate ends gets the gate's end and, when the leader exited, its exit status; after a timeout or a hang, `rc` null. A reused gate has no `phases`.

Rejected:
- **Reusing `steps` (REQ-396) for shell lines.** REQ-396 keeps shell-only lines as they are, and `steps` has no start, end or exit status.

### Decision 6: Metrics and gate debt read the phases (REQ-536, REQ-537)

`orch metrics` gets the table "gate phases": per repo, stage, scope and phase name, the number of gates with that phase, the median and the total `duration_s`, sorted by total. Per gate, `(unmarked)` is `duration_s` minus the sum of its phase durations, never below 0. Only gates with `phases` count, and `--since` applies. `--csv <dir>` writes `metrics-phases.csv` with the columns `repo`, `stage`, `scope`, `phase`, `gates`, `median_s`, `total_s`. The table is left out when no gate in the window has phases.

The gate-debt description, when at least one gate of the window carries `phases`, adds the key `phases` to its JSON data block: per phase name, the number of window gates with it and its median, plus `(unmarked)`. The block is written as today with `json.dumps(..., ensure_ascii=True)` inside the fence. The fixed text gains one sentence: the phase medians show how much of the gate the tests take. The pruning rules and the role stay.

Rejected:
- **A new `orch metrics --phases` option.** One more table in the existing output needs no option.
- **Filing debt tickets per phase.** A new rule beyond the candidate.

### Decision 7: A hang is "no CPU for a stretch after a multiple of the estimate" (REQ-538, REQ-539)

`[general] gate_hang_idle_s` is an integer, 0 (check off) or 60 to 86 400, default 600. `[general] gate_hang_factor` is a number from 1 to 100, default 2. Both are class `exec`, so a machine layer can set them for a slow host. Any other value is a configuration error naming the key: exit 2 at start, and a reload keeps the previous configuration.

The watch (Decision 2) also reads the group's CPU time at every call: the sum of `utime + stime + cutime + cstime` of the group's live processes, from the same `/proc/<pid>/stat` scan as `group_rss`, in clock ticks converted with `os.sysconf("SC_CLK_TCK")`. The growth between two reads is the sum of the positive per-process differences, plus the whole CPU time of a process that appeared since the last read. A process that left adds nothing, so growth is never negative. A gate is hung when both hold:

- it has run (after admission) longer than `gate_hang_factor` times its estimate, or there is no estimate;
- its CPU time grew by less than 1 % of one CPU (`0.01 * gate_hang_idle_s` CPU seconds) over the last `gate_hang_idle_s`.

The 1 % threshold is a constant, not a key. With the default it allows 6 CPU seconds in 10 minutes, far below any test run and above the wake-ups of idle interpreters. Without readings (no `/proc`, or the scan fails) the check is off for the run, and `timeout_s` applies as before.

Rejected:
- **The time multiple alone.** Measured ratios reach 541 for attempt gates.
- **Load or process-state checks (`D` state, no children).** The hung xdist workers slept in a futex wait (`S` state), like an idle worker of a busy gate between tests.
- **A CPU threshold key.** A third knob nobody can tune without data; `idle_max_s` gives the data first (Decision 8).
- **No check without an estimate.** A new workspace would keep waiting for `timeout_s`, and 10 minutes without CPU is a hang for any gate.

**Amendment (`beads-orch-210c`, 2026-11-05): the rerun bound.** A flaky-gate rerun (ADR-0013) runs the failed tests only. On 2026-11-05 one sat 20 minutes at about 8 % CPU, above the 1 % threshold, so the CPU rule never fired and it would have run to `timeout_s`, holding up a release's install step. A rerun with an estimate is therefore also stopped when it has run longer than `max(60 s, gate_hang_factor` times its estimate`)`, busy or not (no new key; the first run keeps the CPU rule only). Without an estimate only the CPU rule applies. The stop is a `GateHung` with `idle_s` 0 and `after_s` the run time, so the gate line keeps outcome `timeout` and `hang: {"idle_s": 0, "after_s": M}`; a real idle hang always has `idle_s` of at least `gate_hang_idle_s` (60 or more), so 0 marks the bound. The log line says `<subject>: rerun gate hung: rerun still running after M s, past its bound (usually X)` and the finding `Acceptance gate hung (<cmd>): rerun still running after M s, past its bound (usually X); last output: ...` instead of "no CPU". The gate fails as a code failure, so the first failure's finding is kept and attempts count as before. Older readers see the same fields.

**Amendment (`beads-orch-tyxhq`, 2026-11-21): a second hang rule for a quiet but not idle tree.** On 2026-11-21 the attempt gate of `beads-orch-wo9pm.9` hung for 3,702 s: all six xdist workers sat in `futex_wait`, but each still used about 2 % of a CPU, so the tree's total stayed above the 1 % threshold and `idle_max_s` was 1. The 1 % rule stays as written. A second rule is added next to it: past the time multiple, a gate is hung when, over the last `gate_hang_idle_s`, it wrote no new stdout or stderr bytes and no new phase-file line and the tree's CPU growth stayed below `QUIET_CPU_NO_PROGRESS_PER_S` (0.25, 25 % of one CPU; a module constant, not a key, as D7 rejected a threshold key). A silent but busy gate (xdist, mypy: 100 % or more) is never stopped by it. The output counter comes from `util._drain`, which now reads chunks as they arrive instead of waiting for 4096 characters; the captured text is unchanged. Without a progress source the new rule is off. `idle_max_s` and the journal fields are unchanged; the hang message may read "no output and under 25 % CPU".

### Decision 8: A hang is a timeout with a reason (REQ-540)

When the watch finds a hang, `sh` ends the group with `_kill_tree` and raises `GateHung`, a subclass of `subprocess.TimeoutExpired` with `idle_s` and `after_s`. Every caller that handles a timeout handles it unchanged, so the outcome is `timeout` and older journal readers keep working. The gate line adds `hang: {"idle_s": N, "after_s": M}`. The log line says `<subject>: <stage> gate hung: no CPU for N s after M s (usually X)`, and the finding says `Acceptance gate hung (<cmd>): no CPU for N s after M s (usually X); last output: ...`. The gate kind stays `code`, as for a timeout, so attempts and escalation count as before.

Every local gate line with readings gets `idle_max_s`: the longest stretch, in whole seconds, in which the CPU growth stayed below the threshold rate. It is the data for tuning the default after the release.

Rejected:
- **A new outcome `hung`.** Every reader of `outcome` (metrics, estimates, gate debt, `orch logs`) would need a change, and the candidate asks to keep the outcome compatible.
- **Classifying a hang as `env`.** A deadlock is usually in the code under test; the agent must see it.

### Decision 9: No `Feature` registration

The phase file costs a gate that writes nothing one empty file, and the hang check is on by default. No function stays off without a key, so no `hooks.Feature` is registered.

## Invariants

- **No push, tag or branch move.** Nothing here touches git.
- **Merges only through `merge_into`.** Unchanged; a hung merge gate fails like a timed-out one.
- **Hooks never stop the loop.** No hook event is added.
- **Processes.** orch ends only the gate's own process group, with the same `_kill_tree` as a timeout. No `shell=True`; the markers of Decision 4 go into the existing gate script, and the command is still one argument of the gate shell.
- **Untrusted data.** The phase file is parsed with fixed patterns and bounds (Decision 3). Names reach the journal, metrics and the debt ticket only as validated text, and the ticket only inside the escaped JSON block. Phase data never becomes a command, an argument or a result.
- **No runtime dependency** (ADR-0004): `/proc`, `os.sysconf`, `os.open` and `re` only.

## Consequences and risks

- **New (contract changes):**
  - `orch.toml` keys `[general] gate_hang_idle_s` (int, 0 or 60–86 400, default 600) and `[general] gate_hang_factor` (number 1–100, default 2), class `exec`;
  - the gate environment variable `ORCH_GATE_PHASES`;
  - the gate journal fields `phases`, `hang` and `idle_max_s`;
  - the `orch metrics` table "gate phases" and its CSV file `metrics-phases.csv`.

  No new state field, hook event, Beads label, result-file field, CLI command, CLI option, prompt change or dependency. Fragments: `added` (phases, keys, metrics table) and `changed` (a quiet gate now stops before `timeout_s`).
- **Not breaking.** Both keys are optional with defaults. The phase file only adds an environment variable and a file outside the worktree. A gate that writes no phase lines runs and is recorded as before. A hung gate's line keeps outcome `timeout`. The one visible change of behaviour: a gate that is quiet for `gate_hang_idle_s` after its time multiple now stops before `timeout_s`.
- **Workspace migration: none needed.** Defaults apply. A workspace that wants the old behaviour sets `gate_hang_idle_s = 0` in `[general]` of `orch.toml` or the machine layer. Journal lines without `phases`, `hang` or `idle_max_s` read as before. This repo's `test_command` gets phase markers after the release (Workflow follow-up).
- **R-206: a healthy but quiet gate is stopped as hung, or forged phase lines mislead metrics and the gate-debt ticket.**
  - A gate that waits for a remote service or sleeps for 10 minutes is stopped. Mitigation: the time multiple, `gate_hang_idle_s` per machine or workspace, 0 to turn the check off, the reason in the log and the finding, and `idle_max_s` to tune the default from data.
  - A gate process writes phase lines that hide where its time goes. Mitigation: orch's own clock, the bounds, and the `(unmarked)` remainder computed from orch's `duration_s`; phases never change a result.
  - The `/proc` scan per watch call adds CPU to orch. Mitigation: once per second per running gate, the same scan `group_rss` does every 2 s today.
- **The saving may never show.** Hangs were 2 of 2 186 gate lines. The value is fewer blocked slots when a hang happens and data on where gate time goes, not a measured speed-up.

## Implementation guidance

The tasks of `openspec/changes/gate-runtime/tasks.md` cut the work. One new module, `gatephases.py` (stdlib only), which gets a row in the module table of `docs/architecture.md`; it imports nothing from orch except `journal.now` (or takes the clock as an argument) and is imported by `gatebackends` and `journal`.

Data structures and signatures (names are binding for the planner; bodies are not):

```python
# gatephases.py
NAME_RE = re.compile(r"[A-Za-z0-9_.:/-]{1,80}")
MAX_BYTES = 64 * 1024
MAX_PHASES = 50

@dataclass
class Phase:
    name: str
    start: str            # journal time form
    end: str | None
    start_mono: float
    end_mono: float | None
    rc: int | None

class PhaseReader:
    def __init__(self, path: Path, clock: Callable[[], tuple[str, float]] = ...) -> None: ...
    def poll(self) -> None: ...                       # read new complete lines, stamp them
    def finish(self, rc: int | None) -> list[dict]:   # last read; close the open phase; journal form
    dropped: int

def parse_line(line: bytes) -> tuple[str, str, int | None] | None: ...  # ("begin"|"end", name, rc)

# util.py
def group_stat(pgid: int) -> tuple[int, dict[int, int]] | None: ...  # rss pages, {pid: cpu ticks}; None = no reading
class GateHung(subprocess.TimeoutExpired):
    idle_s: int
    after_s: int
@dataclass
class HangWatch:
    idle_s: int           # gate_hang_idle_s (> 0)
    factor: float
    estimate_s: float | None
    def update(self, now_mono: float, ticks: dict[int, int] | None) -> GateHung | None: ...
    idle_max_s: int | None
def sh(..., group: bool = False, watch: Callable[[], None] | None = None) -> ...: ...  # watch may raise GateHung

# gitops.GateRun gains
phases: list[dict] | None
hang: dict | None         # {"idle_s": int, "after_s": int}
idle_max_s: int | None
```

| Area | Module and functions | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; `docs/security/threat-model.md`, `security-requirements.md`, `risk-register.md` (R-206) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Parser and reader | `gatephases.parse_line`, `PhaseReader` with a fake clock | 2, 3 | `tests/unit/test_gatephases.py` (`test_req533_…`, `test_req534_…`) |
| Phase file and markers | `gatebackends.run_local` creates the file in the run temp dir, sets `ORCH_GATE_PHASES`, passes `watch`; `gitops.gate_script` markers | 1, 4 | `tests/integration/test_req_gate_phases.py` (real gate shell; a FIFO in place of the file gives no phases) |
| CPU sum and hang decision | `util.group_stat`, `util.HangWatch`, `util.GateHung`, `sh(..., watch=...)` | 7, 8 | `tests/unit/test_gate_hang.py` (fake `/proc` tree, fake samples, `test_req539_…`); `tests/integration/test_req_gate_hang.py` (a real `sleep` with a 1 s stretch built directly, outcome only) |
| Keys | `confkeys` (`general.gate_hang_idle_s`, `general.gate_hang_factor`, class `exec`), `config` ranges; template `orch.toml`; generated `docs/reference/configuration.md` | 7 | `tests/unit/test_config.py` (`test_req538_…`) |
| Journal and finding | `gitops.GateRun` fields; `_execute_gate` and `_stage_verdict` hang finding and log line; `journal` writes `phases`, `hang`, `idle_max_s` | 5, 8 | `tests/unit/test_journal.py` (`test_req535_…`, `test_req540_…`) |
| Metrics | `journal` phase rows; `cli` table "gate phases" and `metrics-phases.csv` | 6 | `tests/unit/test_metrics.py` (`test_req536_…`) |
| Gate debt | `journal.debt_window` rows; `loop.gate_debt_text` key `phases` and the sentence | 6 | `tests/unit/test_gate_debt.py` (`test_req537_…`) |
| Docs | `docs/architecture.md` gate section and module row; `docs/extending.md` (phase markers from Python, Go and TypeScript gates) | 1, 7 | `tests/unit/test_docs_site.py` |

No e2e test: every behaviour shows at a lower tier. No test asserts a wall-clock time below 5 s; hang tests use fake clocks and samples or assert only the outcome.

Error paths:
- The phase file cannot be created: the gate runs without `ORCH_GATE_PHASES`, orch logs it once, and the line has no `phases`.
- The file is missing, a symlink, a FIFO or unreadable at a read: no phases from that read on; never an exception into `sh`.
- A malformed or over-limit line: dropped and counted; one `gate phases: dropped N lines` log line per run.
- `/proc` missing or the scan fails: `group_stat` returns `None`, the hang check is off for that run, `idle_max_s` is absent, and `timeout_s` applies.
- An exception inside `watch` other than `GateHung`: caught and logged in `sh`, and the watch is disabled for the run; the gate continues to its own end or `timeout_s`.
- Out-of-range keys: configuration error naming the key, exit 2 at start, previous configuration kept on reload.

The tickets for the phase file (`run_local`, `gate_script`), the hang stop in `util.sh`, and the parser touch subprocesses, the gate and untrusted gate output, and are `security-sensitive`.
