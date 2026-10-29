# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirement has the reserved id REQ-355 and the ADR the reserved number ADR-0072; keep them. The MODIFIED requirements keep REQ-256, REQ-262 and REQ-267.

All new tests are unit tests: admission is in-process (`pool.Admission` with fake readings, the `harness` fixture of `tests/unit/test_pool.py`), loading and describing the settings file is a pure function, and the doctor check takes its readings through a monkeypatch. No integration or e2e test is added. `tests/fakes/` does not change. No existing test changes its expectations, and none is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0072-gate-cpu-share.md`.
  - Content:
    - design Decisions 1–4, their rejected alternatives, the invariants, the security paragraph and the risks;
    - the observation of the proposal's Why (journal cores per run kind on the 6-core VM, 94 agent CPU waits and 127 gate CPU waits on 2026-10-29) and that the saving is a hypothesis checked by the Workflow follow-up;
    - amends ADR-0046 (admission) and builds on ADR-0045 (machine settings file) and ADR-0049 (gate estimates per profile);
    - names the candidate `beads-orch-v7n6` and the requirements REQ-355, REQ-256, REQ-262 and REQ-267;
    - says the change is not BREAKING and adds one machine-settings profile key (`gate_cpu_target`) and one waiting-reason text, and no `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, CLI command or option, environment variable, module or dependency.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - `docs/security/security-requirements.md`: add the index line `| REQ-355 | spec | parallel-dispatch: Gates have their own CPU share |` after the last REQ row.
  - `docs/security/threat-model.md`: in the parallel-dispatch mapping list (the line naming `test_req267_…`), add `REQ-355 (gate share, unset, only gates, alone) ↔ tests/unit/test_pool.py::test_req355_…`, and in the parallel-dispatch row of the main threats add REQ-355 next to REQ-256 as a checked limit key. No new `R-` id (R-175 covers it).
  - Files: `docs/adr/0072-gate-cpu-share.md`, `docs/decisions.md`, `docs/security/security-requirements.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard pass.
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_req_index.py`

## 2. Settings key

- [ ] 2.1 Load and check `gate_cpu_target` (design Decisions 1 and 3).
  - `schedule.py`:
    - `Profile.gate_cpu_target: int | None = None` and `Active.gate_cpu_target: int | None = None`, filled in `active()` like `cpu_target`;
    - `"gate_cpu_target"` in the `_known` list of a profile and `(10, 100)` in the `_integer` range table;
    - after both are read, when `cpu_target` and `gate_cpu_target` are set and `gate_cpu_target > cpu_target`, raise `ScheduleError(path, f"{key}.gate_cpu_target", f"expected an integer between 10 and {cpu_target}")`;
    - `_label(details=True)` appends `gate_cpu_target <n> %` right after `cpu_target <n> %`.
  - Files: `src/beads_orch/schedule.py`, `tests/unit/test_schedule.py`.
  - Verify (unit, in `tests/unit/test_schedule.py`):
    - extend the parametrization of `test_req256_rejected` with `gate_cpu_target = 9`, `= 101`, `= true` and `cpu_target = 80` with `gate_cpu_target = 90` (key `profiles.office.gate_cpu_target`; the last case's message names 80);
    - extend `test_req256_parallel_limits_accepted` with a `gate_cpu_target` parameter (60, and absent), and add a case with `gate_cpu_target = 60` and no `cpu_target` that loads;
    - extend `test_req262_describe_limits_shown` so the resources case also sets `gate_cpu_target = 60` and expects `cpu_target 90 %; gate_cpu_target 60 %`.
  - TEST: `python -m pytest -q tests/unit/test_schedule.py`

## 3. Admission

- [ ] 3.1 The gate share in `Admission._reason` (design Decision 2 and 4).
  - `pool.py`, `Admission._reason`:
    - the CPU target of the start is `limits.gate_cpu_target if need.gate and limits.gate_cpu_target is not None else limits.cpu_target`;
    - the early return becomes "no `memory_reserve_mb` and no CPU target for this start → admit";
    - the CPU reason keeps its text for agents and reads `gate target <n> %` instead of `target <n> %` for a gate checked against `gate_cpu_target`; a gate checked against `cpu_target` (key unset) keeps `target <n> %`.
  - `_current_limits` and the `harness` fixture already pass `schedule.Active` (the harness by keywords), so `harness(gate_cpu_target=60)` works once 2.1 added the field; 3.1 depends on 2.1.
  - Files: `src/beads_orch/pool.py`, `tests/unit/test_pool.py`.
  - Verify (unit, in `tests/unit/test_pool.py`):
    - `test_req355_gate_share` (scenario "Gate waits, agent starts"): `cpu_target = 90`, `gate_cpu_target = 60`, 6 cores, load 3.5, a running merge gate; an attempt gate needing 1.0 core waits with exactly `… waits: cpu: busy 3.5 of 6 cores, need 1.0, gate target 60 %`, and an agent run needing 0.4 then starts while the gate still waits;
    - `test_req355_unset_keeps_cpu_target` (scenario "Without the key nothing changes"): the same readings without `gate_cpu_target`; the attempt gate starts and nothing is logged. The existing `test_req267_cpu_check` stays as it is;
    - `test_req355_only_gates` (scenario "Only gates limited"): only `gate_cpu_target = 60`; an agent run without an estimate starts while a gate runs, and a gate without an estimate waits with `no estimate yet, waits until nothing else runs`;
    - extend `test_req267_nothing_else_runs` with `gate_cpu_target = 10` (scenario "A gate alone still runs").
  - TEST: `python -m pytest -q tests/unit/test_pool.py`

## 4. Doctor

- [ ] 4.1 Warn about `gate_cpu_target` without a load average (design Decision 4).
  - `doctor.py`: add `("gate_cpu_target", readings.load1 is None, "os.getloadavg")` to the reading-availability tuples of `machine-settings`.
  - Files: `src/beads_orch/doctor.py`, `tests/unit/test_doctor_windows.py`.
  - Verify (unit): extend the parametrization of `test_req262_reserve_without_readings` with a profile line `gate_cpu_target = 60` and no load average; the warning names `gate_cpu_target` and the profile.
  - TEST: `python -m pytest -q tests/unit/test_doctor_windows.py`

## 5. Docs

- [ ] 5.1 Document the key.
  - `docs/extending.md`:
    - the machine settings example under `[profiles.off]`: `gate_cpu_target = 60  # gates are admitted only within 60 %; default cpu_target`;
    - the profile key table: a `gate_cpu_target` row (an integer 10–100, at most `cpu_target`, not a boolean; default `cpu_target`);
    - the section "Parallel runs" (its heading also names `gate_cpu_target`): a bullet for `gate_cpu_target` saying gates use it, agents keep `cpu_target`, set alone only gates have a CPU check, and when to use it (agent runs waiting behind gates); the reason list gains `cpu: busy <x> of <n> cores, need <x>, gate target <n> %`; the migration paragraph names ADR-0072 and the key. Fix every link to the renamed heading's anchor.
  - `docs/architecture.md`: the Admission bullet names `gate_cpu_target` for gates; the ADR-0046 security paragraph lists `gate_cpu_target` among the checked limits.
  - `changelog.d/+beads-orch-v7n6.added.md`: one paragraph naming `gate_cpu_target`, its default and its purpose.
  - Files: `docs/extending.md`, `docs/architecture.md`, `changelog.d/+beads-orch-v7n6.added.md`.
  - Verify (unit): the doc checks pass.
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py`

## 6. Integration

- [ ] 6.1 Run the full gate on the integration branch.
  - Files: none.
  - Verify: `ruff check . && ruff format --check . && mypy && pytest` passes; `openspec validate gate-cpu-share --strict` passes.
  - TEST: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto`

## Workflow follow-up

- [ ] Measure the agent CPU waits before setting the key: on the 6-core VM, count the log lines `agent run waits: cpu:` and `gate waits: cpu:` per day, and the median and p90 of the wait from the first such line of a start to its start, over one working day with `cpu_target = 90`, `max_gates = 2`.
- [ ] Set `gate_cpu_target = 60` in the active profile of the machine settings file of that VM (not `orch.toml`), run one comparable working day, and count the same numbers plus the median merge gate duration and the time from approval to merge. Record both sets of numbers on candidate `beads-orch-v7n6`'s follow-up ticket; if agent CPU waits do not fall, or merges are delayed by more than the agent waits saved, file a backlog ticket to revisit the share (for example counting only gate estimates).
