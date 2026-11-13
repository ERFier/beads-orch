# ADR-0173: Path debt: a registry of single code paths, one check, and a `path-debt` detector

Status: Accepted · Date: 2026-11-12 · Candidate `beads-orch-1h93` (coverage: partial) · Ticket `beads-orch-l5r2j.3` · Spec `openspec/changes/debt-duplicate-path-detector` · Capability `path-debt` (ADDED REQ-739 to REQ-744); `debt-framework` (MODIFIED REQ-712) · Builds on [ADR-0166](0166-debt-framework.md) (debt framework), [ADR-0119](0119-target-architecture.md) (layers), ADR-0169 (debt-size-detector), ADR-0170 (debt-boundary-detector), [ADR-0150](0150-coverage-blob-read.md) (one-blob reader) and [ADR-0095](0095-mechanism-guide.md) (feature and guide page)

## Context

**Two code paths for one operation caused incidents.** On 2026-11-01 review-job merges bypassed the merge queue's lock (`beads-orch-x6g9`): a second path for the same operation, one without the lock. The duplicated sync-gate-approve-merge-close sequences behind `lrgb`, `hfyu`, `rbf5`, `axhm`, `5bu2` and `x6g9` were invisible to diff-only reviews, because the other path was not in the diff (user analysis 2026-11-06). The user asked for this to become a debt detector of the same mechanism as test debt (candidate `beads-orch-1h93`, split from `beads-orch-15og`).

**Single paths are guarded one by one, by hand.** Eight AST tests guard one operation each (`tests/unit/test_merge_service_boundary.py`, `test_admission_boundary.py`, `test_gate_boundary.py`, `test_ticket_store_boundary.py`, `test_readmodel_boundary.py`, `test_flag_propagation_boundary.py`, `test_event_reactions_boundary.py`, `test_debt_boundary.py`; 1,846 lines). Each was written after its incident or refactor. Nothing declares the rule "operation X goes through Y" for an operation that has no such test yet.

**Operations without a guard already have second paths.** Measured on 2026-11-12 at `develop` d8a37c55 with an AST count of calls over `src/beads_orch` (156 files):

- atomic file replace: 2 hand-written atomic replaces, `os.replace` in `adapters/skills.py` and `app/cli/work.py`, outside `platform/util.py` (`util.atomic_write`, which fsyncs first, decision of 2026-11-03, `beads-orch-2lov`), both without an fsync;
- process start: 2 process starts, `subprocess.run`/`subprocess.Popen` in `app/doctor.py` and `app/loop/recovery.py`, outside `platform/util.py`;
- ticket create: 1 direct `bd_create` in `app/cli/work.py`, outside `adapters/beads`, without the find-before-create of `ensure_ticket`;
- branch move: `merge_into` is called only by `services/merge.py` and `update-ref` appears only in `adapters/git`; this one holds ([ADR-0119](0119-target-architecture.md), `test_merge_service_boundary.py`).

**The debt framework has no detector for it.** [ADR-0166](0166-debt-framework.md) left new detectors to their own changes. ADR-0169 (debt-size-detector) and ADR-0170 (debt-boundary-detector) add `size-debt` and `boundary-debt` with one shape: a file the repo owns, a pure check, a gate test, a `pass` detector that reads the base tip from git, one P1 candidate with a target, and refiling only on growth through a stored `measured`. ADR-0170 left "the invariant registry of single code paths" to this change, which follows the same shape on purpose and reuses its source reader.

**Findings are candidates with a target (user direction 2026-11-03).** The count of second paths is an aggregate, so it is filed as one P1 candidate with a target and a scope that can reach it (REQ-715).

**Coverage of `beads-orch-1h93`: partial.** Remaining after this change: the per-change list of existing implementations of the touched operations for the reviewer, proposer and architect; near-duplicate function bodies (AST similarity) for operations nobody declared; scheduled runs; metrics of incidents traced to a detector; packaging as a reusable module; and moving the eight existing per-operation boundary tests onto the registry.

**No saving is claimed.** This ADR does not claim that the detector saves time, incidents or review effort; it records a measurement and a ratchet.

## Decision

The new capability `path-debt` holds REQ-739 to REQ-744; REQ-712 of `debt-framework` is MODIFIED to register `path-debt`.

### Decision 1: The registry declares operations, owners and allowed second paths (REQ-739)

```toml
roots = ["src"]

[[operation]]
name = "atomic-replace"
calls = ["os.replace", "os.rename"]
owners = ["beads_orch.platform.util"]
why = "every replaced file is fsynced first (util.atomic_write, decision of 2026-11-03)"

[[allow]]
operation = "atomic-replace"
caller = "beads_orch.adapters.skills"
reason = "recorded at registry start (debt-duplicate-path-detector, 2026-11-12); remove through the path-debt candidate"
```

An operation has a `name` (lowercase letters, digits and `-`), at least one matcher (`calls`, `methods` or `literals`, Decision 2), a non-empty `owners` list of dotted module names, and a one-line `why`. An owner covers its submodules (`beads_orch.adapters.git` covers `beads_orch.adapters.git.ops`). An `[[allow]]` entry names one operation, one caller module and a `reason`. `roots` map files to modules as in ADR-0170 Decision 1 (`<root>/a/b/c.py` is `a.b.c`, `<root>/a/__init__.py` is `a`).

Parsing uses `tomllib` and accepts only these keys, with bounds: at most 20 roots, 200 operations of at most 20 matchers and 50 owners each, 2,000 entries, strings of at most 300 characters; an operation name once and an (operation, caller) pair once. An unknown key or a wrong value fails parsing naming the key. A hostile file cannot grow the input.

Rejected:

- **One Python test per operation, as today.** The rule lives in code nobody reads as a list; a detector and other repos cannot use it.
- **Allow entries per call line.** Lines move with every edit; the (operation, module) pair is what a reviewer judges.

### Decision 2: Three matchers, all static (REQ-740)

A call site is an (operation, caller module) pair, counted once however often it occurs, found by AST in a module under `roots`:

1. `calls`: dotted names of module-level callables, matched by resolving the caller's imports: `import os` then `os.replace(...)`, `import os as o` then `o.replace(...)`, `from os import replace` then `replace(...)`, and `from beads_orch.adapters.beads import bd_create` then `bd_create(...)` for the name `beads_orch.adapters.beads.bd_create`. Relative imports are resolved as `tests/unit/test_import_boundaries.py` does. A re-exported name is matched only under the names the registry lists.
2. `methods`: attribute names called on any receiver (`x.merge_into(...)`), for methods whose receiver type is not known statically.
3. `literals`: string constants passed as a positional argument of a call or held in a list or tuple literal (`git("update-ref", ...)`, `["create", title, ...]`), for operations performed by a subprocess command word.

Not matched: `getattr`, strings built at run time, calls through a variable holding the function, and tests (only `roots` are scanned). These limits keep the check exact and cheap; such indirection is rare and visible in review.

Rejected:

- **Type inference to resolve method receivers.** It needs a type checker in the dispatcher; the method name is precise enough for the names a registry protects.
- **Matching every string constant.** A command word such as `create` occurs as a dict key or a help text; positional arguments and list elements are where a command line is built.

### Decision 3: Five findings, and the ratchet only lets the count fall (REQ-740)

The check reports, each naming operation and module:

- `new`: a call site outside the operation's owners that no entry allows;
- `stale`: an entry whose operation has no call site in its caller;
- `reason`: an entry without a reason;
- `unknown`: an entry naming an operation the registry does not declare;
- `unmatched`: an operation none of whose matchers finds any call site in any module, owners included. A rename of the protected function would otherwise drop its guard without a failure.

The count of second paths is the number of call sites outside owners, allowed or not. Adding an entry or an owner is a visible diff of `path-registry.toml` with its reason, which the reviewer judges (`docs/agents/reviewer.md`). A stale entry fails until it is removed, so the registry follows the code down.

Rejected:

- **Comparing with the base branch's registry in the test.** A unit test has no base ref and must not start git (test tiers); the diff is what the reviewer sees.
- **No `unmatched` finding.** A registry whose names no longer exist passes forever.

### Decision 4: One pure check, two callers

`services/singlepaths.py` (standard library and `core` only, ADR-0119 `services` layer) defines `parse`, `sites`, `check` and `second_paths` (signatures under Implementation guidance). `sites` takes module name to source text; a source that fails `ast.parse` is returned as skipped, not raised. The module naming is `services/boundaries.module_of` of ADR-0170 if that is on the base; otherwise this change adds the same function, which the second change to land shares.

`tests/unit/test_single_paths.py` reads the working tree in-process (no git process) and calls `check`; the detector feeds the same functions sources from git. One rule set, so the gate and the detector never disagree.

The eight existing boundary tests stay; they check more than call sites (state keys, removed names, comparisons). A later change may move a test's call-site part onto the registry.

Rejected:

- **Extending `test_merge_service_boundary.py` into a general checker.** It is a gate test of this repo; the detector and other repos could not use it.

### Decision 5: orch's registry starts with four operations (REQ-741)

`path-registry.toml` at this repo's root, `roots = ["src"]`:

| operation | matchers | owners |
|---|---|---|
| `branch-move` | methods `merge_into`, `update_ref`; literal `update-ref` | `beads_orch.services.merge`, `beads_orch.adapters.git` |
| `atomic-replace` | calls `os.replace`, `os.rename` | `beads_orch.platform.util` |
| `process-start` | calls `subprocess.run`, `subprocess.Popen`, `subprocess.call`, `subprocess.check_call`, `subprocess.check_output` | `beads_orch.platform.util` |
| `ticket-create` | calls `beads_orch.adapters.beads.bd_create`, `beads_orch.adapters.beads.bd.bd_create` | `beads_orch.adapters.beads` |

Each has a `why` naming the invariant: [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) and ADR-0119 for branch moves; the fsync decision `beads-orch-2lov` for atomic replaces; the env scrub and process-group tracking of `util.sh` for process starts; the find-before-create of `ensure_ticket` for ticket creation. The implementing task generates the `[[allow]]` entries with the service at its base, never by copying the proposal's numbers (5 at d8a37c55). The ratchet guards these four operations from merge on; later changes add more operations with their own owners.

Rejected:

- **Seeding every operation the candidate lists (gate admission, agent start).** The admission and gate paths already have their own tests; agent start goes through `util.sh` and is covered by `process-start`.

### Decision 6: The detector reads the base tip from git, nothing else (REQ-743)

`app/pathdebt.py` holds the detector `path-debt` (trigger `pass`, output `candidate`, cap 1). At the repo's base branch tip it reads the registry through the one-blob reader of [ADR-0150](0150-coverage-blob-read.md) and the `.py` regular-file blobs under `roots` through `tree_sources` of `adapters/git/ops.py` (ADR-0170 Decision 5: one `git ls-tree`, one `git cat-file --batch`, argument lists only, blobs over 1 MB skipped and named). Sources are parsed with `ast.parse`; nothing is imported, compiled to bytecode or run. The working tree, open branches, ticket text and agent output are never read (REQ-713).

The finding: group `-`, key `path-debt:<db>`, title `Remove second code paths of <db>`, `measured` the count of second paths, `target` `path_debt_target`, `rank` the count. The frame of REQ-715:

- `Target: second code paths <= <target> (path_debt_target); measured <count> at <base> <short sha>.`
- Diagnosis: for each operation, compare each second path with the owner's path: what the owner does that the second path skips (a lock, an fsync, an env scrub, a find-before-create); decide whether the second path goes through the owner, whether the owner gains what the second path needs, or whether the second path is a distinct operation that deserves its own declared owner.
- Scope: route callers through the owners, extend owners, split an operation, and remove entries from the registry; never add an entry or an owner to cover a second path without the reviewer accepting its reason, and never weaken a test.
- Data (escaped JSON): base sha, `roots`, the count, the number of `new` and `unmatched` findings at the base tip (non-zero means a ratchet was bypassed or a guard was renamed away), the skipped files, and per operation (at most 50) its `why`, owners and at most 20 second-path modules with their allow reasons.

The detector keeps in memory the base tip of its last complete run per repo and returns the stored result while the tip is unchanged. This is behaviour, not a claimed saving (see Consequences and risks).

Rejected:

- **`ticket` output per operation.** A second path is often removed together with others of the same owner, and the user asked for aggregate debt as a change (2026-11-03).
- **A lower priority for operations without a safety `why`.** REQ-715 fixes priority 1 for candidates; ranking orders them.

### Decision 7: Refile only on growth (REQ-744)

The filing function stores `measured` next to `ticket` and `filed` in the `path-debt` entry (the `debt` section of REQ-718), as ADR-0169 Decision 5 and ADR-0170 Decision 6 do; a missing `measured` reads as "never filed". With the candidate open it is reused (REQ-717). After it is closed, a new one is filed only when the count exceeds the stored `measured`. If one of the sibling changes is on the base, this change extends its `measured` handling to `path-debt` and adds no second mechanism. A missing or malformed registry or a git error is logged as `<db>: path-debt check failed: …`, files nothing and writes no state.

Rejected:

- **Refiling whenever the count is over target.** A human who closes the candidate would see it again after every merge.

### Decision 8: Configuration and feature (REQ-742)

Per repo: `path_registry` (repo-relative path, no `..`, not absolute; unset: off) and `path_debt_target` (integer ≥ 0, default 0), declared in `platform/confkeys.py` like `flaky_debt_threshold`. A wrong value fails config load naming the repo and the key. The feature `path-debt` is registered in `app/pathdebt.py` (`keys` `repos.*.path_registry`, `tunes` `repos.*.path_debt_target`, `default_on=False`, `docs` `docs/guide/how/path-debt.md`), and `beads_orch.app.pathdebt` is added to `hooks.BUILTIN_FEATURE_MODULES` (ADR-0095, decision of 2026-11-05). `orch doctor` warns when `path_registry` is set while the journal is off (REQ-719: no detector runs) and when the file is absent or fails parsing at the base tip. This repo's `orch.toml` sets the keys only in the Workflow follow-up, after a release that knows them.

Rejected:

- **Turning the detector on by the presence of `path-registry.toml` alone.** An opt-in key keeps orch from filing candidates in a repo that has such a file for another purpose.

### Decision 9: REQ-712 is shared with the sibling changes

`debt-size-detector`, `debt-boundary-detector` and this change MODIFY REQ-712. This change's text lists all six detectors (`gate-debt`, `test-debt`, `flaky-debt`, `size-debt`, `boundary-debt`, `path-debt`) and adds `path-debt` to the labels of the one-filing-path AST test, so the archived spec is right only if this change archives after both siblings, which are planned first. The registry test of this change asserts that `path-debt` is registered and does not depend on `size-debt` or `boundary-debt`, so its tasks pass whichever change's code lands first. The Workflow follow-up checks the archived REQ-712.

Rejected:

- **Rewording REQ-712 to stop listing detectors.** That changes the framework's contract beyond this candidate.

## Out of scope

- Feeding the registry into prompts (the per-change list of existing implementations for the reviewer, proposer and architect); it needs a prompt budget decision (`beads-orch-sk7v`).
- Finding duplicate paths nobody declared (near-duplicate function bodies by AST similarity).
- Moving the eight existing boundary tests onto the registry.
- Fixing any second path; the detector's candidate goes through ranking and planning.
- A scheduled trigger; the `pass` trigger runs after merges, the only way the base changes under orch.

## Invariants

- **No push, no tag, no branch move.** The detector reads git with `ls-tree` and `cat-file`; filing stays in `app/debt.py`. The registry adds a gate check for branch moves (`branch-move`) and does not change how branches move.
- **The loop never stops.** Errors are caught per detector and repo by `run_pass` (REQ-719); a failed run writes no state. A source that does not parse is skipped, not an error.
- **Untrusted data.** The registry and the sources are written by agents and merged after review. They are parsed with `tomllib` and `ast.parse` only, never imported or run; only known keys within bounds are used; every operation name, matcher, owner, module, why and reason reaches ticket text only inside the escaped JSON block. Nothing from them becomes a command or an argument other than the fixed git invocations of `tree_sources`.
- **Hooks never stop the loop.** No hook event is added.

## Consequences and risks

- A repo can declare "operation X goes through Y" as data; the gate and the detector apply one rule set; orch's own gate guards four operations from merge on; the count of second paths reaches ranking as one P1 candidate with a target.
- **Contract additions:** the per-repo `orch.toml` keys `path_registry` and `path_debt_target`, the repo file `path-registry.toml`, the label, detector and feature `path-debt`, and the state field `measured` in the `path-debt` entry. No CLI command, result-file field, hook event, kind, prompt placeholder or dependency is added. The implementing tickets write a changelog fragment.
- **Risk: method names are coarse.** `methods` matches any receiver, so an unrelated `x.merge_into` elsewhere counts. Mitigation: the owner list or a distinct operation resolves it in review; the registry names only methods specific enough.
- **Risk: orch's own count files a candidate at once.** With `path_debt_target = 0` the first pass after the Workflow follow-up files a candidate for the second paths at that time (5 at d8a37c55). Intended: it is the debt; the follow-up sets the target deliberately.
- **Risk (accepted): a determined bypass is still possible** (`getattr`, a run-time string). Decision 2 accepts it; the reviewer sees such indirection.
- **Risk: cost per pass.** One `ls-tree`, one `cat-file` and an AST walk of the package per repo when the base tip moved. Not measured; the in-memory tip check keeps it to once per base change, and with `boundary-debt` on, both read the same sources. The Workflow follow-up compares pass durations in the journal before and after. No saving is claimed.
- **Security.** No new trust boundary: the registry and sources are repo content merged after review, handled as data (Invariants). The detector runs only the fixed git reads of `tree_sources`. Tickets that touch `adapters/git/ops.py` or parse repo content are `security-sensitive`. The requirement index lines for REQ-739 to REQ-744 are the security architect's sibling ticket.

## Implementation guidance

Order (migration plan of the change, strangler rule of ADR-0119): this ADR; the service; the repo registry and gate test; config and detector; docs; the merge gate. No state migration: the `path-debt` entry is new and `measured` is a field of it. The workspace turns the detector on in the Workflow follow-up.

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR | this ADR; one dated line in [ADR-0166](0166-debt-framework.md) | all | `tests/unit/test_docs_site.py` |
| Service | `src/beads_orch/services/singlepaths.py` (new): frozen dataclasses `Operation(name: str, calls: tuple[str, ...], methods: tuple[str, ...], literals: tuple[str, ...], owners: tuple[str, ...], why: str)`, `Allow(operation: str, caller: str, reason: str)`, `Registry(roots: tuple[str, ...], operations: tuple[Operation, ...], allows: tuple[Allow, ...])`, `Sites(found: frozenset[tuple[str, str]], skipped: tuple[str, ...])`, `Violation(kind: Literal["new", "stale", "reason", "unknown", "unmatched"], operation: str, module: str)`; `class RegistryError(ValueError)` naming the key; `parse(text: str) -> Registry`; `sites(sources: Mapping[str, str], registry: Registry) -> Sites`; `check(sites: Sites, registry: Registry) -> list[Violation]`; `second_paths(sites: Sites, registry: Registry) -> int`; module naming via `services/boundaries.module_of` or the same function added here | 1–4 | `tests/unit/test_singlepaths.py` (new: `test_req739_…` keys, bounds, duplicates, unknown key; `test_req740_…` each matcher, aliases, relative imports, owner submodules, each of the five findings, skipped unparsable source) |
| Repo registry | `path-registry.toml` (new, repo root); `tests/unit/test_single_paths.py` (new, in-process read of `src`) | 5 | `tests/unit/test_single_paths.py::test_req741_…` |
| Source reader | `src/beads_orch/adapters/git/ops.py`: `tree_sources` of ADR-0170 Decision 5, added only if absent | 6 | its tests from ADR-0170, or new ones in `tests/integration/` (security-sensitive) |
| Config | `src/beads_orch/platform/config.py`, `src/beads_orch/platform/confkeys.py`: `path_registry`, `path_debt_target`; `src/beads_orch/app/doctor.py`: two warnings | 8 | `tests/unit/test_req742_…` in the config and doctor test files |
| Detector | `src/beads_orch/app/pathdebt.py` (new): detector, finding text, in-memory tip cache, feature `path-debt`; `src/beads_orch/app/debt.py`: registers it, stores `measured`; `src/beads_orch/hooks.py`: `BUILTIN_FEATURE_MODULES` | 6–8 | `tests/integration/` against a temporary git repo and the fake `bd`: `test_req743_…`, `test_req744_…` |
| Framework | the `debt-framework` registry and one-filing-path tests list `path-debt` | 9 | `test_req712_…`, `tests/unit/test_debt_boundary.py` |
| Docs | `docs/guide/how/path-debt.md` (new), `docs/guide/how/debt.md`, `docs/agents/reviewer.md`, `docs/architecture.md` (rows for `services/singlepaths.py`, `app/pathdebt.py`), the configuration and label references, `docs/extending.md`, the template `orch.toml`, a changelog fragment | all | `tests/unit/test_docs_site.py`, `tests/unit/test_mechanism_guide.py`, `tests/unit/test_docs_labels.py` |

Error paths: `parse` raises `RegistryError` naming the key; an unparsable source is skipped and named; in the detector a missing or malformed registry or a git error is logged as `<db>: path-debt check failed: …`, files nothing and writes no state (REQ-744), and `run_pass` goes on (REQ-719).
