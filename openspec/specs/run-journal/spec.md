# run-journal Specification

## Purpose
Defines the record orch keeps of every agent run and every gate it executes, the console lines that show a gate while it runs, and the command that finds a ticket's runs again.

## Requirements

### Requirement: Every agent run is journaled
After each agent run, including continuation and rerun runs, the dispatcher SHALL append one JSON line to `runs.jsonl` in its data directory with: ticket, repo, role, kind, tool, provider, model, attempt number, session id (or null), start and end time, exit code, failure class (or null), result status (or null), the path of the run's log file, and the transcript path when the tool's strategy can name it.

#### Scenario: A finished run
- **WHEN** an implementer run for ticket `t` ends with a valid result
- **THEN** `runs.jsonl` gains a line for `t` with role, tool, start, end, exit code 0, result status `done` and the log path

#### Scenario: A run that timed out
- **WHEN** an agent run for `t` is killed by the timeout
- **THEN** its line has failure class `timeout` and an end time

### Requirement: Every gate is journaled and shown
Before an attempt or merge gate runs, the dispatcher SHALL log `<ticket>: attempt gate started` or `<ticket>: merge gate started`. When the gate ends, the result line SHALL include its duration in seconds. One JSON line SHALL be appended to `runs.jsonl` with: ticket, repo, stage (`attempt`, `merge`, `rerun`, `release`, `base`), scope (`attempt`, `integration`, `standalone`, `full`), command, start, end, outcome (`passed`, `failed`, `timeout`, `env`, `reused`), flaky, and an optional `tests` summary. A reused gate SHALL have outcome `reused` and no duration.

#### Scenario: Merge gate
- **WHEN** orch runs the merge gate for ticket `t` and it passes after 312 s
- **THEN** the console shows `t: merge gate started`, then a line with `passed in 312 s`, and `runs.jsonl` gains a gate line with stage `merge` and outcome `passed`

#### Scenario: Flaky gate
- **WHEN** a gate fails and passes on its rerun
- **THEN** the journal has a line for the first run (outcome `failed`), one for the rerun (stage `rerun`, outcome `passed`), and the rerun line is marked flaky

#### Scenario: Reused gate
- **WHEN** a gate is skipped because the same tree and command passed before
- **THEN** the journal has a gate line with outcome `reused`

#### Scenario: Scope recorded
- **WHEN** a member ticket merges into its change's integration branch and later the change merges into the base branch
- **THEN** the ticket's merge gate line has scope `integration` and the change merge's gate line has scope `full`

#### Scenario: Line from an older orch
- **WHEN** `runs.jsonl` holds a gate line with stage `merge` and no `scope`
- **THEN** every reader treats it as scope `full`

#### Scenario: Standalone and base gates recorded
- **WHEN** a repo with `standalone_test_command` merges a ticket of no change into the base branch and later runs its base gate
- **THEN** the ticket's merge gate line has scope `standalone`, and the base gate's line has stage `base`, scope `full` and ticket `base:<db>`

### Requirement: The journal is local, append-only and safe to read
The journal SHALL be appended under the dispatcher's existing state lock so concurrent commands do not interleave lines. It SHALL hold no prompt text, no agent output and no environment values. A malformed or truncated line SHALL be skipped by every reader. `[general] journal = false` SHALL turn journaling off; the key SHALL default to true and accept only booleans.

#### Scenario: Damaged line
- **WHEN** `runs.jsonl` contains a truncated last line
- **THEN** `orch logs` and `orch metrics` skip it and report the other lines

#### Scenario: Journal off
- **WHEN** `[general] journal = false`
- **THEN** no `runs.jsonl` is written, gate lines are still logged, and `orch logs` says the journal is off

### Requirement: orch logs finds a ticket's runs
`orch logs <ticket>` SHALL list the ticket's journaled agent runs and gates in time order with number, kind, tool, start, duration and outcome. `orch logs <ticket> --last` and `--run N` SHALL print that run's log file and its transcript path. An unknown ticket or run number SHALL exit non-zero with a message.

#### Scenario: Listing runs
- **WHEN** ticket `t` had an implementer run, an attempt gate, a review run and a merge gate
- **THEN** `orch logs t` lists the four entries in order with their durations

#### Scenario: Unknown run number
- **WHEN** the user runs `orch logs t --run 9` and `t` has three runs
- **THEN** the command exits non-zero and names the valid range

### Requirement: Gate test reports are summarised as untrusted data
After a merge or release gate, orch SHALL read at most 16 `*.xml` regular files of at most 8 MiB from the report directory, refuse any file containing `<!DOCTYPE`, and use only `testcase` elements with `name`, `classname`, `file`, `time` and `failure`/`error`/`skipped` children. It SHALL store `tests`: count, failed, skipped, seconds, the 20 slowest tests, the 30 slowest files and the time per group, with strings cut to 300 characters and no control characters.

#### Scenario: Summary from two reports
- **WHEN** a merge gate writes `par.xml` with 3 test cases and `serial.xml` with 1 into the report directory
- **THEN** the gate line's `tests` has count 4 and lists the slowest of them first

#### Scenario: Groups from paths
- **WHEN** test cases have the classnames `tests.unit.test_x` and `tests.e2e.test_y`
- **THEN** `tests.groups` has the entries `tests/unit` and `tests/e2e`

#### Scenario: Hostile report
- **WHEN** a report has a `<!DOCTYPE` with entities, a negative `time`, or a 9 MiB size
- **THEN** that file is skipped or the bad time counts as 0, the gate result is unchanged, and orch does not fail

#### Scenario: Bounded line
- **WHEN** a report has 5000 test cases with 2000-character names
- **THEN** the gate line holds at most 20 test names and 30 files, each at most 300 characters

### Requirement: Agent and gate lines record resource use
Each agent line and each gate line that ran a process SHALL carry `peak_rss_mb`, the largest sampled sum of the resident memory of the run's process group, and `cpu_s`, the CPU time of the group leader and its waited-for descendants. A value orch cannot measure on the platform SHALL be null. A reused gate SHALL carry neither. Readers SHALL treat a line without the fields as having null values.

#### Scenario: Gate on Linux
- **WHEN** a merge gate runs on Linux and its process group peaks at about 900 MB
- **THEN** its journal line has a `peak_rss_mb` near 900 and a positive `cpu_s`

#### Scenario: Line from an older orch
- **WHEN** `runs.jsonl` holds an agent line without `peak_rss_mb` and `cpu_s`
- **THEN** `orch logs`, `orch metrics` and the estimates read it, and the estimates do not use it

#### Scenario: Platform without readings
- **WHEN** an agent run ends on Windows
- **THEN** its line has `peak_rss_mb` and `cpu_s` set to null

### Requirement: Gate lines record the gate profile
Each gate line SHALL carry `gate_workers`, the `ORCH_GATE_WORKERS` value orch set for that run or null, and `nice`, the niceness orch asked for or 0; a reused line SHALL carry the values active when the gate was due. Readers SHALL treat a line without the fields as `gate_workers` null and `nice` 0, and a line with a bool, a non-integer or an out-of-range value as matching no profile.

#### Scenario: Gate under an office-hours profile
- **WHEN** the active profile sets `gate_workers = 4` and `nice = 10` and a merge gate runs
- **THEN** its gate line has `gate_workers` 4 and `nice` 10, and the recorded command and reuse fingerprint are the same as without the profile

#### Scenario: Gate without a profile
- **WHEN** no profile is active and a merge gate runs
- **THEN** its gate line has `gate_workers` null and `nice` 0

#### Scenario: Reused gate
- **WHEN** a gate is reused while the active profile sets `gate_workers = 4`
- **THEN** its gate line with outcome `reused` has `gate_workers` 4 and no resource fields

#### Scenario: Line from an older orch
- **WHEN** `runs.jsonl` holds a gate line without `gate_workers` and `nice`
- **THEN** every reader treats it as `workers auto, nice 0`

#### Scenario: Malformed profile value
- **WHEN** a gate line has `gate_workers` `true` or `nice` 40
- **THEN** no comparison of like gates uses it, and `orch metrics` shows its profile as `unknown`

### Requirement: Gate lines name the rules that chose their command
A gate line whose command was chosen by gate rules SHALL carry the field `rules`, the names of the matching rules in config order; other gate lines SHALL NOT carry it. The gate-debt window and the test budget SHALL skip gate lines that carry `rules`. Readers SHALL treat a line without `rules` as a line of the stage's command.

#### Scenario: Rule gate journaled
- **WHEN** a standalone ticket's merge gate runs the command of rule `docs` and passes
- **THEN** its gate line has stage `merge`, scope `full` and `rules` `["docs"]`

#### Scenario: Full gate journaled
- **WHEN** a merge gate runs `test_command`
- **THEN** its gate line has no `rules` field

#### Scenario: Debt window skips rule gates
- **WHEN** a repo sets `gate_target_s = 300`, and the last ten passed full merge gates are five `test_command` runs of 400 s and five rule gates of 20 s
- **THEN** the debt window holds only the five 400 s lines

#### Scenario: Budget skips rule gates
- **WHEN** a change's merge gates include a passed rule gate
- **THEN** that line does not count as a full merge gate of the change's test budget

### Requirement: Journal lines record the host
Each agent and gate line SHALL carry `host`: the machine settings' `[host] name` when set, else the first 12 hex digits of a SHA-256 over a fixed prefix and the machine id, else over the hostname, else null; never the raw machine id or hostname. Each gate line, reused ones included, SHALL also carry `cpus` (the CPUs orch may use at gate start), `cpu_model` and `mem_mb`, null where unreadable. Readers SHALL treat a line without them as null.

#### Scenario: Named host
- **WHEN** the machine settings set `[host] name = "xeon-vm"` and a merge gate runs where orch may use 6 CPUs
- **THEN** its gate line has `host` `xeon-vm`, `cpus` 6, the CPU model and the total memory in MB

#### Scenario: Host from the machine id
- **WHEN** no host name is set and `/etc/machine-id` holds a machine id
- **THEN** every new agent and gate line has a `host` of 12 hex digits, and the machine id appears nowhere in `runs.jsonl`

#### Scenario: Container without a machine id
- **WHEN** no host name is set, no machine id file exists and the hostname is `96897809c8ff`
- **THEN** the lines have a `host` of 12 hex digits derived from the hostname, and `96897809c8ff` appears nowhere in `runs.jsonl`

#### Scenario: Reused gate
- **WHEN** a gate is reused on host `xeon-vm` with 6 usable CPUs
- **THEN** its gate line with outcome `reused` has `host` `xeon-vm` and `cpus` 6, and no resource fields

#### Scenario: Unreadable readings
- **WHEN** `/proc/cpuinfo` and `/proc/meminfo` cannot be read
- **THEN** the gate line has `cpu_model` and `mem_mb` null, and the gate result and its journal line are written as usual

#### Scenario: Line from an older orch
- **WHEN** `runs.jsonl` holds agent and gate lines without `host`, `cpus`, `cpu_model` and `mem_mb`
- **THEN** `orch logs` and `orch metrics` read them, and their host is shown as `unknown`

### Requirement: Like gates share host, effective workers and nice
A gate's profile SHALL be its `host`, its effective workers (`gate_workers`, else `cpus`, else auto) and `nice`. Every comparison of like gates (debt window, budget wall reference and noise, metrics profile rows, gate admission estimates) SHALL use it. A line without `host` SHALL match only lines without `host`; a malformed `host` or `cpus` SHALL match no profile. A profile with a host SHALL be shown with `, host <h>` appended.

#### Scenario: Move to another machine
- **WHEN** the earlier full merge gates ran on host `a` with `cpus` 12 and G runs on host `b` with `cpus` 6, all without `gate_workers` and with `nice` 0
- **THEN** G's `like_gates` is 0, `added_s` and `noise_s` are unknown, and the budget log line names `workers 6, nice 0, host b`

#### Scenario: Set and automatic workers on one host
- **WHEN** on host `b` with `cpus` 6 one gate ran with `gate_workers` 6 and another without `gate_workers`, both with `nice` 0
- **THEN** both have the profile `workers 6, nice 0, host b`

#### Scenario: Resized machine
- **WHEN** on host `b` an automatic gate ran with `cpus` 6 and a later one with `cpus` 8
- **THEN** they have different profiles

#### Scenario: First gates after the upgrade
- **WHEN** a repo with `gate_target_window = 10` has ten passed full merge gates without `host` and then one on host `b`
- **THEN** the debt window holds only the gate on host `b`, no gate-debt ticket is filed, and the test budget of that gate's change has `like_gates` 0

#### Scenario: Older lines keep their profile
- **WHEN** a journal holds only gate lines without `host` and `cpus`
- **THEN** the debt window, the test budget and `orch metrics` give the same results and texts as before this change

#### Scenario: Estimates on this host
- **WHEN** the next merge gate of `app` runs on host `b`, and the last merge gates of `app` with resource fields ran on host `a` and host `b` with the same `gate_workers` and `nice`
- **THEN** its estimates use only the gates of host `b`; without such a gate on host `b`, they use the gates of any profile as before

#### Scenario: Malformed host
- **WHEN** a gate line has `host` 42, `host` `a b` with a control character, or `cpus` `true`
- **THEN** no comparison of like gates uses it, and `orch metrics` shows its profile as `unknown`

### Requirement: Gate lines record the backend and its steps
A gate journal line of a stage whose backends are not exactly `shell` SHALL carry `backend` (the backend's name) and `steps` (the bounded steps of its result, each with `name`, `status`, `duration_s` and `cache_hit`). A line written by the `local` fallback of a remote backend SHALL also carry `fallback_of` with the remote backend's name. Lines of `shell`-only stages SHALL keep their current fields. (REQ-396)

#### Scenario: Backend line
- **WHEN** the base stage lists `shell` and `fake-local`, and `fake-local` passes with steps `lint` and `unit`, `unit` a cache hit
- **THEN** the `shell` line and the `fake-local` line both carry `backend`, and the `fake-local` line's `steps` lists `lint` and `unit` with `cache_hit` true for `unit`

#### Scenario: Shell-only line
- **WHEN** a repo sets no `gate_backends`
- **THEN** its gate lines have no `backend`, `steps` or `fallback_of` field

#### Scenario: Fallback line
- **WHEN** `fake-remote` with `fallback = "local"` is unavailable and the stage runs `shell`
- **THEN** the `shell` line carries `fallback_of` `fake-remote`

### Requirement: A rank run line names its step and prompt size
The journal line of an agent run of kind `rank` SHALL carry `step`, `bugs` or `final`, and `prompt_bytes`, the UTF-8 length of the prompt sent. A reused bug step SHALL write no agent line. Readers of the journal SHALL accept lines without these fields, and `orch metrics` SHALL count both steps under the ranking ticket. (REQ-547)

#### Scenario: Ranking with both steps
- **WHEN** a ranking runs a bug step and a final step
- **THEN** the journal has two agent lines for the ranking ticket, with `step` `bugs` and `final`, each with `prompt_bytes` equal to the length of its prompt and at most 51 200

#### Scenario: Older lines
- **WHEN** the journal holds rank lines written before this change
- **THEN** `orch metrics` reads them and reports the same totals as before

### Requirement: Gate lines record their phases
A gate journal line SHALL carry `phases` when at least one phase was read: a list in `begin` order of objects with `name`, `start`, `end`, `duration_s` and `rc`. An open phase SHALL end at the next `begin` with `rc` null, or at the gate's end with the gate's exit status, null after a timeout or hang. A reused gate and a gate without phases SHALL have no `phases`. Readers SHALL accept lines without it. (REQ-535)

#### Scenario: Merge gate with phases
- **WHEN** a merge gate writes `begin ruff`, `begin mypy` and `begin pytest`, and exits 1
- **THEN** its journal line has three phases in that order, `ruff` and `mypy` with `rc` null, `pytest` with `rc` 1, and each `start` no later than its `end`

#### Scenario: Explicit end
- **WHEN** a gate writes `begin docs` and later `end docs 0`
- **THEN** the phase `docs` has `rc` 0 and ends when orch read the `end` line

#### Scenario: Timed-out gate
- **WHEN** a gate times out while its phase `pytest` is open
- **THEN** `pytest` ends with the gate's end and has `rc` null

#### Scenario: Older lines
- **WHEN** the journal holds gate lines without `phases`
- **THEN** `orch logs` and `orch metrics` read them as before

### Requirement: An agent run line records its start prompt size
The journal line of an agent run of kind `work`, `plan`, `replan`, `review` or `answer` SHALL carry `prompt`, an object with `bytes`, `tokens` (the estimate), `budget`, `context_tokens` of the tool and `cut`, the sorted list of cut part kinds (empty when nothing was cut). Readers of the journal SHALL accept lines without `prompt`. (REQ-532)

#### Scenario: Run with cut notes
- **WHEN** a work run of `app-24` with `claude-haiku` starts with its notes cut
- **THEN** its journal line has `prompt.cut` `["ticket-notes"]`, `prompt.context_tokens` 128000, `prompt.budget` 12800, and `prompt.bytes` equal to the UTF-8 length of the prompt sent

#### Scenario: Older lines
- **WHEN** the journal holds agent lines written before this change
- **THEN** `orch metrics` reads them and reports the same totals as before

### Requirement: Flaky rerun lines name their tests
A gate line with stage `rerun` and `flaky` true SHALL carry `flaky_tests`: the test ids of the first run named as in "Gate failures name the failing tests", at most 10, each fullmatching orch's test-id pattern and not starting with `-`, and only when at least one id is left. Other gate lines SHALL have no `flaky_tests`. Readers SHALL accept lines without it. (REQ-561)

#### Scenario: Flaky rerun with test ids
- **WHEN** the first run fails with `FAILED tests/test_a.py::test_x[gitlab]` and the rerun passes
- **THEN** the rerun's gate line has `flaky` true and `flaky_tests` `["tests/test_a.py::test_x[gitlab]"]`

#### Scenario: Flaky rerun without test ids
- **WHEN** the first run fails with output that names no test and the rerun passes
- **THEN** the rerun's gate line has `flaky` true and no `flaky_tests`

#### Scenario: Failed rerun
- **WHEN** the first run and the rerun both fail
- **THEN** neither gate line has `flaky_tests`

#### Scenario: Older lines
- **WHEN** the journal holds flaky rerun lines without `flaky_tests`
- **THEN** `orch logs` and `orch metrics` read them as before
