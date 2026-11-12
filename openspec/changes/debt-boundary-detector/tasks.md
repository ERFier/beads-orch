# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-733 to REQ-738; the MODIFIED requirement keeps REQ-712;
- ADR number ADR-0170.

Where the tests go:
- **Unit:** the pure service (`tests/unit/test_boundaries_service.py`): parsing, module names, the two crossing forms, what is not a crossing, the three findings; the repo ratchet (`tests/unit/test_private_names.py`, reads the working tree in-process); the config keys (`tests/unit/test_config_boundary_debt.py`); the doctor warnings and the feature; the boundary test (`tests/unit/test_debt_boundary.py`). No process starts.
- **Integration:** the blob reader and the detector against a temporary git repo with the fake `bd` and a journal file (`tests/integration/test_boundary_debt.py`).
- **e2e:** none. Every requirement is shown by a lower tier; the pass trigger is already driven by the debt-framework tests.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data.

This change shares REQ-712, `app/debt.py`, `adapters/git/ops.py` and `tests/unit/test_debt_boundary.py` with the change `debt-size-detector` (design Decision 8). Where that change's code is already on the task's base, extend it (its `measured` handling, its blob reader) instead of adding a second one; where it is not, add the same for `boundary-debt` only.

Task 2.2 depends on 2.1. Task 3.1 depends on 2.1. Task 3.2 depends on 3.1 and 2.1. Task 4.1 depends on 2.2 and 3.2. Task 5.1 depends on every task of sections 1 to 4.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0170-boundary-debt.md` and the security index.
  - The ADR records design Decisions 1–8 with their rejected alternatives, the invariants and the risks; the facts of the proposal's Why (`beads-orch-x6g9`; 0 layer violations and 338 private cross-module names across 118 module pairs by 60 modules at `develop` 9708fb9d on 2026-11-12; the legacy layer emptied by ADR-0168); that no saving is claimed; the candidate `beads-orch-ry7l` and its remaining part (the proposal's Coverage line); REQ-733 to REQ-738, the capability `boundary-debt` and the MODIFIED REQ-712.
  - It builds on ADR-0166 (debt framework, adds a detector), ADR-0119 Decision 6 and ADR-0168 (layer rules in the gate), ADR-0169 (the size-debt detector it mirrors), ADR-0150 (reading one blob at a revision) and ADR-0095 (feature registration). Add a dated one-line note to ADR-0166 that `boundary-debt` is a detector of it.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0170` and the areas `debt` and `architecture`.
  - `docs/security/security-requirements.md`: index lines for REQ-733 to REQ-738 as `boundary-debt: <requirement name>`. No risk is added: the budget file and the sources are parsed (`tomllib`, `ast.parse`), never imported or run, and reach ticket text only as escaped JSON, the same path as ADR-0166's data blocks.
  - Files: `docs/adr/0170-boundary-debt.md`, `docs/adr/0166-debt-framework.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The budget and the ratchet

- [ ] 2.1 The pure service (REQ-733, REQ-734).
  - `src/beads_orch/services/boundaries.py` (new), standard library and `core` only: `Budget`, `Allow`, `Crossing` (module, owner, name), `Violation` (kind `new`, `stale` or `reason`, module, owner, name, message naming the fix); `parse(text)` with `tomllib`, the keys and bounds of design Decision 1, an unknown key, a wrong value or a pair twice raising `ValueError` naming the key or pair; `module_of(path, roots)`; `crossings(sources)` per design Decision 2, returning the crossings and the modules that failed `ast.parse`; `check(found, budget)` of REQ-734.
  - Files: `src/beads_orch/services/boundaries.py`, `tests/unit/test_boundaries_service.py`.
  - Verify (unit): every scenario of REQ-733 and REQ-734 as `test_req733_…`/`test_req734_…`, plus a dotted chain `a.b._x` and `getattr` not counted; `tests/unit/test_import_boundaries.py` passes.
  - Gate: `python -m pytest -q tests/unit/test_boundaries_service.py tests/unit/test_import_boundaries.py`

- [ ] 2.2 orch's own budget and gate test (REQ-735).
  - `boundary-budget.toml` (new, repo root): `roots = ["src"]` and one `[[allow]]` entry per (module, owner) pair crossed on the task's base, names sorted, with the reason `recorded at ratchet start (debt-boundary-detector); reduce through the boundary-debt candidate`. Generate the entries with the service, never by copying the proposal's numbers; sort entries by module, then owner.
  - `tests/unit/test_private_names.py` (new): read every `.py` file under `src/` of the working tree in-process (skipping `__pycache__`), run `crossings` and `check` against `boundary-budget.toml`, and fail listing every violation's message. Name it `test_req735_private_name_budget_holds`.
  - Files: `boundary-budget.toml`, `tests/unit/test_private_names.py`.
  - Verify (unit): the test passes on the task's base; parametrized in-process cases with a copied budget, one without a name the sources cross and one with an extra name, show the REQ-735 scenarios "A change uses another module's private name" and "Budget kept tight".
  - Gate: `python -m pytest -q tests/unit/test_private_names.py tests/unit/test_boundaries_service.py`

## 3. The detector

- [ ] 3.1 Configuration, doctor and the blob reader (REQ-736).
  - `platform/confkeys.py` and `platform/config.py`: `repos.*.boundary_budget` (repo-relative path without `..`, not absolute) and `repos.*.boundary_debt_target` (integer ≥ 0, default 0), errors naming the repo and the key; add the keys to `docs/reference/configuration.md` and the template `src/beads_orch/templates/orch.toml` as commented examples, as `flaky_debt_threshold` is.
  - `adapters/git/ops.py`: a public `tree_sources(cwd, rev, roots, suffix=".py", max_bytes=1_000_000)`: one `git ls-tree -r -z --full-tree <rev> -- <roots…>`, only `100644`/`100755` blobs with the suffix, one `git cat-file --batch` over their ids, returning path to text (UTF-8 with replacement) and the skipped paths over `max_bytes`; argument lists only. Share the reader with `tree_line_counts` if that exists on the base.
  - `app/doctor.py`: the two warnings of REQ-736 (journal off; budget file absent or failing `parse` at the base tip, read with the one-blob reader of ADR-0150). If `tests/unit/test_doctor_config_coverage.py` needs the key in its repo-shaped config, set it there as a test-only addition (decision of 2026-11-09) and say so in the PR.
  - Files: `src/beads_orch/platform/confkeys.py`, `src/beads_orch/platform/config.py`, `src/beads_orch/adapters/git/ops.py`, `src/beads_orch/app/doctor.py`, `src/beads_orch/templates/orch.toml`, `docs/reference/configuration.md`, `tests/unit/test_config_boundary_debt.py`, `tests/integration/test_boundary_debt.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit, integration): the REQ-736 scenarios "Path outside the repo", "Negative target" and "Budget file missing"; `tree_sources` on a temporary repo returns a committed file, ignores an uncommitted change, a symlink and a file outside the roots, and skips a blob over the limit.
  - Gate: `python -m pytest -q tests/unit/test_config_boundary_debt.py tests/integration/test_boundary_debt.py tests/unit/test_doctor_config_coverage.py tests/unit/test_confkeys_defaults.py`

- [ ] 3.2 The detector, its filing and the feature (REQ-712, REQ-736, REQ-737, REQ-738).
  - `app/boundarydebt.py` (new): `BOUNDARY_DEBT` (`pass`, `candidate`, cap 1), `applies` when `boundary_budget` is set, `detect` per design Decisions 5 and 6 using `tree_sources`, the one-blob reader, `services.boundaries` and `services.debt.candidate_text`; the in-memory last-tip result; the feature `boundary-debt` of Decision 7. Add `beads_orch.app.boundarydebt` to `hooks.BUILTIN_FEATURE_MODULES`, and the PR says so (decision of 2026-11-05).
  - `app/debt.py`: register `BOUNDARY_DEBT` in `_register_builtins`; let the filing function store a finding's `measured` in the entry for `boundary-debt` and let the detector read it back (Decision 6), reusing the `size-debt` handling if it is on the base. No other detector's behaviour changes.
  - `tests/unit/test_debt_boundary.py`: the label `boundary-debt` in the one-filing-path check and in the registry list; assert `boundary-debt` is registered without asserting the absence of other detectors (Decision 8).
  - Files: `src/beads_orch/app/boundarydebt.py`, `src/beads_orch/app/debt.py`, `src/beads_orch/platform/hooks.py`, `tests/unit/test_debt_boundary.py`, `tests/integration/test_boundary_debt.py`.
  - Verify (unit, integration): both REQ-712 scenarios for `boundary-debt`; the REQ-736 scenario "Feature registered"; every REQ-737 and REQ-738 scenario against a temporary git repo, the fake `bd` and a journal file, as `test_req737_…`/`test_req738_…`.
  - Gate: `python -m pytest -q tests/integration/test_boundary_debt.py tests/unit/test_debt_boundary.py tests/integration/test_debt_framework.py tests/unit/test_import_boundaries.py tests/unit/test_mechanism_guide.py`

## 4. Docs

- [ ] 4.1 Update the docs.
  - `docs/guide/how/boundary-debt.md` (new, feature `boundary-debt`): the five headings; what a crossing is, the budget file, the ratchet findings, the detector, its candidate and refile rule, the two keys; ADR-0170 and the spec `boundary-debt` in `openspec/changes/debt-boundary-detector` as plain code text (decision of 2026-11-09). Keep it under the 4096-byte guard.
  - `docs/guide/how/debt.md`: `boundary-debt` in the list of detectors. `docs/agents/reviewer.md`: a name added to a boundary budget needs a reason that holds, and is debt the change adds. `docs/architecture.md`: the module table (`services/boundaries.py`, `app/boundarydebt.py`, the changed `app/debt.py` and `adapters/git/ops.py`), the state table (`measured` in `debt.boundary-debt`) and the list of orch-created tickets. `docs/reference/labels.md`: the label `boundary-debt`; extend the scanner in `tests/unit/test_docs_labels.py` only if needed, as the answered decision for `app/archreview.py` allows.
  - `changelog.d/+beads-orch-bdne1.feature.md`: the boundary budget, the ratchet test and the `boundary-debt` detector with its two keys.
  - Files: the docs above, `tests/unit/test_docs_labels.py` if needed, and the fragment.
  - Verify (unit): the docs-site, mechanism-guide, extending, labels and requirement-index tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py tests/unit/test_extending.py tests/unit/test_docs_labels.py tests/unit/test_req_index.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate debt-boundary-detector --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate debt-boundary-detector --strict`

## Workflow follow-up

- After the release, set `boundary_budget = "boundary-budget.toml"` in `[repos.beads-orch]` of `orch.toml` and choose `boundary_debt_target` (0 files the whole debt at once); run the unit tests that read `orch.toml` and `orch doctor` before merging the edit.
- On the first pass after that, check the log and `orch metrics --debt` for one `boundary-debt` filing, that the candidate is labelled `openspec-candidate` and `boundary-debt` at priority 1, and that its measured count matches the crossings `tests/unit/test_private_names.py` finds at the same base tip.
- After both `debt-size-detector` and this change are archived, check that REQ-712 in `openspec/specs/debt-framework/spec.md` lists `size-debt` and `boundary-debt`; file a bug if one is missing.
- Over the first week, compare the median duration of merge passes in the journal before and after the detector was turned on; file a bug if it grew noticeably.
- Check that no change added a name to `boundary-budget.toml` without a reason the reviewer accepted.
