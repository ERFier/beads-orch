# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-696 to REQ-703;
- ADR number ADR-0164.

Where the tests go:
- **Unit:** the service (`tests/unit/test_archreview_service.py`): the due rule, the input caps and `omitted`, the validation of `structural_debt` and the description texts. Also the config and feature tests and the rendered prompt. They run in-process and start no process.
- **Integration:** the subscriber and `request_review` with the debt checks, the per-pass filing, the path check and the empty commit, and the candidate filing at merge. These use temporary git repos, the fake `bd` and the fake agent (`tests/integration/test_archreview.py`).
- **e2e:** one test of the whole loop with the fakes (`tests/e2e/test_archreview_flow.py`): a change merge files the review, the fake reviewer changes the target and returns one finding, `orch approve` merges it, and the candidate is filed. No lower tier shows the chain from the event through approval to the merge.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data.

Task 2.2 depends on 2.1. Tasks 2.3, 2.4 and 2.5 depend on 2.2. Task 2.6 depends on 2.4 and 2.5. Task 3.1 depends on every task of section 2. Task 4.1 depends on every task of sections 1 to 3.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0164-architecture-review.md` and the security index.
  - The ADR records:
    - design Decisions 1–8 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why (ADR-0119's debt found in about 5 minutes once asked, the line counts of 2026-11-01, the six locally fixed bugs, the three debt checks that see no structure);
    - that no saving is claimed;
    - the candidate `beads-orch-uavf1`, its remaining part (bug clusters `beads-orch-9gxbb`, detectors `beads-orch-ypmp`, review levels `beads-orch-njiqa`) and the label `structural-debt` that `beads-orch-qy169` will read;
    - REQ-696 to REQ-703 and the capability `architecture-review`.
  - It builds on ADR-0028, ADR-0029, ADR-0113 (debt checks), ADR-0026 (`human_approval`), ADR-0095 (feature registration) and ADR-0119 (layers, events). Add a one-line note to ADR-0028, ADR-0029 and ADR-0113 that their checks now also call `request_review` (ADR-0164).
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0164` and the areas `architecture` and `debt`.
  - `docs/security/security-requirements.md`: index lines for REQ-696 to REQ-703, as `architecture-review: <requirement name>`. No risk is added. Agent output already becomes ticket text on the `orch backlog` and `new_threats` paths. REQ-699 and REQ-702 keep it inside escaped JSON, with labels, keys and priority set only by orch, and REQ-701 narrows what the agent may change.
  - Files: `docs/adr/0164-architecture-review.md`, the ADR-0028, ADR-0029 and ADR-0113 files in `docs/adr/`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The review

- [ ] 2.1 Settings and the feature (REQ-696).
  - `config.py`, `confkeys.py`: validate `[repos.<db>.architecture_review]` with `every`, `on`, `role`, `target`, `approval` and their defaults. The role is checked only when the review is on. Reload keeps the previous configuration on an error, as for every key.
  - `app/archreview.py` (new): register the feature `architecture-review` (`keys` `repos.*.architecture_review.every` and `.on`, `tunes` `.role`, `.target` and `.approval`, `prompts` `architecture-review.md`, default off), with a doctor `check` that warns when the review is on while the journal is off. Add `beads_orch.app.archreview` to `hooks.BUILTIN_FEATURE_MODULES`; the PR says so (decision of 2026-11-05).
  - Files: `src/beads_orch/config.py`, `src/beads_orch/confkeys.py`, `src/beads_orch/app/archreview.py`, `src/beads_orch/hooks.py`, `tests/unit/test_archreview_config.py`.
  - Verify (unit): every scenario of REQ-696 as `test_req696_…`, and the existing config-catalog, import-boundary and mechanism-guide tests pass. The guide page arrives in 3.1, so this task adds `architecture-review` to the guide test's exemptions only if that test requires it, and 3.1 removes it again.
  - Gate: `python -m pytest -q tests/unit/test_archreview_config.py tests/unit/test_import_boundaries.py tests/unit/test_mechanism_guide.py`

- [ ] 2.2 The pure service (REQ-697 due rule, REQ-699, REQ-702 validation).
  - `services/archreview.py` (new), standard library and `core` only. It holds:
    - the state entry reader (a malformed entry reads as empty);
    - `due(entry, every, on) -> bool`, and the reset after a filing;
    - `review_input(...)`, which builds the JSON block from given values with the caps of design Decision 4 and `omitted`;
    - the fixed ticket and candidate texts, with JSON written with escaping;
    - `findings(raw) -> (valid, invalid_indexes)` with the limits of REQ-702;
    - the candidate key `structural-debt:<db>:<key_part(title)>`.
  - Files: `src/beads_orch/services/archreview.py`, `tests/unit/test_archreview_service.py`.
  - Verify (unit): the due scenarios of REQ-697 (count reached, release with and without a change merge, debt not configured), the REQ-699 scenarios (escaped `TEST:` title, 900 files, known findings, first-review period), and the REQ-702 validation scenarios, each as `test_req<n>_…`.
  - Gate: `python -m pytest -q tests/unit/test_archreview_service.py tests/unit/test_import_boundaries.py`

- [ ] 2.3 Triggers (REQ-697, REQ-703).
  - `app/reactions.py`: the subscriber `architecture-review`. It counts a `UnitMerged` of a change unit into the repo's base and records `release` on a `released` run event, only for repos with the review on. It writes the `architecture_review` section of `state.json` atomically.
  - `app/archreview.py`: `request_review(db, reason)`, which never raises. Call it after a new ticket is created in the gate-debt check (`loop.py`, reason `gate-debt`), in `flakydebt.py` (`flaky-debt`) and in the test-debt filing of `gitops.py` (`test-debt`, only when the ticket is new).
  - Files: `src/beads_orch/app/reactions.py`, `src/beads_orch/app/archreview.py`, `src/beads_orch/loop.py`, `src/beads_orch/flakydebt.py`, `src/beads_orch/gitops.py`, `tests/integration/test_archreview.py`.
  - Verify (integration): the REQ-697 scenarios "Ticket merge does not count", "New gate-debt ticket" and "Reused test-debt ticket", the REQ-696 scenario "Off without the table", and the REQ-703 malformed-entry scenario. The existing event-reactions, gate-debt, flaky-debt and test-budget tests pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_archreview.py tests/unit/test_import_boundaries.py`

- [ ] 2.4 Filing the review ticket (REQ-698, REQ-699, REQ-703).
  - `app/archreview.py`: a step called once per pass from `loop.py`. For each repo whose review is due and has no open `architecture-review` ticket, it reads the input:
    - `git ls-files` and line counts at the base tip, skipping binary files;
    - the journal's full merge gates and flaky reruns of the period;
    - open debt tickets and the period's closed bugs and `structural-debt` candidates, through the existing `bd` readers;
    - the ADR files changed on the base in the period;
    - the decision records of the period.

    It then creates the ticket with `ensure_ticket` (key `architecture-review:<db>:<filed time>`), sets `human_approval` when `approval = "human"`, resets the entry and logs `architecture review: filed <id> (<triggers>)`. Every error is caught and logged, and the count and requests are kept.
  - Files: `src/beads_orch/app/archreview.py`, `src/beads_orch/loop.py`, `tests/integration/test_archreview.py`.
  - Verify (integration): the REQ-698 scenarios (filed, one open review, waits for a human under approval off, repo mode decides) and the REQ-703 scenario "bd fails while filing".
  - Gate: `python -m pytest -q tests/integration/test_archreview.py`

- [ ] 2.5 The prompt and the result (REQ-700, REQ-701, REQ-702 storage).
  - `prompts/architecture-review.md` (new): a new first line naming the **architecture reviewer**, the target document, the rule that only it may change, the input block as data, the `known` rule, the result field `structural_debt` with its limits and an example, and the shared run rules and result section.
  - `kinds.py`:
    - render that prompt for tickets labelled `architecture-review`;
    - after a `done` result, run the path check with the message `architecture review changed <paths>`;
    - commit with `allow_empty`;
    - validate `structural_debt` through the service, store the valid entries on the ticket record and append them to the notes as escaped JSON.
  - `tests/fakes/agent`: recognise the first line. Change the files of the work tree as the test asks (only the target, the target and another file, or nothing), and return `structural_debt` entries the test sets.
  - Files: `src/beads_orch/prompts/architecture-review.md`, `src/beads_orch/kinds.py`, `tests/fakes/agent`, `tests/unit/test_archreview_prompt.py`, `tests/integration/test_archreview.py`.
  - Verify: the REQ-700 scenarios (unit, rendered prompt, and fake agent recognition), the REQ-701 scenarios (integration), and the REQ-702 "Invalid entry" scenario (integration). The existing prompt first-line and fake-agent tests pass.
  - Gate: `python -m pytest -q tests/unit/test_archreview_prompt.py tests/integration/test_archreview.py`

- [ ] 2.6 Candidates at the merge (REQ-702, REQ-703).
  - The subscriber `architecture-review` also takes a `UnitMerged` of a ticket with stored `structural_debt`. It files each finding with `ensure_ticket` (labels `openspec-candidate` and `structural-debt`, priority 2, type `task`, no parent, the key from the service), notes the filed ids on the review ticket and clears the stored field. Errors are caught and logged.
  - `tests/e2e/test_archreview_flow.py`: one test of the whole flow (see "Where the tests go").
  - Files: `src/beads_orch/app/reactions.py`, `src/beads_orch/app/archreview.py`, `tests/integration/test_archreview.py`, `tests/e2e/test_archreview_flow.py`.
  - Verify: the REQ-702 scenarios "Review closed without merge", "Same finding again" and "Text from the agent" (integration), and "Findings filed after approval" (e2e).
  - Gate: `python -m pytest -q tests/integration/test_archreview.py tests/e2e/test_archreview_flow.py`

## 3. Docs

- [ ] 3.1 Update the docs.
  - `docs/guide/how/architecture-review.md` (new, under 4096 bytes, `Features: \`architecture-review\``): what it does, when it acts (the triggers and the "one change merge" bound), what you see (the ticket, `orch pending`, the candidates after the merge), what you can decide (the five keys), and Details (ADR-0164 and the spec named as plain code text while the change is unarchived, decision of 2026-11-09). Remove any guide-test exemption that 2.1 added.
  - `docs/reference/configuration.md`, `docs/reference/labels.md` (`architecture-review`, `structural-debt`), `docs/reference/result-file.md` (`structural_debt`) and `docs/reference/prompts.md` (`architecture-review.md`).
  - `docs/architecture.md`: `services/archreview.py` and `app/archreview.py` in the module map, and the subscriber in the reactions paragraph.
  - `docs/extending.md`: a debt detector calls `app.archreview.request_review(db, reason)` after it creates a new ticket.
  - `changelog.d/+beads-orch-uavf1.feature.md`: one fragment.
  - Files: the files above.
  - Verify (unit): the docs-site, mechanism-guide, extending and requirement-index tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py tests/unit/test_extending.py tests/unit/test_req_index.py`

## 4. Integration

- [ ] 4.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate architecture-review --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate architecture-review --strict`

## Workflow follow-up

- After the release, the operator chooses the count and turns the review on for this repo in `orch.toml`: `[repos.beads-orch.architecture_review]` with `every = <N>` and `on = ["release", "debt"]`, keeping the defaults `role = "arch"`, `target = "docs/architecture-target.md"` and `approval = "human"`. Run the unit tests that read `orch.toml` and `orch doctor` before merging that edit.
- After the first three reviews, report per review the triggers, the size of the input block, the agent's tokens and duration from the journal, the number of findings, and how many became candidates. File a bug for any finding that repeats a `known` entry.
