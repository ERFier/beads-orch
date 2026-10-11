# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0012-change-label-and-ticket-hierarchy.md` with design Decisions 4, 6 and 9: the `change:<folder name>` label set by orch on plan, created, replan and archive tickets; an open descendant holds dispatch, merge and change completion; the hierarchical-id assumption and its fallback; the rejected alternatives (hold label, parent→child dependency, prompt-set labels). Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0011 and names the rejected alternatives.

## 2. Fakes model Beads

- [ ] 2.1 Teach both fake `bd`s (`tests/fakes/bd`, `tests/fakes/bd-go/main.go`) `supersede <old> --with <new>` (close `<old>`, store a `supersedes` link) and make `close` exit 1 with "cannot close: open child issues" on stderr while an issue with id prefix `<id>.` is open (design Decisions 7 and 8). Rebuild and commit the Go binaries with `tests/fakes/bd-go/build.py`. Verify: unit tests against both fakes for supersede, close with an open child (refused) and close after the child is closed (accepted); the binary reproducibility test passes; the full suite stays green.

## 3. Coverage and strict Spec tasks lines

- [ ] 3.1 Add a strict parser for `Spec tasks:` lines (design Decision 2) and use it in the coverage step of `kinds._process_meta`: covered tasks come from worked tickets created by this plan (all attempts) plus tasks recorded before; a line on an epic, an unparseable line or an unknown id goes into the `_spec_gap` finding with the ticket id and the line; `spec_tasks_covered` claims without a ticket are named in the finding (design Decision 1). Keep the lenient read for recorded tickets and filter stored ids of old records to known task ids. Verify with unit tests for the grammar (ids, spaces, `none`, `none (reason)`, prose, unknown id, Spec Kit `T012`) and flow tests: an epic with `Spec tasks:` (`FAKE_EPIC_SPEC_TASKS`) sends the plan back; a result that claims a task no ticket names sends it back; a follow-up `role:plan` ticket naming group 2 passes; an old record containing `(follow-up` yields no such id in the delta prompt.
- [ ] 3.2 Update `openspec-input.md` and `spec-kit-input.md`: the line grammar, "the epic gets no `Spec tasks:` line", tasks a human must do become `human-task` tickets, and orch checks the tickets, not the result list. Update the fake agent so its normal plan branch keeps passing. Update `docs/specs.md` (coverage section) and add `changelog.d/+plan-integrity-coverage.changed.md`. Verify: `grep -n "Spec tasks" src/beads_orch/prompts/*.md` shows the grammar in both input prompts; the end-to-end flow test passes; `towncrier build --draft --version 0.0.0` lists the fragment.

## 4. A change finishes when nothing below its epic is open

- [ ] 4.1 In `specs.sync_specs` require that no open issue below the folder's epic exists except the archive ticket before creating the archive ticket (OpenSpec) or finishing (Spec Kit), and before `_finish` after the archive (design Decision 3); read open issues once per database and pass. Verify with flow tests: a ticket added under the epic after planning delays the archive ticket until it is closed; an archive ticket closed while another child is open leaves the folder not done and the epic open, without a `bd close` error; Spec Kit with a late child behaves the same; a folder without an epic keeps today's behaviour.
- [ ] 4.2 Describe the completion rule in `docs/specs.md` and add `changelog.d/+plan-integrity-archive.fixed.md` (a change is no longer archived while a ticket below its epic is open). Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 5. Open sub-tickets hold a ticket

- [ ] 5.1 In `loop.next_ticket` skip a non-epic ticket with an open descendant (design Decision 4), derived from one `open_issues` call per database per pass. Remove step 4's `bd dep add $TICKET <sub-id>` from `replanner.md` (order between sub-tickets stays), and update the fake agent's replan branch if it relies on it. Verify with flow tests: after a replan with two sub-tickets the original is not dispatched until both are closed and is then dispatched as `impl-complex`; a test asserts the rendered `replanner.md` has no `bd dep add $TICKET`.
- [ ] 5.2 In `gitops.do_merge` refuse to merge a ticket with open descendants before the merge gate, through `hold_after_env_fault` with kind `children` (keeps `ready-to-merge`, adds `needs-human`, no attempt, log names the descendants). Verify with a flow test: a ready-to-merge ticket that gets an open child is not merged, keeps `ready-to-merge`, gets `needs-human`, its attempt count is unchanged, and the log names the child; after the child is closed and `needs-human` removed, it merges and closes.
- [ ] 5.3 Document the hold and the merge refusal in `docs/architecture.md` (dispatch and merge sections) and add `changelog.d/+plan-integrity-replan-hold.fixed.md`. Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 6. Traceable plans

- [ ] 6.1 Add `TEMPLATE_HEADINGS` to `openspec.py` and `speckit.py` and make `specs.title_of` return the folder name with `: <heading>` only for a real heading (design Decision 5). Verify with unit tests: `# Proposal` in `plan-integrity` gives `plan-integrity`; `# Proposal: Export as JSON` in `add-json-export` gives `add-json-export: Export as JSON`; `# Feature Specification: Account deletion` in `specs/003-account-deletion` gives `003-account-deletion: Account deletion`; `orch plan --change` creates `Plan: plan-integrity` in a flow test.
- [ ] 6.2 Label the plan ticket, every created ticket of a plan or replan of a labelled ticket, and the archive ticket with `change:<folder name>`, and link each created epic to the plan ticket with a `related` dependency (design Decision 6); label and link failures are logged, not fatal. Verify with flow tests: after a plan, `bd list --label change:<name>` in the fake returns plan ticket, epic and all tickets; the epic stores a `related` link to the plan ticket; replan sub-tickets and the archive ticket carry the label; a forced failure of `label add` (`FAKE_BD_FAIL`) logs and the plan still closes.
- [ ] 6.3 Document the plan title and the `change:` label in `docs/specs.md` (including the same-name caveat and that older changes are not backfilled) and add `changelog.d/+plan-integrity-traceability.added.md`. Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 7. Delta plans supersede

- [ ] 7.1 Change `spec-delta.md` to create the replacement first and run `bd supersede <old> --with <new>` for a changed task with an open ticket (design Decision 7); make the fake agent's delta branch do the same. Add `changelog.d/+plan-integrity-supersede.changed.md`. Verify with a flow test: a delta plan of a changed task closes the old ticket with a `supersedes` link to the new one, and the rendered prompt contains `bd supersede`; `towncrier build --draft --version 0.0.0` lists the fragment.

## 8. Integration

- [ ] 8.1 Run the full gate and one end-to-end flow test covering the whole change: plan an OpenSpec folder (titled after the folder, labelled), add a ticket under the epic after planning, replan one ticket into sub-tickets, merge everything; the original is held until its sub-tickets close, the archive ticket appears only after the late ticket closes, and the epic closes after the archive. Verify: the test passes and `ruff check . && ruff format --check . && pytest` is green.

## Workflow follow-up

- After the release, optionally backfill `change:<name>` on the open tickets of changes planned before it (manual `bd label add`).
- Close the candidates `beads-orch-hln`, `beads-orch-9cf`, `beads-orch-wil` and `beads-orch-w6w` once the change is archived.
