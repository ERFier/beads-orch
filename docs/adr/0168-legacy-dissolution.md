# ADR-0168: Phase 2 of the target architecture: dissolve the legacy layer

Status: Accepted · Date: 2026-11-09 · Epic `beads-orch-gvnro` · Done interactively (user decision 2026-11-09, orch drained while it runs) · Builds on [ADR-0119](0119-target-architecture.md) (target architecture, layers, strangler rules) · Replaces the intent of the closed candidate `beads-orch-92at` (module-split)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Code differs, the code stands: D3 names adapters/agentcli for agentcli; the module is app/cli/agent.py (user decision 2026-11-13: the wrapper bytes of ADR-0009/0010 stay).

## Context

- **Phase 1 built the new layers beside the old code.** The 17 candidates of ADR-0119 added `core`, `ports`, `services`, `store`, `adapters` and `app` (about 13,500 lines on 2026-11-09). ADR-0119 kept every existing module in place ("Existing modules stay where they are until a candidate moves them"), and no candidate moves one.
- **The legacy layer did not shrink.** Measured from the commit before ADR-0119 (2026-11-05) to develop on 2026-11-09: legacy went from 48 modules and 45,235 lines to 47 modules and 44,367 lines. `gitops.py` shrank from 4596 to 3036 lines; `kinds.py` grew from 2738 to 3310, `loop.py` from 2189 to 2496, `candidates.py` from 2808 to 3111. `cli.py` has 4987 lines.
- **Module splitting was dropped, not done.** `beads-orch-92at` (module-split, filed 2026-10-23 at P3) never won a ranking. It was closed on 2026-11-05 as "superseded by the architecture rework lanes", but none of those lanes moves a module.
- **Done was recorded by a process event.** 15 of the 17 phase-1 candidates were closed as "Covered by change X, merged". `beads-orch-s7a3` (event-reactions) is still open with 19 inline `notify_event` calls left, although `docs/architecture-target.md` listed it as done.
- **Tests are the main cost of a move.** About 3,000 monkeypatches in `tests/` target attributes of legacy modules (`gitops` 613, `kinds` 401, `pipeline` 366, `loop` 361, `cli` 127). ADR-0119 rejected moving modules first for this reason.
- **No import path is public yet.** orch has not been released publicly and has no external plugins (user, 2026-11-09). `docs/extending.md` shows plugin examples that import `beads_orch.hooks`, `beads_orch.config.C`, `beads_orch.pipeline.Outcome`, `beads_orch.beads.bd_close`, `beads_orch.strategies.Strategy`, `beads_orch.gatebackends`, `beads_orch.doctor`, `beads_orch.reviewreq`, `beads_orch.secrets`, and names `beads_orch.kinds.needs_human`, `beads_orch.gitops` and `beads_orch.agents` helpers; these examples follow the code.
- **Some shared infrastructure fits no layer.** `config` is imported by 48 modules (14 in the new layers), `util` by 47 (16), `hooks` by 31, `journal` by 19. `store` may not import `adapters`, so this infrastructure cannot move into `adapters` without breaking `store`.

## Decision

### Decision 1: The goal is an empty legacy layer

At the end of phase 2, `src/beads_orch` has no module outside the layer packages except `__init__.py` and `__main__.py`. Every moved module obeys its layer's import rules from the step that moves it: the import check of ADR-0119 Decision 6 is the step's done check, not a later cleanup.

### Decision 2: A `platform` layer for shared infrastructure

A new package `beads_orch.platform` holds infrastructure that the outer layers share: process and file helpers, logging, configuration loading and the key catalog, secrets, the schedule, the run journal and progress, the plugin registry, and the agent environment. It may import `core`, `ports` and `platform`. `store`, `adapters`, `app` and the legacy layer may import it; `core`, `ports` and `services` may not. Values from it reach services as arguments or through ports.

The layer map in `docs/architecture-target.md` and `tests/unit/test_import_boundaries.py` change together in the groundwork step.

### Decision 3: Where each legacy module goes

| Legacy module | Target |
|---|---|
| `flow`, `failures`, `budget`, `gatephases`, `flowdef`, `flowrender`, `flakydebt`, the pure parts of `approval`, `candidates` and `decisions` | `core` |
| `util` (split), `agent_env`, `journal`, `progress`, `secrets`, `layers`, `confkeys`, `config`, `schedule`, `feature_registry`, `hooks` | `platform` |
| `beads`, `shared` | `adapters/beads` |
| `gitops` | `adapters/git` (git mechanics) and `app` (orchestration that remains) |
| `strategies`, the run part of `agents`, `containers`, `notify`, `reviewreq`, `gatebackends`, `skills` | `adapters` (agents, containers, notifier, review host, gate, skills) |
| `openspec`, `speckit`, `specs` | `adapters/specs` behind the `spec_format` port |
| `agentcli` | `adapters/agentcli` (the inbound agent channel, ADR-0119 Decision 7) |
| `state`, the registry part of `decisions` | `store` |
| `kinds`, `pipeline`, `loop`, `pool`, `archive`, the rest of `candidates`, `doctor`, `preflight`, `graph`, the rest of `agents` | `app` (one subpackage each for kinds, pipeline and the loop) |
| `cli` | `app/cli`, one module per command group |

A step may refine a row (for example split a module across two targets) when its code shows a better cut; the step's ticket records why.

### Decision 4: Old import paths vanish; no compatibility layer

The step that moves a module removes its old path in the same branch: no shims, no re-exports and no facade (user decision 2026-11-09: no import path is public, the project has not been released publicly). `docs/extending.md` and the bundled skills follow each step and import from the new homes. Changelog fragments describe user-visible behaviour only; import paths are not part of it.

### Decision 5: Moves by codemod, one step per module group

A script under `scripts/` moves a module or a set of names: it rewrites imports in `src/` and `tests/`, and rewrites monkeypatch targets (`monkeypatch.setattr(<module>, ...)`, `"beads_orch.<module>.<name>"` strings, `mock.patch` targets) to the new home. A patch target that no longer reaches the code it meant to patch (the name is imported by value elsewhere) is reported and fixed by hand. Tests keep checking the same behaviour; rewriting them onto in-memory ports is not part of phase 2.

Each step is one branch off `develop` that passes the full gate and is merged into `develop` after a green gate (user decision 2026-11-09). Order: groundwork, then bottom-up so that every move finds its dependencies already in a layer:

1. Groundwork: the `platform` layer in the map and the import check, the legacy ratchet (Decision 6), the codemod script.
2. Pure modules into `core`.
3. `platform`, part 1: `util`, `agent_env`, `journal`, `progress`.
4. `platform`, part 2: `secrets`, `layers`, `confkeys`, `config`, `schedule`, `feature_registry`, `hooks`.
5. Small adapters: `notify`, `containers`, `strategies`, `reviewreq`, `gatebackends`, `skills`, `openspec`, `speckit`, `specs`.
6. `beads` and `shared` into `adapters/beads`; `state` and the decision registry into `store`.
7. `gitops`.
8. `agents` and `agentcli`.
9. `approval`, `candidates`, `archive`, `pool`, `doctor`, `preflight`, `graph`.
10. `kinds`.
11. `pipeline`.
12. `loop`.
13. `cli`.

### Decision 6: A legacy ratchet in the gate

`tests/unit/test_legacy_ratchet.py` compares the legacy modules and their line counts with a recorded list in the repo. A legacy module that is not on the list, or that has more lines than recorded, fails the gate. A step that moves code lowers the recorded numbers in the same branch. The list may only shrink; raising a number needs a reason in the step's commit and is shown in the merge summary.

### Decision 7: Done means checked

A phase-2 ticket is closed only when its check passes: the moved modules are gone from the legacy list, the import check passes for their new layer, and no module re-exports an old path. The ticket's close reason names the check. The same rule is proposed for orch's own candidate closing in a separate candidate.

## Rejected alternatives

- **Keep moving behaviour through new services only (phase 1 style).** Measured over phase 1, this leaves the legacy layer at the same size and adds a second structure.
- **Rewrite tests onto ports and fakes while moving.** Better tests, but several times slower; it can follow per module after phase 2.
- **Deprecated shims or a stable plugin facade.** Considered first, then dropped by the user on 2026-11-09: no import path is public yet, and shims or a facade would keep old paths alive for tests and code to lean on. A stable plugin API can be decided before the first public release.
- **Put shared infrastructure into `adapters`.** `store` may not import `adapters`, and `config` and `util` are imported from every outer layer.
- **Run phase 2 as orch candidates.** The steps touch every module and conflict with any change in flight; the user decided to run them interactively while orch is drained.

## Consequences and risks

- While phase 2 runs, orch is drained, and no other change may be in flight: every step touches modules that other changes edit.
- The codemod cannot see every patch: a name imported by value into another module is patched where it is used, not where it is defined. Such patches surface as failing tests and are fixed by hand.
- Import cycles that legacy hid will show up when a module enters a layer. Breaking them is part of the step that meets them.
- Every step changes import paths that local plugins, scripts or notes may use. There are none outside this repo today.

## Migration

No configuration, result-file or state change. Import paths change without a transition; `docs/extending.md` shows the new ones.
