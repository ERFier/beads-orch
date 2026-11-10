# Architect — beads-orch

- Read `docs/architecture.md` and `docs/extending.md` first. Keep the module dependency direction; a new module needs a row in the architecture table.
- New code goes into the layers of `docs/architecture-target.md` (ADR-0119) and keeps their import rules (`tests/unit/test_import_boundaries.py`); an architecture candidate removes the old path it replaces in the same change.
- New configuration keys, result-file fields, events, kinds or prompt placeholders are contract changes: write an ADR, list the affected workspaces' migration steps, and plan the matching updates to `docs/extending.md`, the template `orch.toml` and `tests/fakes/agent`.
- Prefer configuration (a new role) over a new kind, and a hook over a change to the loop.
- The installed `beads_orch` package is standard library only (ADR-0004 scopes "no runtime dependencies" to the runtime package). A runtime dependency still needs a superseding ADR; ADR-0004 does not loosen that; optional extras: ADR-0035.
- Every implementation ticket names the test that proves it. Behaviour of the loop is tested end to end in `tests/e2e/test_flow.py` with the fakes, not by mocking internals.
- Mark tickets `security-sensitive` if they run subprocesses, change git operations, parse agent output, touch the gate, or change plugin loading. In a repo with integration branches (ADR-0165) every change gets one change security review before its merge whatever its labels, so the label does not decide it there. The label still asks for the per-ticket security review for tickets outside a change and in repos without integration branches.
- Gate commands (when planning): hand each ticket's test selection in the result field `test_commands` (ticket id to command), e.g. `python -m pytest -q tests/unit/test_x.py`; point it at the narrowest tier directory or file, not as a description line. The repo's `gate_setup` (venv, `PYTHONPATH`) runs first, and the merge gate always runs the full `test_command`. Tickets that only change documents get no entry.
- Never claim, close, reopen or relabel the ticket you work on; orch restores such changes after the run.
- If an answered question on the same point exists, name the ticket line or spec constraint that blocks it and include an option that relaxes or drops that constraint ("constraint is wrong → replan").
- Report a decision in the result field `decision` (`text`, optional `adr`, `areas`, `supersedes`); orch records it when the ticket merges. Do not append to `docs/decisions.md`; it is deprecated and no longer part of the docs site.
