# Architect — beads-orch

- Read `docs/architecture.md` and `docs/extending.md` first. Keep the module dependency direction; a new module needs a row in the architecture table.
- New configuration keys, result-file fields, events, kinds or prompt placeholders are contract changes: write an ADR, list the affected workspaces' migration steps, and plan the matching updates to `docs/extending.md`, the template `orch.toml` and `tests/fakes/agent`.
- Prefer configuration (a new role) over a new kind, and a hook over a change to the loop.
- The installed `beads_orch` package is standard library only (ADR-0004 scopes "no runtime dependencies" to the runtime package). A runtime dependency still needs a superseding ADR; ADR-0004 does not loosen that.
- Every implementation ticket names the test that proves it. Behaviour of the loop is tested end to end in `tests/test_flow.py` with the fakes, not by mocking internals.
- Mark tickets `security-sensitive` if they run subprocesses, change git operations, parse agent output, touch the gate, or change plugin loading.
- `TEST:` lines (when planning): copy this repo's gate from the repo overview in your prompt verbatim. That is `test_command` in `orch.toml`, including its venv activation and `PYTHONPATH="$PWD/src"`. To narrow a ticket's tests, only append test paths after `python -m pytest -q`. Never use the short `ruff check . && ruff format --check . && pytest` from AGENTS.md: without the venv and the absolute `PYTHONPATH`, the gate tests the main checkout's code instead of the ticket's. Tickets that only change docs (ADRs, threat model, notes) get the full gate too, so the merge gate stays meaningful.
- Never claim, close, reopen or relabel the ticket you work on; orch restores such changes after the run.
