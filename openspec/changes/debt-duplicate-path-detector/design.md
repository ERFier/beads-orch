# Design

## Context

The debt framework (ADR-0166) has one registry in `app/debt.py`, a pure service `services/debt.py` (`Detector`, `Finding`, `candidate_text`, `plan`) and the one filing function `file_findings`. A `pass` detector runs after the merge pass while the journal or the config changed (REQ-714); a `candidate` finding is filed with the frame of REQ-715 under its orch-key (REQ-717) and recorded in `debt.<detector>.<db>.<group>` (REQ-718). Detectors may read the journal, `state.json`, the configuration and git (REQ-713).

The sibling changes `debt-size-detector` (ADR-0169) and `debt-boundary-detector` (ADR-0170) add `size-debt` and `boundary-debt` with one shape: a file the repo owns, a pure check, a gate test, a `pass` detector that reads the base tip from git and files one P1 candidate with a target, and refiling only on growth through a stored `measured`. This change follows that shape on purpose, so the three detectors read alike, and reuses `boundary-debt`'s source reader.

Today single paths are guarded by eight hand-written AST tests, one per operation (proposal's Why). They encode the rule in Python per operation; there is no place that declares "operation X goes through Y", so an operation without its own test has no guard, and the measurement found 5 second paths of 3 unguarded operations.

Goals: a registry file the repo owns that declares operations, their owners and the known second paths; one pure check used by the gate test and the detector; the registry in orch's own gate; a `path-debt` detector that files one P1 candidate with a target.

Non-goals: prompt input for reviewers, undeclared duplicates, moving the existing boundary tests, fixing the second paths (proposal's Out of scope).

## Decisions

### Decision 1: The registry declares operations, owners and allowed second paths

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

An operation has a `name` (lowercase letters, digits and `-`), at least one matcher (`calls`, `methods` or `literals`, Decision 2), a non-empty `owners` list of dotted module names, and a one-line `why`. An owner covers its submodules (`beads_orch.adapters.git` covers `beads_orch.adapters.git.ops`). An `[[allow]]` entry names one operation and one caller module and a `reason`. `roots` map files to modules as in `debt-boundary-detector` Decision 1 (`<root>/a/b/c.py` is `a.b.c`, `<root>/a/__init__.py` is `a`). Parsing uses `tomllib` and accepts only these keys, with bounds (at most 20 roots, 200 operations of at most 20 matchers and 50 owners each, 2,000 entries, strings of at most 300 characters, a (operation, caller) pair once, an operation name once), so a hostile file cannot grow the input.

*Rejected:* one Python test per operation, as today. The rule lives in code nobody reads as a list; a detector and other repos cannot use it. *Rejected:* allow entries per call line. Lines move with every edit; the (operation, module) pair is what a reviewer judges.

### Decision 2: Three matchers, all static

A call site is an (operation, caller module) pair, counted once however often it occurs, found by AST in a module under `roots`:

1. `calls`: dotted names of module-level callables, matched by resolving the caller's imports: `import os` then `os.replace(...)`, `import os as o` then `o.replace(...)`, `from os import replace` then `replace(...)`, and `from beads_orch.adapters.beads import bd_create` then `bd_create(...)` for the name `beads_orch.adapters.beads.bd_create`. Relative imports are resolved like `tests/unit/test_import_boundaries.py` does. A re-exported name is matched only under the names the registry lists.
2. `methods`: attribute names called on any receiver (`x.merge_into(...)`), for methods whose receiver type is not known statically.
3. `literals`: string constants passed as a positional argument of a call or held in a list or tuple literal (`git("update-ref", ...)`, `["create", title, ...]`), for operations performed by a subprocess command word.

Not matched: `getattr`, strings built at run time, calls through a variable holding the function, and tests (only `roots` are scanned). These limits keep the check exact and cheap; such indirection is rare and visible in review.

*Rejected:* type inference to resolve method receivers. It needs a type checker in the dispatcher; the method name is precise enough for the names a registry protects. *Rejected:* matching every string constant. A command word such as `create` occurs as a dict key or a help text; positional arguments and list elements are where a command line is built.

### Decision 3: Five findings, and the ratchet only lets the count fall

The check (REQ-740) reports, each naming operation and module:

- `new`: a call site outside the operation's owners that no entry allows;
- `stale`: an entry whose operation has no call site in its caller;
- `reason`: an entry without a reason;
- `unknown`: an entry naming an operation the registry does not declare;
- `unmatched`: an operation none of whose matchers finds any call site in any module, owners included. A rename of the protected function would otherwise drop its guard without a failure.

The count of second paths is the number of call sites outside owners, allowed or not. Adding an entry or an owner is a visible diff of `path-registry.toml` with its reason, which the reviewer judges (`docs/agents/reviewer.md`). A stale entry fails until it is removed, so the registry follows the code down.

*Rejected:* comparing with the base branch's registry in the test. A unit test has no base ref and must not start git (test tiers); the diff is what the reviewer sees. *Rejected:* no `unmatched` finding. A registry whose names no longer exist passes forever.

### Decision 4: One pure check, two callers

`services/singlepaths.py` (standard library and `core` only, ADR-0119 `services`): `parse(text) -> Registry`, `sites(sources: Mapping[str, str], registry) -> Sites` (module name to source text; a source that fails `ast.parse` is returned as skipped, not raised), `check(sites, registry) -> list[Violation]` and `second_paths(sites, registry) -> int`. It takes the module naming of `debt-boundary-detector`'s `services/boundaries.module_of` if that is on the base, and otherwise adds the same function, which the second change to land shares. `tests/unit/test_single_paths.py` reads the working tree in-process (no git process) and calls `check`; the detector feeds it sources from git. One rule set, so the gate and the detector never disagree.

The eight existing boundary tests stay; they check more than call sites. A later change may move a test's call-site part onto the registry.

*Rejected:* extending `test_merge_service_boundary.py` into a general checker. It is a gate test of this repo; the detector and other repos could not use it.

### Decision 5: orch's registry starts with four operations

`path-registry.toml` in this repo, `roots = ["src"]`:

| operation | matchers | owners |
|---|---|---|
| `branch-move` | methods `merge_into`, `update_ref`; literal `update-ref` | `beads_orch.services.merge`, `beads_orch.adapters.git` |
| `atomic-replace` | calls `os.replace`, `os.rename` | `beads_orch.platform.util` |
| `process-start` | calls `subprocess.run`, `subprocess.Popen`, `subprocess.call`, `subprocess.check_call`, `subprocess.check_output` | `beads_orch.platform.util` |
| `ticket-create` | calls `beads_orch.adapters.beads.bd_create`, `beads_orch.adapters.beads.bd.bd_create` | `beads_orch.adapters.beads` |

Each has a `why` naming the invariant (ADR-0019 and ADR-0119 for branch moves; the fsync decision `beads-orch-2lov`; the env scrub and process-group tracking of `util.sh`; find-before-create of `ensure_ticket`). The task generates the `[[allow]]` entries with the service at its base, never by copying the proposal's numbers (5 at d8a37c55). The ratchet guards these four operations from merge on; more operations are added by later changes with their own owners.

*Rejected:* seeding every operation the candidate lists (gate admission, agent start). The admission and gate paths already have their own tests; agent start goes through `util.sh` and is covered by `process-start`.

### Decision 6: The detector reads the base tip from git, nothing else

`app/pathdebt.py` holds the detector `path-debt` (trigger `pass`, output `candidate`, cap 1). At the repo's base branch tip it reads the registry through the one-blob reader of ADR-0150 and the `.py` regular-file blobs under `roots` through `tree_sources` of `adapters/git/ops.py` (`debt-boundary-detector` Decision 5: one `git ls-tree`, one `git cat-file --batch`, argument lists only, blobs over 1 MB skipped and named). Sources are parsed with `ast.parse`; nothing is imported, compiled to bytecode or run. The working tree, open branches, ticket text and agent output are never read (REQ-713).

The finding: group `-`, key `path-debt:<db>`, title `Remove second code paths of <db>`, `measured` the count of second paths, `target` `path_debt_target`, `rank` the count. The frame of REQ-715:

- `Target: second code paths <= <target> (path_debt_target); measured <count> at <base> <short sha>.`
- Diagnosis: for each operation, compare each second path with the owner's path: what the owner does that the second path skips (a lock, an fsync, an env scrub, a find-before-create); decide whether the second path goes through the owner, whether the owner gains what the second path needs, or whether the second path is a distinct operation that deserves its own declared owner.
- Scope: route callers through the owners, extend owners, split an operation, and remove entries from the registry; never add an entry or an owner to cover a second path without the reviewer accepting its reason, and never weaken a test.
- Data (escaped JSON): base sha, `roots`, the count, the number of `new` and `unmatched` findings at the base tip (non-zero means a ratchet was bypassed or a guard was renamed away), the skipped files, and per operation (at most 50) its `why`, owners and at most 20 second-path modules with their allow reasons.

The detector keeps in memory the base tip of its last complete run per repo and returns the stored result while the tip is unchanged; this is behaviour, not a claimed saving (see Risks).

*Rejected:* `ticket` output per operation. A second path is often removed together with others of the same owner, and the user asked for aggregate debt as a change (2026-11-03). *Rejected:* a lower priority for operations without a safety `why`. REQ-715 fixes priority 1 for candidates; ranking orders them.

### Decision 7: Refile only on growth

The filing function stores `measured` next to `ticket` and `filed` in the `path-debt` entry, as `debt-size-detector` Decision 5 and `debt-boundary-detector` Decision 6 do; a missing `measured` reads as "never filed". With the candidate open it is reused (REQ-717). After it is closed, a new one is filed only when the count exceeds the stored `measured`. If one of the sibling changes is on the base, this change extends its `measured` handling to `path-debt` and adds no second mechanism.

*Rejected:* refiling whenever the count is over target. A human who closes the candidate would see it again after every merge.

### Decision 8: Configuration and feature

Per repo: `path_registry` (repo-relative path, no `..`, not absolute; unset: off) and `path_debt_target` (integer ≥ 0, default 0), declared in `platform/confkeys.py` like `flaky_debt_threshold`. The feature `path-debt` is registered in `app/pathdebt.py` (`keys` `repos.*.path_registry`, `tunes` `repos.*.path_debt_target`, `default_on=False`, `docs` `docs/guide/how/path-debt.md`), and `beads_orch.app.pathdebt` is added to `hooks.BUILTIN_FEATURE_MODULES` (decision of 2026-11-05). `orch doctor` warns when `path_registry` is set while the journal is off (REQ-719: no detector runs) and when the file is absent or fails parsing at the base tip. This repo's `orch.toml` sets the keys only in the Workflow follow-up, after a release that knows them.

*Rejected:* turning the detector on by the presence of `path-registry.toml` alone. An opt-in key keeps orch from filing candidates in a repo that has such a file for another purpose.

### Decision 9: REQ-712 is shared with the sibling changes

`debt-size-detector`, `debt-boundary-detector` and this change MODIFY REQ-712. This change's text lists all six detectors, so the archived spec is right only if this change archives after both siblings, which are planned first. The registry test of this change asserts that `path-debt` is registered and does not depend on `size-debt` or `boundary-debt`, so its tasks pass whichever change's code lands first. The Workflow follow-up checks the archived REQ-712.

*Rejected:* rewording REQ-712 to stop listing detectors. That changes the framework's contract beyond this candidate.

## Invariants

- **No push, no tag, no branch move.** The detector reads git with `ls-tree` and `cat-file`; filing stays in `app/debt.py`. The registry adds a gate check for branch moves (`branch-move`) and does not change how branches move.
- **The loop never stops.** Errors are caught per detector and repo by `run_pass` (REQ-719); a failed run writes no state. A source that does not parse is skipped, not an error.
- **Untrusted data.** The registry and the sources are written by agents and merged after review. They are parsed with `tomllib` and `ast.parse` only, never imported or run; only known keys within bounds are used; every operation name, matcher, owner, module, why and reason reaches ticket text only inside the escaped JSON block. Nothing from them becomes a command or an argument other than the fixed git invocations of `tree_sources`.
- **Hooks never stop the loop.** No hook event is added.

## Risks / Trade-offs

- **Method names are coarse.** `methods` matches any receiver, so an unrelated `x.merge_into` elsewhere counts. → The owner list or a distinct operation resolves it in review; the registry names only methods specific enough.
- **orch's own count files a candidate at once.** With `path_debt_target = 0` the first pass after the follow-up files a candidate for the 5 second paths. → Intended: it is the debt; the follow-up sets the target deliberately.
- **A determined bypass is still possible** (`getattr`, a run-time string). → Decision 2 accepts it; the reviewer sees such indirection.
- **Cost per pass.** One `ls-tree`, one `cat-file` and an AST walk of the package per repo when the base tip moved. Not measured; the in-memory tip check keeps it to once per base change, and with `boundary-debt` on, both read the same sources. → The Workflow follow-up compares pass durations in the journal before and after.

## Migration Plan

One change, no state migration: the `path-debt` entry is new and `measured` is a field of it. The ADR first, then the service, then the repo registry and gate test, then config and detector, then docs, then the merge gate. The workspace turns the detector on in the Workflow follow-up.

## Open Questions

None.
