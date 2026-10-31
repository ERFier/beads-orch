# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-428 and REQ-429 and the ADR has the reserved number ADR-0084; keep them. No new risk id.

Where the tests go:
- **Unit:** the rendered `security-review.md` text. In-process.
- **Integration:** the routing of `_file_new_threats` with the fake `bd`, a temporary repo and a planned change record in the state; the change merge waiting for an open threat ticket below the epic.
- **e2e:** none. The routing is shown in-process with the fake `bd`, as REQ-58 is (`tests/integration/test_req_single_repo_followups.py`); no lower tier is missing.

No existing test is weakened or removed; the REQ-58 tests pass unchanged.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0084-threat-tickets-to-change.md`.
  - Content:
    - design Decisions 1–5, their rejected alternatives, the invariants, the risks and that there is no migration;
    - the observations of the proposal's Why: the four base conflicts in `docs/security/` of 2026-10-30/31 (`beads-orch-9xoo.23`, `beads-orch-os2m.22`, `beads-orch-yk3w.19`, `beads-orch-os2m.23`), the threat tickets `beads-orch-23g7` and `beads-orch-mdcb` from `beads-orch-yk3w.8.3`; that no saving is claimed and the Workflow follow-up counts conflicts and the wait;
    - names the candidate `beads-orch-qxxo` and the requirements REQ-428 and REQ-429 (added); builds on ADR-0019 (integration branches), ADR-0041 (change ticket tree) and ADR-0044 (threat-model scope);
    - says the change is not breaking: `orch.toml`, `state.json` and the existing result-file fields keep their meaning; `new_threats[].pre_existing` is optional.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0084` and the areas `security` and `integration`. Do not edit `docs/decisions.md` (ADR-0074).
  - Security docs:
    - `docs/security/threat-model.md`: the trust-table row "Result fields `new_threats[].system`, …" also names `new_threats[].pre_existing`; SR7 gets a note that a member threat ticket is filed below the change's epic from orch's change record (never from the result file) and that `pre_existing` (compared with `true`) only selects today's top-level target; an assessment paragraph in the style of the ADR-0081 one: no new trust-boundary crossing, no new risk;
    - `docs/security/dfd.md`: F69 names `new_threats[].pre_existing`, F70 names the parent epic and the `change:` label of a member threat ticket;
    - `docs/security/security-requirements.md`: the index lines REQ-428 (class `spec`, `change-integration: A new threat from a change's security review is filed in the change`) and REQ-429 (class `spec`, `threat-modelling: The security review marks pre-existing threats`), and a mapping paragraph (status **planned**) naming the tests of tasks 2 and 3.
  - Files: `docs/adr/0084-threat-tickets-to-change.md`, `docs/security/threat-model.md`, `docs/security/dfd.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the doc checks pass.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Routing

- [ ] 2.1 File a change's threat tickets in the change (design Decisions 1, 2, 4 and 5).
  - `kinds.py`: `_file_new_threats(db, rid, tid, impl, res, s=None)`. For an entry that goes to the review's database, when `s` is given, `gitops.change_of(db, tid, s, held=True)` returns a record with an `epic` and without `change_merge`, and the entry is not an object with `pre_existing` equal to `True`: create the ticket with `parent` the epic, the labels `role:security-arch`, `branch:docs` and the epic's `change:` label when `change_value_ok` accepts it, and `inherit_labels=False`; log `<rid>: new threat → <db>/<id> (change <name>)`. Every other entry is created exactly as today. `process_review` passes `s`.
  - Files: `src/beads_orch/kinds.py`, `tests/integration/test_req_threat_tickets_to_change.py` (new).
  - Verify (integration, fake `bd`, temporary repo with `integration_branches = true`, a planned change record with an epic in the state):
    - `test_req428_threat_routing`, parametrized with the scenarios "Threat from a change's review", "Pre-existing threat", "Value other than true", "Ticket outside a change" and "System-wide threat in a multi-repo workspace", plus a record whose `change_merge` is `"pending"` (top-level ticket); it checks parent, labels (no other epic label such as `security-sensitive` set on the epic) and, for the member case, that `gitops.ticket_base` returns the integration branch;
    - the REQ-58 tests in `tests/integration/test_req_single_repo_followups.py` and `tests/integration/test_single_repo_kinds.py` pass unchanged.
  - TEST: `python -m pytest -q tests/integration/test_req_threat_tickets_to_change.py tests/integration/test_req_single_repo_followups.py tests/integration/test_single_repo_kinds.py tests/integration/test_review_record.py`

- [ ] 2.2 Show that the change merge waits for an open threat ticket (design Decision 3).
  - No production code is expected: `specs._late_children` already holds the change. If the test shows otherwise, fix it in `specs.py` within this task.
  - Files: `tests/integration/test_req_threat_tickets_to_change.py`.
  - Verify (integration): `test_req428_change_merge_waits_for_threat_ticket` (scenario "Change merge waits for the threat ticket"): with every planned ticket of the change closed and a threat ticket filed by `_file_new_threats` open below the epic, `specs.sync_specs` logs `waiting for open tickets below <epic>` and the epic gets no `ready-to-merge`; after the threat ticket is closed the next pass goes on (archive ticket created).
  - TEST: `python -m pytest -q tests/integration/test_req_threat_tickets_to_change.py`

## 3. Review prompt

- [ ] 3.1 Tell the security reviewer about `pre_existing` (design Decision 4).
  - `src/beads_orch/prompts/security-review.md` step 4: add that an entry gets `"pre_existing": true` when the threat lies in code or a flow the change does not add or change; orch files such a threat on the base branch and every other one with the change. Leave the first line, the run rules, the result JSON example and the completeness rule unchanged; the fake agent needs no change.
  - Files: `src/beads_orch/prompts/security-review.md`, `tests/unit/test_prompts.py`.
  - Verify (unit): `test_req429_security_review_marks_pre_existing` (scenario "Rendered security review prompt") checks the new text, the unchanged first line and JSON example; the existing security-review prompt test passes unchanged.
  - TEST: `python -m pytest -q tests/unit/test_prompts.py`

## 4. Docs

- [ ] 4.1 Update the user docs and add the fragments.
  - `docs/architecture.md`: in "Agent contract", the known field `new_threats` names its keys `threat`, `system` and `pre_existing`; where follow-up tickets of a review are described, say that a threat from the review of a change's ticket is filed below the change's epic and merged with the change.
  - `docs/reference/result-file.md`: a section `new_threats` with the three keys and where orch files the ticket.
  - `changelog.d/+threat-tickets-to-change.added.md`: "A security review can mark a new threat as `pre_existing`; orch then files its threat-model ticket on the base branch."
  - `changelog.d/+threat-tickets-to-change.changed.md`: "A threat-model ticket from the security review of a change's ticket is filed below the change's epic and merged into its integration branch, so it reaches the base branch with the change merge instead of conflicting with the running change."
  - Files: `docs/architecture.md`, `docs/reference/result-file.md`, `changelog.d/+threat-tickets-to-change.added.md`, `changelog.d/+threat-tickets-to-change.changed.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists both fragments; the doc tests pass (unit, plus `tests/integration/test_extending.py`).
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py tests/integration/test_extending.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, then `openspec validate threat-tickets-to-change --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2 and 3 and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate threat-tickets-to-change --strict`

## Workflow follow-up

- After the release that ships this change and `orch run` restarted on it, check at the first security review of a change's ticket with `new_threats` that the log line ends in `(change <name>)` and that `bd show <threat ticket> --json` has the epic as parent and the `change:` label.
- Count for two weeks the base conflicts of integration branches whose paths include `docs/security/`, and how many of them came from a threat ticket merged into `develop` while that change ran; compare with the four of 2026-10-30/31.
- Measure per change with a threat ticket the time from the last other ticket's merge to the epic's `ready-to-merge` (journal), to see what the wait of design Decision 3 costs.
