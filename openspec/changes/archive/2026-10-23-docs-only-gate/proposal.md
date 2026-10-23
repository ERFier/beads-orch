# Proposal

## Why

- **Docs-only tickets pay almost the whole integration merge gate.** Observed on 2026-10-21/22 in this repo:
  - the proposal `beads-orch-m5tx` (only `openspec/changes/…`) took 531 s;
  - `beads-orch-5qhn.1` (one new ADR) took 528 s, while its agent work took 80 s;
  - `beads-orch-5qhn.2` (test baseline notes) took 495 s.
  
  The code tickets `beads-orch-5qhn.3` and `beads-orch-5qhn.5` of the same change took 35–39 s each.
- **Cause.** `select_affected` in `tests/affected.py` returns `None` ("keep everything") unless every changed path passes `_acceptable`. `_acceptable` accepts only `.py` paths under `src/beads_orch` and `tests/{unit,integration,e2e}`. So any path under `docs/`, `openspec/` or `changelog.d/` selects the whole integration and e2e tiers. So does a Markdown file at the repository root. The same happens when a code ticket only adds a changelog fragment.
- **What a docs-only gate would still run** (measured on 2026-10-22 in the devcontainer, serial, without `pytest-xdist`):
  - `ruff check . && ruff format --check .`: under 1 s;
  - `pytest tests/unit`: 2412 passed in 19.7 s;
  - `pytest tests/integration/test_extending.py`: 4 passed in 1.0 s. This is the only integration or e2e module that reads a documentation path of the checkout (`changelog.d/` through `towncrier build --draft`, and `CHANGELOG.md`).
  
  The expected saving is therefore most of the ~500 s per docs-only ticket merge. This stays a hypothesis until task 4.1 measures a docs-only integration gate.
- **Which tests read repository files outside their temporary repos.** These integration and e2e modules locate the checkout from their own `__file__`:
  - `test_extending.py` reads `changelog.d/` and `CHANGELOG.md`;
  - `test_config_roles_reload.py` reads `orch.toml`;
  - `test_e2e_marker.py` and `test_tiers.py` read `pyproject.toml` and `tests/`;
  - `test_req_metrics.py` and `test_orch_stats.py` read `scripts/`;
  - `test_candidate_ranking.py` reads `src/beads_orch/templates`, and `test_prompts.py`, `test_req_agent_stdin.py` and `test_req_change_labels.py` read `src/beads_orch/prompts`;
  - the others use only `src/`, `tests/fakes/`, or a file next to themselves.
  
  Unit tests that read `docs/` or `README.md` always run under `--orch-affected`.

Candidates: beads-orch-cjnm

This change takes the candidate `beads-orch-cjnm` (skip the integration tests in the merge gate for docs-only changes).

Out of scope:
- Any change to `orch` itself (`src/beads_orch`), to the gate commands in `orch.toml`, to the full gate, or to the attempt gate.
- Narrowing the selection for other non-Python paths: `orch.toml`, `pyproject.toml`, `scripts/`, `tests/fakes/`, `tests/conftest.py`, `tests/affected.py`, and prompts or other non-Python files under `src/`. These keep selecting everything.

## What Changes

- **Documentation paths select only their readers.** These paths stop selecting the whole integration and e2e tiers:
  - `docs/**`;
  - `openspec/**`;
  - `changelog.d/**`;
  - a `*.md` file at the repository root.
  
  Such a path selects only the integration and e2e modules listed as readers of it. Today that is `tests/integration/test_extending.py`, for `changelog.d/**` and `CHANGELOG.md`. A changed source or test path in the same change is selected exactly as before.
- **The readers are a checked table.** `tests/affected.py` lists every integration and e2e module that locates the checkout from its own `__file__`, with the documentation paths it reads. That list may be empty. A unit test fails when such a module is missing from the table or when a listed module no longer exists. So a new test that reads `docs/` from the checkout cannot be deselected unnoticed.
- **Everything else stays as it is.** The selector still selects everything in these cases:
  - for any path outside the two Python patterns and the documentation paths, for example `src/beads_orch/prompts/*.md`, `orch.toml`, `pyproject.toml`, `tests/fakes/…` or `tests/conftest.py`;
  - for `conftest.py` and `__init__.py`;
  - for an empty list, `*`, or a suspicious entry (empty, absolute, `..`, backslash, U+FFFD);
  - for a deleted source file;
  - whenever `ORCH_GATE_SCOPE` is not `integration`.
- **ADR-0028 gets an amendment** for the rule, and the threat model's REQ-175 (b) and the GS22 row follow.

No new `orch.toml` key, state field, command, result field, hook event, kind or module. No change under `src/beads_orch`. Not BREAKING. No changelog fragment, because `tests/affected.py` is this repo's test harness and nothing changes for users.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `test-harness`: a documentation path (`docs/**`, `openspec/**`, `changelog.d/**`, root `*.md`) selects only the integration and e2e modules listed as its readers, instead of every test. Every integration or e2e module that reads the checkout is listed in that table.

## Impact

- **Test harness:** `tests/affected.py` (the documentation path class and the readers table in `select_affected`).
- **Tests:** `tests/unit/test_affected.py`. The case `[SRC_JOURNAL, "docs/x.md"]` moves from `test_req175_everything_selected` into a new test that asserts the narrower result. New cases cover documentation paths, readers, suspicious documentation paths, and the table guard.
- **Docs:** an amendment to `docs/adr/0028-gate-scope-and-test-debt.md`, and REQ-175 (b) and the GS22 row in `docs/security/threat-model.md`.
- **Invariants:** unchanged. The full `test_command` still runs at the change merge, at standalone merges and at the release, before anything reaches a base branch. The change touches no code under `src/beads_orch`: no push, no tag, no branch move and no hook behaviour changes. Tests stay offline.
