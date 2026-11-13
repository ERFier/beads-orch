# Design

## Context

The debt framework (ADR-0166) has one registry in `app/debt.py`, a pure service `services/debt.py` (`Detector`, `Finding`, `candidate_text`, `plan`) and the one filing function `file_findings`. A `pass` detector runs after the merge pass while the journal or the config changed (REQ-714); a `candidate` finding is filed with the frame of REQ-715 under its orch-key (REQ-717) and recorded in `debt.<detector>.<db>.<group>` (REQ-718). Detectors may read the journal, `state.json`, the configuration and git (REQ-713).

The layer map is a gate test since ADR-0119 Decision 6, and ADR-0168 emptied the legacy layer; at `develop` 9708fb9d it has no violations. What remains of the candidate's "module boundary violations and private cross-module names" in this repo is the private names: 338 uses across 118 module pairs (proposal's Why). The sibling change `debt-size-detector` (ADR-0169) adds `size-debt` with the same shape: a budget file the repo owns, a pure check, a gate test, a `pass` detector that files one P1 candidate with a target, and refiling only on growth through a stored `measured`. This change follows that shape on purpose, so the two detectors read alike.

Goals: a budget file the repo owns; one pure check used by the gate test and the detector; the ratchet in orch's own gate; a `boundary-debt` detector that files one P1 candidate with a target.

Non-goals: layer rules for other repos, duplicate code paths, the invariant registry, making names public (proposal's Out of scope).

## Decisions

### Decision 1: The budget lives in a TOML file the repo owns, one entry per module pair

```toml
roots = ["src"]

[[allow]]
module = "beads_orch.app.gitops"
owner = "beads_orch.adapters.git.ops"
names = ["_head", "_tree_file"]
reason = "recorded at ratchet start (debt-boundary-detector, 2026-11-12); reduce through the boundary-debt candidate"
```

`roots` are the directories whose children are top-level packages or modules; a file `<root>/a/b/c.py` is module `a.b.c`, `<root>/a/__init__.py` is `a`. Parsing uses `tomllib` and accepts only these keys, with bounds (at most 20 roots, at most 5,000 entries of at most 200 names, strings of at most 300 characters, names matching `_[A-Za-z0-9_]*` and not starting with `__`), so a hostile file cannot grow the input. One entry per (module, owner) pair keeps the file at about 120 entries for this repo instead of 338, and puts all uses of one owner by one module, which a reviewer judges together, in one place.

*Rejected:* one entry per name. Three times the entries and reasons for the same review. *Rejected:* a count per owner only. A new private use would hide behind a removed one, and the gate could not name what changed.

### Decision 2: What counts as a crossing

A crossing is a (module, owner, name) triple, counted once however often it occurs, where both modules are under `roots`, the module is not the owner, and the name has one leading underscore and is not a dunder. Two forms are found by AST:

1. `from <owner> import <name>`, absolute or relative (resolved like `tests/unit/test_import_boundaries.py` does), where `<owner>` is a module under `roots`. A package's `__init__` is its own module, so `from pkg import _x` is a crossing with owner `pkg`.
2. `<alias>.<name>` where `<alias>` is a plain name the module binds to an owner module by `import <owner> as <alias>` or `from <package> import <owner-module>` (with or without `as`), anywhere in the module.

Not counted: `import a.b` followed by `a.b._x` (a dotted chain), `getattr` and strings, names of the standard library or third parties, and tests (only `roots` are scanned; this repo's root is `src`). These limits keep the check exact and cheap; a chain or a `getattr` is rare and visible in review. Same-package crossings count: the measurement shows 179 of 338 are within a package, and a package-private convention would need a rule this repo does not have.

*Rejected:* counting every attribute access `x._y`. It flags private attributes of objects (`self._lock`), which are not module contracts. *Rejected:* counting occurrences. One more call of an already crossed name is not new debt; the triple is the contract.

### Decision 3: The ratchet only lets the count fall

The check (REQ-734) reports `new`, `stale` and `reason`. A new crossing fails; adding it to an entry is a visible diff of `boundary-budget.toml` with its `reason`, which the reviewer judges (`docs/agents/reviewer.md`). A name no longer crossed fails until it is removed, so the budget follows the code down. No slack: the counts are exact, unlike line counts that change with every edit.

*Rejected:* comparing with the base branch's budget in the test. A unit test has no base ref and must not start git (test tiers); the diff is what the reviewer sees.

### Decision 4: One pure check, two callers

`services/boundaries.py` (standard library only, ADR-0119 `services`): `parse(text) -> Budget`, `module_of(path, roots) -> str | None`, `crossings(sources: Mapping[str, str]) -> set[Crossing]` (module name to source text; a source that fails `ast.parse` is returned as skipped, not raised), `check(found, budget) -> list[Violation]`. `tests/unit/test_private_names.py` reads the working tree in-process (no git process) and calls `check`; the detector feeds it sources from git. One rule set, so the gate and the detector never disagree.

`tests/unit/test_import_boundaries.py` keeps its own `imported` function; it is a gate test of this repo, and the service does not replace it.

*Rejected:* adding the private-name check to `test_import_boundaries.py`. The detector could not use it, and other repos have no such test.

### Decision 5: The detector reads the base tip from git, nothing else

`app/boundarydebt.py` holds the detector `boundary-debt` (trigger `pass`, output `candidate`, cap 1). At the repo's base branch tip it reads the budget file through the one-blob reader of ADR-0150 and the `.py` regular-file blobs (modes `100644`, `100755`) under `roots` through one helper in `adapters/git/ops.py`: one `git ls-tree -r -z --full-tree <rev> -- <roots>` and one `git cat-file --batch` over the matched blob ids, argument lists only, blobs over 1 MB skipped and named. If `debt-size-detector` has added `tree_line_counts` by then, both share one blob reader. Sources are decoded as UTF-8 with replacement and parsed with `ast.parse`; nothing is imported, compiled to bytecode or run. Symlinks and submodules are not read; the working tree, open branches, ticket text and agent output are never read (REQ-713).

The finding: group `-`, key `boundary-debt:<db>`, title `Reduce private cross-module names of <db>`, `measured` the count, `target` `boundary_debt_target`, `rank` the count. The frame of REQ-715:

- `Target: private cross-module names <= <target> (boundary_debt_target); measured <count> at <base> <short sha>.`
- Diagnosis: start with the owners crossed most; for each, the names other modules use are its real contract: decide per name whether it becomes public API of the owner, whether the code that needs it moves into the owner, or whether two modules implement the same operation and one path should go (the `beads-orch-x6g9` case); keep the layer rules of `docs/architecture-target.md` (or the repo's equivalent).
- Scope: rename private names to public ones with a docstring, move code between modules and layers, merge duplicate paths, and remove names and entries from the budget file; never add an entry or a name to one, and never weaken a test.
- Data (escaped JSON): base sha, `roots`, the count, the number of `new` findings at the base tip (non-zero means a ratchet was bypassed), the skipped files, and at most 20 owners, most crossed first, each with its count and at most 20 `[module, name]` pairs.

The detector remembers in memory the base tip of its last complete run per repo and returns the stored result while the tip is unchanged; this is behaviour, not a claimed saving (see Risks).

*Rejected:* measuring the dispatcher's checkout of the repo. It may hold uncommitted or other-branch files; the base tip is what was merged. *Rejected:* `ticket` output per owner. One owner's names are often fixed together with their users across modules; the aggregate is a change (user direction 2026-11-03). *Rejected:* importing the modules to inspect them. That would run repo code in the dispatcher.

### Decision 6: Refile only on growth

The filing function stores `measured` next to `ticket` and `filed` in the `boundary-debt` entry, as `debt-size-detector` Decision 5 does for `size-debt`; a missing `measured` reads as "never filed". With the candidate open it is reused (REQ-717). After it is closed, a new one is filed only when the count exceeds the stored `measured`. Whichever of the two changes lands first adds the field handling in `app/debt.py` for its own detector; the second extends the same code to its detector and does not add a second mechanism.

*Rejected:* refiling whenever the count is over target. A human who closes the candidate would see it again after every merge.

### Decision 7: Configuration and feature

Per repo: `boundary_budget` (repo-relative path, no `..`, not absolute; unset: off) and `boundary_debt_target` (integer ≥ 0, default 0), declared in `platform/confkeys.py` like `flaky_debt_threshold`. The feature `boundary-debt` is registered in `app/boundarydebt.py` (`keys` `repos.*.boundary_budget`, `tunes` `repos.*.boundary_debt_target`, `default_on=False`, `docs` `docs/guide/how/boundary-debt.md`), and `beads_orch.app.boundarydebt` is added to `hooks.BUILTIN_FEATURE_MODULES` (decision of 2026-11-05). `orch doctor` warns when `boundary_budget` is set while the journal is off (REQ-719: no detector runs) and when the file is absent or fails parsing at the base tip. This repo's `orch.toml` sets the keys only in the Workflow follow-up, after a release that knows them.

*Rejected:* turning the detector on by the presence of `boundary-budget.toml` alone. An opt-in key keeps orch from filing candidates in a repo that has such a file for another tool.

### Decision 8: REQ-712 is shared with `debt-size-detector`

Both changes MODIFY REQ-712. This change's text lists all five detectors, so the archived spec is right in either archive order only if this change archives after `debt-size-detector`, which is planned first. The registry test of this change asserts that `boundary-debt` is registered and does not depend on `size-debt`, so its tasks pass whichever change's code lands first. The Workflow follow-up checks the archived REQ-712.

*Rejected:* rewording REQ-712 to stop listing detectors. That changes the framework's contract beyond this candidate.

## Invariants

- **No push, no tag, no branch move.** The detector reads git with `ls-tree` and `cat-file`; filing stays in `app/debt.py`.
- **The loop never stops.** Errors are caught per detector and repo by `run_pass` (REQ-719); a failed run writes no state. A source that does not parse is skipped, not an error.
- **Untrusted data.** The budget file and the sources are written by agents and merged after review. They are parsed with `tomllib` and `ast.parse` only, never imported or run; only known keys within bounds are used; every module name, owner, private name, path and reason reaches ticket text only inside the escaped JSON block. Nothing from them becomes a command or an argument other than the fixed git invocations, which take `roots` as pathspecs after `--` and blob ids that `ls-tree` returned.
- **Hooks never stop the loop.** No hook event is added.

## Risks / Trade-offs

- **orch's own count files a candidate at once.** With `boundary_debt_target = 0` the first pass after the follow-up files a candidate for 338 crossings. → Intended: it is the debt; the follow-up sets the target deliberately and the candidate goes through ranking.
- **Renames touch many files.** Making a name public changes every user and the patch targets of tests. → The candidate's scope allows it; the layer and size checks still hold.
- **Same-package crossings may be intended.** → Each stays allowed by its entry with a reason; the target, not the gate, decides how far to reduce.
- **Cost per pass.** One `ls-tree`, one `cat-file` and an AST parse of the package (156 files in `src/`) per repo when the base tip moved. Not measured; the in-memory tip check keeps it to once per base change. → The Workflow follow-up compares pass durations in the journal before and after.
- **Edits outside orch.** A base moved by a human merge is measured at the next pass after the journal changes. → Accepted; merges under orch always write the journal.

## Migration Plan

One change, no state migration: the `boundary-debt` entry is new and `measured` is a field of it. The ADR first, then the service, then the repo budget and gate test, then config and detector, then docs, then the merge gate. The workspace turns the detector on in the Workflow follow-up.

## Open Questions

None.
