# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-334..REQ-337 and the ADR the reserved number ADR-0064; keep them.

There is no new e2e test. The host id, the fields, the profile and its readers, the metrics tables and the settings are in-process behaviour (unit). Only a gate line written by a real gate run and `orch metrics --host` as a command need a process (integration). `tests/fakes/` does not change. No existing test changes its expectations, except assertions that list every key of a gate line or of the budget's `profile` record, or every column of `metrics-scope.csv`; none is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0064-host-in-journal.md`.
  - Content:
    - design Decisions 1–7, their rejected alternatives, the invariants and the risks;
    - the observations of the proposal's Why (the move of 2026-10-28, `beads-orch-gjwa`; the 3175-line journal kept apart; the user's correction that the host, not the core count, keys the match; no machine id and a container-id hostname in this devcontainer, measured 2026-10-29);
    - amends ADR-0049 Decisions 1–6 (the profile includes the host and the effective workers), ADR-0045 (the `[host]` table) and ADR-0022 (the new journal fields); builds on ADR-0046 (admission estimates) and ADR-0044 Decision 5;
    - names the candidate `beads-orch-6qut` and the requirements REQ-334..REQ-337;
    - says the change is not BREAKING and adds the journal fields `host`, `cpus`, `cpu_model`, `mem_mb`, the `machine.toml` key `[host] name`, the option `orch metrics --host`, `metrics-hosts.csv`, the `metrics-scope.csv` column `host` and the key `host` of the budget `profile` record; no `orch.toml` key, result-file field, hook event, kind, label, CLI command, module or dependency; `--until` and `--journal` stay out of scope.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - In `docs/security/threat-model.md`, add a section "Host-in-journal assessment (ADR-0064)" in the style of "Prompt-show assessment (ADR-0063)" with these STRIDE rows; no new `R-` id:
    - HJ1 (**I**): the journal or `orch status` exposes the machine id or the hostname. Mitigation: only a prefixed SHA-256 cut to 12 hex digits is written or shown; a named host is the operator's chosen label (REQ-334, REQ-337);
    - HJ2 (**T**): a hand-edited or forged line with another `host` or `cpus` joins a comparison. Mitigation: the pattern and range checks of `gate_profile`; a malformed value matches no profile (REQ-335);
    - HJ3 (**T**): `/proc/cpuinfo`, the host name or a journal value carries control characters into the terminal or a CSV. Mitigation: `cpu_model` cleaned and cut to 100 characters when written, the host pattern, `one_line` when printed (REQ-334, REQ-336);
    - HJ4 (**D**): a huge `/proc/cpuinfo` or a blocking file slows every journal write. Mitigation: one bounded, line-by-line read per process, cached; a reading error gives null (REQ-334);
    - HJ5 (**T, E**): an agent that can write `machine.toml` renames the host. Mitigation: it changes reports and estimates only, never a merge or an approval; same band as ADR-0045's settings risk (L2/I2, Accepted) (REQ-337).
  - Add the index lines REQ-334..REQ-337 with class `spec` and a requirement ↔ test mapping paragraph in the style of the prompt-show one (status **planned**).
  - Files: `docs/adr/0064-host-in-journal.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Host id and settings

- [ ] 2.1 The `[host]` table and the host readings (design Decisions 1 and 6).
  - `schedule.py`:
    - `load` accepts the optional top-level table `[host]` with the one key `name` (pattern of Decision 3, not `unknown`); another key, type or value raises `ScheduleError` naming the file and `host` or `host.name`; `Settings` gains `host_name: str | None`; a file with only `[host]` loads with no window and no profile;
    - `host_info()` returns a frozen record `(host, source, cpu_model, mem_mb)` by the order of Decision 1, the readings cached per process and the name taken from the settings this process loaded, else from one `load(settings_path())` (an invalid or missing file gives no name); every reading error gives the next source or null and never raises;
    - `usable_cpus()`: `os.process_cpu_count()`, else `len(os.sched_getaffinity(0))`, else `os.cpu_count()`, else `None`;
    - `describe` adds `host <id> (named|from machine id|from hostname)` or `host unknown`, also when no settings file exists.
  - Files: `src/beads_orch/schedule.py`, `tests/unit/test_schedule.py`, `tests/unit/test_host_info.py` (new).
  - Verify (unit):
    - `test_req337_host_table`, parametrized over the scenarios "Named host", "File with only a host name" and "Invalid host name" (`unknown`, a space, a key `id`, an integer): the loaded name, no active window or profile, and the error naming the file and the key;
    - `test_req334_host_id`, parametrized over a set name, a machine id in `/etc/machine-id`, one only in `/var/lib/dbus/machine-id`, a malformed machine id file, no machine id with hostname `96897809c8ff`, and an empty hostname (paths and `socket.gethostname` monkeypatched to a temporary directory): the id and source of Decision 1, 12 hex digits for a hash, and the raw value absent from the result;
    - `test_req334_hardware_readings`: a `/proc/cpuinfo` stand-in with a control character and a 300-character model name gives a cleaned model of at most 100 characters; unreadable files give null; `MemTotal: 24615700 kB` gives 24039;
    - `test_req337_describe`: scenario "No settings file": `describe` shows the hashed id with `from hostname` and not the hostname; with a name, `host xeon-vm (named)`;
    - the existing tests of `test_schedule.py` pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_schedule.py tests/unit/test_host_info.py`

## 3. Journal fields

- [ ] 3.1 Write `host`, `cpus`, `cpu_model` and `mem_mb` (design Decision 2).
  - `journal.py`: `append_agent` takes `host`; `append_gate` takes `host`, `cpus`, `cpu_model` and `mem_mb`; values that fail the checks of Decision 2 are written as null.
  - `gitops.py`: `_gate_once` stores `usable_cpus()` in the thread-local next to `(gate_workers, nice)`; `_take_profile` returns it too; `_journal_gate` and the release gate pass `cpus` and the fields of `schedule.host_info()` (imported lazily); the reused line takes the values of when the gate was due.
  - `agents.py`: the agent line passes `host` from `schedule.host_info()` (imported lazily).
  - Files: `src/beads_orch/journal.py`, `src/beads_orch/gitops.py`, `src/beads_orch/agents.py`, `tests/unit/test_journal.py`, `tests/integration/test_req_gate_journal.py`.
  - Verify:
    - unit, `test_req334_line_fields`, parametrized over an agent line, a gate line, a reused gate line and a line with `cpu_model` and `mem_mb` null: the fields present with their values, the reused line without resource fields (scenarios "Reused gate", "Unreadable readings");
    - unit, `test_req334_older_line`: scenario "Line from an older orch" (`orch logs` and `metrics` read it; host `unknown`);
    - integration, `test_req334_gate_line_host` in `tests/integration/test_req_gate_journal.py`: a real gate run in a temporary repo with `ORCH_MACHINE_CONFIG` pointing at a file with `[host] name = "xeon-vm"` writes a gate line with `host` `xeon-vm` and an integer `cpus` ≥ 1 (scenario "Named host"); with no name and a monkeypatched hostname, the hostname appears nowhere in `runs.jsonl` (scenario "Container without a machine id");
    - the existing journal tests pass; assertions listing every gate-line key gain the four fields.
  - TEST: `python -m pytest -q tests/unit/test_journal.py tests/integration/test_req_gate_journal.py`

## 4. Like gates

- [ ] 4.1 The profile with host and effective workers, and its readers (design Decisions 3 and 4).
  - `journal.py`: `Profile = tuple[str | None, int | None, int]`; `gate_profile` and `profile_text` of Decision 3; `test_budget` stores `profile` as `{"host", "gate_workers", "nice"}` with the effective workers; `budget_suffix` reads old and new records; `scope_rows` keys and sorts per Decision 4 and carries the host.
  - `gitops.py`: `pool_need` passes `(host_info().host, act.gate_workers or usable_cpus(), act.nice or 0)` for gates.
  - `pool.py`: `estimate` compares through `journal.gate_profile`; the fallback to any profile stays.
  - `loop.py`: no code change expected; the debt text names the new profile through `profile_text`.
  - Files: `src/beads_orch/journal.py`, `src/beads_orch/gitops.py`, `src/beads_orch/pool.py`, `tests/unit/test_journal.py`, `tests/unit/test_pool.py`, `tests/unit/test_metrics_tests.py`, `tests/integration/test_gate_debt.py`, `tests/integration/test_req_gate_profile_forged.py`.
  - Verify:
    - unit, `test_req335_profile`, parametrized over the scenarios "Set and automatic workers on one host", "Resized machine", "Malformed host" (`42`, a control character, `cpus` `true`) and a line without `host`: the profile and its text;
    - unit, `test_req335_budget_move`: scenario "Move to another machine" (`like_gates` 0, `added_s` and `noise_s` unknown, the suffix names `workers 6, nice 0, host b`), and a stored ADR-0049 record without `host` still reads as before;
    - unit, `test_req335_debt_window_upgrade`: scenario "First gates after the upgrade" for the debt window and the budget;
    - unit, `test_req335_older_lines_unchanged`: scenario "Older lines keep their profile": the existing fixtures of `test_journal.py` and `test_metrics_tests.py` give the same results and texts (`test_gate_debt.py` passes unchanged for the debt text);
    - unit, `test_req335_estimate_host` in `tests/unit/test_pool.py`: scenario "Estimates on this host", with and without a like line on host `b`;
    - integration, `tests/integration/test_req_gate_profile_forged.py` gains the forged `host` and `cpus` cases;
    - the existing tests of REQ-283, REQ-284, REQ-174 and REQ-266 pass unchanged, except assertions that list every key of the budget `profile` record.
  - TEST: `python -m pytest -q tests/unit/test_journal.py tests/unit/test_pool.py tests/unit/test_metrics_tests.py tests/integration/test_gate_debt.py tests/integration/test_req_gate_profile_forged.py`

## 5. Metrics and status

- [ ] 5.1 `orch metrics --host`, the host table and the scope host column (design Decision 5).
  - `journal.py`: `host_rows(lines)` and a host filter helper.
  - `cli.py`: `--host` with a help text, checked against the pattern or `unknown` (exit 2 naming `--host`), applied after `--since` and before every table including `--tests`; `no journal lines for host <h>` and exit 0 when nothing is left; the host table after the day table without `--tests`; `metrics-hosts.csv` with `host, cpu_model, mem_mb, cpus, first, last, runs, gates`; the scope table's host column and `metrics-scope.csv` `scope, host, gate_workers, nice, gates, reused, gate_s, median_s`; printed values through `one_line`.
  - Files: `src/beads_orch/journal.py`, `src/beads_orch/cli.py`, `tests/unit/test_journal.py`, `tests/integration/test_logs_metrics.py`, `tests/unit/test_cli_help.py`.
  - Verify:
    - unit, `test_req336_host_rows`: scenario "Two machines" and the `unknown` row of "Lines without a host";
    - unit, `test_req336_scope_rows_per_host`: scenario "Scope rows per host";
    - integration, `test_req336_metrics_host` in `tests/integration/test_logs_metrics.py`, parametrized over the scenarios "Filter by host" (with `--tests`), "Lines without a host", "Host without lines", "Invalid host argument" and `--csv` (the files `metrics-hosts.csv` and `metrics-scope.csv` and their header lines);
    - the existing `orch metrics` tests pass; assertions listing every column of `metrics-scope.csv` gain `host`; `tests/unit/test_cli_help.py` keeps passing.
  - TEST: `python -m pytest -q tests/unit/test_journal.py tests/unit/test_cli_help.py tests/integration/test_logs_metrics.py`

- [ ] 5.2 `orch status` and the doctor check `machine-settings` show the host (design Decision 6).
  - `cli.py` (`orch status`) and `doctor.py` (`machine-settings`) print the host line of `schedule.describe`, also without a settings file; the check's result level does not change.
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/doctor.py`, `tests/integration/test_doctor_checks.py`, `tests/unit/test_schedule.py`.
  - Verify: unit, `test_req337_status_host`: scenarios "Named host" and "No settings file" for the status text; integration, `test_req337_doctor_host` in `tests/integration/test_doctor_checks.py`: the `machine-settings` line names the host and keeps `ok` without a file.
  - TEST: `python -m pytest -q tests/unit/test_schedule.py tests/integration/test_doctor_checks.py`

## 6. Docs

- [ ] 6.1 Update the user docs and add the fragment.
  - `docs/run-statistics.md`: the fields `host`, `cpus`, `cpu_model`, `mem_mb`; how the host id is made; like gates by host, effective workers and nice; `orch metrics --host`, the host table, `metrics-hosts.csv` and the scope `host` column; that a journal of another machine without `host` must stay apart; "Migration: none".
  - `docs/architecture.md`: the `schedule.py` row (`host_info`, `usable_cpus`, the `[host]` table) and the machine-settings security paragraph (the name, the hashed id, no subprocess).
  - `docs/development.md`: in the paragraph on `machine.toml`, set `[host] name` on each machine, since the container's hostname changes on rebuild and it has no machine id.
  - `changelog.d/+host-in-journal.added.md`: one `added` fragment ("Journal lines record the host, and gate lines the usable CPUs, CPU model and memory; like-gate comparisons no longer mix machines, `orch metrics --host` filters by host, and `machine.toml` can name the host with `[host] name`.").
  - Files: `docs/run-statistics.md`, `docs/architecture.md`, `docs/development.md`, `changelog.d/+host-in-journal.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under added (after the repo's `gate_setup`). The existing doc tests pass (unit, plus `tests/integration/test_extending.py`).
  - TEST: `python -m pytest -q tests/unit tests/integration/test_extending.py`

## 7. Integration

- [ ] 7.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate host-in-journal --strict`. Check that every scenario of the delta specs has a test named in tasks 2–5, and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate host-in-journal --strict`

## Workflow follow-up

- After the release that ships the host fields, set `[host] name` in this machine's `machine.toml` (the volume `beads-orch-config`, not `orch.toml`), and check with `orch status` that the host line says `named`.
- Check after the first gates on the new release: the new gate lines in `.orchestra/runs.jsonl` carry `host`, `cpus`, `cpu_model` and `mem_mb`, and `orch metrics` shows the host table with this machine's CPU model and memory.
- Check after the third full merge gate on the named host: a change's test budget line shows `host <name>` and `like_gates` of at least 3, and `orch metrics --host <name>` gives the scope medians of this machine alone.
- Keep the archived 3175-line journal of the old machine (`beads-orch-gjwa`) apart; it has no `host`, and `orch metrics --host unknown` on the live journal shows only the lines written before the upgrade.
