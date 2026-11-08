# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command.

Reserved ids: none. There is no new ADR, REQ or `R-` id. R-206 keeps the number ADR-0108 gave it.

Where the tests go:
- **Unit:** `tests/unit/test_risk_register.py` (new). It reads `docs/security/threat-model.md` and `docs/security/risk-register.md` in-process, with no process start.
- **Integration, e2e:** none.

No test may call a real model or a real `bd`. No existing test is weakened or removed.

Task order:
- 2.1 depends on 1.1.
- 3.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Restore the R-206 row in the risk register.
  - No new ADR. ADR-0108 "Consequences and risks" already records R-206, and its line "adds R-206 to the risk register" names this row (design Decision 1).
  - In `docs/security/risk-register.md`, insert the R-206 row between the R-205 and R-207 rows. Copy it from `git show f8062c5b:docs/security/risk-register.md` (the line starting `| **R-206** |`). Keep every cell except Status unchanged: Risk, Likelihood Unlikely (2), Impact Minor (2), Score **4**, Treatment `Accepted (band) — …`, Measures, Requirement (`REQ-534, REQ-536, REQ-537, REQ-538, REQ-539, REQ-540; REQ-172 (e), REQ-174 (g)`) and Residual.
  - Replace the Status cell with `Implemented (checked <date of the work>: …)`. Name what you find in `src/beads_orch/` (`gatephases.py`, `ORCH_GATE_PHASES`, `GateHung`, `gate_hang_factor`) and the test files that hold `test_req534_*` to `test_req540_*` (`grep -rlE "def test_req53[4-9]|def test_req540" tests`; 13 files on 2026-11-08). Write only what exists at the time of the work.
  - Add a `fixed` changelog fragment `changelog.d/+<this ticket>.fixed.md`: "The security risk register has its R-206 row (gate hang stop and forged gate phases, ADR-0108) again; a merge had dropped it."
  - Files: `docs/security/risk-register.md`, `changelog.d/+<this ticket>.fixed.md`.
  - Verify (unit): `git diff` shows exactly one added register line and no removed line. The docs-site and requirement-index checks pass.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_req_index.py`

## 2. Guard

- [ ] 2.1 Test that every risk the threat model rates has a register row (design Decisions 2 and 3, `threat-modelling` scenario "Rated risk without a row").
  - New `tests/unit/test_risk_register.py` with one test, `test_threat_model_risks_have_register_rows`:
    - rated ids: every match of `\*\*(R-\d+)\*\*` in `docs/security/threat-model.md`;
    - row ids: every match of `^\| \*\*(R-\d+)\*\*` (multiline) in `docs/security/risk-register.md`;
    - assert that the rated ids are a subset of the row ids. The failure message lists the missing ids, sorted.
  - The test's docstring names the convention (bold `**R-n**` = rated or cited risk; unbolded = history, such as the unused R-189). It also names the requirement "The risk register is rated under the scope".
  - Check the guard by hand once and say so in the result summary: with the R-206 row removed from a scratch copy, the test fails and names R-206. Pass the copy's paths to the helper, or monkeypatch the paths. Do not commit the scratch copy.
  - Files: `tests/unit/test_risk_register.py`.
  - Verify (unit): the new test passes on the branch with task 1.1 merged.
  - Gate: `python -m pytest -q tests/unit/test_risk_register.py`

## 3. Integration

- [ ] 3.1 Run the merge gate and validate the change.
  - Run `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate risk-register-r206 --strict`.
  - Files: none.
  - Verify (unit, integration, e2e): the full suite passes and validation reports the change as valid.
  - Gate: `ruff check . && ruff format --check . && mypy && pytest && openspec validate risk-register-r206 --strict`

## 4. Workflow follow-up

- [ ] 4.1 After the release, check that `docs/security/risk-register.md` on `main` has the R-206 row and that `tests/unit/test_risk_register.py` is part of the released suite. No `orch.toml` change.
