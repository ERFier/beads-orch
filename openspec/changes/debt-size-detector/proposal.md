# Proposal

## Why

- **Large modules grew unnoticed.** On 2026-11-01 `cli.py` had 4,158 lines and `gitops.py` 3,615 (candidate `beads-orch-tofk`). No role and no check flagged them; the debt was found only in the analysis that led to ADR-0119, and dissolving it took the `legacy-dissolution` change (ADR-0168).
- **The debt is still there.** Measured on 2026-11-12 at `develop` 37f3797c with `wc -l` over the tracked Python files:
  - `src/`: 156 files, 62,327 lines; 14 files over 1,000 lines with 6,676 lines over that limit (22 files over 800 lines, 10,174 lines over). The largest are `app/candidates.py` 2,572, `app/gitops.py` 2,168, `app/doctor.py` 2,086, `platform/config.py` 1,736 and `app/pipeline/run.py` 1,727.
  - `tests/`: 635 files, 176,734 lines; 4 files over 1,500 lines with 3,590 lines over that limit, the largest `tests/e2e/test_flow.py` with 4,673.
- **The debt framework has no structural detector.** ADR-0166 (`debt-framework`, archived 2026-11-10) registered `gate-debt`, `test-debt` and `flaky-debt` and left new detectors to their own parts, each at most M (proposal of `debt-framework`, Coverage of `beads-orch-ypmp`).
- **The user asked for a ratchet (2026-11-06).** Per-module and per-file size budgets recorded in the repo that may only shrink; a change that grows a file over its budget fails the gate unless it raises the budget with a reason the reviewer sees; the same pattern as `tests/unit/test_import_boundaries.py` (ADR-0119 Decision 6).
- **Findings must be candidates with a target (user direction 2026-11-03).** Small fix tickets did not reach an aggregate target: four gate-time tickets trimmed about 30 s while the gate grew from 384 s to about 850 s. A size finding is aggregate too, so it is filed as a P1 candidate with an explicit target and a scope that can reach it (REQ-715).

Candidates: beads-orch-tofk

Coverage: beads-orch-tofk partial: function-size budgets (an oversized function inside a file under its budget) and a ratchet for repos orch drives that do not run a size test of their own remain

## What Changes

- **A size budget file (REQ-727).** A repo records its size limits in a TOML file it owns: limit groups (`include` patterns and a line limit) and per-file budget entries (`lines` and a `reason`) for files already over their group's limit, plus a `slack`.
- **One ratchet rule set (REQ-728).** A pure check over measured line counts and the budget: a file over its budget or limit fails; an entry that is stale, looser than `slack`, or has no reason fails. A raise is a diff of the budget file with its reason, so the reviewer sees it.
- **orch's own gate holds the ratchet (REQ-729).** `size-budget.toml` at the repo root with the limits `src/` 1,000 and `tests/` 1,500 lines and one entry for each file over them at the start; `tests/unit/test_size_budget.py` runs the check over the working tree.
- **A size-debt detector (REQ-730 to REQ-732).** With `size_budget` set for a repo, a `pass` detector `size-debt` reads the budget file and the line counts at the base branch tip from git, and files one P1 candidate `Reduce oversized files of <db>` when the lines over the group limits exceed `size_debt_target`. After that candidate closes, a new one is filed only when the excess has grown beyond its last filing.
- **Docs.** ADR-0169, the guide page `docs/guide/how/size-debt.md` with the feature `size-debt`, `docs/guide/how/debt.md`, `docs/agents/reviewer.md` (a raised budget needs a reason that holds), `docs/architecture.md`, the configuration reference and a changelog fragment.

New:
- `orch.toml` keys, per repo: `size_budget` (repo-relative path; unset: off) and `size_debt_target` (integer ≥ 0, default 0);
- repo file: `size-budget.toml` in this repo, read by the gate test and, after the Workflow follow-up sets `size_budget`, by the detector;
- state: `measured` in the `debt` entry of `size-debt` (the section of REQ-718);
- label and detector: `size-debt`; feature: `size-debt`;
- modules: `services/sizebudget.py`, `app/sizedebt.py`; a tree line-count helper in `adapters/git/ops.py`.

No CLI command, result-file field, hook event or dependency is added. No saving is claimed.

Out of scope:
- Function and method size; near-duplicate bodies, duplicate code paths and boundary violations (other detector parts).
- A size ratchet run by orch's acceptance gate for repos without their own size test; packaging the check for other projects.
- Splitting any oversized file: the detector's candidate goes through ranking and planning.
- A scheduled trigger; the `pass` trigger runs after merges, which are the only way the base changes under orch.

## Capabilities

### New Capabilities

- `size-debt`:
  - The size budget file (REQ-727).
  - The size ratchet check (REQ-728).
  - orch's own gate holds the size ratchet (REQ-729).
  - Size debt is configured per repo (REQ-730).
  - The size-debt detector files a candidate with a target (REQ-731).
  - Size debt is refiled only when it grows, and never stops the loop (REQ-732).

### Modified Capabilities

- `debt-framework`: REQ-712 registers `size-debt` as a fourth detector and its label in the one-filing-path check.

## Impact

- **Code:** `services/sizebudget.py` (new, pure: parse, line count, check, excess); `app/sizedebt.py` (new: the detector, the feature `size-debt`; listed in `hooks.BUILTIN_FEATURE_MODULES`); `app/debt.py` (registers the detector; stores `measured`); `adapters/git/ops.py` (line counts of the blobs at a commit); `platform/config.py` and `platform/confkeys.py` (the two keys); `app/doctor.py` (two warnings).
- **Repo files:** `size-budget.toml`, `tests/unit/test_size_budget.py`.
- **Tests:** unit tests for the service, the config keys and doctor; integration tests for the detector against a temporary git repo and the fake `bd`; the `debt-framework` boundary test lists `size-debt`.
- **Invariants:** no push, no tag, no branch move; the detector only reads git (`ls-tree`, `cat-file`) and files through `app/debt.py`. Errors never stop the loop (REQ-719). The budget file is repo content written by agents and is handled as data.
