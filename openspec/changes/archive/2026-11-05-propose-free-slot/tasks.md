# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-577 to REQ-580; the renamed requirement keeps REQ-368;
- ADR number ADR-0118.

This change builds on `work-limits` (ADR-0117). Plan it after `work-limits` has merged; where a task counts the changes in flight, it uses `slots.count` from that change.

Where the tests go:
- **Unit:** the propose check, `skipped_propose`, the start of a run for a free slot, the release skip, the config warnings and messages, and the texts of `orch pipeline` from stubbed state. All of these run in-process.
- **Integration:** `orch pipeline` and `orch doctor` through the fake `bd` with a configuration that sets `propose_early` and `release` after `propose`.
- **e2e:** one loop flow with the fake agent where the change merge's run skips `propose` at full slots and the next merge's run proposes. No lower tier shows the chain of merges, runs and plans across ticks.

No test may call a real model or a real `bd`. No existing test is weakened or removed. A test that asserts the start at `n = max_changes` with `propose_early`, the old texts `started early` or `early run <run> ended`, or the old messages `max_changes and propose_early need ...` is changed to the matching scenario of the modified requirement, because this change removes that behaviour. Requirement tests are named `test_req<n>_…`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0118-propose-free-slot.md` and the security index.
  - The ADR records:
    - design Decisions 1–8 with their rejected alternatives, the invariants, the risks and the migration;
    - the observations of the proposal's Why (batch `flaky-debt` chosen on 2026-11-04 at 02:10 UTC with 3 of 3 in flight, its plan waiting from 02:23 to 23:13, the chain of runs `6a1be73a2db1` and `ce32e176e50b`, and the user decision of 2026-11-05 at about 00:15 UTC);
    - that no saving is claimed;
    - the candidates `beads-orch-rfya` and `beads-orch-rz8u`, REQ-577 to REQ-580, the renamed REQ-368 and the modified requirements.
  - It amends ADR-0075 Decisions 1 (the worked example), 4 (early runs) and 6 (the keys and their check), and ADR-0111 Decisions 4 and 7 (the run after a park is a run for a free slot). Add an amendment note at the top of each amended decision that links ADR-0118.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0118` and the area `pipeline`.
  - `docs/security/security-requirements.md`: index lines for REQ-577 to REQ-580, as `change-pipeline: <requirement name>`, and the new name of REQ-368. No risk is added: the change adds no surface (design "Invariants").
  - Files: `docs/adr/0118-propose-free-slot.md`, `docs/adr/0075-parallel-changes.md`, `docs/adr/0111-expedite-ranking.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Configuration

- [ ] 2.1 Accept and ignore `propose_early`, and change the messages of REQ-369 (REQ-578, modified REQ-369, design Decision 5).
  - `config.PIPELINE_DEFAULTS` drops `propose_early`. `_check_pipeline_table` keeps it in `known`, ignores its value of any type, leaves it out of the merged table, and warns once per process through `_warn_stderr` with `config.removed_propose_early_text(db)`.
  - The rule of REQ-369 reads only `max_changes`, with the messages `max_changes needs a plan step` and `max_changes needs integration_branches = true in [repos.<db>]`.
  - `confkeys`: a `Key` for `repos.*.pipeline.propose_early` with the help text `Removed; ignored with a warning (ADR-0118).` and `since="0.45.0"`.
  - Files: `src/beads_orch/config.py`, `src/beads_orch/confkeys.py`, `tests/unit/test_config_pipeline.py`.
  - Verify (unit): every scenario of REQ-578 (the load part) as `test_req578_…`; the scenarios of REQ-369 as the existing `test_req369_…` tests with the new messages.
  - Gate: `python -m pytest -q tests/unit/test_config_pipeline.py tests/unit/test_doctor_config_coverage.py`

- [ ] 2.2 Warn about `release` after `propose` (REQ-579, design Decision 6).
  - `_check_pipeline_table` (change pipeline only, not the release table) warns once per process with `config.release_after_propose_text(db)` when `release` comes after `propose` in `steps`. The deprecation warning of REQ-519 stays as it is.
  - Files: `src/beads_orch/config.py`, `tests/unit/test_config_pipeline.py`.
  - Verify (unit): the load part of every scenario of REQ-579 as `test_req579_…`. The existing `test_req519_…` tests and `tests/unit/test_config_release.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_config_pipeline.py tests/unit/test_config_release.py`

## 3. Pipeline

- [ ] 3.1 `propose` runs only into a free slot (REQ-577, design Decisions 1 and 2).
  - Before the `propose` step of a run with `change` or `early` set, `pipeline` prunes `in_flight` (reading tickets) and counts with `slots.count`. At or over `max_changes`, and when `next_choice` names no batch or parked proposal with an expedited candidate, it moves `index` past `plan`, logs `run <run> skips propose: <n> of <max> changes in flight (<names>)` and sets `skipped_propose`. A run that reaches `propose` clears it.
  - `_entry` loads `skipped_propose` only as a boolean (anything else reads as `false`); `_default` has `false`.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_pipeline_state.py`.
  - Verify (unit, stubbed state and `bd`): every scenario of REQ-577 as `test_req577_…`; the field's load in `tests/unit/test_pipeline_state.py`.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_parallel.py tests/unit/test_pipeline_state.py`

- [ ] 3.2 A run for a free slot replaces the early run (renamed REQ-368, modified REQ-554 and REQ-555, design Decisions 3, 4 and 7).
  - `_early_start` starts a run when `n < max_changes` and either `n ≥ 1` or `skipped_propose`; the `propose_early` branch goes. `_begin(..., early=True)` logs and notifies `run <run> started for a free change slot: <n> of <max> changes in flight`. `_start_condition` logs `run <run> for a free slot ended: change <name> finished first`. `_park_for_expedited` keeps beginning its run with `early=True`.
  - The state field `early` keeps its name and meaning in `_entry`, `_plan` and `_park_for_expedited`.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_pipeline_batch.py`.
  - Verify (unit, stubbed state and `bd`): every scenario of the renamed REQ-368 as the existing `test_req368_…` tests (changed to the new texts and to "Propose early with one slot" as modified) plus "Slot freed without a change merge"; the scenarios of REQ-554 and REQ-555 as the existing `test_req554_…`/`test_req555_…` tests with the new texts.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_parallel.py tests/unit/test_pipeline_batch.py tests/unit/test_pipeline_state.py`

- [ ] 3.3 A run without a change merge skips `release` (REQ-580, design Decision 6).
  - When a run with `change` unset reaches `release`, the step is done with the message `skipped: no change merge in this run` and the log line `run <run> skips release: no change merge in this run`. No version is computed, no release branch, merge, merge-back or tag is made.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_parallel.py`.
  - Verify (unit, stubbed git and state): both scenarios of REQ-580 as `test_req580_…`. The existing release tests of the change pipeline (integration, temporary git repos) pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_parallel.py tests/integration/test_pipeline_release.py`

## 4. Status and doctor

- [ ] 4.1 `orch pipeline` and `orch doctor` texts (modified "orch pipeline shows and controls the pipeline", REQ-578 and REQ-579 doctor parts, design Decisions 4, 5 and 6).
  - `cli._pl_table` shows `run <run> for a free slot, started <time>`; `cli._pl_json` keeps `"early"`.
  - The feature check of `change-pipeline` (`pipeline._pipeline_check`) adds `removed_propose_early_text(db)` for every pipeline table that sets the key and `release_after_propose_text(db)` for every change pipeline with `release` after `propose`. The raw table is read from the loaded config, not from ticket or agent text.
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_parallel.py`, `tests/integration/test_pipeline_cli.py`.
  - Verify: the scenario "Early run and changes in flight" as the existing test with the new text (unit, from stubbed state); `orch doctor` with a configuration that sets `propose_early = true` and lists `release` after `propose` shows both warnings, through the fake `bd` (integration, `test_req578_…` and `test_req579_…`).
  - Gate: `python -m pytest -q tests/unit/test_pipeline_parallel.py tests/integration/test_pipeline_cli.py`

## 5. Flow, docs and configuration

- [ ] 5.1 The loop flow of a skipped `propose` (REQ-577, renamed REQ-368).
  - In `tests/e2e/test_pipeline_parallel.py`, change the flows that set `propose_early = true` to the new behaviour, and add one flow with the fake agent and the fake `bd`: `max_changes = 2`, changes `y` and `z` in flight, and a mini change opened over the limit. When `y` merges, its run skips `propose` (2 of 2 in flight) and no proposal ticket is created. When the mini change ends, a run for a free slot proposes from the newest ranking.
  - Files: `tests/e2e/test_pipeline_parallel.py`.
  - Verify (e2e): the flows pass. The other e2e flows of the pipeline pass unchanged.
  - Gate: `python -m pytest -q tests/e2e/test_pipeline_parallel.py tests/e2e/test_dispatch_refusal_flow.py`

- [ ] 5.2 Update the docs, the feature registration, the changelog and this repo's `orch.toml`.
  - `docs/extending.md`: the pipeline keys table (`propose_early` removed and ignored), the error table (new messages, the two warnings), "Early runs" rewritten as "Runs for a free slot" with the propose check, and a migration note: remove `propose_early`; move `release` before `propose` or to `[repos.<db>.release]`.
  - `docs/architecture.md`: the state row (`early` now marks a run for a free slot, `skipped_propose`), the "Start" and "Yield" paragraphs.
  - `docs/guide/how/change-pipeline.md`: when `propose` runs, runs for a free slot, the new log lines; drop `propose_early` from the knobs.
  - Feature registration: `change-pipeline` keeps its keys and docs; no new feature, because no new mechanism or key is added.
  - Regenerate `docs/reference/configuration.md` for the changed `confkeys` entry.
  - `orch.toml` of this repo: remove `propose_early = false` from `[repos.beads-orch.pipeline]` and shorten its comment to the rule of REQ-577. The installed orch already treats a missing key as `false`.
  - Fragments: `changelog.d/+beads-orch-rfya.removed.md` (`propose_early` removed and ignored with a warning; refused in a later release), `changelog.d/+beads-orch-rfya.changed.md` (`propose` only into a free slot, the new log and status texts, the REQ-369 messages) and `changelog.d/+beads-orch-rz8u.changed.md` (`release` after `propose` warns and is skipped in runs without a change merge).
  - Files: `docs/extending.md`, `docs/architecture.md`, `docs/guide/how/change-pipeline.md`, `docs/reference/configuration.md`, `orch.toml`, `changelog.d/+beads-orch-rfya.removed.md`, `changelog.d/+beads-orch-rfya.changed.md`, `changelog.d/+beads-orch-rz8u.changed.md`.
  - Verify (unit): the docs-site, docs-reference, docs-labels and feature-registry tests pass, `orch.toml` loads without the `propose_early` warning, and `towncrier build --draft --version 0.0.0` lists the three fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/unit/test_docs_labels.py tests/unit/test_feature_registry.py tests/unit/test_feature_registry_fields.py && towncrier build --draft --version 0.0.0`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - If `work-limits` is not archived yet, rebase the MODIFIED blocks of "orch pipeline shows and controls the pipeline" and REQ-554 on the then current main spec (design Decision 8).
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate propose-free-slot --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate propose-free-slot --strict`

## Workflow follow-up

- After the release, check on three days with `orch pipeline --json` and the log that no `plan` step of beads-orch waits for a change slot without a bug batch or mini change having taken it, and count the `skips propose` lines.
- Over the first two weeks, measure from the log how long a change slot stays free between a change merge and the next proposal ticket, and report the numbers.
- After the release, file a candidate (through `orch backlog`, not by hand) to refuse `propose_early` as an unknown key and `release` after `propose` at load in the next release.
