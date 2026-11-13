# Proposal

## Why

- **Two code paths for one operation caused incidents.** On 2026-11-01 review-job merges bypassed the merge queue's lock (`beads-orch-x6g9`): a second path for the same operation, one without the lock. The duplicated sync-gate-approve-merge-close sequences behind `lrgb`, `hfyu`, `rbf5`, `axhm`, `5bu2` and `x6g9` were invisible to diff-only reviews, because the other path was not in the diff (user analysis 2026-11-06). The user asked for this to become a debt detector of the same mechanism as test debt (candidate `beads-orch-1h93`, split from `beads-orch-15og`).
- **Single paths are guarded one by one, by hand.** Eight AST tests guard one operation each (`tests/unit/test_merge_service_boundary.py`, `test_admission_boundary.py`, `test_gate_boundary.py`, `test_ticket_store_boundary.py`, `test_readmodel_boundary.py`, `test_flag_propagation_boundary.py`, `test_event_reactions_boundary.py`, `test_debt_boundary.py`; 1,846 lines). Each was written after its incident or refactor; nothing declares the rule "operation X goes through Y" for an operation that has no such test yet.
- **Operations without a guard already have second paths.** Measured on 2026-11-12 at `develop` d8a37c55 with an AST count of calls over `src/beads_orch` (156 files):
  - atomic file replace: `os.replace` is called outside `platform/util.py` (`util.atomic_write`, which fsyncs first, decision of 2026-11-03, `beads-orch-2lov`) in 2 modules, `adapters/skills.py` and `app/cli/work.py`, both without an fsync;
  - process start: `subprocess.run`/`subprocess.Popen` outside `platform/util.py` in 2 modules, `app/doctor.py` and `app/loop/recovery.py`;
  - ticket create: `bd_create` outside `adapters/beads` in 1 module, `app/cli/work.py`, without the find-before-create of `ensure_ticket`;
  - branch move: `merge_into` is called only by `services/merge.py` and `update-ref` appears only in `adapters/git`; this one holds (ADR-0119, `test_merge_service_boundary.py`).
- **The debt framework has no detector for it.** ADR-0166 (`debt-framework`) left new detectors to their own parts of at most M; `debt-size-detector` (ADR-0169) and `debt-boundary-detector` (ADR-0170) add `size-debt` and `boundary-debt`, and the latter left "the invariant registry of single code paths" to this part.
- **Findings must be candidates with a target (user direction 2026-11-03).** Small fix tickets did not reach an aggregate target (four gate-time tickets trimmed about 30 s while the gate grew from 384 s to about 850 s). The count of second paths is an aggregate, so it is filed as one P1 candidate with a target and a scope that can reach it (REQ-715).

Candidates: beads-orch-1h93

Coverage: beads-orch-1h93 partial: the per-change list of existing implementations of the touched operations for the reviewer, proposer and architect, near-duplicate function bodies (AST similarity) for operations nobody declared, scheduled runs, metrics of incidents traced to a detector, packaging as a reusable module, and moving the eight existing per-operation boundary tests onto the registry remain

## What Changes

- **A path registry file (REQ-739).** A repo declares in a TOML file it owns its source roots, its protected operations (a name, the callees that perform it, the modules that own it, and why) and one `[[allow]]` entry with a reason per known second path (operation and caller module).
- **One path rule set (REQ-740).** A pure check finds every call site of a declared operation by AST and compares it with the registry: a call site outside the owners that no entry allows is `new`, an entry no call site needs is `stale`, an entry without a reason is `reason`, an entry naming an undeclared operation is `unknown`, and an operation whose callees match no call site at all is `unmatched` (a rename silently dropped the guard). The ratchet only lets the count of second paths fall.
- **orch's own gate holds the registry (REQ-741).** `path-registry.toml` at the repo root with root `src`, four operations (`branch-move`, `atomic-replace`, `process-start`, `ticket-create`) and the 5 second paths of the Why as entries at the start; `tests/unit/test_single_paths.py` runs the check over the working tree.
- **A path-debt detector (REQ-742 to REQ-744).** With `path_registry` set for a repo, a `pass` detector `path-debt` reads the registry and the Python sources at the base branch tip from git, and files one P1 candidate `Remove second code paths of <db>` when the count of second paths exceeds `path_debt_target`. After that candidate closes, a new one is filed only when the count has grown beyond its last filing.
- **Docs.** ADR-0173, the guide page `docs/guide/how/path-debt.md` with the feature `path-debt`, `docs/guide/how/debt.md`, `docs/agents/reviewer.md` (a new allow entry or a new owner needs a reason that holds), `docs/architecture.md`, the configuration and label references and a changelog fragment.

New:
- `orch.toml` keys, per repo: `path_registry` (repo-relative path; unset: off) and `path_debt_target` (integer ≥ 0, default 0);
- repo file: `path-registry.toml` in this repo, read by the gate test and, after the Workflow follow-up sets `path_registry`, by the detector;
- state: `measured` in the `debt` entry of `path-debt` (the section of REQ-718; the same field `debt-size-detector` and `debt-boundary-detector` add);
- label and detector: `path-debt`; feature: `path-debt`;
- modules: `services/singlepaths.py`, `app/pathdebt.py`; it uses the source-blob reader `tree_sources` of `adapters/git/ops.py` that `debt-boundary-detector` adds, or adds it if that change has not landed.

No CLI command, result-file field, hook event or dependency is added. No saving is claimed.

Out of scope:
- Feeding the registry into prompts: the per-change list of existing implementations for the reviewer, proposer and architect (user input 2026-11-06 (b)); it needs a prompt budget decision (`beads-orch-sk7v`) and is its own part.
- Finding duplicate paths nobody declared: near-duplicate function bodies by AST similarity.
- Moving the eight existing boundary tests onto the registry; they check more than call sites (state keys, removed names, comparisons) and stay as they are.
- Fixing any second path (the two hand-written atomic writes, the two process starts, the direct `bd_create`): the detector's candidate goes through ranking and planning.
- A scheduled trigger; the `pass` trigger runs after merges, which are the only way the base changes under orch. A lower priority for pure duplication: REQ-715 keeps every debt candidate at priority 1.

## Capabilities

### New Capabilities

- `path-debt`:
  - The path registry file (REQ-739).
  - Call sites of declared operations are found and checked against the registry (REQ-740).
  - orch's own gate holds the path registry (REQ-741).
  - Path debt is configured per repo (REQ-742).
  - The path-debt detector files a candidate with a target (REQ-743).
  - Path debt is refiled only when it grows, and never stops the loop (REQ-744).

### Modified Capabilities

- `debt-framework`: REQ-712 registers `path-debt` as a detector and its label in the one-filing-path check.

## Impact

- **Code:** `services/singlepaths.py` (new, pure: parse, find call sites, check); `app/pathdebt.py` (new: the detector, the feature `path-debt`; listed in `hooks.BUILTIN_FEATURE_MODULES`); `app/debt.py` (registers the detector; stores `measured`); `adapters/git/ops.py` (`tree_sources`, shared with `boundary-debt`); `platform/config.py` and `platform/confkeys.py` (the two keys); `app/doctor.py` (two warnings).
- **Repo files:** `path-registry.toml`, `tests/unit/test_single_paths.py`.
- **Tests:** unit tests for the service, the config keys and doctor; integration tests for the detector against a temporary git repo and the fake `bd`; the `debt-framework` boundary test lists `path-debt`.
- **Invariants:** no push, no tag, no branch move; the detector only reads git (`ls-tree`, `cat-file`) and files through `app/debt.py`. Errors never stop the loop (REQ-719). The registry and the sources are repo content written by agents and are handled as data: parsed, never imported or run.
