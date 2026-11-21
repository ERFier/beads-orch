# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-745 to REQ-751; the MODIFIED requirements keep their names (and REQ-175 its id);
- ADR number ADR-0175; risk R-215.

Where the tests go:
- **Unit:** the component map and import check (`tests/unit/test_component_boundaries.py`, `ast` only, no process); the contract marker check; the selector (`tests/unit/test_affected.py`, sources in `tmp_path`); the scope choice of the merge spec, the gate plan and the fingerprint; the config keys and doctor probe; the base-gate counter, trigger and bug text as pure functions over a state dict and a fake tracker.
- **Integration:** the changed-paths file of attempt gates against a temporary git repo; the base gate job with a temporary git repo, the fake `bd` and a gate command that passes or fails (worktree created and removed, journal line, one bug, no second bug, no branch moved).
- **e2e:** none. Every requirement is shown by a lower tier; the merge pass already has e2e coverage, and the base gate is a job called after it.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data.

Task 2.2 depends on 2.1. Task 2.3 depends on 2.1 and 2.2. Task 3.2 depends on 3.1. Task 3.3 depends on 3.2. Task 4.1 depends on 2.3 and 3.3. Task 5.1 depends on every task of sections 1 to 4.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0175-gate-selection.md` and the security documents.
  - The ADR records design Decisions 1–8 with their rejected alternatives, the invariants and the risks; the facts of the proposal's Why (full merge gate median 460 s → 738 s, 80 full gates a day on 2026-11-01; 609 test files and about 22 min for the interactive full gate on 2026-11-12); that no saving is claimed and the measurement is in the Workflow follow-up; the candidate `beads-orch-9q8f` and its remaining part (the proposal's Coverage line); REQ-745 to REQ-751, the capability `gate-selection` and the MODIFIED requirements of `acceptance-gate`, `test-harness` and `run-journal`.
  - Header: "Amends ADR-0028 (D1, D2, D3, D8 and the non-goal 'Narrowing the attempt gate')"; builds on ADR-0119 and ADR-0168 (layers), ADR-0163 (gate layers), ADR-0019 (owned checkouts), ADR-0061 (gate rules), ADR-0095 (features), ADR-0174 (ADR threshold). Add a dated amendment note to ADR-0028 that names ADR-0175 and the amended decisions; regenerate `docs/adr/index.md` with `python scripts/adr_index.py`.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0175` and the areas `gate` and `architecture`.
  - `docs/security/risk-register.md`: R-215 "A cross-component regression reaches the base branch through a standalone merge" with the controls of design "Risks and trade-offs"; update R-129 and R-130 (standalone scope only from orch's merge spec; fingerprint suffix) and REQ-169 and REQ-175 (e) in `docs/security/security-requirements.md` to name `standalone`; index lines for REQ-745 to REQ-751; `docs/security/threat-model.md` and `docs/security/dfd.md`: the base gate process (detached worktree, `bd create` as an argument list, test ids display only) and the attempt gate's changed-paths file.
  - Files: `docs/adr/0175-gate-selection.md`, `docs/adr/0028-gate-scope-and-test-debt.md`, `docs/adr/index.md`, `docs/security/risk-register.md`, `docs/security/security-requirements.md`, `docs/security/threat-model.md`, `docs/security/dfd.md`.
  - Verify (unit): the requirement-index, ADR-index and docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_adr_index.py tests/unit/test_docs_site.py`

## 2. Components and selection in this repo

- [ ] 2.1 The component map and its check (REQ-745, REQ-746).
  - `tests/components.py` (new): `Component(modules, contract, reasons)` and `COMPONENTS` per design Decision 6, built from the import graph of the task's base, never by copying the design table blindly; every `core` and `ports` module a contract module; a module whose names another component imports is a contract module of its own component, with a one-line reason. Move a module between the design's components only to keep a contract smaller, with the reason in the map.
  - `tests/unit/test_component_boundaries.py` (new): membership (exactly one component; `__init__.py` of `beads_orch` in `core`), contract rule for `core` and `ports`, the import rule over every module including imports inside functions and under `TYPE_CHECKING` (resolve imports like `tests/unit/test_import_boundaries.py`), and the comparison with the table under `<!-- component-map -->` in `docs/architecture-target.md`. Tests `test_req745_…`, `test_req746_…`.
  - `docs/architecture-target.md`: a section "Components" with the table and the rules in words.
  - Files: `tests/components.py`, `tests/unit/test_component_boundaries.py`, `docs/architecture-target.md`.
  - Verify (unit): every scenario of REQ-745 and REQ-746 against modules written to `tmp_path`, and the real tree passes; `tests/unit/test_import_boundaries.py` and `tests/unit/test_layer_membership.py` pass.
  - Gate: `python -m pytest -q tests/unit/test_component_boundaries.py tests/unit/test_import_boundaries.py tests/unit/test_layer_membership.py`

- [ ] 2.2 The contract marker (REQ-747).
  - `pyproject.toml`: register `contract(name): tests one side of the contract of component <name>` in `markers`.
  - Mark `tests/integration/test_contract_gate.py`, `tests/integration/test_contract_tracker.py` and `tests/integration/test_contract_vcs.py` with `pytestmark = pytest.mark.contract("<component>")`, using the components of `ports.gate_runner`, `ports.tracker` and `ports.vcs` in `tests/components.py`; add the marker to other modules only where they test a contract module through a fake.
  - A unit test in `tests/unit/test_component_boundaries.py` reads every `contract` marker of the collected test modules by `ast` and fails for a name not in `COMPONENTS`, naming the module (`test_req747_…`).
  - Files: `pyproject.toml`, `tests/integration/test_contract_gate.py`, `tests/integration/test_contract_tracker.py`, `tests/integration/test_contract_vcs.py`, `tests/unit/test_component_boundaries.py`.
  - Verify (unit): both scenarios of REQ-747; the three contract modules still pass unchanged otherwise.
  - Gate: `python -m pytest -q tests/unit/test_component_boundaries.py tests/integration/test_contract_gate.py tests/integration/test_contract_tracker.py tests/integration/test_contract_vcs.py`

- [ ] 2.3 Selection by component and scope (MODIFIED test-harness requirement, REQ-175 (e)).
  - `tests/affected.py`: `selection` narrows for `ORCH_GATE_SCOPE` in `attempt`, `integration`, `standalone`, else None; `select_affected` per design Decision 8: everything for a contract module, `tests/components.py` or a source module in no component; otherwise today's set plus the integration and e2e importers of any module of the changed components; return the components' names too (or a second function) so that `tests/conftest.py` keeps every item carrying a matching `contract` marker. All existing rules (documentation readers, CLI closure, deleted files, suspicious paths, parse failures kept) stay.
  - `tests/conftest.py`: apply the marker rule in `pytest_collection_modifyitems`; the selection stays sorted and deterministic for every xdist worker.
  - Files: `tests/affected.py`, `tests/conftest.py`, `tests/unit/test_affected.py`.
  - Verify (unit): every scenario of the MODIFIED requirement, including the three new ones; the existing tests of `tests/unit/test_affected.py` keep their assertions (paths updated only where the scenario's module moved to its current layer).
  - Gate: `python -m pytest -q tests/unit/test_affected.py tests/unit/test_component_boundaries.py`

## 3. orch: scopes, changed paths and the base gate

- [ ] 3.1 Changed paths for attempt gates (MODIFIED "Merge gates receive their scope and changed paths").
  - `app/gate.py` (and `adapters/gate.py` where the files are made): create the changed-paths file for attempt gates with the diff of `refs/heads/<ticket_base>` against the attempt worktree's `HEAD` (argv list, `*` on failure, no report directory); remove it in the same `finally` as merge gates. The gate command text, the ticket's gate command and `attempt_check_command` stay unchanged.
  - Files: `src/beads_orch/app/gate.py`, `src/beads_orch/adapters/gate.py`, `tests/integration/test_gate_files.py`.
  - Verify (integration): the scenario "Attempt gate" with a temporary git repo; the hostile-name and removal scenarios also for an attempt gate; existing merge-gate tests unchanged.
  - Gate: `python -m pytest -q tests/integration/test_gate_files.py tests/integration/test_gate_scope.py`

- [ ] 3.2 The standalone scope and its keys (REQ-748, REQ-751 keys and probe, MODIFIED acceptance-gate and run-journal requirements).
  - `core/merge.py`: `standalone` in `GATE_SCOPES`. `app/merge.py::_ticket_spec`: `standalone` for kind `TICKET_INTO_BASE` when the repo's `standalone_test_command` is a non-empty string, else `full`; mini change, resolution, change merge, bug batch and release unchanged.
  - `services/gate.py`: `plan` accepts `standalone` (rule stage `base`); `fingerprint` appends `"standalone"` for it. The command selection (in `app/gate.py` or where `test_cmd` lives now) takes `standalone_test_command` for scope `standalone` with the fallback chain of `full`.
  - `platform/journal.py`: `standalone` in `SCOPES`, `base` among the stages readers accept.
  - `platform/config.py`, `platform/confkeys.py`: `standalone_test_command` (string) and `base_gate_every` (integer ≥ 1, not bool) per repo, checked on load and reload with messages naming `[repos.<db>]` and the key. `app/doctor.py`: `standalone_test_command` in the gate probe fields.
  - Files: `src/beads_orch/core/merge.py`, `src/beads_orch/app/merge.py`, `src/beads_orch/services/gate.py`, `src/beads_orch/app/gate.py`, `src/beads_orch/platform/journal.py`, `src/beads_orch/platform/config.py`, `src/beads_orch/platform/confkeys.py`, `src/beads_orch/app/doctor.py`, unit tests next to the existing ones for each module.
  - Verify (unit): every scenario of REQ-748 and the "Wrong type" and "Probe" scenarios of REQ-751; the new scenarios of the MODIFIED acceptance-gate and run-journal requirements; `metrics` shows a `standalone` row. Existing scope, fingerprint and journal tests unchanged. Add temporary `EXEMPT` entries for the two keys in `tests/unit/test_mechanism_guide.py` naming `docs/reference/configuration.md` (project decision of 2026-11-12); task 3.3 removes them.
  - Gate: `python -m pytest -q tests/unit -k "merge or gate or journal or config or doctor or metrics or mechanism"`

- [ ] 3.3 The base gate and the feature (REQ-749, REQ-750, REQ-751 feature).
  - `app/basegate.py` (new): `count(state, db, tid)` after a standalone merge, `reset(state, db, commit)` after a full gate on the base tip (called from the change merge and release paths and by the base gate itself), `due(state, db, every)`, and the job of design Decisions 3 and 4: detached worktree at `refs/heads/<base>`, the one gate composition with scope `full`, admission like a merge gate, journal stage `base` and ticket `base:<db>`, worktree removed in `finally`, bug text with `gate_test_ids`, deduplication by an open `base-gate` issue, every exception logged and swallowed. State section `base_gate` (`count`, `since` up to 50 ids, `last`). `register_feature("gate-selection", ..., module=__name__)` with the two keys as tunes and the guide page; add the module to `hooks.BUILTIN_FEATURE_MODULES`.
  - `app/loop/` (the merge pass's caller) calls the base gate after the merge pass when due; `app/merge.py` calls `count` and `reset`.
  - `docs/guide/how/gate-selection.md` (new, under 4096 bytes, the five headings and a Features line), `docs/reference/labels.md` (`base-gate`), `docs/reference/configuration.md` (both keys); remove the temporary `EXEMPT` entries of task 3.2; a `KNOWN_SITES` entry in `tests/unit/test_docs_labels.py` keyed on the function that files the bug.
  - Files: `src/beads_orch/app/basegate.py`, `src/beads_orch/app/loop/merges.py` (or the module that runs the merge pass), `src/beads_orch/app/merge.py`, `src/beads_orch/platform/hooks.py`, `docs/guide/how/gate-selection.md`, `docs/reference/labels.md`, `docs/reference/configuration.md`, `tests/unit/test_mechanism_guide.py`, `tests/unit/test_docs_labels.py`, `tests/unit/test_basegate.py`, `tests/integration/test_basegate.py`.
  - Verify (unit): counter, reset, trigger, "Off without the standalone command", bug text, the hostile test name and "Feature listed". (integration): "Tenth standalone merge starts the base gate", "Base gate moves nothing" (branch refs and tags compared before and after), "Failure files a bug", "No second bug", "An exception in the base gate", with the fake `bd` and a temporary git repo.
  - Gate: `python -m pytest -q tests/unit/test_basegate.py tests/integration/test_basegate.py tests/unit/test_mechanism_guide.py tests/unit/test_docs_labels.py`

## 4. Docs

- [ ] 4.1 Guide, extension and architecture docs, templates, changelog.
  - `docs/extending.md` "Gate scopes": the scope `standalone`, `ORCH_GATE_CHANGED` for attempt gates, the base gate; `docs/guide/how/gate.md`: a link to the new page; `docs/architecture.md`: `app/basegate.py`, the state section `base_gate`, the journal stage `base`; `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: both keys commented out with one line each; `changelog.d/+gate-selection.added.md`.
  - Files: `docs/extending.md`, `docs/guide/how/gate.md`, `docs/architecture.md`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `changelog.d/+gate-selection.added.md`.
  - Verify (unit, integration): the docs-site, extending and template tests pass.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/integration/test_extending.py tests/unit -k "template or mechanism"`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate gate-selection --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate gate-selection --strict`

## Workflow follow-up

- After the release, add `--orch-affected` to both pytest calls of `attempt_test_command` in `[repos.beads-orch]` of `orch.toml`; run the unit tests that read `orch.toml` and `orch doctor` before merging the edit. Over the next 20 attempt gates, compare their median duration in `orch metrics` with the 20 before; revert the edit if it did not fall.
- Measure before switching standalone merges: over one week of journal lines, compute for standalone ticket merges into `develop` the median of the full gate and, by running the planned `standalone_test_command` (`integration_test_command` plus the docs stage) on 10 of those merged trees by hand, the median of the selected gate, and how often the selection was everything. Only if the selected median is lower, set `standalone_test_command` and leave `base_gate_every` at its default; run the `orch.toml` unit tests and `orch doctor` first.
- After the switch, check that the first standalone merge journals scope `standalone`, that the tenth starts a base gate with stage `base`, and that a failing base gate files exactly one P1 `base-gate` bug; watch for a base-gate bug whose failing test ran in none of the standalone gates of `since` and record each such miss in the bug.
- After a month, report in the candidate's change notes: full vs standalone gate median, gate hours a day, base-gate runs and failures, and misses found only by the base gate, change merge or release; if misses are frequent, propose lowering `base_gate_every` or unsetting `standalone_test_command`.
