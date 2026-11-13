# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-752 and REQ-753; the two MODIFIED `gate-debt` requirements stay unnumbered;
- ADR number ADR-0176.

Where the tests go:
- **Unit:** the pure trend helper (`tests/unit/test_debt_service.py`), the window helper and `budget_pick` (`tests/unit/test_journal_debt_windows.py`, new), the key and the doctor warning (`tests/unit/test_config_gate_trend.py`, new), the candidate text (`tests/unit/test_gate_debt_text.py`), the feature registrations (`tests/unit/test_mechanism_guide.py`). No process starts.
- **Integration:** filing, reuse and the review request with the fake `bd` and a journal file (`tests/integration/test_gate_debt.py`).
- **e2e:** none. The pass trigger is already driven by the debt-framework tests, and every requirement here is shown by a lower tier.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data.

Task 2.2 depends on 2.1. Task 3.1 depends on 2.2. Task 4.1 depends on 2.2 and 3.1. Task 5.1 depends on every task of sections 1 to 4.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0176-gate-debt-trend.md`.
  - The ADR records design Decisions 1–7 with their rejected alternatives and the risks; the facts of the proposal's Why (the user input of 2026-11-06 with the medians 460 s on 2026-10-29 and 738 s on 2026-11-01; the leftovers read at `develop` ca4a7680); that no saving is claimed; the candidate `beads-orch-vkyf` and its remaining part (the proposal's Coverage line); REQ-752, REQ-753 and the two MODIFIED `gate-debt` requirements.
  - It amends ADR-0028 Decision 6 and ADR-0166 Decision 1 (the design's `Amends:` line) and builds on ADR-0166 (debt framework), ADR-0049 (gate profile) and the architecture review's debt signal (REQ-697). Add a dated one-line note to ADR-0028 and ADR-0166 that ADR-0176 amends them.
  - `docs/security/security-requirements.md`: index lines for REQ-752 and REQ-753 as `gate-debt: <requirement name>`. No risk is added: the trend is numbers orch computes from its journal, and journal strings stay in the escaped block (REQ-715).
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0176` and the areas `debt` and `gate`.
  - Files: `docs/adr/0176-gate-debt-trend.md`, `docs/adr/0028-gate-scope-and-test-debt.md`, `docs/adr/0166-debt-framework.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The trend

- [ ] 2.1 The window helper, the trend helper and `budget_pick` (REQ-752, design Decisions 1 and 6).
  - `platform/journal.py`: `debt_windows(lines, repo, after, size) -> tuple[list[dict], list[dict]]` returns the newest window (equal to `debt_window`'s result) and the `size` gates of the same profile directly before it under the same filters, the second list empty when fewer exist; `debt_window` keeps its signature and result and may call it. Rename `_budget_pick` to `budget_pick` (same signature and result) and update every caller, including `app/debt.py`; keep no alias.
  - `services/debt.py`: pure `trend(previous, newest) -> dict | None` returning `previous_median_s`, `median_s`, `rise_pct` (rounded to whole numbers) and `window`, or `None` when either list is shorter than the other or empty, or the previous median is 0.
  - Files: `src/beads_orch/platform/journal.py`, `src/beads_orch/services/debt.py`, `src/beads_orch/app/debt.py`, `tests/unit/test_journal_debt_windows.py`, `tests/unit/test_debt_service.py`.
  - Verify (unit): the windows of "Rise below the target", "Too few gates for two windows" and "Previous window of another profile" as `test_req752_…`; `debt_window` returns the same list as before for the existing journal fixtures; `trend` for the medians 460/700 gives `rise_pct` 52, a falling median a negative rise, and a zero previous median `None`; no module outside `platform/journal.py` names `_budget_pick` (grep in the test).
  - Gate: `python -m pytest -q tests/unit/test_journal_debt_windows.py tests/unit/test_debt_service.py tests/unit/test_test_budget.py tests/unit/test_import_boundaries.py`

- [ ] 2.2 The key, the doctor warning and the trend finding (REQ-752, REQ-753, MODIFIED "A gate target is configured per repo" and "orch files one ticket when the gate exceeds its target").
  - `platform/confkeys.py` and `platform/config.py`: `repos.*.gate_trend_pct`, an integer from 1 to 1000 (a bool is rejected), checked in `_check_gate_target`, the error naming the repo and the key. `app/doctor.py`: the warning `gate_trend_pct has no effect without gate_target_s` for a repo that sets it without a target. If `tests/unit/test_doctor_config_coverage.py` needs the key in its repo-shaped config, set it there as a test-only addition (decision of 2026-11-09) and say so in the PR.
  - `app/debt.py`: `_detect_gate_debt` reads both windows through `debt_windows`; over the target it files as today; at most the target, with `gate_trend_pct` set and a rise above it, it returns one finding with the same group, key, title, cap and labels (design Decision 3), `measured` the newest median, `target` `gate_target_s`, `rank` the rise ratio. `gate_debt_text` takes the trend: the `trend` block key whenever a full previous window exists, and for a trend finding the `Target:` line and the first diagnosis line of design Decision 4; every other line stays as today.
  - Files: `src/beads_orch/platform/confkeys.py`, `src/beads_orch/platform/config.py`, `src/beads_orch/app/doctor.py`, `src/beads_orch/app/debt.py`, `tests/unit/test_config_gate_trend.py`, `tests/unit/test_gate_debt_text.py`, `tests/integration/test_gate_debt.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit, integration): the scenarios "Invalid trend" and "Trend without a target" (unit); every REQ-752 scenario with the fake `bd`, a journal file and the architecture-review state as `test_req752_…` (integration); every REQ-753 scenario on the text as `test_req753_…` (unit); the existing gate-debt tests pass unchanged, which shows "Below target or too few gates" with the trend off.
  - Gate: `python -m pytest -q tests/unit/test_config_gate_trend.py tests/unit/test_gate_debt_text.py tests/integration/test_gate_debt.py tests/integration/test_debt_framework.py tests/unit/test_doctor_config_coverage.py tests/unit/test_confkeys_defaults.py`

## 3. Ownership

- [ ] 3.1 Register the gate-debt and test-budget features in `app/debt.py`; fix the template comments (design Decision 5).
  - Move `Feature("gate-debt", …)` out of `app/loop/common.py` and `Feature("test-budget", …)` out of `app/gitops.py` into `app/debt.py`, keeping name, `since`, `docs`, `default_on` and `tunes`; `gate-debt` adds `repos.*.gate_trend_pct` to `tunes` and the summary `a gate slower than its target, or rising fast, files one candidate to speed it up`. If an EXEMPT entry in `tests/unit/test_mechanism_guide.py` covered `gate_trend_pct` after task 2.2, remove it (decision of 2026-11-05) and say so in the PR.
  - `templates/orch.toml` and `templates/orch-workspace.toml`: `gate_target_s` files one gate-debt candidate; `gate_debt_role` is ignored since the debt framework; a commented `gate_trend_pct` example (`# gate_trend_pct = 25   # also file it when the median rose more than 25 % over the previous window`).
  - Files: `src/beads_orch/app/debt.py`, `src/beads_orch/app/loop/common.py`, `src/beads_orch/app/gitops.py`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `tests/unit/test_mechanism_guide.py`.
  - Verify (unit): a test asserts that `gate-debt` and `test-budget` are registered with module `beads_orch.app.debt` and that `gate-debt` tunes `repos.*.gate_trend_pct`; the mechanism-guide, config-key and reference tests pass.
  - Gate: `python -m pytest -q tests/unit/test_mechanism_guide.py tests/unit/test_debt_boundary.py tests/unit/test_confkeys_defaults.py tests/unit/test_docs_reference.py tests/unit/test_import_boundaries.py`

## 4. Docs

- [ ] 4.1 Update the docs.
  - `docs/guide/how/gate-debt.md`: when the trend acts, what its candidate says, the key `gate_trend_pct` and the doctor warning; ADR-0176 linked in Details. Keep it under the 4096-byte guard (decision of 2026-11-08).
  - `docs/guide/how/debt.md`: `gate_trend_pct` among the gate-debt keys. `docs/reference/configuration.md`: `gate_trend_pct` next to `gate_target_window`, and the stale `gate_debt_role` text if any. `docs/reference/labels.md`: the `gate-debt` row also names the trend. `docs/architecture.md`: `debt_windows`, `budget_pick` and the feature registrations of `app/debt.py`.
  - `changelog.d/+beads-orch-x7qd5.feature.md`: the opt-in gate-time trend with `gate_trend_pct` and the `trend` data of the gate-debt candidate.
  - Files: the docs above and the fragment.
  - Verify (unit): the docs-site, mechanism-guide, labels and requirement-index tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py tests/unit/test_docs_labels.py tests/unit/test_req_index.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate debt-gate-test-migration --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate debt-gate-test-migration --strict`

## Workflow follow-up

- After the release, set `gate_trend_pct` in `[repos.beads-orch]` of `orch.toml` (a value above the gate noise `orch metrics --tests` shows, for example 25); run the unit tests that read `orch.toml` and `orch doctor` before merging the edit.
- Over the next two weeks, check the log and `orch metrics --debt`: a trend filing is one `gate-debt` row, its candidate carries `trend` and names the structural signal, and the architecture review recorded `debt:gate-debt`. Compare each trend filing with the journal's medians; file a bug if a filing came from overlapping gates rather than a rise of the alone gates.
- Check that no workspace still holds an open legacy gate-debt ticket with a `role:` label (`bd list --label gate-debt --status open`); when none does, propose the removal of the legacy compatibility named in the Coverage line as a candidate.
