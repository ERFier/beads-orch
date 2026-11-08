# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command.

Reserved ids:
- ADR-0151 (from `orch-agent ids ADR- --count 1`).
- No new REQ, SREQ or `R-` id. REQ-578, REQ-579 and REQ-580 keep their ids (design Decision 5).

Where the tests go:
- **Unit:** `tests/unit/test_config_pipeline.py` (load errors), `tests/unit/test_pipeline_parallel.py` (doctor check, stored runs), `tests/unit/test_confkeys_defaults.py` (catalog). All run in-process, with no process start.
- **Integration:** `tests/integration/test_pipeline_cli.py`. A real `orch` start exits 2.
- **E2e:** none new. `tests/e2e/test_pipeline_parallel.py::test_req580_free_slot_run_does_not_release` moves to the unit tier (design Decision 4).

No test may call a real model or a real `bd`. No assertion is weakened. Tests of the removed warnings are replaced by tests of the refusals with the same `test_req578_…` / `test_req579_…` names.

Task order:
- 2.1 depends on 1.1.
- 3.1 depends on 1.1.
- 4.1 depends on 2.1.
- 5.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write ADR-0151 and the REQ index rows.
  - New `docs/adr/0151-refuse-propose-early.md`, in the header form of `docs/adr/0150-coverage-blob-read.md`. Title: "`propose_early` and `release` after `propose` are refused at load". Header fields:
    - status Accepted, the date of the work;
    - candidates `beads-orch-m7tsi` and `beads-orch-4c8p`, both with coverage full;
    - spec `openspec/changes/config-keys`;
    - capability `change-pipeline`: RENAMED and MODIFIED REQ-578 and REQ-579, MODIFIED REQ-580;
    - amends [ADR-0118](0118-propose-free-slot.md) Decisions 5 and 6;
    - builds on ADR-0103 and ADR-0004.
  - Content: the Context, the seven design Decisions with their rejected alternatives, the Invariants, and Consequences with "Breaking" and "Workspace migration". The migration: delete `propose_early`, and move `release` before `propose` or to `[repos.<db>.release]` with `trigger-release`.
  - In `docs/adr/0118-propose-free-slot.md`, add one line under Decisions 5 and 6: "Amended by ADR-0151: refused at load since <version of the release>." Leave the rest as history.
  - In `docs/security/security-requirements.md`:
    - Rename the index rows of REQ-578 to "propose_early is refused" and of REQ-579 to "release after propose in the change pipeline is refused". The REQ-580 row stays.
    - Add one mapping paragraph after the propose-free-slot one, in the same form. It names the changed tests, the moved e2e test, and "no new surface; the change only narrows which configurations load".
  - Files: `docs/adr/0151-refuse-propose-early.md`, `docs/adr/0118-propose-free-slot.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the docs-site, ADR-index and requirement-index checks pass.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_req_index.py`

## 2. Refuse the old configurations

- [ ] 2.1 Refuse `propose_early` and `release` after `propose` at load (design Decisions 1 to 3, REQ-578, REQ-579).
  - `config._check_pipeline_table`:
    - Before the unknown-key loop, `"propose_early" in table` raises `ConfigError(f"{where} propose_early was removed in 0.53.0; delete it (ADR-0118)")`. `where` is `orch.toml: [repos.<db>.pipeline]`.
    - Drop `propose_early` from `known`, from the warning and from the `merged.pop`.
    - Right after `_check_step_order`, `release_after_propose(steps)` raises `ConfigError(f"{where} steps: release after propose is not allowed; move it before propose or to [repos.{db}.release] (ADR-0118)")`.
  - Remove `removed_propose_early_text`, `_PROPOSE_EARLY_WARNED`, `release_after_propose_text` and `_RELEASE_AFTER_PROPOSE_WARNED`. Keep `release_after_propose`. Remove both warnings from `pipeline._pipeline_check`. Leave `pipeline._release` and its skip unchanged (REQ-580).
  - `confkeys`: remove `Key("repos.*.pipeline.propose_early", ...)`.
  - Unit tests in `tests/unit/test_config_pipeline.py`. Rewrite these tests to the new requirement text and keep their names:
    - `test_req578_old_configuration` and `test_req578_any_value`: `ConfigError` with the exact message, for `true` and for `"yes"`.
    - `test_req578_without_the_key`: loads, and stderr has no `propose_early`.
    - `test_req579_release_after_plan`: `ConfigError` with the exact message.
    - `test_req579_release_before_propose`: loads with only the REQ-519 deprecation warning.
  - Replace `test_req578_counts_for_no_rule` with `test_req578_refused_without_a_propose_step`: `steps = ["close-candidates"]` with `propose_early = true` is refused.
  - Remove `test_req579_warns_once` and the `fresh_warnings` and `fresh_release_after_propose` fixtures. They test the once-per-process warning, which no longer exists. Say so in the PR.
  - Update the other uses of `propose_early` in that file: the line 130 `known` message, which drops the key, and the load at line 181. Also update the parameter row "Propose early with one slot" in `tests/unit/test_pipeline_parallel.py` (line 218). Drop that row if the other rows already cover its case, and keep it without the key otherwise.
  - Replace `test_req578_pipeline_check_warns_with_and_without_a_rank_role` in `tests/unit/test_pipeline_parallel.py` with `test_req578_pipeline_check_never_names_propose_early`, parametrized over `ranked` as before: `_pipeline_check` with `propose_early` in `raw` returns no line naming it.
  - Integration, `tests/integration/test_pipeline_cli.py`: replace `test_req578_doctor_warns` and `test_req579_doctor_warns` with one test, `test_req578_req579_refused_at_start`. It is parametrized over `extra = "propose_early = true\n"` with `STEPS`, and over `AFTER_STEPS`. `orch doctor` exits non-zero, or reports the load error the way it reports any `ConfigError`, and the output has the exact message. A third case, `STEPS` without the key, loads and names neither. Before you write the assertion, check how `orch doctor` reports a `ConfigError` today (`doctor.py`), and assert that form.
  - Add a `removed` fragment and a `changed` fragment to `changelog.d/`:
    - `+<this ticket>.removed.md`: "`[repos.<db>.pipeline] propose_early` is refused at load; delete it from `orch.toml` (ADR-0151)."
    - `+<this ticket>.changed.md`: "A `release` step after `propose` in `[repos.<db>.pipeline] steps` is refused at load; move it before `propose` or to `[repos.<db>.release]` (ADR-0151)."
  - Docs:
    - `docs/extending.md`: the migration paragraph near line 1064, the keys-table row of `propose_early` (remove it), the unknown-key error row (drop the key), and the two warning rows near line 1108. These become two error rows with the new messages.
    - `docs/guide/how/change-pipeline.md`: replace "`propose_early` is removed and ignored with a warning." with "`propose_early` and a `release` after `propose` are refused at load." The page is 4087 bytes, so keep it within the 4096-byte guard by the decision of 2026-11-08 (`beads-orch-oscal`).
    - Feature registrations stay.
  - Files: `src/beads_orch/config.py`, `src/beads_orch/confkeys.py`, `src/beads_orch/pipeline.py`, `tests/unit/test_config_pipeline.py`, `tests/unit/test_pipeline_parallel.py`, `tests/integration/test_pipeline_cli.py`, `docs/extending.md`, `docs/guide/how/change-pipeline.md`, `changelog.d/`.
  - Verify (unit, integration): the rewritten tests pass. `grep -rn "propose_early" src/beads_orch` matches only the refusal in `config.py`. The mechanism-guide, docs-reference and config-show tests pass.
  - Gate: `python -m pytest -q tests/unit/test_config_pipeline.py tests/unit/test_pipeline_parallel.py tests/integration/test_pipeline_cli.py tests/unit/test_mechanism_guide.py tests/unit/test_docs_reference.py tests/unit/test_req_config_show.py tests/unit/test_doctor_config_coverage.py`

## 3. Gate hang keys

- [ ] 3.1 Give `general.gate_hang_idle_s` and `general.gate_hang_factor` their release (design Decision 6, candidate `beads-orch-4c8p`).
  - In `src/beads_orch/confkeys.py`, set `since="0.51.0"` on both `Key` entries. Leave the `acceptance-gate` feature and `docs/guide/how/gate.md` as they are.
  - Unit test in `tests/unit/test_confkeys_defaults.py`: `test_gate_hang_keys_are_released_and_tune_acceptance_gate`. It asserts three things: both catalog keys have `since == "0.51.0"`, both are in the `tunes` of the built-in feature `acceptance-gate`, and `docs/guide/how/gate.md` names both.
  - Files: `src/beads_orch/confkeys.py`, `tests/unit/test_confkeys_defaults.py`.
  - Verify (unit): the new test and `tests/unit/test_mechanism_guide.py::test_req495_real_tree` pass. `grep 'since=""' src/beads_orch/confkeys.py` matches nothing.
  - Gate: `python -m pytest -q tests/unit/test_confkeys_defaults.py tests/unit/test_mechanism_guide.py tests/unit/test_docs_reference.py`

## 4. Stored runs

- [ ] 4.1 Move the REQ-580 end-to-end case to the unit tier (design Decisions 3 and 4, REQ-580 scenario "Run for a free slot").
  - Remove `tests/e2e/test_pipeline_parallel.py::test_req580_free_slot_run_does_not_release`. Its `orch.toml` no longer loads.
  - Add `test_req580_stored_run_keeps_its_steps` to `tests/unit/test_pipeline_parallel.py`. Use the existing `env` fixture and the `_no_git` stub. The run record is a run for a free slot without `change`, with stored `steps = ["close-candidates", "propose", "plan", "release"]` and `index` at `release`, while `C.pipelines["sys"]["steps"]` is `["close-candidates", "release", "propose", "plan"]`. Advance the run through the normal step dispatch, not by calling `_release` directly. Assert three things: the log has `pipeline sys: run <run> skips release: no change merge in this run`, `_no_git` saw no release call, and the step that ran was the stored `release`.
  - Keep the three existing `test_req580_*` unit tests.
  - Files: `tests/e2e/test_pipeline_parallel.py`, `tests/unit/test_pipeline_parallel.py`.
  - Verify (unit, e2e): the new unit test passes. `tests/e2e/test_pipeline_parallel.py` passes without the removed test.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_parallel.py tests/e2e/test_pipeline_parallel.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate config-keys --strict`.
  - Check that `towncrier build --draft --version 0.0.0` lists both fragments.
  - Files: none.
  - Verify (unit, integration, e2e): the full suite passes, and validation reports the change as valid.
  - Gate: `ruff check . && ruff format --check . && mypy && pytest && openspec validate config-keys --strict`

## 6. Workflow follow-up

- [ ] 6.1 After the release, check that this workspace's `orch.toml` still loads (`orch doctor` shows no load error) and that the released `orch config show` lists no `propose_early`. No `orch.toml` change.
