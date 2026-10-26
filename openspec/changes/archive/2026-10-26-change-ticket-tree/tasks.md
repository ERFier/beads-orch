# Tasks

Requirement ids: REQ-243 to REQ-250 are the `ticket-tree` requirements in spec order:

| Id | Requirement |
|---|---|
| REQ-243 | change ticket per batch |
| REQ-244 | plan below a change ticket |
| REQ-245 | plan stays in the tree |
| REQ-246 | review and fix children |
| REQ-247 | refused-parent fallback |
| REQ-248 | orch's labels only |
| REQ-249 | closed children never hold |
| REQ-250 | earlier changes keep their shape |

The changed `change-pipeline` requirement extends the existing propose-and-plan test.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0041-change-ticket-tree.md` with design Decisions 1–8, their rejected alternatives, the invariants and the risks. Add its line at the end of `docs/decisions.md`. Mark ADR-0026 (change pipeline) as amended by ADR-0041 in its status line, because `propose` now creates the change ticket and the proposal goes below it. The ADR also records the planner contract change: `planner.md` "Where tickets go", and plans of a folder with a change ticket that are sent back for tickets outside the tree.
  - Files: `docs/adr/0041-change-ticket-tree.md`, `docs/decisions.md`, `docs/adr/0026-change-pipeline.md` (status line).
  - Verify: the ADR names:
    - the candidate `beads-orch-r2dn`;
    - the state fields `change_ticket` (pipeline entry, `proposed` entries, folder record);
    - `--no-inherit-labels`, the fallback with a `related` link, and the tickets left out (questions, measure plans, decisions, holds, human tasks, ranking);
    - that the change is not BREAKING.

    Test (unit): `python -m pytest -q tests/unit/test_extending.py`.

## 2. Creating children

- [ ] 2.1 In `beads.py`, add `inherit_labels: bool = True` to `bd_create`, which appends `--no-inherit-labels` when it is false. Add `create_child(db, title, desc, lbls, prio, parent, itype, fallback_parent)` → `(id, below)` as in design Decision 3:
  1. create below `parent` without inheritance;
  2. on a `bd` failure (`RuntimeError`, `OSError`, `subprocess.SubprocessError`), log one line naming `parent`, create as today with `fallback_parent`, and add `dep_add(db, new, parent, "related")`, logging a refusal;
  3. let a failing fallback raise.

  No caller changes yet.
  - Files: `src/beads_orch/beads.py`, `tests/unit/test_beads.py`, `tests/integration/test_beads.py`.
  - Verify:
    - Unit (`tests/unit/test_beads.py`, `bd` monkeypatched, no process): `test_req248_…` checks that `inherit_labels=False` puts `--no-inherit-labels` in the argument list and that the default leaves it out.
    - Integration (`tests/integration/test_beads.py`, fake `bd`): `test_req247_…`. With `FAKE_BD_FAIL` set to `--parent <id>`, the child is created below `fallback_parent`, `bd show` of it lists `<id>` as related, `below` is false, and the log names `<id>`. Without the failure, the id starts with `<id>.` and `below` is true.
  - TEST: `python -m pytest -q tests/unit/test_beads.py tests/integration/test_beads.py`

## 3. Reviews and defect fixes below their ticket

- [ ] 3.1 In `kinds.process_work`, create the review and the defect fix with `create_child(..., parent=tid, fallback_parent=root_of(tid))` (design Decisions 3 and 5):
  - review labels: `role:<review role>`, `review`, plus the ticket's `change:` label when it has a valid one;
  - fix labels: `role:impl-complex`, plus the same `change:` label;
  - add `dep_add(db, tid, fix)` only when `below` is false.

  Titles, descriptions, priorities and `s["reviews"]` stay as they are. `_plan_mitigations`, question and decision creates stay unchanged (Decision 6).
  - Files: `src/beads_orch/kinds.py`, `tests/integration/test_ticket_tree.py` (new). Touch `tests/affected.py` only if its checkout-reader check asks for it.
  - Verify (integration, new `tests/integration/test_ticket_tree.py`, `orch run --once` with the fake agent and fake `bd`, `FAKE_BD_LOG` for the arguments):
    - `test_req246_…` covers "Review of a top-level ticket" and "Defect found by the tester": the fix id starts with `<tid>.`, there is no `blocks` dependency, and the tester ticket is held while the fix is open and dispatched after it is closed;
    - `test_req248_…` covers "Review of a labelled work ticket" through the `create` argv in the `FAKE_BD_LOG`;
    - `test_req247_…` covers "Review below a refused parent" with `FAKE_BD_FAIL=--parent <tid>`: the review is below `root_of(tid)`, `s["reviews"]` maps it, the review run still finds its ticket, and the fallback fix keeps its `blocks` dependency;
    - `test_req249_…` covers "Replan after review rounds" with `FAKE_REVIEW` changes requested twice and a replan that creates one sub-ticket.

    The existing review and tester tests (`tests/integration/test_review_record.py`, `tests/e2e/test_flow.py`, `tests/e2e/test_cross_family_flow.py`) pass. A test that asserts the old placement is changed to the new one, and never deleted or weakened.
  - TEST: `python -m pytest -q tests/integration/test_ticket_tree.py tests/integration/test_review_record.py tests/e2e/test_flow.py tests/e2e/test_cross_family_flow.py`

## 4. Plans below the change ticket

- [ ] 4.1 In `specs.py` (design Decisions 2, 4 and 8):
  - `plan_change(s, db, folder, intro="", change_ticket=None)`. For a first plan, or a record whose epic is closed: after every `PlanError` check, use `change_ticket` when `bd show` reports it open, else create `Change <folder name>` (`-t epic`, `change:<name>`, priority 2, no parent, no `Spec:`/`TEST:` line). Record `change_ticket` and `epic` in the folder's record, and create the plan ticket with `create_child(..., parent=<change ticket>, fallback_parent=None)`.
  - `record_plan` sets `rec["epic"] = rec["change_ticket"]` when present, and otherwise infers it as today.
  - The archive create in `sync_specs` passes `inherit_labels=False` and keeps its explicit labels.
  - `outside_tree(acc, c)` lists the accepted ids that are neither `c` nor start with `c + "."`, and `Gap` gets the field `outside`.
  - In `kinds._spec_gap`, add the finding `These tickets are not below the change ticket <C>: <ids>. Create every ticket with --parent <C>, and close the ones outside with bd close.`

  `cmd_plan` without a folder stays unchanged.
  - Files: `src/beads_orch/specs.py`, `src/beads_orch/kinds.py`, `src/beads_orch/cli.py` (only if `cmd_plan` needs the new argument), `tests/unit/test_specs.py`, `tests/unit/test_specs_plan.py`, `tests/e2e/test_req_plan_coverage.py`, `tests/e2e/test_req_change_labels.py`.
  - Verify:
    - Unit (`tests/unit/test_specs.py`): `test_req245_…` for `outside_tree`, including "Change ticket listed as created" and a sibling id that only shares the prefix without the dot (`x-c1`).
    - Unit (`tests/unit/test_specs_plan.py`, `bd` monkeypatched): `test_req244_…` covers "Plan by hand", "Unchanged folder" (no create call), a closed pipeline-given ticket replaced by a new one, and `test_req250_…` "Record from an earlier version".
    - e2e (`tests/e2e/test_req_plan_coverage.py`, fake planner): `test_req245_…` covers "Planner creates its own epic" and "Outside tickets closed on the next attempt", with the outside tickets planted by the test through the fake `bd` and closed between attempts. The existing REQ-38 and REQ-40 tests pass. Where one assumed a planner epic at top level, it now expects the change ticket as the epic, and still asserts every label and link it asserted before.
  - TEST: `python -m pytest -q tests/unit/test_specs.py tests/unit/test_specs_plan.py tests/e2e/test_req_plan_coverage.py tests/e2e/test_req_change_labels.py`
- [ ] 4.2 Change the first bullet of "Where tickets go" in `src/beads_orch/prompts/planner.md` to the text of design Decision 4, and keep the first line and every other rule byte for byte. Write `changelog.d/+change-ticket-tree.changed.md`: the planner creates every ticket below `$EPIC`, plans of a change with a change ticket are sent back for tickets outside it, and reviews and defect fixes are created below their ticket.
  - Files: `src/beads_orch/prompts/planner.md`, `changelog.d/+change-ticket-tree.changed.md`, `tests/unit/test_prompts.py`.
  - Verify (unit, `tests/unit/test_prompts.py`): `test_req245_b_…` checks that the rendered `planner.md` contains "Create every ticket with `--parent $EPIC`" and no longer contains "If the ticket belongs to a work package". `tests/unit/test_req_prompt_rules.py` and the fake agent's role detection pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_req_prompt_rules.py`

## 5. The pipeline's change ticket

- [ ] 5.1 In `pipeline.py` (design Decision 1):
  - add the entry field `change_ticket` (default `None`; the loader keeps only a string that passes `_ID_OK` and does not start with `-`), reset with `batch` and `proposal` when a run starts;
  - in `_create_proposal`, create the change ticket once, store it before the proposal create, and link each kept candidate `related` (a refusal is logged). Then create the proposal with `create_child(..., parent=<change ticket>, fallback_parent=None)`. A failing change-ticket create returns `Outcome("fail", "change ticket not created: <type>")`;
  - copy `change_ticket` into `e["proposal"]` and into the `proposed` entry;
  - `_plan` passes `e["change_ticket"]` to `plan_change`.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_state.py`, `tests/unit/test_pipeline_proposal.py`, `tests/e2e/test_pipeline_propose.py`.
  - Verify:
    - Unit (`tests/unit/test_pipeline_state.py`): an entry without `change_ticket`, with `-x` and with a number loads `None`; a valid id is kept.
    - Unit (`tests/unit/test_pipeline_proposal.py`, `bd` monkeypatched): `test_req243_…` covers "Proposal create fails once" (one change-ticket create across two ticks) and "Change ticket create fails" (hold, no proposal create).
    - e2e (`tests/e2e/test_pipeline_propose.py`): extend `test_human_chooses_the_batch_then_proposal_waits_for_approve_then_plan` with "Batch with two candidates" and the new scenario "Plan below the change ticket". `bd show <change ticket>` lists the candidates as related. The proposal, the plan ticket and every ticket the fake planner created have ids starting with `<change ticket>.`, and the folder's record has `epic` = the change ticket. Do not add a new e2e test.
  - TEST: `python -m pytest -q tests/unit/test_pipeline_state.py tests/unit/test_pipeline_proposal.py tests/e2e/test_pipeline_propose.py tests/e2e/test_pipeline_flow.py`

## 6. Docs

- [ ] 6.1 Update the docs and write the user-facing fragment:
  - `docs/architecture.md`: the ticket tree (change ticket, children, reviews below their ticket, the tickets left out), the state fields `change_ticket`, and the open-sub-ticket table of design Decision 7 in short form;
  - `docs/extending.md`: only if it describes where planners put tickets or how reviews are created;
  - `docs/security/threat-model.md`: plan acceptance by tree (created ids outside the change ticket), label inheritance, and the fallback. Add to the ADR-0012 hierarchy surface (P9–P11) the new check and its REQ-245, REQ-247 and REQ-248 rows;
  - `changelog.d/+change-ticket-tree.added.md`: one change ticket per change, with its proposal, plan, planned tickets and archive ticket below it and its candidates linked.
  - Files: `docs/architecture.md`, `docs/extending.md`, `docs/security/threat-model.md`, `changelog.d/+change-ticket-tree.added.md`.
  - Verify (unit): the docs and bundled-content tests pass, and `towncrier build --draft --version 0.0.0` lists both fragments.
  - TEST: `python -m pytest -q tests/unit/test_extending.py tests/unit/test_readme_lifecycle.py && towncrier build --draft --version 0.0.0`

## 7. Integration

- [ ] 7.1 Run the merge gate command and `openspec validate change-ticket-tree --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-r2dn` if `close-candidates` did not close it through the `Candidates:` line. Use a reason that names the change.
- No `orch.toml` change is needed for this repo.
- After the release and restart, check the first change that the pipeline proposes:
  - `bd show <change ticket>` lists the proposal, the plan and the planned tickets as children, and the candidates as related;
  - reviews of its tickets are their children and carry no `role:` label but the review role (`bd list --label review --json`);
  - no `child … not created below` line is in the log. If one is there, record the bd error. If it is a depth limit, file a candidate.
- Look for open change tickets without open children after a skipped or abandoned run (`bd list --type epic`), and close them by hand with a reason.
