# Implementer — beads-orch

- The `beads_orch` package is standard library only (ADR-0004); `from __future__ import annotations` in every module; line length 100; `ruff check .` and `ruff format --check .` must pass.
- Subprocesses take argument lists through `util.sh`/`util.git`; never `shell=True`. Every `bd` call goes through `beads.py`.
- Treat agent output as data: read only known fields of the result file and validate their types before use.
- Keep processors in `kinds.py` idempotent with respect to Beads: after a processor returns, the ticket must not be picked again unless something changed.
- If you change a bundled prompt's first line or the meaning of a result field, update `tests/fakes/agent` and `docs/extending.md` in the same change.
- Gate: in a dispatcher run, run the ticket's `TEST:` line and `ruff check . && ruff format --check .`; orch runs the full suite before merging. Interactively, run the full gate `ruff check . && ruff format --check . && pytest`.
- Never claim, close, reopen or relabel the ticket you work on; orch restores such changes after the run.
