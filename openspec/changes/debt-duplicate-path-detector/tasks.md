# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-739 to REQ-744; the MODIFIED requirement keeps REQ-712;
- ADR number ADR-0173.

Where the tests go:
- **Unit:** the pure service (`tests/unit/test_singlepaths_service.py`): parsing, the three matchers, what is not a call site, the five findings; the repo ratchet (`tests/unit/test_single_paths.py`, reads the working tree in-process); the config keys (`tests/unit/test_config_path_debt.py`); the doctor warnings and the feature; the boundary test (`tests/unit/test_debt_boundary.py`). No process starts.
- **Integration:** the detector against a temporary git repo with the fake `bd` and a journal file (`tests/integration/test_path_debt.py`).
- **e2e:** none. Every requirement is shown by a lower tier; the pass trigger is already driven by the debt-framework tests.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data.

This change shares REQ-712, `app/debt.py`, `adapters/git/ops.py` (`tree_sources`), the module naming of `services/boundaries.py` and `tests/unit/test_debt_boundary.py` with the changes `debt-size-detector` and `debt-boundary-detector` (design Decisions 4, 7 and 9). Where their code is already on the task's base, use and extend it (`tree_sources`, `module_of`, the `measured` handling) instead of adding a second one; where it is not, add the same for `path-debt` only, in the place and with the signature those changes specify.

Task 2.2 depends on 2.1. Task 3.1 depends on 2.1. Task 3.2 depends on 3.1 and 2.1. Task 4.1 depends on 2.2 and 3.2. Task 5.1 depends on every task of sections 1 to 4.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0173-path-debt.md` and the security index.
  - The ADR records design Decisions 1–9 with their rejected alternatives, the invariants and the risks; the facts of the proposal's Why (`beads-orch-x6g9`; the eight per-operation boundary tests; at `develop` d8a37c55 on 2026-11-12: 2 hand-written atomic replaces, 2 process starts and 1 direct `bd_create` outside their owners, and `merge_into` called only by `services/merge.py`); that no saving is claimed; the candidate `beads-orch-1h93` and its remaining part (the proposal's Coverage line); REQ-739 to REQ-744, the capability `path-debt` and the MODIFIED REQ-712.
  - It builds on ADR-0166 (debt framework, adds a detector), ADR-0119 (single paths of the target architecture), ADR-0169 and ADR-0170 (the size and boundary detectors it mirrors and shares `tree_sources` with), ADR-0150 (reading one blob at a revision) and ADR-0095 (feature registration). Add a dated one-line note to ADR-0166 that `path-debt` is a detector of it.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0173` and the areas `debt` and `architecture`.
  - `docs/security/security-requirements.md`: index lines for REQ-739 to REQ-744 as `path-debt: <requirement name>`. No risk is added: the registry and the sources are parsed (`tomllib`, `ast.parse`), never imported or run, and reach ticket text only as escaped JSON, the same path as ADR-0166's data blocks.
  - Files: `docs/adr/0173-path-debt.md`, `docs/adr/0166-debt-framework.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The registry and the ratchet

- [ ] 2.1 The pure service (REQ-739, REQ-740).
  - `src/beads_orch/services/singlepaths.py` (new), standard library and `core` only: `Registry`, `Operation`, `Allow`, `Site` (operation, module, lines), `Violation` (kind `new`, `stale`, `reason`, `unknown` or `unmatched`, operation, module, message naming the fix); `parse(text)` with `tomllib`, the keys and bounds of design Decision 1, an unknown key, a wrong value, an operation without a matcher, an operation name or a pair twice raising `ValueError` naming the key, operation or pair; `sites(sources, registry)` per design Decision 2 (relative imports resolved like `tests/unit/test_import_boundaries.py`), returning the call sites and the modules that failed `ast.parse`; `check(sites, registry)` of REQ-740; `second_paths(sites, registry)`. Use `services.boundaries.module_of` if it is on the base; otherwise add `module_of(path, roots)` here.
  - Files: `src/beads_orch/services/singlepaths.py`, `tests/unit/test_singlepaths_service.py`.
  - Verify (unit): every scenario of REQ-739 and REQ-740 as `test_req739_…`/`test_req740_…`, plus `from os import replace` then `replace(...)`, a relative import of a `calls` name, a `literals` string that is a dict key or a keyword argument value not matched, `getattr(os, "replace")` not matched, and an `unknown` and a `reason` finding; `tests/unit/test_import_boundaries.py` passes.
  - Gate: `python -m pytest -q tests/unit/test_singlepaths_service.py tests/unit/test_import_boundaries.py`

- [ ] 2.2 orch's own registry and gate test (REQ-741).
  - `path-registry.toml` (new, repo root): `roots = ["src"]`, the four operations of design Decision 5 with their matchers, owners and a `why` each, and one `[[allow]]` entry per second path found on the task's base with the reason `recorded at registry start (debt-duplicate-path-detector); remove through the path-debt candidate`. Generate the entries with the service, never by copying the proposal's numbers; sort them by operation, then caller. If an operation is `unmatched` on the base, stop and ask instead of dropping it.
  - `tests/unit/test_single_paths.py` (new): read every `.py` file under `src/` of the working tree in-process (skipping `__pycache__`), run `sites` and `check` against `path-registry.toml`, and fail listing every violation's message. Name it `test_req741_single_paths_hold`.
  - Files: `path-registry.toml`, `tests/unit/test_single_paths.py`.
  - Verify (unit): the test passes on the task's base; parametrized in-process cases with a copied registry and sources, one with an added `subprocess.run` caller and one without an allowed caller's call, show the REQ-741 scenarios "A change adds a second path" and "Registry kept tight".
  - Gate: `python -m pytest -q tests/unit/test_single_paths.py tests/unit/test_singlepaths_service.py`

## 3. The detector

- [ ] 3.1 Configuration, doctor and the source reader (REQ-742).
  - `platform/confkeys.py` and `platform/config.py`: `repos.*.path_registry` (repo-relative path without `..`, not absolute) and `repos.*.path_debt_target` (integer ≥ 0, default 0), errors naming the repo and the key; add the keys to `docs/reference/configuration.md` and the template `src/beads_orch/templates/orch.toml` as commented examples, as `flaky_debt_threshold` is.
  - `adapters/git/ops.py`: use `tree_sources` if `debt-boundary-detector` has added it; otherwise add it with that change's signature and behaviour (`tree_sources(cwd, rev, roots, suffix=".py", max_bytes=1_000_000)`: one `git ls-tree -r -z --full-tree <rev> -- <roots…>`, only `100644`/`100755` blobs with the suffix, one `git cat-file --batch`, path to UTF-8 text with replacement and the skipped paths; argument lists only).
  - `app/doctor.py`: the two warnings of REQ-742 (journal off; registry absent or failing `parse` at the base tip, read with the one-blob reader of ADR-0150). If `tests/unit/test_doctor_config_coverage.py` needs the key in its repo-shaped config, set it there as a test-only addition (decision of 2026-11-09) and say so in the PR.
  - Files: `src/beads_orch/platform/confkeys.py`, `src/beads_orch/platform/config.py`, `src/beads_orch/adapters/git/ops.py`, `src/beads_orch/app/doctor.py`, `src/beads_orch/templates/orch.toml`, `docs/reference/configuration.md`, `tests/unit/test_config_path_debt.py`, `tests/integration/test_path_debt.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit, integration): the REQ-742 scenarios "Path outside the repo", "Negative target" and "Registry file missing"; if this task adds `tree_sources`, it returns a committed file and ignores an uncommitted change, a symlink and a file outside the roots on a temporary repo.
  - Gate: `python -m pytest -q tests/unit/test_config_path_debt.py tests/integration/test_path_debt.py tests/unit/test_doctor_config_coverage.py tests/unit/test_confkeys_defaults.py`

- [ ] 3.2 The detector, its filing and the feature (REQ-712, REQ-742, REQ-743, REQ-744).
  - `app/pathdebt.py` (new): `PATH_DEBT` (`pass`, `candidate`, cap 1), `applies` when `path_registry` is set, `detect` per design Decisions 6 and 7 using `tree_sources`, the one-blob reader, `services.singlepaths` and `services.debt.candidate_text`; the in-memory last-tip result; the feature `path-debt` of Decision 8. Add `beads_orch.app.pathdebt` to `hooks.BUILTIN_FEATURE_MODULES`, and the PR says so (decision of 2026-11-05).
  - `app/debt.py`: register `PATH_DEBT` in `_register_builtins`; let the filing function store a finding's `measured` in the entry for `path-debt` and let the detector read it back (Decision 7), reusing the `size-debt`/`boundary-debt` handling if it is on the base. No other detector's behaviour changes.
  - `tests/unit/test_debt_boundary.py`: the label `path-debt` in the one-filing-path check and in the registry list; assert `path-debt` is registered without asserting the absence of other detectors (Decision 9). If `tests/unit/test_docs_labels.py` needs the label at the `('debt', 'file_findings')` site, extend that `KNOWN_SITES` entry (decision of 2026-11-12).
  - Files: `src/beads_orch/app/pathdebt.py`, `src/beads_orch/app/debt.py`, `src/beads_orch/platform/hooks.py`, `tests/unit/test_debt_boundary.py`, `tests/integration/test_path_debt.py`, `tests/unit/test_docs_labels.py`.
  - Verify (unit, integration): both REQ-712 scenarios for `path-debt`; the REQ-742 scenario "Feature registered"; every REQ-743 and REQ-744 scenario against a temporary git repo, the fake `bd` and a journal file, as `test_req743_…`/`test_req744_…`.
  - Gate: `python -m pytest -q tests/integration/test_path_debt.py tests/unit/test_debt_boundary.py tests/integration/test_debt_framework.py tests/unit/test_import_boundaries.py tests/unit/test_mechanism_guide.py`

## 4. Docs

- [ ] 4.1 Update the docs.
  - `docs/guide/how/path-debt.md` (new, feature `path-debt`): the five headings; what an operation, an owner and a second path are, the registry file and its three matchers, the five ratchet findings, the detector, its candidate and refile rule, the two keys; ADR-0173 and the spec `path-debt` in `openspec/changes/debt-duplicate-path-detector` as plain code text (decision of 2026-11-09). Keep it under the 4096-byte guard.
  - `docs/guide/how/debt.md`: `path-debt` in the list of detectors. `docs/agents/reviewer.md`: an `[[allow]]` entry or an owner added to a path registry needs a reason that holds, and is a second path the change adds. `docs/architecture.md`: the module table (`services/singlepaths.py`, `app/pathdebt.py`, the changed `app/debt.py`), the state table (`measured` in `debt.path-debt`) and the list of orch-created tickets. `docs/reference/labels.md`: the label `path-debt`.
  - `changelog.d/+beads-orch-l5r2j.feature.md`: the path registry, the ratchet test and the `path-debt` detector with its two keys.
  - Files: the docs above and the fragment.
  - Verify (unit): the docs-site, mechanism-guide, extending, labels and requirement-index tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py tests/unit/test_extending.py tests/unit/test_docs_labels.py tests/unit/test_req_index.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate debt-duplicate-path-detector --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate debt-duplicate-path-detector --strict`

## Workflow follow-up

- After the release, set `path_registry = "path-registry.toml"` in `[repos.beads-orch]` of `orch.toml` and choose `path_debt_target` (0 files the whole debt at once); run the unit tests that read `orch.toml` and `orch doctor` before merging the edit.
- On the first pass after that, check the log and `orch metrics --debt` for one `path-debt` filing, that the candidate is labelled `openspec-candidate` and `path-debt` at priority 1, and that its measured count matches the second paths `tests/unit/test_single_paths.py` finds at the same base tip.
- After `debt-size-detector`, `debt-boundary-detector` and this change are archived, check that REQ-712 in `openspec/specs/debt-framework/spec.md` lists `size-debt`, `boundary-debt` and `path-debt`; file a bug if one is missing.
- Over the first week, compare the median duration of merge passes in the journal before and after the detector was turned on; file a bug if it grew noticeably.
- Check that no change added an `[[allow]]` entry or an owner to `path-registry.toml` without a reason the reviewer accepted.
