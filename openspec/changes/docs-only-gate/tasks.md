# Tasks

## 1. Decision record

- [ ] 1.1 Add the section "Amendment (docs-only-gate): documentation paths select only their readers" to `docs/adr/0028-gate-scope-and-test-debt.md`, after the `beads-orch-g2f5` amendment. It covers design Decisions 1 and 2 with their rejected alternatives, and names the candidate `beads-orch-cjnm`. In `docs/security/threat-model.md`, update REQ-175 (b) and its test column, and the GS22 row (design Decision 3).
  - Verify: the amendment says that the change touches only `tests/affected.py`, tests and docs, adds no `orch.toml` key and is not BREAKING. REQ-175 (b) and GS22 list the documentation paths as the one narrowing and keep every other everything-selected case.

## 2. Selector

- [ ] 2.1 In `tests/affected.py`, add the documentation path class (design Decision 1) and the readers table (Decision 2). Initially it lists every integration and e2e module that locates the checkout, with `("changelog.d/", "CHANGELOG.md")` for `tests/integration/test_extending.py` and `()` for the others. `select_affected` accepts a change whose paths are each a documentation path or a path `_acceptable` accepts. Documentation paths add only the readers that exist and match. Every other rule stays unchanged: the entry checks, `conftest.py`/`__init__.py`, the deleted-source rule and the CLI closure. Read only with `ast`, as before.
  - Verify: `pytest tests/unit/test_affected.py` passes, and every case of `test_req175_everything_selected` other than `[SRC_JOURNAL, "docs/x.md"]` still returns `None`.

## 3. Tests

- [ ] 3.1 In `tests/unit/test_affected.py`, move the case `[SRC_JOURNAL, "docs/x.md"]` out of `test_req175_everything_selected` into a new `req("REQ-175")` test. It asserts that the result equals the selection of `[SRC_JOURNAL]` alone. Parametrize the new test with these cases:
  - documentation only (`docs/adr/0099-x.md`, `openspec/changes/x/proposal.md`, `README.md`): `frozenset()`;
  - `changelog.d/+x.added.md` and `CHANGELOG.md` with a reader written to `tmp_path`: the reader only;
  - a listed reader that does not exist in `tmp_path`: not selected.
  
  Add to `test_req175_everything_selected` these cases, which must keep returning `None`:
  - `src/beads_orch/prompts/worker.md`, `tests/fakes/README.md` and `orch.toml`;
  - `docs/../src/beads_orch/cli.py`, `/docs/x.md`, `docs\\x.md` and `docs/�.md`;
  - the bare names `docs` and `openspec`.
  
  Extend existing tests instead of adding near-copies.
  - Verify: `pytest tests/unit/test_affected.py` passes, and no assertion of an existing test was removed or loosened.
- [ ] 3.2 Add the table guard of design Decision 2 to `tests/unit/test_affected.py`. It parses the checkout's `tests/integration` and `tests/e2e` with `ast` and asserts that the modules locating the checkout equal the table's keys. Its failure message names the missing or stale module. Also add a case that writes such a module to `tmp_path` and shows that the detection finds it.
  - Verify: `pytest tests/unit/test_affected.py` passes on the change branch. Removing one key from the table locally makes the guard fail with that module's name; do not commit that edit.

## 4. Measurement and integration

- [ ] 4.1 Measure the saving claimed in the proposal's Why on the same machine, back to back. Run this repo's `integration_test_command` with `ORCH_GATE_SCOPE=integration` and an `ORCH_GATE_CHANGED` file. Use two paths lists: (a) `docs/adr/0028-gate-scope-and-test-debt.md` alone, and (b) that path plus `changelog.d/+x.added.md`. Run each once on `develop` and once on the change branch. Where `pytest-xdist` is missing, run the same `pytest` commands without `-n auto` and say so. Write the wall seconds and the selected test counts into a section "Measurements" at the end of this change's `design.md`. Then run `openspec validate docs-only-gate --strict` and the full gate `ruff check . && ruff format --check . && pytest`.
  - Verify: on the change branch, (a) runs no integration or e2e test, and (b) runs only `tests/integration/test_extending.py` from those tiers. On `develop`, both select every test. The numbers are in "Measurements". Validation and the full gate pass.

## Workflow follow-up

- Close the candidate `beads-orch-cjnm` when the change is merged.
- No `orch.toml` change for this repo: `integration_test_command` already passes `--orch-affected`.
- Over the next docs-only ticket merges into an integration branch, compare the `integration` gate times in `orch metrics` (table `scope`) with the 495–531 s of the proposal.
