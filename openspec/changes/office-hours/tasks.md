# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADR (task 1.1) assigns the requirement numbers (`REQ-<n>`): the next free numbers after the highest one in `docs/` (REQ-254 at the time of writing, unless a change merged in between takes it), in spec order:
- `n`: Machine settings come from a machine-local file;
- `n+1`: The settings file is checked;
- `n+2`: One window and one profile are active at a time;
- `n+3`: Profile switches apply at the next loop pass;
- `n+4`: A profile holds kinds of work;
- `n+5`: A profile limits gate workers;
- `n+6`: A profile lowers the priority of agents and gates;
- `n+7`: Status and doctor show the schedule.

The tests below use the names `test_req<n>_…` from there. No new e2e test: the loop holds are shown by the existing integration loop tests of `orch pause --all`, the rest by unit tests with injected times and by integration tests with a real child process (ADR-0020). `tests/fakes/` does not change.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0045-office-hours.md` (the next free number).
  - Content: design Decisions 1–9, their rejected alternatives, the invariants, the risks, and the requirement numbers.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - Add the eight requirement ids to the "Requirement index" of `docs/security/threat-model.md` with class `spec` and where `office-hours`.
  - Files: `docs/adr/0045-office-hours.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify: the ADR names the candidate `beads-orch-awqn`, the file locations and `ORCH_MACHINE_CONFIG`, the profile keys `hold`, `gate_workers` and `nice`, the work kinds `tickets`, `merges` and `pipeline`, `ORCH_GATE_WORKERS`, the `machine-settings` doctor check, the keys left to `beads-orch-dxl` and `beads-orch-qdz1`, and says the change is not BREAKING for `orch.toml` or result files. Doc checks and the requirement-index guard (unit) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Schedule module

- [ ] 2.1 Write `src/beads_orch/schedule.py`: location, load and checks (design Decisions 1–3, 8).
  - `settings_path(env, platform) -> Path`: the location rules of Decision 1, as a pure function of the environment mapping and the platform name.
  - `load(path) -> Settings | None`: `None` for a missing file; `ScheduleError` (message `<file>: <key>: <problem>`) for every check of the requirement "The settings file is checked". Time zones through `zoneinfo`; a zone that cannot be loaded is an error naming `schedule.timezone`.
  - `Settings` and `Profile` are frozen dataclasses; unknown keys are rejected at every level.
  - Files: `src/beads_orch/schedule.py` (new), `tests/unit/test_schedule.py` (new).
  - Verify (unit, `tests/unit/test_schedule.py`, temp files, no process):
    - `test_req<n>_…`: the location for `ORCH_MACHINE_CONFIG`, for `XDG_CONFIG_HOME` set and empty, for `~/.config` and for `%APPDATA%` on `win32` (scenario "File from the environment"); a missing file gives `None` (scenario "No settings file").
    - `test_req<n+1>_…`, parametrized over each rejected case of the requirement, the message names the file and the key (scenarios "Unknown profile key", "Undefined profile", "Unknown time zone"); a valid file with every key and an empty profile loads.
  - TEST: `python -m pytest -q tests/unit/test_schedule.py`
- [ ] 2.2 Active window and next switch (design Decisions 2, 4 and 8).
  - `active(settings, now) -> Active` with `window`, `profile`, `hold`, `gate_workers`, `nice`, `until` and `next_window`; `until` is the earliest instant within 8 days at which the window or the profile changes, else `None`. `Active` for `settings=None` is the empty one.
  - `describe(active)`: the `now:` and `next:` lines of design Decision 9.
  - Files: `src/beads_orch/schedule.py`, `tests/unit/test_schedule.py`.
  - Verify (unit, `tests/unit/test_schedule.py`, aware datetimes passed in): `test_req<n+2>_…` covers the scenarios "Inside a window", "End is exclusive", "Window across midnight", "Skipped date" and "Overlapping windows", the system zone when `timezone` is absent (monkeypatched local zone), the `until` and `next_window` of each case, and a DST change day in `Europe/Berlin` (window boundaries on wall-clock time).
  - TEST: `python -m pytest -q tests/unit/test_schedule.py`

## 3. The loop applies the profile

- [ ] 3.1 Reload and switch log per pass (design Decision 4).
  - `schedule.reload_if_changed()`: re-read when the file's mtime or size changed or it appeared or vanished; on `ScheduleError` log `schedule reload failed: …` once per file version and keep the last valid settings.
  - `loop.run`: at startup load the file, print `orch run: <message>` and exit 2 on `ScheduleError`; at each pass after `C.reload_if_changed()` call `reload_if_changed()` and `active(now)`, and log the switch line when the window or profile name differs from the last pass (and at the first pass).
  - Files: `src/beads_orch/schedule.py`, `src/beads_orch/loop.py`, `tests/unit/test_schedule.py`, `tests/integration/test_manual_pause.py`.
  - Verify:
    - unit (`tests/unit/test_schedule.py`): `test_req<n+3>_…` drives `reload_if_changed` and the switch memo over a temp file with injected times: "Switch logged once", "File edited while orch runs" (the new value is active after the reload), "Broken file on reload" (one log line, last valid settings kept, a second pass logs nothing new).
    - integration (`tests/integration/test_manual_pause.py`, the existing `workspace` fixture with `ORCH_MACHINE_CONFIG` set): "Broken file at startup": `orch run --once` exits 2, names the file and the key, and dispatches nothing.
  - TEST: `python -m pytest -q tests/unit/test_schedule.py tests/integration/test_manual_pause.py`
- [ ] 3.2 The holds (design Decision 5).
  - `tickets`: `next_ticket` and `_summarize_waiting` get `held=True` when the dispatch pause or the profile holds tickets.
  - `merges`: skip `_merge_pending_ready` for the pass; approvals stay.
  - `pipeline`: `pipeline.tick` is not called for the pass; no state is written.
  - Log each hold once when it starts and once when it ends.
  - Files: `src/beads_orch/loop.py`, `tests/integration/test_manual_pause.py`.
  - Verify (integration, `tests/integration/test_manual_pause.py`): parametrize `test_dispatch_pause_holds_starts_but_merges_continue` into `test_req<n+4>_…` over the hold source (`orch pause --all`, profile `tickets`) for "Tickets held", and add cases for "Merges held in office hours" (A dispatched, B unmerged with its approval kept, merged at a pass after the file drops the hold) and "Pipeline held" (the pipeline entry in `state.json` is unchanged across the held pass). The existing assertions of the dispatch-pause test stay.
  - TEST: `python -m pytest -q tests/integration/test_manual_pause.py`
- [ ] 3.3 `ORCH_GATE_WORKERS` and `nice` (design Decisions 6 and 7).
  - `_gate_once` adds `ORCH_GATE_WORKERS` to the gate environment when the active profile sets `gate_workers`; the gate script, the recorded command and the fingerprint are unchanged. `probe_gate` passes no profile.
  - `util.sh(..., group=True, nice=0)`: when `nice` > 0 and not on Windows, `os.setpriority(os.PRIO_PGRP, p.pid, nice)` right after `Popen`; an `OSError` is logged and the run continues. `agents.run_agent` and `_gate_once` pass the active profile's `nice`.
  - The loop hands the pass's `Active` to the gate and agent runners through one module-level accessor in `schedule.py` (`current()`), set by the loop each pass; outside `orch run` it is the empty `Active`.
  - Files: `src/beads_orch/schedule.py`, `src/beads_orch/util.py`, `src/beads_orch/gitops.py`, `src/beads_orch/agents.py`, `tests/unit/test_util.py`, `tests/integration/test_req_gate_output.py`, `tests/integration/test_req_gate_reuse.py`.
  - Verify:
    - integration (`tests/integration/test_req_gate_output.py`, real `bash -lc` through `run_gate`): `test_req<n+5>_…` "Gate reads the worker count" with and without the key; `test_req<n+6>_…` "Niceness of a gate and its children" (skipped on Windows): the gate starts `python -c` printing `os.getpriority(os.PRIO_PROCESS, 0)` and the output is `10`.
    - integration (`tests/integration/test_req_gate_reuse.py`): "Reuse across a switch".
    - unit (`tests/unit/test_util.py`, `os.setpriority` monkeypatched to raise): "Priority cannot be set" — one log line, the result of the run is returned.
  - TEST: `python -m pytest -q tests/unit/test_util.py tests/integration/test_req_gate_output.py tests/integration/test_req_gate_reuse.py`

## 4. Status and doctor

- [ ] 4.1 Show the schedule (design Decision 9).
  - `orch status`: the `Schedule` block after the pauses, from `schedule.load`, `active(now)` and `describe`; "none" and "invalid" lines as in the design.
  - `orch doctor`: a registered check `machine-settings` (ok with the `now`/`next` text or "no settings file" and the path; fail on `ScheduleError`; warn on `nice` under `win32`).
  - Both stay read-only (the short-commands guard passes unchanged).
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/doctor.py`, `tests/integration/test_req_status_text.py`, `tests/integration/test_doctor_checks.py`, `tests/unit/test_doctor_windows.py`.
  - Verify:
    - integration (`tests/integration/test_req_status_text.py`, `ORCH_MACHINE_CONFIG` and a fixed time through the module's clock seam): `test_req<n+7>_…` "Status inside a window", plus the "none" and "invalid" lines.
    - integration (`tests/integration/test_doctor_checks.py`): "Doctor with an invalid file" and "Doctor without a file".
    - unit (`tests/unit/test_doctor_windows.py`): the `nice` warning under a monkeypatched `win32`.
  - TEST: `python -m pytest -q tests/integration/test_req_status_text.py tests/integration/test_doctor_checks.py tests/unit/test_doctor_windows.py tests/unit/test_short_commands.py`

## 5. Docs

- [ ] 5.1 Document office hours.
  - `docs/extending.md`: a section "Office hours" with the file locations, an example file, the window rules (first match, midnight, `skip_dates`, DST), the profile keys, the work kinds, the reload behaviour, and `ORCH_GATE_WORKERS` with the `pytest -n "${ORCH_GATE_WORKERS:-auto}"` example; next to the `orch pause --all` paragraph, how the two holds combine.
  - `docs/architecture.md`: the loop pass (reload, switch, holds), `schedule.py` in the module map, and the settings file in the security model's list of inputs (operator configuration, no commands).
  - `docs/security/threat-model.md`: the settings file as a data store with its assessment (design "Risks": an agent writing the file, rated L2/I2, `Accepted (band)`).
  - `README.md`: a short section "Office hours" pointing to `docs/extending.md`.
  - Write `changelog.d/+office-hours.added.md`: an optional machine-local `machine.toml` schedules office and off hours; its profiles hold tickets, merges or pipeline steps, limit gate workers through `ORCH_GATE_WORKERS` and lower the priority of agents and gates; `orch status` and `orch doctor` show the active window.
  - Files: `docs/extending.md`, `docs/architecture.md`, `docs/security/threat-model.md`, `README.md`, `changelog.d/+office-hours.added.md`.
  - Verify: doc checks and the requirement-index guard (unit) pass.
  - TEST: `python -m pytest -q tests/unit`

## 6. Integration

- [ ] 6.1 Run the merge gate of the change and `openspec validate office-hours --strict`. Check that:
  - the docs, the ADR, the changelog fragment and `schedule.py` name the same keys, kinds, file locations and variables;
  - `git grep -n "ORCH_GATE_WORKERS"` finds `gitops.py`, `docs/extending.md`, the ADR and the tests, and no `orch.toml` template;
  - no file under `tests/fakes/` changed and `pyproject.toml` still has `dependencies = []`;
  - `orch-agent` commands do not import `schedule` (`git grep -n "schedule" src/beads_orch/agentcli.py` is empty).
  - Files: none beyond fixes the checks find.
  - Verify: the merge gate passes, and the validation passes.
  - TEST: `ruff check . && ruff format --check . && mypy && openspec validate office-hours --strict && python -m pytest -q -n auto -m "not serial" && python -m pytest -q -m serial`

## Workflow follow-up

- After archive, close `beads-orch-awqn` (done by `close-candidates`).
- Tell `beads-orch-dxl` and `beads-orch-qdz1` (a note on each candidate) that their per-window settings go into `[profiles.<name>]` of `machine.toml` and that `schedule.current()` gives the active window.
- After the release and the restart, change this repo's `orch.toml` on a `chore/` branch, together with `tests/unit/test_gate_commands.py`: `-n auto` becomes `-n "${ORCH_GATE_WORKERS:-auto}"` in `test_command`, `integration_test_command`, `attempt_test_command` and `gate_rerun`; the test asserts it. Then run `python -m pytest -q tests/unit/test_gate_commands.py` and `orch doctor --gate`.
- On this machine, after the release: ask the user for the office hours and limits, write `~/.config/orch/machine.toml`, and check `orch doctor` and `orch status`.
- Checks after the release: compare the median merge-gate time inside and outside the office window over two weeks (`orch metrics` or the journal) and the number of gate runs killed for low memory; if the gate-debt median rises only because of office-hour gates, file a candidate with the numbers.
