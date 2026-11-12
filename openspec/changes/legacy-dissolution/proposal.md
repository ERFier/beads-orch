## Why

ADR-0168 (epic `beads-orch-gvnro`) sets the goal of phase 2: an empty legacy layer. Steps P2-1 to P2-5 were done by hand between 2026-11-09 and 2026-11-11 and merged into develop (last merge 31d20066). They took the legacy layer from 45 modules and 44,840 lines to 19 modules and 29,125 lines (`tests/unit/legacy_ratchet.txt`). The remaining eight steps (P2-6 to P2-13, tickets `beads-orch-gvnro.6` to `.13`) carry the hard cuts:

- `state` (store) calls Beads.
- `gitops` mixes git mechanics with approval, Beads and state.
- `agentcli` calls `cli` commands.
- `pool` is used by adapters but reads the state.
- `kinds` (3,817 lines), `pipeline` (3,590), `loop` (2,335) and `cli` (5,046) have no inner structure yet.

The user decided on 2026-11-11 to plan the rest as an OpenSpec change with an explicit plan step, run here and not through orch's pipeline. The plan should be reviewable before code moves, and it should not be rediscovered at each step. The facts collected so far are in candidate `beads-orch-blh3q`.

## What Changes

- **P2-6:** `beads` and `shared` move into an `adapters/beads` package; `state` and the decision registry move into `store`. The Beads-writing parts of `state` and `decisions` move into `app`.
- **P2-7:** `gitops` splits: git-only mechanics go into an `adapters/git` package, everything that reads approval, Beads or state goes into `app`.
- **P2-8:** the process part of `agents` goes into `adapters`, prompt assembly and `run_agent` into `app`. `agentcli` goes into `app`, a refinement of the ADR row because it calls `cli` commands.
- **P2-9:** `approval`, `candidates`, `archive`, `doctor`, `preflight` and `graph` move into `app`. `pool` and `progress` move into `platform`, a refinement because adapters use them.
- **P2-10, P2-11, P2-12:** `kinds`, `pipeline` and `loop` each become an `app` subpackage.
- **P2-13:** `cli` becomes `app/cli`, with one module per command group. The `orch` entry point and `python -m beads_orch` follow.
- **A plan step before each code step:** an explicit name-to-module table is written into this change's design before code moves; the user is asked only when it raises a question.
- **A dependency classifier script** that computes the cut of a module by what each function transitively touches.
- **BREAKING (internal only):** old import paths vanish without shims (ADR-0168 Decision 4). Plugins change their imports as `docs/extending.md` shows.

Out of scope:

- rewriting tests onto in-memory ports;
- behaviour changes of any kind;
- new orch.toml keys, state fields or CLI commands;
- a stable plugin API, which is decided before the first public release;
- the steps P2-1 to P2-5 that are already done.

This change adds no orch.toml keys, state fields or CLI commands.

## Capabilities

### New Capabilities
- `layer-boundaries`: the package layout as a checked contract. Every module belongs to a layer, imports obey the layer rules, moved modules leave no old import path, and the entry points and observable behaviour stay as they were.

### Modified Capabilities
(none)

## Impact

- **Code:** the 19 legacy modules under `src/beads_orch`, and the importers of those modules in `app/`, `adapters/`, `store/` and `platform/`; `__main__.py`; the `orch` entry point in `pyproject.toml`.
- **Tests:** imports and monkeypatch targets throughout `tests/`; `tests/unit/test_import_boundaries.py` (the `legacy` layer goes when it is empty); `tests/unit/legacy_ratchet.txt`.
- **Docs:** `docs/architecture.md` (the module map), `docs/architecture-target.md`, `docs/extending.md`, and the bundled skills that name modules; the changelog fragment `changelog.d/+beads-orch-gvnro.changed.md`.
- **Operations:** orch stays drained until P2-13 is merged, and the user decides when to undrain. orch does not plan, apply or archive this change. The user runs it, and it is applied interactively.
