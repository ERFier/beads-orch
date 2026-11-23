# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-763 to REQ-772; MODIFIED requirements keep their names and ids (REQ-499, REQ-501, REQ-502, REQ-545, REQ-558, REQ-575, REQ-577, REQ-578, REQ-507, REQ-716); REMOVED: REQ-552, REQ-554 (their ids are not reused);
- ADR number ADR-0187; no new risk id.

Where the tests go:
- **Unit:** the intake rule, the bug-row, batch, fold and placement rules, `candidates.due` and the freed-slot entries, the config refusal, the slot count with the reserved slot, the WIP order, the flaky-debt labels, the prompt texts (pure functions, prepared state, no process).
- **Integration:** the CLI (`orch expedite --release`, `orch queue --all`, `orch candidates accept bugs:<name>`) with the fake `bd`; the dispatcher filter with the fake `bd`.
- **E2E:** only the loop flows no lower tier shows: a bug filed by hand going through ranking, propose, plan and merge in a slot; one ranking per merge; the expedited run beside a waiting run. Extend `tests/e2e/test_pipeline_parallel.py`, `tests/e2e/test_bug_batches.py` or `tests/e2e/test_pipeline_propose.py` where they already build the setting; a new e2e module only if none fits.

No test may call a real model or a real `bd`. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data. Tests of REQ-552 and REQ-554 become tests of the rules that replace them (the requirement is removed); no other existing test is weakened or removed, and a MODIFIED requirement keeps a test per kept scenario.

Task 2.1 comes first among the code tasks; 2.2, 3.1, 4.1, 6.1 and 7.1 depend on it. Task 3.2 depends on 3.1. Task 5.1 depends on 4.1. Task 5.2 depends on 3.2 and 5.1. Task 5.3 depends on 6.1. Task 8.1 depends on every task of sections 2 to 7. Task 9.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0187-single-intake.md` and the requirement index.
  - The ADR records design Decisions 1–9 with their rejected alternatives, the invariants (ADR-0026's one run per repo narrowed to one normal plus one expedited run that ends after `plan`; no push, `merge_into`, hooks untouched), the risks and the migration; the facts of the proposal's Why; the human decisions of 2026-11-22 (candidate `beads-orch-qxhds`); REQ-763 to REQ-772, the MODIFIED and REMOVED requirements; that no time saving is claimed; the downgrade note for the run kind `expedited`.
  - Header: "Amends: ADR-0025 D3, D9, D10; ADR-0097 D4, D7, D8, D9; ADR-0105 (exclusion in `candidates.due`); ADR-0111 D1, D2, D4, D5; ADR-0117 D6, D7; ADR-0118 D3; ADR-0021 D4; ADR-0026 (one run per repo)". Add a dated amendment note to each amended ADR naming ADR-0187 and the decisions; regenerate `docs/adr/index.md` with `python scripts/adr_index.py`.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0187` and the areas `pipeline`, `ranking`, `dispatch`.
  - `docs/security/requirements/README.md`: index lines for REQ-763 to REQ-772 (class `spec`, capability: requirement name), in id order after REQ-762 or the last row present; REQ-552 and REQ-554 rows marked removed as the index does for removed requirements.
  - Files: `docs/adr/0187-single-intake.md`, `docs/adr/0025-candidate-ranking.md`, `docs/adr/0097-bug-batches.md`, `docs/adr/0105-replanned-mini-change.md`, `docs/adr/0111-expedite-ranking.md`, `docs/adr/0117-work-limits.md`, `docs/adr/0118-propose-free-slot.md`, `docs/adr/0021-dispatch-order-wip-limit-and-expedite.md`, `docs/adr/0026-change-pipeline.md`, `docs/adr/index.md`, `docs/security/requirements/README.md`.
  - Verify (unit): the requirement-index, ADR-index and docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_adr_index.py tests/unit/test_docs_site.py`

## 2. Single intake

- [ ] 2.1 The single-intake rule and its feature (REQ-763).
  - `src/beads_orch/app/intake.py` (new): `single(cfg, db) -> bool` per design Decision 1 (steps list `propose` and `plan`, `[candidates] autonomy` is 3); register the feature `single-intake` (`keys=()`, `applies` = any repo has single intake, docs `docs/guide/how/single-intake.md`, summary naming the rule).
  - `docs/guide/how/single-intake.md` (new, mechanism-guide form, at most 4 096 bytes): what enters how (candidates, bugs, debt), what still starts directly, the freed-slot ranking, the expedite lane, the `intake` queue reason; links ADR-0187 and the `single-intake` spec.
  - `tests/unit/test_intake.py` (new): `test_req763_…` for every scenario, the reload one with two loaded configurations.
  - Files: `src/beads_orch/app/intake.py`, `docs/guide/how/single-intake.md`, `tests/unit/test_intake.py`, `tests/unit/test_mechanism_guide.py` (only if its exemptions need the new page; no exemption added for the feature).
  - Verify (unit): the scenarios of REQ-763; the mechanism-guide check passes with the new feature and page.
  - Gate: `python -m pytest -q tests/unit/test_intake.py tests/unit/test_mechanism_guide.py`

- [ ] 2.2 The dispatcher holds top-level work tickets (REQ-764, MODIFIED "orch queue shows why tickets wait").
  - `src/beads_orch/app/loop/order.py::dispatchable`: after the hold-label check, filter per design Decision 2 with the skipped reason `intake` and the detail `single intake: enters as a candidate or bug`; a ticket with a `runs` entry, a branch or an attempt record passes.
  - `src/beads_orch/app/cli/` (`orch queue`): the reason in its place of the order and the `--json` code `intake`.
  - Tests: unit `test_req764_…` for the filter on prepared rows and state (all five scenarios); integration in `tests/integration/test_queue_cli.py` for the new queue scenario.
  - Files: `src/beads_orch/app/loop/order.py`, `src/beads_orch/app/cli/status.py` or the module that renders `orch queue`, `tests/unit/test_dispatch_intake.py` (new), `tests/integration/test_queue_cli.py`.
  - Verify (unit, integration): every scenario of REQ-764 and the added queue scenario; the existing queue scenarios unchanged.
  - Gate: `python -m pytest -q tests/unit/test_dispatch_intake.py tests/integration/test_queue_cli.py tests/unit/test_dispatch_refusal.py`

## 3. Bugs in the ranking

- [ ] 3.1 Bug rows, folds and bug batches without a role (MODIFIED REQ-499, REQ-501, REQ-545; REQ-765).
  - `src/beads_orch/app/candidates.py::is_bug_row` and `core/candidates.py` validation: per design Decision 3, the db's single intake decides; `validate_bugs` accepts roleless bugs and 1 to 10 per batch there; single-bug batches `bug-<n>` from the position in the bug input; `design-sized` verdicts dropped with one log line there.
  - `src/beads_orch/prompts/ranker-bugs.md` (bundled prompt; first line unchanged): a bug batch may hold one bug, folds and batches may take bugs without a role, every bug row should land in a fold or batch.
  - Tests: unit `test_req765_…` and the new scenarios of the MODIFIED requirements in `tests/unit/test_candidates_input.py` and the bug-step validation tests; every kept scenario keeps its test (the role cases run with a repo without single intake).
  - Files: `src/beads_orch/app/candidates.py`, `src/beads_orch/core/candidates.py`, the bundled `ranker-bugs.md`, `tests/unit/test_candidates_input.py`, `tests/unit/test_candidate_ranking.py`, `tests/unit/test_prompts.py` (only for the prompt text).
  - Verify (unit): every scenario of REQ-765 and of the three MODIFIED requirements; the fake agent still recognises the bug-step prompt.
  - Gate: `python -m pytest -q tests/unit/test_candidates_input.py tests/unit/test_candidate_ranking.py tests/unit/test_prompts.py tests/unit/test_fake_agent.py`

- [ ] 3.2 Bug batches placed and never applied in single-intake repos (REQ-766, MODIFIED REQ-502).
  - `src/beads_orch/app/candidates.py` (`combine`/`store`): the placement of design Decision 4 after the human order; at autonomy 2 and 3 no bug batch of a single-intake repo is applied; `orch candidates accept bugs:<name>` for such a batch changes nothing and prints `bugs:<name> is proposed by the change pipeline`.
  - Tests: unit `test_req766_…` (order, pinned first, nothing applied); integration in `tests/integration/test_candidates_apply.py` for the accept scenario and the kept level scenarios.
  - Files: `src/beads_orch/app/candidates.py`, `src/beads_orch/app/cli/candidates.py`, `tests/unit/test_candidate_ranking.py`, `tests/integration/test_candidates_apply.py`.
  - Verify (unit, integration): every scenario of REQ-766 and MODIFIED REQ-502.
  - Gate: `python -m pytest -q tests/unit/test_candidate_ranking.py tests/integration/test_candidates_apply.py`

## 4. Ranking triggers

- [ ] 4.1 One ranking per freed slot; `every_h` refused; no ranking on expedite or pin (REQ-767, REQ-770, MODIFIED "Triggers", REMOVED REQ-552).
  - `src/beads_orch/app/candidates.py::due` and `src/beads_orch/app/loop/housekeeping.py::_rank_triggers`: per design Decision 6, `candidates.freed` entries (unit left the in-flight set, start of `orch run`, unfilled slot with new input; at most 50) and one ticket per entry; no ADR-0105 exclusion and no `on_change_merged` for single-intake repos; remove `_unranked`, `candidates.unranked`, the `asked` handling and the ranking notes of `orch expedite` and `orch candidates pin` (older `asked` state loads and is ignored).
  - `src/beads_orch/platform/config.py`: the `every_h` refusal with the exact error of REQ-770; drop it from `CANDIDATES_DEFAULTS` and the configuration catalog; `bd_gc.every_h` untouched.
  - `src/beads_orch/store/ranking.py`: `freed` with tolerant loading.
  - Tests: unit `test_req767_…`, `test_req770_…` and the MODIFIED "Triggers" scenarios in `tests/unit/test_candidates_due.py`, `tests/unit/test_candidates_triggers.py`, `tests/unit/test_config_candidates.py`; the REQ-552 tests in `tests/unit/test_candidates_triggers.py`, `tests/unit/test_candidates_request.py`, `tests/unit/test_candidates_state.py`, `tests/integration/test_expedite.py`, `tests/integration/test_candidates_cli.py` become tests of "no ranking on pin, expedite or time" and of `asked` being ignored.
  - Files: `src/beads_orch/app/candidates.py`, `src/beads_orch/app/loop/housekeeping.py`, `src/beads_orch/platform/config.py`, `src/beads_orch/store/ranking.py`, `src/beads_orch/app/cli/candidates.py`, `src/beads_orch/app/cli/control.py` (expedite output), the tests named above.
  - Verify (unit, integration): every scenario of REQ-767, REQ-770 and MODIFIED "Triggers"; no test of the repo still asserts a ranking on expedite or pin.
  - Gate: `python -m pytest -q tests/unit/test_candidates_due.py tests/unit/test_candidates_triggers.py tests/unit/test_candidates_request.py tests/unit/test_candidates_state.py tests/unit/test_config_candidates.py tests/integration/test_expedite.py tests/integration/test_candidates_cli.py`

## 5. Pipeline

- [ ] 5.1 `propose` takes only a fresh ranking (REQ-768, MODIFIED "orch starts a run for a free change slot", "Which batch comes next", "Parallel changes need integration branches and a plan step").
  - `src/beads_orch/app/candidates.py` (store): set `candidates.fresh[db]` per design Decision 6; `src/beads_orch/app/pipeline/propose.py::_propose`/`_chosen_batch`: the wait `waiting for a fresh ranking` and the use of `fresh[db]` in single-intake repos, `ranked_at` on the run; `src/beads_orch/app/pipeline/run.py`: a run for a free slot in a single-intake repo starts only while `fresh[db]` is set; `src/beads_orch/store/runs.py`: `ranked_at` (optional, tolerant).
  - `orch pipeline` shows `fresh ranking: <at>` or `waiting for a fresh ranking`.
  - Tests: unit `test_req768_…` and the new scenarios of the MODIFIED requirements in `tests/unit/test_pipeline_parallel.py` and `tests/unit/test_pipeline_batch.py`; the kept scenarios keep their tests ("Propose early with one slot" without `propose_early`).
  - Files: `src/beads_orch/app/candidates.py`, `src/beads_orch/app/pipeline/propose.py`, `src/beads_orch/app/pipeline/run.py`, `src/beads_orch/store/runs.py`, `src/beads_orch/store/ranking.py`, `src/beads_orch/app/cli/pipeline.py`, `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_pipeline_batch.py`, `tests/unit/test_pipeline_state.py`.
  - Verify (unit): every scenario of REQ-768 and of the three MODIFIED requirements.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_parallel.py tests/unit/test_pipeline_batch.py tests/unit/test_pipeline_state.py tests/unit/test_pipeline_cli.py`

- [ ] 5.2 Bug batches proposed and planned as changes (MODIFIED "Bugs of a change batch go with its proposal").
  - `src/beads_orch/app/pipeline/propose.py`: `candidate_doc` and `_create_proposal` for a `bugs:<name>` batch (`candidates: []`, the bug rows); `_plan_bugs` leaves a roleless bug in place with a log line; `close-candidates` closes a bug of the batch whose `Coverage:` line says `full`, as for candidates.
  - `src/beads_orch/prompts/proposer.md` (first line unchanged): a batch without candidates writes `Candidates: none`; a bug with a role gets no task (orch moves it), a bug without a role gets a task and a `Coverage:` line.
  - Tests: unit for the doc, the proposal and the roleless case in `tests/unit/test_pipeline_proposal.py` and `tests/unit/test_pipeline_candidates.py`; the prompt rule in `tests/unit/test_prompts.py`; the fake agent's proposer still recognised.
  - Files: `src/beads_orch/app/pipeline/propose.py`, the bundled `proposer.md`, `tests/unit/test_pipeline_proposal.py`, `tests/unit/test_pipeline_candidates.py`, `tests/unit/test_prompts.py`, `tests/fakes/` (only if the fake proposer must write `Candidates: none`).
  - Verify (unit): every scenario of the MODIFIED requirement.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_proposal.py tests/unit/test_pipeline_candidates.py tests/unit/test_prompts.py tests/unit/test_fake_agent.py`

- [ ] 5.3 The expedited run (REQ-769, REMOVED REQ-554).
  - `src/beads_orch/app/pipeline/run.py` and `propose.py`: per design Decision 5, the run kind `expedited` started at the next pass after `orch expedite` on an open candidate or bug of a single-intake repo, beside an active run, at most one per repo; its batch (stored batch or `expedite-<n>`); it runs the configured steps from `propose` through `plan` and ends; remove `_park_for_expedited` and the yield (parked proposals of older state still resume, REQ-555); `store/runs.py`: the kind, tolerant loading.
  - `orch pipeline`: `expedited run <run> for <id>: <step>`.
  - Tests: unit `test_req769_…` for start, batch choice, scope and the second-unit wait; the REQ-554 tests in `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_pipeline_state.py` and `tests/e2e/test_pipeline_parallel.py` become tests that a waiting plan keeps its run while the expedited run proceeds; e2e: one flow in `tests/e2e/test_pipeline_parallel.py` where an expedited bug runs beside a run waiting at `approve-proposal`.
  - Files: `src/beads_orch/app/pipeline/run.py`, `src/beads_orch/app/pipeline/propose.py`, `src/beads_orch/store/runs.py`, `src/beads_orch/app/cli/pipeline.py`, `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_pipeline_state.py`, `tests/e2e/test_pipeline_parallel.py`.
  - Verify (unit, e2e): every scenario of REQ-769; no test asserts a park for an expedited batch.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_parallel.py tests/unit/test_pipeline_state.py tests/e2e/test_pipeline_parallel.py`

## 6. Slots, WIP and the release flag

- [ ] 6.1 The reserved slot, expedited work under the WIP limit, and the gate queue (MODIFIED REQ-575, "Limit on unfinished work", "Expedited tickets go first"; REQ-771).
  - `src/beads_orch/app/admission.py`: the reserved slot per design Decision 5 (free slot, else reserved, else wait first in line), the waiting line `<n> of <max>+1` while an expedited unit holds it; the WIP rule (an expedited stage-4 ticket waits for the WIP count, first when it allows a start); `src/beads_orch/app/dispatch.py`/`loop/order.py`: the order; `src/beads_orch/app/pool.py`: the gate queue puts expedited tickets first, no preemption.
  - Tests: unit `test_req771_…` (replan inside a change and inside a bug-batch record keep the count; top-level replan in a repo without single intake opens a mini change) in `tests/unit/test_app_admission.py` or the replan unit tests; the MODIFIED scenarios in `tests/unit/test_app_admission.py`, `tests/unit/test_dispatch_hold.py` and the dispatch-order unit tests; the gate-queue scenario as a unit test of `pool`.
  - Files: `src/beads_orch/app/admission.py`, `src/beads_orch/app/dispatch.py`, `src/beads_orch/app/loop/order.py`, `src/beads_orch/app/pool.py`, `tests/unit/test_app_admission.py`, `tests/unit/test_dispatch_hold.py`, `tests/unit/test_admission.py`.
  - Verify (unit): every scenario of REQ-771 and of the three MODIFIED requirements; the existing REQ-548 and REQ-576 tests unchanged.
  - Gate: `python -m pytest -q tests/unit/test_app_admission.py tests/unit/test_admission.py tests/unit/test_dispatch_hold.py tests/integration/test_req_expedite.py tests/integration/test_replan_mini_change.py`

- [ ] 6.2 `orch expedite --release` (REQ-772).
  - `src/beads_orch/app/cli/parser.py` and the expedite command: the option, the shared checks of `orch release after` (REQ-514) before the mark, refusal with `--change`, both lines printed; the `expedite` feature's help text.
  - Tests: integration `test_req772_…` in `tests/integration/test_expedite.py` with the fake `bd` (metadata on), all three scenarios.
  - Files: `src/beads_orch/app/cli/parser.py`, `src/beads_orch/app/cli/control.py` (or the module of `cmd_expedite`), `tests/integration/test_expedite.py`.
  - Verify (integration): every scenario of REQ-772.
  - Gate: `python -m pytest -q tests/integration/test_expedite.py tests/unit/test_mechanism_guide.py`

## 7. Debt

- [ ] 7.1 flaky-debt files a roleless bug in single-intake repos (MODIFIED REQ-558, REQ-716).
  - `src/beads_orch/app/debt.py::_labels_type_priority`: per design Decision 8, no `role:` label when the finding's repo has single intake; text, key, cap and dedup unchanged; `flaky_debt_role` stays validated as today.
  - Tests: unit for the new scenarios in `tests/unit/test_flaky_debt.py` and `tests/unit/test_debt_service.py`; the kept scenarios run with a repo without single intake.
  - Files: `src/beads_orch/app/debt.py`, `tests/unit/test_flaky_debt.py`, `tests/unit/test_debt_service.py`.
  - Verify (unit): every scenario of both MODIFIED requirements.
  - Gate: `python -m pytest -q tests/unit/test_flaky_debt.py tests/unit/test_debt_service.py tests/unit/test_debt_features.py`

## 8. Docs and the end-to-end flow

- [ ] 8.1 Guide pages, references, fragments and the done-when flow.
  - Guide pages (mechanism-guide form, at most 4 096 bytes each): `docs/guide/how/candidates.md` (triggers: freed slots, no `every_h`, no ranking on expedite or pin; bugs in batches), `docs/guide/how/change-pipeline.md` (fresh ranking, bug batches as changes, the expedited run), `docs/guide/how/dispatch-order.md` (expedited work waits for WIP, the reserved slot, `--release`), `docs/guide/how/flaky-debt.md` (roleless bug in single-intake repos), `docs/guide/how/single-intake.md` (cross-links). `docs/reference/configuration.md` (`every_h` removed; `on_change_merged` only for repos without single intake), `docs/reference/cli.md` (`orch expedite --release`, queue reason `intake`), `docs/architecture.md` (module `app/intake.py`).
  - Fragments: `changelog.d/+<ticket>.changed.md` (single intake for repos with autonomy 3 and a proposing pipeline; expedite lane), `changelog.d/+<ticket>.removed.md` (`[candidates] every_h`, ranking on expedite or pin), `changelog.d/+<ticket>.added.md` (`orch expedite --release`).
  - E2E (`tests/e2e/test_bug_batches.py` or `tests/e2e/test_pipeline_propose.py`): a bug filed by hand (type `bug`, no label) in a single-intake repo is not dispatched, appears in the next ranking, is proposed, planned and merged in a slot; a unit merge creates exactly one ranking ticket and the next `propose` takes its first batch.
  - Files: the docs and fragments named above, one e2e module.
  - Verify (unit, e2e): docs-site, mechanism-guide and labels checks; the e2e flow.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py tests/e2e/test_bug_batches.py tests/e2e/test_pipeline_propose.py`

## 9. Integration

- [ ] 9.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate single-intake --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate single-intake --strict`

## Workflow follow-up

- Migration by the supervisor session, by hand, after the release: convert or close the open top-level bugs and role tickets of `beads-orch` that `orch queue --all` lists with `intake` (bugs: remove the `role:` label; others: make them candidates); remove roles from open backlog tickets; update the filing rules (supervisor memory and handover rules, `orch backlog` usage, the every-bug-P1-with-a-role rule, the bundled prompts' filing hints).
- `orch.toml` of this repo: delete `[candidates] on_change_merged` (no longer consulted for a single-intake repo) and the `flaky_debt_role` comment line's promise of a role ticket.
- Over two weeks after the release, check in the journal and `orch metrics`: no ticket outside a change starts from `bd ready` except question, conflict-resolution and fix tickets of a running unit; bug batches form when overlapping bugs exist; the count of ranking tickets equals freed slots plus manual requests, with the `orch run` start and unfilled-slot rankings counted separately by their trigger.
- Over the same period, count mini changes in `beads-orch` and how long each held a slot; if none opened, file a candidate to remove the mini-change kind and ADR-0105's slot rule (human decision 2026-11-22).
- Record the proposal runs and review rounds per bug batch, to see what a single-bug proposal costs.
