# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-727 to REQ-732; the MODIFIED requirement keeps REQ-712;
- ADR number ADR-0169.

Where the tests go:
- **Unit:** the pure service (`tests/unit/test_sizebudget_service.py`): parsing, line count, the four findings and the excess; the repo ratchet (`tests/unit/test_size_budget.py`, reads the working tree in-process); the config keys (`tests/unit/test_config_size_debt.py`); the doctor warnings and the feature; the boundary test (`tests/unit/test_debt_boundary.py`). No process starts.
- **Integration:** the tree line-count helper and the detector against a temporary git repo with the fake `bd` and a journal file (`tests/integration/test_size_debt.py`).
- **e2e:** none. Every requirement is shown by a lower tier; the pass trigger is already driven by the debt-framework tests.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data.

Task 2.2 depends on 2.1. Task 3.1 depends on 2.1. Task 3.2 depends on 3.1 and 2.1. Task 4.1 depends on 2.2 and 3.2. Task 5.1 depends on every task of sections 1 to 4.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0169-size-debt.md` and the security index.
  - The ADR records design Decisions 1–6 with their rejected alternatives, the invariants and the risks; the facts of the proposal's Why (4,158 and 3,615 lines on 2026-11-01; the 2026-11-12 measurement: 14 src files over 1,000 lines with 6,676 lines over, 4 test files over 1,500 lines with 3,590 over); that no saving is claimed; the candidate `beads-orch-tofk` and its remaining part (the proposal's Coverage line); REQ-727 to REQ-732, the capability `size-debt` and the MODIFIED REQ-712.
  - It builds on ADR-0166 (debt framework, adds a fourth detector), ADR-0119 Decision 6 (a rule recorded in the repo and checked in the gate), ADR-0150 (reading one blob at a revision) and ADR-0095 (feature registration). Add a dated one-line note to ADR-0166 that `size-debt` is a detector of it.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0169` and the areas `debt` and `architecture`.
  - `docs/security/security-requirements.md`: index lines for REQ-727 to REQ-732 as `size-debt: <requirement name>`. No risk is added: the budget file is parsed into known keys within bounds and reaches ticket text only as escaped JSON, the same path as ADR-0166's data blocks.
  - Files: `docs/adr/0169-size-debt.md`, `docs/adr/0166-debt-framework.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The budget and the ratchet

- [ ] 2.1 The pure service (REQ-727, REQ-728).
  - `src/beads_orch/services/sizebudget.py` (new), standard library and `core` only: `Budget`, `Group`, `Entry`, `Violation` (kind `over`, `stale`, `loose` or `reason`, path, lines, budget, message naming the fix) and `FileExcess`; `parse(text)` with `tomllib`, the keys and bounds of design Decision 1, an unknown key or wrong value raising `ValueError` naming the key; `group_of(path, budget)` (first match, `fnmatch.fnmatchcase`); `count_lines(data)`; `check(sizes, budget)` and `excess(sizes, budget)` of REQ-728.
  - Files: `src/beads_orch/services/sizebudget.py`, `tests/unit/test_sizebudget_service.py`.
  - Verify (unit): every scenario of REQ-727 and REQ-728 as `test_req727_…`/`test_req728_…`; `tests/unit/test_import_boundaries.py` passes.
  - Gate: `python -m pytest -q tests/unit/test_sizebudget_service.py tests/unit/test_import_boundaries.py`

- [ ] 2.2 orch's own budget and gate test (REQ-729).
  - `size-budget.toml` (new, repo root): `slack = 50`, groups `src/*.py` 1000 and `tests/*.py` 1500, and one entry per file over its limit on the task's base, with its current line count and the reason `recorded at ratchet start (debt-size-detector); reduce through the size-debt candidate`. Generate the entries by measuring, never by copying the proposal's numbers.
  - `tests/unit/test_size_budget.py` (new): walk `src/` and `tests/` of the working tree in-process (skipping `__pycache__`), count lines with `count_lines`, run `check` against `size-budget.toml`, and fail listing every violation's message. Name it `test_req729_size_budget_holds`.
  - Files: `size-budget.toml`, `tests/unit/test_size_budget.py`.
  - Verify (unit): the test passes on the task's base; a parametrized in-process case with a copied budget whose entry is one line below a file's count shows the REQ-729 scenario "A change grows a large module", and one with an entry 51 lines above shows "Budget kept tight".
  - Gate: `python -m pytest -q tests/unit/test_size_budget.py tests/unit/test_sizebudget_service.py`

## 3. The detector

- [ ] 3.1 Configuration, doctor and the git helper (REQ-730).
  - `platform/confkeys.py` and `platform/config.py`: `repos.*.size_budget` (repo-relative path without `..`, not absolute) and `repos.*.size_debt_target` (integer ≥ 0, default 0), errors naming the repo and the key; add the keys to `docs/reference/configuration.md` and the template `src/beads_orch/templates/orch.toml` as commented examples, as `flaky_debt_threshold` is.
  - `adapters/git/ops.py`: `tree_line_counts(cwd, rev, match)`: one `git ls-tree -r -z --full-tree <rev>`, only `100644`/`100755` blobs whose path `match` accepts, one `git cat-file --batch` over their ids, counts by `services.sizebudget.count_lines`; argument lists only.
  - `app/doctor.py`: the two warnings of REQ-730 (journal off; budget file absent or failing `parse` at the base tip, read with `_tree_file`). If `tests/unit/test_doctor_config_coverage.py` needs the key in its repo-shaped config, set it there as a test-only addition (decision of 2026-11-09) and say so in the PR.
  - Files: `src/beads_orch/platform/confkeys.py`, `src/beads_orch/platform/config.py`, `src/beads_orch/adapters/git/ops.py`, `src/beads_orch/app/doctor.py`, `src/beads_orch/templates/orch.toml`, `docs/reference/configuration.md`, `tests/unit/test_config_size_debt.py`, `tests/integration/test_size_debt.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit, integration): the REQ-730 scenarios "Path outside the repo", "Negative target" and "Budget file missing"; `tree_line_counts` on a temporary repo counts a committed file, ignores an uncommitted change and a symlink.
  - Gate: `python -m pytest -q tests/unit/test_config_size_debt.py tests/integration/test_size_debt.py tests/unit/test_doctor_config_coverage.py tests/unit/test_confkeys_defaults.py`

- [ ] 3.2 The detector, its filing and the feature (REQ-712, REQ-730, REQ-731, REQ-732).
  - `app/sizedebt.py` (new): `SIZE_DEBT` (`pass`, `candidate`, cap 1), `applies` when `size_budget` is set, `detect` per design Decisions 4 and 5 using `tree_line_counts`, `_tree_file`, `services.sizebudget` and `services.debt.candidate_text`; the in-memory last-tip result; the feature `size-debt` of Decision 6. Add `beads_orch.app.sizedebt` to `hooks.BUILTIN_FEATURE_MODULES`, and the PR says so (decision of 2026-11-05).
  - `app/debt.py`: register `SIZE_DEBT` in `_register_builtins`; let the filing function store a finding's `measured` in the entry for `size-debt`, and let the detector read it back from its entry (Decision 5). No other detector's behaviour changes.
  - `tests/unit/test_debt_boundary.py`: the label `size-debt` in the one-filing-path check and the registry list (REQ-712 MODIFIED).
  - Files: `src/beads_orch/app/sizedebt.py`, `src/beads_orch/app/debt.py`, `src/beads_orch/platform/hooks.py`, `tests/unit/test_debt_boundary.py`, `tests/integration/test_size_debt.py`.
  - Verify (unit, integration): both REQ-712 scenarios; the REQ-730 scenario "Feature registered"; every REQ-731 and REQ-732 scenario against a temporary git repo, the fake `bd` and a journal file, as `test_req731_…`/`test_req732_…`.
  - Gate: `python -m pytest -q tests/integration/test_size_debt.py tests/unit/test_debt_boundary.py tests/integration/test_debt_framework.py tests/unit/test_import_boundaries.py tests/unit/test_mechanism_guide.py`

## 4. Docs

- [ ] 4.1 Update the docs.
  - `docs/guide/how/size-debt.md` (new, feature `size-debt`): the five headings; the budget file, the ratchet findings, the detector, its candidate and refile rule, the two keys; ADR-0169 and the spec `size-debt` in `openspec/changes/debt-size-detector` as plain code text (decision of 2026-11-09). Keep it under the 4096-byte guard.
  - `docs/guide/how/debt.md`: `size-debt` in the list of detectors. `docs/agents/reviewer.md`: a raised entry in a size budget needs a reason that holds, and a new entry is debt the change adds. `docs/architecture.md`: the module table (`services/sizebudget.py`, `app/sizedebt.py`, the changed `app/debt.py` and `adapters/git/ops.py`), the state table (`measured` in `debt.size-debt`) and the list of orch-created tickets. `docs/reference/labels.md`: the label `size-debt`; extend the scanner in `tests/unit/test_docs_labels.py` only if needed, as the answered decision for `app/archreview.py` allows.
  - `changelog.d/+beads-orch-0bpdv.feature.md`: the size budget, the ratchet test and the `size-debt` detector with its two keys.
  - Files: the docs above, `tests/unit/test_docs_labels.py` if needed, and the fragment.
  - Verify (unit): the docs-site, mechanism-guide, extending, labels and requirement-index tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py tests/unit/test_extending.py tests/unit/test_docs_labels.py tests/unit/test_req_index.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate debt-size-detector --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate debt-size-detector --strict`

## Workflow follow-up

- After the release, set `size_budget = "size-budget.toml"` in `[repos.beads-orch]` of `orch.toml` and choose `size_debt_target` (0 files the whole debt at once); run the unit tests that read `orch.toml` and `orch doctor` before merging the edit.
- On the first pass after that, check the log and `orch metrics --debt` for one `size-debt` filing, that the candidate is labelled `openspec-candidate` and `size-debt` at priority 1, and that its measured excess matches `tests/unit/test_size_budget.py`'s count at the same base tip.
- Over the first week, compare the median duration of merge passes in the journal before and after the detector was turned on; file a bug if it grew noticeably.
- Check that no change raised an entry in `size-budget.toml` without a reason the reviewer accepted.
