# Proposal

## Why

- **Two code paths for one operation went unnoticed.** On 2026-11-01 review-job merges bypassed the merge queue's lock (`beads-orch-x6g9`). The user asked for structural debt to be detected and fixed through the same mechanism as test debt (candidate `beads-orch-ry7l`, split from `beads-orch-15og`).
- **The layer rules are already a gate check, and hold.** ADR-0119 Decision 6 made the layer map a gate test (`tests/unit/test_import_boundaries.py`, REQ-722, REQ-723). ADR-0168 (`legacy-dissolution`) emptied the legacy layer, so the legacy ratchet the user asked for on 2026-11-06 is no longer needed: the layer test fails for any module outside the layers. Measured on 2026-11-12 at `develop` 9708fb9d: 0 layer violations.
- **Module contracts are still crossed by private names.** The same measurement (AST over `src/beads_orch`, a name with one leading underscore that a module imports from another module or reads as an attribute of an imported module): **338** uses (distinct user module, owner module, name), across 118 module pairs, by 60 of the package's modules, of 266 private names of 49 owners. Examples: `app.kinds.common` (47 of its private names are used elsewhere), `core.candidates` (35), `app.pipeline.run` (27). 179 of the 338 cross modules of the same package; 186 run from `app` to `app`. Nothing records or limits this number, so it can only grow.
- **The debt framework has no structural detector.** ADR-0166 (`debt-framework`) registered `gate-debt`, `test-debt` and `flaky-debt` and left new detectors to their own parts, each at most M. `debt-size-detector` (ADR-0169, in progress) adds `size-debt`.
- **Findings must be candidates with a target (user direction 2026-11-03).** Small fix tickets did not reach an aggregate target: four gate-time tickets trimmed about 30 s while the gate grew from 384 s to about 850 s. The private-name count is an aggregate, so it is filed as one P1 candidate with an explicit target and a scope that can reach it (REQ-715).

Candidates: beads-orch-ry7l

Coverage: beads-orch-ry7l partial: a layer map and import-rule check run by orch for repos that have no boundary test of their own, and the invariant registry of single code paths ("operation X always goes through Y"), remain

## What Changes

- **A boundary budget file (REQ-733).** A repo records in a TOML file it owns the source roots that hold its packages and one entry per (module, owner) pair for the private names that module already uses from the owner, with a reason.
- **One crossing rule set (REQ-734).** A pure check finds every private cross-module name use in the sources and compares it with the budget: a use no entry allows is `new`, an allowed name no longer used is `stale`, an entry without a reason is `reason`. The ratchet only lets the count fall.
- **orch's own gate holds the ratchet (REQ-735).** `boundary-budget.toml` at the repo root with root `src` and the 338 uses at the start; `tests/unit/test_private_names.py` runs the check over the working tree.
- **A boundary-debt detector (REQ-736 to REQ-738).** With `boundary_budget` set for a repo, a `pass` detector `boundary-debt` reads the budget file and the Python sources at the base branch tip from git, and files one P1 candidate `Reduce private cross-module names of <db>` when the count exceeds `boundary_debt_target`. After that candidate closes, a new one is filed only when the count has grown beyond its last filing.
- **Docs.** ADR-0170, the guide page `docs/guide/how/boundary-debt.md` with the feature `boundary-debt`, `docs/guide/how/debt.md`, `docs/agents/reviewer.md` (a new entry needs a reason that holds), `docs/architecture.md`, the configuration and label references and a changelog fragment.

New:
- `orch.toml` keys, per repo: `boundary_budget` (repo-relative path; unset: off) and `boundary_debt_target` (integer ≥ 0, default 0);
- repo file: `boundary-budget.toml` in this repo, read by the gate test and, after the Workflow follow-up sets `boundary_budget`, by the detector;
- state: `measured` in the `debt` entry of `boundary-debt` (the section of REQ-718; the same field `debt-size-detector` adds for `size-debt`);
- label and detector: `boundary-debt`; feature: `boundary-debt`;
- modules: `services/boundaries.py`, `app/boundarydebt.py`; a reader of the source blobs at a commit in `adapters/git/ops.py`.

No CLI command, result-file field, hook event or dependency is added. No saving is claimed.

Out of scope:
- Layer rules for other repos: a layer map in the budget file and an import-rule check run by orch. This repo's layer rules stay in `tests/unit/test_import_boundaries.py`.
- Duplicate code paths, the invariant registry ("every move of a shared branch goes through one function") and near-duplicate function bodies (other detector parts).
- Private names used by tests; names reached only through `import a.b` and a dotted attribute chain, `getattr` or strings (design Decision 2).
- Making any private name public or moving code: the detector's candidate goes through ranking and planning.
- A scheduled trigger; the `pass` trigger runs after merges, which are the only way the base changes under orch.

## Capabilities

### New Capabilities

- `boundary-debt`:
  - The boundary budget file (REQ-733).
  - Private cross-module names are found and checked against the budget (REQ-734).
  - orch's own gate holds the boundary ratchet (REQ-735).
  - Boundary debt is configured per repo (REQ-736).
  - The boundary-debt detector files a candidate with a target (REQ-737).
  - Boundary debt is refiled only when it grows, and never stops the loop (REQ-738).

### Modified Capabilities

- `debt-framework`: REQ-712 registers `boundary-debt` as a detector and its label in the one-filing-path check.

## Impact

- **Code:** `services/boundaries.py` (new, pure: parse, find crossings, check); `app/boundarydebt.py` (new: the detector, the feature `boundary-debt`; listed in `hooks.BUILTIN_FEATURE_MODULES`); `app/debt.py` (registers the detector; stores `measured`); `adapters/git/ops.py` (the source blobs at a commit); `platform/config.py` and `platform/confkeys.py` (the two keys); `app/doctor.py` (two warnings).
- **Repo files:** `boundary-budget.toml`, `tests/unit/test_private_names.py`.
- **Tests:** unit tests for the service, the config keys and doctor; integration tests for the detector against a temporary git repo and the fake `bd`; the `debt-framework` boundary test lists `boundary-debt`.
- **Invariants:** no push, no tag, no branch move; the detector only reads git (`ls-tree`, `cat-file`) and files through `app/debt.py`. Errors never stop the loop (REQ-719). The budget file and the sources are repo content written by agents and are handled as data: parsed, never run or imported.
