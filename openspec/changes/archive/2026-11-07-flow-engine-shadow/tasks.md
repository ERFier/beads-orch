# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-648 to REQ-652;
- ADR number ADR-0139.

Where the tests go:
- **Unit:** the core types, the engine's rules with plain values (no process), the rule table and `OBSERVED` against `flowdef.TICKET`, the drift kinds, the last-seen memory, the log limit, the journal line, `orch flow drift` on a journal file in a temporary directory.
- **Integration:** the observation sites with the fake `bd` and temporary git repos, including a raising engine.
- **e2e:** one loop flow with the fake agent through a red gate, a retry, changes requested, approval and a merge, which journals no drift. The existing e2e flows pass unchanged in what they check.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`.

Task 3.1 depends on 2.1. Tasks 4.1, 4.2 and 5.1 depend on 3.1. Task 6.1 depends on 4.1 and 4.2. Task 7.1 depends on 5.1 and 6.1. Task 8.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0139-flow-engine-shadow.md` and the security index.
  - The ADR records design Decisions 1–8 with their rejected alternatives, the invariants, the risks and the migration.
  - It states the facts of the proposal's Why: 13 nodes and 24 edges of `flowdef.TICKET`, the 44 functions of the AST scan, `to_unit()` returning `recorded`, and `UnitTransitioned` only for pipeline runs.
  - It says that no saving is claimed, names the candidate `beads-orch-26ha` (full), REQ-648 to REQ-652, the capability `flow-engine` and the modified `flow-show` requirement REQ-399.
  - It implements ADR-0119 Decision 1 in shadow mode for the Ticket and Review units, and amends ADR-0080 (the flow definition is read at run time by the shadow, which decides nothing). Add a note under ADR-0119 Decision 1 in `docs/adr/0119-target-architecture.md` and an amendment note under the decision of ADR-0080 that link ADR-0139.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0139` and the areas `architecture`, `flow` and `journal`.
  - `docs/security/security-requirements.md`: index lines for REQ-648 to REQ-652 as `flow-engine: <requirement name>`, and a mapping paragraph like the one of ADR-0133. Explain why no risk is added: the shadow decides nothing, its outcomes are fixed names from the code and never ticket or agent text, `orch flow drift` reads the local journal only and escapes what it prints.
  - Files: `docs/adr/0139-flow-engine-shadow.md`, `docs/adr/0119-target-architecture.md`, `docs/adr/0080-flow-show.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Engine

- [ ] 2.1 Add the core types and the engine (REQ-648; design Decisions 1 and 2).
  - `core/flow.py` (new): `FlowMachine`, `Observation`, `Expectation`, `Drift` and `DriftKind` as frozen dataclasses and a `StrEnum`, standard library only.
  - `services/flowengine.py` (new): the outcome names, the flags, the rule table of design Decision 2 keyed by edge id, and `FlowEngine.expect`. Nothing calls the engine yet.
  - Files: `src/beads_orch/core/flow.py`, `src/beads_orch/services/flowengine.py`, `tests/unit/test_flowengine.py` (new), `tests/unit/test_core_vocabulary.py`.
  - Verify (unit, plain values): each scenario of REQ-648 as `test_req648_…`; one parametrized case per edge of design Decision 2 (the edge is expected for its outcome and its condition, and no other edge out of the same node is); the rule table has the same edge ids as `flowdef.TICKET` (the test may import `flowdef`, the service may not); `no-rule` for no fit and for two fits.
  - Gate: `python -m pytest -q tests/unit/test_flowengine.py tests/unit/test_core_vocabulary.py tests/unit/test_import_boundaries.py tests/unit/test_flowdef.py`

## 3. Shadow

- [ ] 3.1 Add the shadow, the journal line and the feature (REQ-649, REQ-650, REQ-651; design Decisions 3–7).
  - `app/flowshadow.py` (new):
    - `machine()`: the `FlowMachine` from `flowdef.TICKET`, `flowdef.BOUNDS` and the configured bound values, built once per process;
    - `observe(db, unit, before, outcome, after, *, record, flags)`: returns `None`, catches every `Exception` and logs `flow shadow: <ExceptionType>` once per type;
    - the last-seen memory with the `needs-human>dispatch` rule, the review-unit check of Decision 4 and forgetting at end nodes;
    - the four drift kinds, the log limit (one line per signature, 20 signatures, then the pointer line) and the journal line;
    - `OBSERVED` as in design Decision 3, with `needs-human>closed:closed` marked as made by a human;
    - `reset()` for tests, and the feature registration `flow-shadow` (`since` the next release, `default_on=True`, no keys, docs `docs/guide/how/flow-shadow.md, docs/reference/cli.md`).
  - `journal.py`: the type `flow-drift` in `_TYPES` and `append_flow_drift(...)`, which cuts `repo` and `unit` like other ids.
  - `hooks.py`: add `beads_orch.app.flowshadow` to `BUILTIN_FEATURE_MODULES` (project decision of 2026-11-05, ADR-0095 Decision 5); the PR says so.
  - Files: `src/beads_orch/app/flowshadow.py`, `src/beads_orch/journal.py`, `src/beads_orch/hooks.py`, `tests/unit/test_flowshadow.py` (new), `tests/unit/test_journal.py`.
  - Verify (unit, `observe` called directly with records and a temporary data directory): the REQ-651 scenarios as `test_req651_…`; "Review for a ticket elsewhere" of REQ-650 as `test_req650_…`; "Every edge has a site" of REQ-649 as `test_req649_…` (every code reference in `OBSERVED` is a dotted `<module>.<function>` that resolves); a raising engine logs once per type and `observe` returns `None`; the journal reader keeps `flow-drift` lines and skips a malformed one.
  - Gate: `python -m pytest -q tests/unit/test_flowshadow.py tests/unit/test_journal.py tests/unit/test_import_boundaries.py tests/unit/test_feature_registry.py`

## 4. Observation sites

- [ ] 4.1 Observe the work path (REQ-649, REQ-650; design Decisions 3 and 4).
  - `loop.py`: where a chosen ticket starts (`start>dispatch`, and `needs-human>dispatch` through the memory) and where its worktree is ready (`dispatch>implement`); `_recover_review` observes an adopted review unit.
  - `kinds.py`: `_process_work` observes `implement>post-run-checks`, `post-run-checks>attempt-gate`, `attempt-gate>implement`, `attempt-gate>review` and `attempt-gate>approval`, and the created review unit (`start → review`, outcome `review-requested`); `_fail` and `escalate` observe `attempt-gate>replan`, `attempt-gate>needs-human` and `review>needs-human`.
  - `gitops.py`: `finish_closed_replans` observes `replan>closed`.
  - Each call passes the counters before the code's own increment and the flags of design Decision 2, and carries a comment naming F2 (`beads-orch-r28a`). Update `OBSERVED` where the call sits in another function of the same module.
  - Files: `src/beads_orch/loop.py`, `src/beads_orch/kinds.py`, `src/beads_orch/gitops.py`, `src/beads_orch/app/flowshadow.py`, `tests/integration/test_flowshadow_sites.py` (new).
  - Verify (integration, fake `bd`, temporary git repos, the engine replaced by a recorder): each listed edge is observed once with the expected `before`, outcome and `after` for a ticket that takes it; "Review request" of REQ-650 as `test_req650_…`; "Shadow error changes nothing" of REQ-649 as `test_req649_…` for the work path (labels, status and record equal with a raising engine). The existing tests of `kinds` and `loop` pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_flowshadow_sites.py tests/unit/test_flowshadow.py tests/unit/test_flowdef.py tests/unit/test_loop_orphan_review.py`

- [ ] 4.2 Observe review, approval and merge (REQ-649, REQ-650; design Decisions 3 and 4).
  - `kinds.py`: `_process_review` observes the verdict edge for the ticket and for the review unit (`review>implement:changes_requested`, `review>approval:approved`).
  - `gitops.py`: `send_back` observes `post-run-checks>implement:base conflict`, `review>implement:base conflict`, `merge>implement:send-back` and `merge>needs-human:send-backs used up`; `hold_for_approval` and `merge_or_hold` observe `approval>merge` and `approval>human-approval`.
  - `cli.py`: `cmd_approve` observes `human-approval>merge` after the approval is stored.
  - `app/merge.py`: `finish_ticket` observes `merge>merged:into base` or `merge>merged:into integration branch` after the ticket is closed.
  - Files: `src/beads_orch/kinds.py`, `src/beads_orch/gitops.py`, `src/beads_orch/cli.py`, `src/beads_orch/app/merge.py`, `src/beads_orch/app/flowshadow.py`, `tests/integration/test_flowshadow_sites.py`.
  - Verify (integration, fake `bd`, temporary git repos, the engine replaced by a recorder): each listed edge is observed once for a ticket that takes it, the review unit's verdict is observed and the unit forgotten; "Shadow error changes nothing" of REQ-649 for the review, approval and merge path. The merge-service tests pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_flowshadow_sites.py tests/unit/test_flowshadow.py tests/unit/test_merge_service.py tests/unit/test_architecture_parity.py`

## 5. Report

- [ ] 5.1 Add `orch flow drift` (REQ-652; design Decision 7).
  - `cli.py`: the subcommand `drift` of `flow` with `--repo` and `--format text|json`, `skip_plugins=True`, reading `journal.read()` only; the grouping and rendering live in `app/flowshadow.py` (`report(lines, repo)`), the command prints them.
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/app/flowshadow.py`, `tests/unit/test_flow_drift_cli.py` (new).
  - Verify (unit, journal file in a temporary data directory, `cli.main` in-process): each scenario of REQ-652 as `test_req652_…`; the journal-off message; a unit key with control characters is printed escaped; the command takes no state lock (a held lock does not block it). `tests/unit/test_graph_cli.py` passes unchanged.
  - Gate: `python -m pytest -q tests/unit/test_flow_drift_cli.py tests/unit/test_graph_cli.py tests/unit/test_cli_help.py`

## 6. End to end

- [ ] 6.1 Show a clean shadow on a real loop flow (REQ-649; design Decision 5).
  - `tests/e2e/test_flow_shadow.py` (new): one ticket with the fake agent through a red gate, a retry, a review with changes requested, a second review that approves, and a merge into the base. Assert "Clean flow" of REQ-649 as `test_req649_…`: no `flow-drift` journal line and no `flow drift:` log line. If the flow shows a drift, fix the observation site or the rule of this change; a drift between `flowdef.TICKET` and the code itself is filed with `orch-agent backlog` and the scenario is not weakened.
  - Files: `tests/e2e/test_flow_shadow.py`, and fixes in `src/beads_orch/app/flowshadow.py` or `src/beads_orch/services/flowengine.py` if needed.
  - Verify (e2e, fake agent and fake `bd`): the new test passes; `tests/e2e/test_flow.py` passes unchanged.
  - Gate: `python -m pytest -q tests/e2e/test_flow_shadow.py tests/e2e/test_flow.py`

## 7. Docs

- [ ] 7.1 Update the architecture pages and the guide, and add the fragment.
  - `docs/architecture.md`: add `core/flow.py`, `services/flowengine.py` and `app/flowshadow.py` to the module map; describe the shadow, the observation sites and `orch flow drift`.
  - `docs/architecture-target.md`: F1 is done with a link to ADR-0139.
  - `docs/guide/how/flow-shadow.md` (new, the mechanism-guide layout, `Features: flow-shadow`): what the shadow does, when it acts (every ticket and review transition of `orch run`), what you see (the `flow drift:` log line, the journal line, `orch flow drift`), what you can decide (read the report; file a ticket per drift), details (ADR-0139, the spec `flow-engine`). Link it from `docs/guide/how/flow-graph.md` and `docs/guide/how/run-journal.md`; `docs/index.md` picks the page up by its glob.
  - `docs/reference/cli.md`: `orch flow drift` with its options and exit codes.
  - `changelog.d/+beads-orch-26ha.feature.md`: the flow engine runs the ticket flow in shadow mode and `orch flow drift` reports where `flowdef` and the code differ.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/guide/how/flow-shadow.md`, `docs/guide/how/flow-graph.md`, `docs/guide/how/run-journal.md`, `docs/reference/cli.md`, `changelog.d/+beads-orch-26ha.feature.md`.
  - Verify (unit): the docs-site, docs-reference and mechanism-guide tests pass with the feature `flow-shadow` covered, and `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/unit/test_mechanism_guide.py && towncrier build --draft --version 0.0.0`

## 8. Integration

- [ ] 8.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate flow-engine-shadow --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate flow-engine-shadow --strict`

## Workflow follow-up

- One week after the release, run `orch flow drift` on the system repo and each other repo. Report each signature with its count and an example unit, and file one ticket per signature that says whether `flowdef.TICKET` or the code is wrong. F2 (`beads-orch-r28a`) uses these tickets as its input.
- Over the same week, check the dispatcher log for `flow shadow: <ExceptionType>` lines. Any line is a bug of the shadow; file it.
- Over the same week, compare the `bd-calls` lines per pass with the week before. The change claims no saving and adds no `bd` call; a rise is a bug of design Decision 3.
