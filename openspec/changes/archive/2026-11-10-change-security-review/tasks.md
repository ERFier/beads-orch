# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-704 to REQ-711;
- ADR number ADR-0165.

Where the tests go:
- **Unit:** the pure helper (`tests/unit/test_change_security_review.py`): the due rule, the review and planning ticket texts, the id extraction with its caps, the escaped findings block. Also the flow definition and engine rules (`tests/unit/test_flowdef.py`, `tests/unit/test_flowengine.py`, `tests/unit/test_changeflow.py`) and the rendered prompts (`tests/unit/test_prompts.py`). They run in-process and start no process.
- **Integration:** filing, approval, findings, the bound, the no-swap rule and the error paths with temporary git repos, the fake `bd` and the fake agent (`tests/integration/test_change_security_review.py`), and the fake agent's new role (`tests/integration/test_fake_agent.py`).
- **e2e:** one test of the whole loop (`tests/e2e/test_change_security_review_flow.py`): a change with an integration branch whose `security-sensitive` ticket gets a normal review, whose change review requests changes once, whose fix is planned and merged, and whose second round approves before the archive and the change merge. No lower tier shows that chain.

No test may call a real model or a real `bd`. No existing test is weakened or removed; an existing test that pins the per-ticket swap for a ticket of an integration change is changed to the new rule only where REQ-705 says so, and the PR names it. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data.

Task 2.2 depends on 2.1. Task 2.3 depends on nothing in section 2. Task 2.4 depends on 2.2 and 2.3. Task 2.5 depends on 2.4. Task 2.6 depends on 2.5. Task 3.1 depends on every task of section 2. Task 4.1 depends on every task of sections 1 to 3.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0165-change-security-review.md` and the security index.
  - The ADR records:
    - design Decisions 1–8 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why (288 security-review runs, $169, about 17 % of agent cost, about $125 over normal reviews, 42 `security-arch` runs since 2026-11-01), and that no saving is claimed before the follow-up measures it;
    - the changed meaning of `general.security_review_role` (change review in repos with integration branches, per-ticket review elsewhere, `""` turns both off);
    - the candidate `beads-orch-1j7c2`, REQ-704 to REQ-711 and the capability `change-security-review`.
  - It amends ADR-0027 (the per-ticket swap) and builds on ADR-0019 (integration branches), ADR-0084 (threat tickets in the change) and ADR-0161 (change level of the flow engine). Add a one-line note to ADR-0027 that ADR-0165 narrows its swap.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0165` and the areas `security`, `review` and `flow`.
  - `docs/security/security-requirements.md`: index lines for REQ-704 to REQ-711, as `change-security-review: <requirement name>`, class `spec`. `docs/security/threat-model.md`: an assessment entry "Change security review" stating that findings reach a planning ticket only inside an escaped JSON block (REQ-709), that orch recognises the review by its change record (REQ-706), and that it adds no DFD element or flow and no risk.
  - Files: `docs/adr/0165-change-security-review.md`, `docs/adr/0027-role-catalog-and-cross-family-review.md`, `docs/security/security-requirements.md`, `docs/security/threat-model.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The review

- [ ] 2.1 The pure helper (REQ-704 due rule, REQ-706 texts, REQ-709 findings block).
  - `services/changesecurity.py` (new), standard library and `core` only. It holds:
    - `due(kind, has_branch, role) -> bool` for Decision 1 (Change or BugBatch, an integration branch, a non-empty role); it takes no labels, and its caller reads none from Beads (REQ-131 (e));
    - the review ticket title and description from given values (folder, branches, ticket ids and titles, ids), with the 200 caps and the omitted counts;
    - `ids(texts) -> list[str]`, the sorted REQ-/SREQ- ids in the given texts;
    - the planning ticket title and description, with the findings and unsatisfied requirements as one escaped JSON block, at most 30 findings, each field cut to 500 characters, and the omitted count;
    - the orch-keys `security-review:<db>:<key>:<round>` and `security-fixes:<db>:<key>:<round>`.
  - Files: `src/beads_orch/services/changesecurity.py`, `tests/unit/test_change_security_review.py`, `docs/architecture.md` (one module-map row).
  - Verify (unit): the REQ-704 due scenarios (no label at all, label removed, empty role, mini change), the REQ-706 "Ids listed" scenario and the caps, and the REQ-709 "Hostile finding text" scenario for the description, each as `test_req<n>_…`; the import-boundary test passes.
  - Gate: `python -m pytest -q tests/unit/test_change_security_review.py tests/unit/test_import_boundaries.py`

- [ ] 2.2 The change-level node, its effects and the record field (REQ-704, REQ-706, REQ-708 to REQ-711, modified REQ-688).
  - `flowdef.py`: the node `security-review` and the edges of design Decision 3, with the flag `security-review` and the guard on `tickets>archive:done` and `tickets>change-merge:done`; the engine rules for them.
  - The change record field `security_review` (`round`, `ticket`, `plan`, `status`, the count of `changes_requested` rounds) in the change store, read as absent from an older `state.json`.
  - `specs.sync_specs`: compute the flag with `services.changesecurity.due`, skip the current review ticket as a late child, report `security-approved` and `security-round` as Decisions 3, 6 and 7 say, and file a new round after a human removed `needs-human` at the bound.
  - `app/changeflow.py` effects: file the review ticket (round 1 and later rounds), move on after approval, hold at the bound. Each catches and logs its errors and keeps the node.
  - Files: `src/beads_orch/flowdef.py`, `src/beads_orch/services/flowengine.py`, `src/beads_orch/specs.py`, `src/beads_orch/app/changeflow.py`, `src/beads_orch/store/changes.py`, `tests/unit/test_flowdef.py`, `tests/unit/test_flowengine.py`, `tests/unit/test_changeflow.py`, `tests/integration/test_change_security_review.py`.
  - Verify (unit): the effect-table and rule-table tests cover the new edges; the engine picks `tickets>security-review:done` with the flag and `tickets>archive:done` without it. Verify (integration): the REQ-704 change scenarios, REQ-706 "First round filed" and "Filed once", REQ-711 both scenarios, and the modified REQ-688 scenario "Security review filed by its edge", as `test_req<n>_…`.
  - Gate: `python -m pytest -q tests/unit/test_flowdef.py tests/unit/test_flowengine.py tests/unit/test_changeflow.py tests/integration/test_change_security_review.py`

- [ ] 2.3 The prompt and the fake agent (REQ-707).
  - `prompts/change-security-review.md` (new) as design Decision 5 says, with the scope and rating section, the run rules and the result JSON example of `security-review.md`; `security-review.md` unchanged.
  - Add `change-security-review.md` to the prompts of the feature `threat-modelling` in `kinds.py`.
  - `tests/fakes/agent`: recognise `**change security reviewer**` before the `**security reviewer**` check; approve by default, and return `changes_requested` with one finding naming a file while the round in the rendered prompt is at most the number in the environment variable `FAKE_CHANGE_SECURITY_REJECT` (the e2e test sets 1).
  - Files: `src/beads_orch/prompts/change-security-review.md`, `src/beads_orch/kinds.py` (feature registration only), `tests/fakes/agent`, `tests/unit/test_prompts.py`, `tests/integration/test_fake_agent.py`.
  - Verify (unit): REQ-707 "Rendered prompt", including the equal result JSON example and the threat-model scope rules of `threat-modelling`; the prompt-budget test passes. Verify (integration): REQ-707 "Fake agent".
  - Gate: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_prompt_budget.py tests/integration/test_fake_agent.py tests/unit/test_mechanism_guide.py`

- [ ] 2.4 Running the change review and handling its result (REQ-706 to REQ-710).
  - `kinds.process_review`: take a review ticket as the change review only when a change record's `security_review.ticket` names it; run it in a detached worktree at the integration branch's head with `$CHANGE`, `$BASE` and `$BRANCH`, rendering `change-security-review.md` whatever the role's `prompt`; discard the worktree and merge nothing.
  - On `approved`: set `status` `approved`, close the review ticket, file new threats through `_file_new_threats` as a review of a change member. On `changes_requested` below the bound: file the planning ticket from `services.changesecurity`; at the bound: set `status` `held` and add `needs-human` to the epic.
  - Files: `src/beads_orch/kinds.py`, `tests/integration/test_change_security_review.py`.
  - Verify (integration): REQ-706 "Recognised by the record", REQ-707 "Agent changes a file", REQ-708 all scenarios, REQ-709 all scenarios, REQ-710 both scenarios, and the modified `change-integration` scenarios "Change merge waits for the security review" and "Threat from the change security review"; the existing `tests/integration/test_req_threat_tickets_to_change.py` passes unchanged.
  - Gate: `python -m pytest -q tests/integration/test_change_security_review.py tests/integration/test_req_threat_tickets_to_change.py`

- [ ] 2.5 Normal reviews for the tickets of a reviewed change (REQ-705).
  - `kinds.process_work` and the `process_review` fallback check: no swap for a ticket of a change for which `services.changesecurity.due` holds, decided from orch's change record. `doctor.py`: the check of the security review role also names the change review.
  - Files: `src/beads_orch/kinds.py`, `src/beads_orch/doctor.py`, `tests/integration/test_change_security_review.py`.
  - Verify (integration): REQ-705 all three scenarios; the existing cross-family and doctor role tests pass.
  - Gate: `python -m pytest -q tests/integration/test_change_security_review.py tests/unit/test_doctor_roles.py`

- [ ] 2.6 The whole flow end to end (REQ-704 to REQ-710).
  - The e2e test described above, with the fake `bd` and the fake agent.
  - Files: `tests/e2e/test_change_security_review_flow.py`.
  - Verify (e2e): the change reaches `done` with exactly two review tickets, one planning ticket and one change merge; the security-sensitive ticket's review had `role:review`.
  - Gate: `python -m pytest -q tests/e2e/test_change_security_review_flow.py`

## 3. Docs

- [ ] 3.1 Update the docs and the role notes.
  - `docs/guide/how/threat-modelling.md` (under 4096 bytes, `Features: \`threat-modelling\``): the change review in repos with integration branches, the per-ticket review elsewhere, the rounds and the planning ticket, and Details naming ADR-0165 and the spec `change-security-review` as plain code text while the change is unarchived (decision of 2026-11-09).
  - `docs/guide/how/review.md` and `docs/guide/how/integration-branches.md`: one sentence each on the change review before the archive and the change merge.
  - `docs/agents/security-reviewer.md`: the rules phrased for both subjects (ticket and change). `docs/agents/architect.md` and `src/beads_orch/prompts/planner.md`: every change with an integration branch gets one security review whatever its labels; `security-sensitive` marks where security matters and swaps the reviewer per ticket only outside such a change (standalone tickets, mini changes, repos without integration branches).
  - `docs/reference/configuration.md` and the `confkeys` help of `general.security_review_role`, the comments in `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`, `docs/reference/prompts.md` (`change-security-review.md`, `$CHANGE`), `docs/reference/labels.md` (`security-sensitive`), `docs/reference/flow-graph.md` if it lists the change-level nodes.
  - `docs/architecture.md`: the change level's new node in the flow paragraph.
  - `changelog.d/+beads-orch-1j7c2.changed.md`: one fragment.
  - Files: the files above.
  - Verify (unit): the docs-site, mechanism-guide, prompt, config-catalog and requirement-index tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py tests/unit/test_prompts.py tests/unit/test_req_index.py`

## 4. Integration

- [ ] 4.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate change-security-review --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate change-security-review --strict`

## Workflow follow-up

- Two weeks after the release, report from `orch metrics` and the journal: security-review runs and their cost per change, against the baseline in the proposal (288 runs, $169 since 2026-11-01, 42 changes), the rounds per change, and how many changes reached the bound.
- For the first three changes with an integration branch after the release, check that each got exactly one round-1 review ticket, that its tickets were reviewed with their normal `review_role`, and that the change merge waited for the approval. File a bug in the change's area for any deviation.
