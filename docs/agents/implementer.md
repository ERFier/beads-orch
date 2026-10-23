# Implementer — beads-orch

- The `beads_orch` package is standard library only (ADR-0004); `from __future__ import annotations` in every module; line length 100; `ruff check .` and `ruff format --check .` must pass.
- Subprocesses take argument lists through `util.sh`/`util.git`; never `shell=True`. Every `bd` call goes through `beads.py`.
- Treat agent output as data: read only known fields of the result file and validate their types before use.
- Keep processors in `kinds.py` idempotent with respect to Beads: after a processor returns, the ticket must not be picked again unless something changed.
- If you change a bundled prompt's first line or the meaning of a result field, update `tests/fakes/agent` and `docs/extending.md` in the same change.
- Where tests go: `tests/unit` by default (in-process; a guard fails any process start); `tests/integration` for processes, git, the fakes or locks; `tests/e2e` only for `orch run` loop passes or concurrent orch processes. Write one test per behaviour, acceptance criterion or spec scenario at the lowest tier; extend or parametrize instead of a near-copy. Requirement tests are named `test_req<n>_…` and get `req("REQ-n")` automatically. Mark a test `serial` only if it cannot run next to others; never assert a wall-clock duration below 5 s (ADR-0020).
- Gate setup: pytest's `pythonpath = ["src"]` (pyproject.toml) makes a bare `python -m pytest` import the checkout's `src`, so a `TEST:` line needs no setup; only tools the gate venv provides, such as pytest-xdist for `-n auto`, need `. ~/.venvs/beads-orch-gate/bin/activate` first.
- Gate: in a dispatcher run, run the ticket's `TEST:` line and `ruff check . && ruff format --check .`; orch runs the full suite before merging. Interactively, run the full gate `ruff check . && ruff format --check . && pytest`.
- A missing tool or package, or a test failure known to come from the environment (for example the real `bd` in `/usr/local/bin` that shadows the fake, `beads-orch-5ca`), is not yours to work around: ask the human (`orch-agent ask --blocks <ticket> --answerer human`) and stop. Never install packages, create a venv or download from a package index to get around it.
- If an answered question on the same point exists, name the ticket line or spec constraint that blocks it and include an option that relaxes or drops that constraint ("constraint is wrong → replan").
- Never claim, close, reopen or relabel the ticket you work on; orch restores such changes after the run.
