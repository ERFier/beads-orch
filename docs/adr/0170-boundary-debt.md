# ADR-0170: Boundary debt: a boundary budget the repo owns, a private-name ratchet in the gate and a `boundary-debt` detector

Status: Accepted · Date: 2026-11-12 · Candidate `beads-orch-ry7l` (coverage: partial) · Ticket `beads-orch-bdne1.3` · Spec `openspec/changes/debt-boundary-detector` · Capability `boundary-debt` (ADDED REQ-733 to REQ-738); `debt-framework` (MODIFIED REQ-712) · Builds on [ADR-0166](0166-debt-framework.md) (debt framework; adds a fifth detector), [ADR-0119](0119-target-architecture.md) Decision 6 (a rule recorded in the repo and checked in the gate), [ADR-0168](0168-legacy-dissolution.md) (legacy layer emptied), [ADR-0169](0169-size-debt.md) (`debt-size-detector`, the sibling detector of the same shape), [ADR-0150](0150-coverage-blob-read.md) (reading one blob at a revision) and [ADR-0095](0095-mechanism-guide.md) (feature registration and guide page)

## Context

**Two code paths for one operation went unnoticed.** On 2026-11-01 review-job merges bypassed the merge queue's lock (`beads-orch-x6g9`). The user asked for structural debt to be detected and fixed through the same mechanism as test debt (candidate `beads-orch-ry7l`, split from `beads-orch-15og`).

**The layer rules are already a gate check, and hold.** [ADR-0119](0119-target-architecture.md) Decision 6 made the layer map a gate test (`tests/unit/test_import_boundaries.py`, REQ-722, REQ-723). [ADR-0168](0168-legacy-dissolution.md) (`legacy-dissolution`) emptied the legacy layer, so the legacy ratchet the user asked for on 2026-11-06 is no longer needed: the layer test fails for any module outside the layers. Measured on 2026-11-12 at `develop` 9708fb9d: 0 layer violations.

**Module contracts are still crossed by private names.** The same measurement (AST over `src/beads_orch`; a name with one leading underscore that a module imports from another module or reads as an attribute of an imported module): **338** uses (distinct user module, owner module, name), across 118 module pairs, by 60 of the package's modules, of 266 private names of 49 owners. Examples: `app.kinds.common` (47 of its private names are used elsewhere), `core.candidates` (35), `app.pipeline.run` (27). 179 of the 338 cross modules of the same package; 186 run from `app` to `app`. Nothing records or limits this number, so it can only grow.

**The debt framework has no structural detector for boundaries.** [ADR-0166](0166-debt-framework.md) registered `gate-debt`, `test-debt` and `flaky-debt` and left new detectors to their own parts, each at most M. [ADR-0169](0169-size-debt.md) (`debt-size-detector`) adds `size-debt`. This change follows that shape on purpose, so the two detectors read alike.

**Findings must be candidates with a target (user direction 2026-11-03).** Small fix tickets did not reach an aggregate target: four gate-time tickets trimmed about 30 s while the gate grew from 384 s to about 850 s. The private-name count is an aggregate, so it is filed as one P1 candidate with an explicit target and a scope that can reach it (REQ-715).

**No saving is claimed.** This change records and bounds private cross-module names and files work to reduce them. It does not itself make a name public or move code, and the cost of a detector run is not measured (Risks).

**Candidate and coverage.** This change covers `beads-orch-ry7l` in part. Its remaining part (the proposal's `Coverage:` line): a layer map and import-rule check run by orch for repos that have no boundary test of their own, and the invariant registry of single code paths ("operation X always goes through Y").

Goals: a budget file the repo owns; one pure check used by the gate test and the detector; the ratchet in orch's own gate; a `boundary-debt` detector that files one P1 candidate with a target.

Non-goals: layer rules for other repos (a layer map in the budget file and an import-rule check run by orch; this repo's layer rules stay in `tests/unit/test_import_boundaries.py`); duplicate code paths, the invariant registry and near-duplicate function bodies (other detector parts); private names used by tests; names reached only through `import a.b` and a dotted chain, `getattr` or strings (Decision 2); making any private name public or moving code (the candidate goes through ranking and planning); a scheduled trigger.

### Requirement changes

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): `openspec/changes/debt-boundary-detector`. New capability `boundary-debt`:

- **REQ-733** The boundary budget file.
- **REQ-734** Private cross-module names are found and checked against the budget.
- **REQ-735** orch's own gate holds the boundary ratchet.
- **REQ-736** Boundary debt is configured per repo.
- **REQ-737** The boundary-debt detector files a candidate with a target.
- **REQ-738** Boundary debt is refiled only when it grows, and never stops the loop.

MODIFIED, `debt-framework`: **REQ-712** (One registry of debt detectors files every debt ticket) lists five detectors, `gate-debt`, `test-debt`, `flaky-debt`, `size-debt` and `boundary-debt`, and adds the label `boundary-debt` to the AST check of the one filing path.

**New contract items:**

- `orch.toml` keys, per repo: `boundary_budget` (repo-relative path; unset: off) and `boundary_debt_target` (integer ≥ 0, default 0);
- repo file: `boundary-budget.toml` in this repo, read by the gate test and, once the Workflow follow-up sets `boundary_budget`, by the detector;
- state: the field `measured` in the `debt["boundary-debt"][<db>]["-"]` entry (the section of REQ-718; the same field ADR-0169 adds for `size-debt`);
- label and detector `boundary-debt`; feature `boundary-debt` (guide page `docs/guide/how/boundary-debt.md`);
- modules: `services/boundaries.py`, `app/boundarydebt.py`; the reader `tree_sources` and the public `tree_file` in `adapters/git/ops.py`.

No CLI command, result-file field, hook event, prompt placeholder or dependency is added.

## Decision

### Decision 1: The budget lives in a TOML file the repo owns, one entry per module pair

```toml
roots = ["src"]

[[allow]]
module = "beads_orch.app.gitops"
owner = "beads_orch.adapters.git.ops"
names = ["_head", "_tree_file"]
reason = "recorded at ratchet start (debt-boundary-detector, 2026-11-12); reduce through the boundary-debt candidate"
```

`roots` are the directories whose children are top-level packages or modules; a file `<root>/a/b/c.py` is module `a.b.c`, `<root>/a/__init__.py` is `a`. Parsing uses `tomllib` and accepts only these keys, with bounds: at most 20 roots, at most 5,000 entries of at most 200 names, strings of at most 300 characters, names matching `_[A-Za-z0-9_]*` and not starting with `__`. A (`module`, `owner`) pair appears at most once. An unknown key or a wrong value fails parsing naming the key (`allow[0].ticket`, `allow[0].names`) or the pair (REQ-733), so a hostile file cannot grow the input. One entry per pair keeps the file at about 120 entries for this repo instead of 338, and puts all uses of one owner by one module, which a reviewer judges together, in one place.

Rejected:

- **One entry per name.** Three times the entries and reasons for the same review.
- **A count per owner only.** A new private use would hide behind a removed one, and the gate could not name what changed.

### Decision 2: What counts as a crossing

A crossing is a (module, owner, name) triple, counted once however often it occurs, where both modules are under `roots`, the module is not the owner, and the name has one leading underscore and is not a dunder (REQ-734). Two forms are found by AST:

1. `from <owner> import <name>`, absolute or relative (resolved like `tests/unit/test_import_boundaries.py` does), where `<owner>` is a module under `roots`. A package's `__init__` is its own module, so `from pkg import _x` is a crossing with owner `pkg`.
2. `<alias>.<name>` where `<alias>` is a plain name the module binds to an owner module by `import <owner> as <alias>` or `from <package> import <owner-module>` (with or without `as`), anywhere in the module.

Not counted: `import a.b` followed by `a.b._x` (a dotted chain), `getattr` and strings, names of the standard library or third parties, and tests (only `roots` are scanned; this repo's root is `src`). These limits keep the check exact and cheap; a chain or a `getattr` is rare and visible in review. Same-package crossings count: the measurement shows 179 of 338 are within a package, and a package-private convention would need a rule this repo does not have.

Rejected:

- **Counting every attribute access `x._y`.** It flags private attributes of objects (`self._lock`), which are not module contracts.
- **Counting occurrences.** One more call of an already crossed name is not new debt; the triple is the contract.

### Decision 3: The ratchet only lets the count fall

The check reports `new` (a crossing no entry allows), `stale` (an allowed name no longer crossed) and `reason` (an entry without a reason), each naming module, owner and name (REQ-734). A new crossing fails; adding it to an entry is a visible diff of `boundary-budget.toml` with its `reason`, which the reviewer judges (`docs/agents/reviewer.md`). A name no longer crossed fails until it is removed, so the budget follows the code down (REQ-735). No slack: the counts are exact, unlike line counts that change with every edit.

Rejected:

- **Comparing with the base branch's budget in the test.** A unit test has no base ref and must not start git (test tiers); the diff is what the reviewer sees.

### Decision 4: One pure check, two callers

`services/boundaries.py` (standard library only, ADR-0119 `services` layer) holds the one rule set: `parse`, `module_of`, `crossings`, `check` (Implementation guidance). `tests/unit/test_private_names.py` reads the working tree in-process (no git process) and calls `check`; the detector feeds it sources from git. The gate and the detector never disagree.

`tests/unit/test_import_boundaries.py` keeps its own `imported` function; it is a gate test of this repo, and the service does not replace it.

Rejected:

- **Adding the private-name check to `test_import_boundaries.py`.** The detector could not use it, and other repos have no such test.

### Decision 5: The detector reads the base tip from git, nothing else

`app/boundarydebt.py` holds the detector `boundary-debt` (trigger `pass`, output `candidate`, cap 1). At the repo's base branch tip it reads:

- the budget file through the one-blob reader of [ADR-0150](0150-coverage-blob-read.md), called through the public `tree_file` (Implementation guidance, public reader note);
- the `.py` regular-file blobs (modes `100644`, `100755`) under `roots` through `tree_sources` in `adapters/git/ops.py`: one `git ls-tree -r -z --full-tree <rev> -- <roots>` and one `git cat-file --batch` over the matched blob ids, argument lists only, blobs over 1 MB skipped and named. `tree_line_counts` of ADR-0169 exists, so both share one blob reader.

Sources are decoded as UTF-8 with replacement and parsed with `ast.parse`; nothing is imported, compiled to bytecode or run. A source that does not parse is skipped and named, not an error. Symlinks and submodules are not read; the working tree, open branches, ticket text and agent output are never read (REQ-713, REQ-737).

The finding: group `-`, key `boundary-debt:<db>`, title `Reduce private cross-module names of <db>`, `measured` the count, `target` `boundary_debt_target`, `rank` the count. It is filed only when the count exceeds `boundary_debt_target`. The frame of REQ-715 ([ADR-0166](0166-debt-framework.md) Decision 4):

- `Target: private cross-module names <= <target> (boundary_debt_target); measured <count> at <base> <short sha>.`
- Diagnosis: start with the owners crossed most; for each, the names other modules use are its real contract: decide per name whether it becomes public API of the owner, whether the code that needs it moves into the owner, or whether two modules implement the same operation and one path should go (the `beads-orch-x6g9` case); keep the layer rules of `docs/architecture-target.md` (or the repo's equivalent).
- Scope: rename private names to public ones with a docstring, move code between modules and layers, merge duplicate paths, and remove names and entries from the budget file; never add an entry or a name to one, and never weaken a test.
- Data (escaped JSON): base sha, `roots`, the count, the number of `new` findings at the base tip (non-zero means a ratchet was bypassed), the skipped files, and at most 20 owners, most crossed first, each with its count and at most 20 `[module, name]` pairs.

The detector remembers in memory the base tip of its last complete run per repo and returns the stored result while the tip is unchanged. This is behaviour, not a claimed saving (Risks).

Rejected:

- **Measuring the dispatcher's checkout of the repo.** It may hold uncommitted or other-branch files; the base tip is what was merged.
- **`ticket` output per owner.** One owner's names are often fixed together with their users across modules; the aggregate is a change (user direction 2026-11-03).
- **Importing the modules to inspect them.** That would run repo code in the dispatcher.

### Decision 6: Refile only on growth

The filing function stores `measured` next to `ticket` and `filed` in the `boundary-debt` entry, as ADR-0169 Decision 5 does for `size-debt`; a missing `measured` reads as "never filed". With the candidate open it is reused (REQ-717). After it is closed, a new one is filed only when the count exceeds the stored `measured` (REQ-738). Whichever of the two changes lands first adds the field handling in `app/debt.py` for its own detector; the second extends the same code to its detector and does not add a second mechanism. Where this rule lives: Implementation guidance, refile placement.

Rejected:

- **Refiling whenever the count is over target.** A human who closes the candidate would see it again after every merge.

### Decision 7: Configuration and feature

Per repo: `boundary_budget` (repo-relative path, no `..`, not absolute; unset: off) and `boundary_debt_target` (integer ≥ 0, default 0), declared in `platform/confkeys.py` like `flaky_debt_threshold`. A wrong value fails config load naming the repo and the key (REQ-736). The feature `boundary-debt` is registered in `app/boundarydebt.py` (`keys` `repos.*.boundary_budget`, `tunes` `repos.*.boundary_debt_target`, `default_on=False`, `docs` `docs/guide/how/boundary-debt.md`), and `beads_orch.app.boundarydebt` is added to `hooks.BUILTIN_FEATURE_MODULES` (decision of 2026-11-05, [ADR-0095](0095-mechanism-guide.md) Decision 5). `orch doctor` warns when `boundary_budget` is set while the journal is off (REQ-719: no detector runs), and when the file is absent or fails parsing at the base tip. This repo's `orch.toml` sets the keys only in the Workflow follow-up, after a release that knows them.

Rejected:

- **Turning the detector on by the presence of `boundary-budget.toml` alone.** An opt-in key keeps orch from filing candidates in a repo that has such a file for another tool.

### Decision 8: REQ-712 is shared with `debt-size-detector`

Both changes MODIFY REQ-712. This change's text lists all five detectors, so the archived spec is right in either archive order only if this change archives after `debt-size-detector`, which is planned first. The registry test of this change asserts that `boundary-debt` is registered and does not depend on `size-debt`, so its tasks pass whichever change's code lands first. The Workflow follow-up checks the archived REQ-712.

Rejected:

- **Rewording REQ-712 to stop listing detectors.** That changes the framework's contract beyond this candidate.

## Invariants

- **No push, no tag, no branch move.** The detector reads git with `ls-tree` and `cat-file` only; filing stays in `app/debt.py` (REQ-712).
- **The loop never stops.** Errors are caught per detector and repo by `run_pass` (REQ-719); a failed run writes no state. A missing or malformed budget file or a git error is logged as `<db>: boundary-debt check failed: …`, files nothing and writes no state (REQ-738). A source that does not parse is skipped, not an error.
- **Untrusted data.** The budget file and the sources are written by agents and merged after review. They are parsed with `tomllib` and `ast.parse` only, never imported or run; only known keys within bounds are used; every module name, owner, private name, path and reason reaches ticket text only inside the escaped JSON block (`json.dumps(..., ensure_ascii=True)`), so no description line starts with `TEST:` (REQ-737). Nothing from them becomes a command or an argument other than the fixed git invocations, which take `roots` as pathspecs after `--` and blob ids that `ls-tree` returned.
- **Hooks never stop the loop.** No hook event is added.

## Consequences and risks

- No module of this repo can start using another module's private name without a visible, reasoned diff of `boundary-budget.toml`; the budget can only shrink with the code.
- Boundary debt reaches ranking, proposal and planning as one P1 candidate with a target, a diagnosis and a scope.
- **Risk: orch's own count files a candidate at once.** With `boundary_debt_target = 0` the first pass after the follow-up files a candidate for 338 crossings. Intended: it is the debt; the follow-up sets the target deliberately and the candidate goes through ranking.
- **Risk: renames touch many files.** Making a name public changes every user and the patch targets of tests. The candidate's scope allows it; the layer and size checks still hold.
- **Risk: same-package crossings may be intended.** Each stays allowed by its entry with a reason; the target, not the gate, decides how far to reduce.
- **Risk: cost per pass.** One `ls-tree`, one `cat-file` and an AST parse of the package (156 files in `src/`) per repo when the base tip moved. Not measured; the in-memory tip check keeps it to once per base change. The Workflow follow-up compares pass durations in the journal before and after.
- **Risk (accepted): edits outside orch.** A base moved by a human merge is measured at the next pass after the journal changes; merges under orch always write the journal.
- **Risk: REQ-712 archive order** (Decision 8). Mitigated by planning this change after `debt-size-detector` and by the Workflow follow-up's check of the archived text.
- **Security:** no new trust boundary. The budget file and the Python sources at the base tip are agent-written repo content read by orch; they are bounded, parsed (never imported or run) into known keys and syntax trees, and reach ticket text only as escaped JSON, the same path as ADR-0166's data blocks. The git reads take fixed argument lists, `roots` only after `--`, and blob ids from `ls-tree`. REQ-733 to REQ-738 are recorded here, not implemented; their requirement index lines belong to the security architect's index (`docs/security/security-requirements.md`).

## Implementation guidance

Order (tasks.md of the change): this ADR; the pure service; the repo budget and gate test; the git reader; config keys and the feature; the detector; doctor; docs; the merge gate.

**`src/beads_orch/services/boundaries.py`** (new, standard library and `core` only):

```python
@dataclass(frozen=True)
class Allow:
    module: str
    owner: str
    names: frozenset[str]
    reason: str


@dataclass(frozen=True)
class Budget:
    roots: tuple[str, ...]
    allow: tuple[Allow, ...]


@dataclass(frozen=True, order=True)
class Crossing:
    module: str
    owner: str
    name: str


@dataclass(frozen=True)
class Found:
    crossings: frozenset[Crossing]
    skipped: tuple[str, ...]  # modules whose source failed ast.parse


@dataclass(frozen=True)
class Violation:
    kind: Literal["new", "stale", "reason"]
    module: str
    owner: str
    name: str | None  # None for "reason"
    message: str  # names module, owner, name and the fix


def parse(text: str) -> Budget: ...  # ValueError naming the key or the pair (REQ-733)
def module_of(path: str, roots: Sequence[str]) -> str | None: ...
def crossings(sources: Mapping[str, str]) -> Found: ...  # module name -> source text
def check(found: Found, budget: Budget) -> list[Violation]: ...
```

**Layer note (planner, ADR-0119).** `adapters` may not import `services`, so `adapters/git/ops.tree_sources` returns decoded texts and never parses; `app/boundarydebt.py` passes them to `services.boundaries.crossings`. One rule set stays.

```python
def tree_sources(
    cwd: str | Path,
    rev: str,
    roots: Sequence[str],
    max_bytes: int = 1_000_000,
) -> tuple[dict[str, str], list[str]]: ...  # (path -> text, skipped paths)
```

It runs `git ls-tree -r -z --full-tree <rev> -- <roots>`, keeps entries of type `blob` with mode `100644` or `100755` whose path ends in `.py`, feeds their blob ids to one `git cat-file --batch` through the reader `tree_line_counts` already uses, and decodes each blob as UTF-8 with `errors="replace"`; blobs over `max_bytes` go to the skipped list. A git error raises (the detector's caller logs it).

**Public reader note (planner, REQ-735).** `adapters.git.ops._tree_file` and `_head` are private, so the detector and doctor using them would add crossings to the ratchet. The git ticket adds a public `tree_file(cwd, rev, path)` in `ops.py` that delegates to `_tree_file` (existing callers unchanged); new code uses it and the public `adapters.git` port for the base tip.

**`src/beads_orch/app/boundarydebt.py`** (new): the `Detector` `boundary-debt` (`trigger="pass"`, `output="candidate"`, `cap=1`, `applies` true when `boundary_budget` is set), its `detect` (base tip through the public port, `tree_file` for the budget, `boundaries.parse`, `tree_sources`, `module_of` per path, `crossings`, `check` for the `new` count, `candidate_text` of `services/debt.py` with the frame of Decision 5), the in-memory last-tip cache per repo, and `register_feature("boundary-debt", ..., module=__name__)`. `app/debt.py` registers the detector; `hooks.BUILTIN_FEATURE_MODULES` lists `beads_orch.app.boundarydebt`.

**Feature note (planner, ADR-0095).** `tests/unit/test_mechanism_guide.py::test_req495_real_tree` fails for a config key no feature covers, so the config ticket also creates `app/boundarydebt.py` with only the feature registration, its `BUILTIN_FEATURE_MODULES` entry and a minimal guide page; the detector ticket adds the detector to that module.

**Refile placement (planner, REQ-713).** A detector may read journal, state, config and git, not `bd`, so it cannot see whether the candidate is still open. The refile-on-growth rule of Decision 6 therefore lives in `app/debt.file_findings`: for a detector in one module-level set `_REFILE_ON_GROWTH` (here `boundary-debt`; `debt-size-detector` already added the same rule for `size-debt` as `_SIZE_DEBT` in `app/debt.py`, so join both into that one set and mechanism), a finding whose key is not open and whose `measured` is not greater than the stored numeric `measured` of its entry is dropped (no ticket, entry unchanged; a missing or non-numeric stored value means never filed); `measured` is written whenever the entry is written (filed or reused). Other detectors are unchanged.

**Configuration:** `platform/confkeys.py` and `platform/config.py` (the two keys, validation of REQ-736); `app/doctor.py` (the two warnings, using `tree_file` and the public port).

**Repo files:** `boundary-budget.toml` (entries generated by measuring the task's base, never copied from this ADR); `tests/unit/test_private_names.py` (`test_req735_private_names_hold`).

**Docs:** `docs/guide/how/boundary-debt.md` (feature `boundary-debt`), `docs/guide/how/debt.md`, `docs/agents/reviewer.md` (a new entry needs a reason that holds), `docs/architecture.md` (rows for the two modules), `docs/extending.md` (the fifth built-in detector in the detector list, if it lists them), the configuration and label references, the template `orch.toml` (the two keys, commented out), and a changelog fragment. `tests/fakes/agent` needs no change: no prompt or result field changes.

**Tests:** unit tests for the service (`test_req733_…`, `test_req734_…`), the repo ratchet (`test_req735_…`), the config keys and doctor (`test_req736_…`), the boundary test listing `boundary-debt` (REQ-712); integration tests for `tree_sources` and the detector against a temporary git repo with the fake `bd` (`test_req737_…`, `test_req738_…`). Requirement tests are named `test_req<n>_…`. The tickets touching subprocesses, git reads or agent-written input (`tree_sources`, `tree_file`, the detector, the budget parser) are `security-sensitive`.

## Migration

None required. Both keys are opt-in: with `boundary_budget` unset the detector does not run and nothing changes.

- **Configuration:** a workspace that wants the detector sets, per repo, `boundary_budget = "<repo-relative path>"` (`repos.*.boundary_budget`) and optionally `boundary_debt_target = <n>` (`repos.*.boundary_debt_target`, default 0), and adds that budget file to the repo.
- **Labels:** the label `boundary-debt` is new; it appears on candidates the detector files.
- **State:** the `debt["boundary-debt"][<db>]["-"]` entry is new and carries the field `measured` beside `ticket` and `filed`; no existing entry changes and no migration step runs.
- **Not changed:** no result-file field, hook event, CLI command or prompt placeholder is added, so `docs/extending.md`'s contracts and `tests/fakes/agent` need no change; the template `orch.toml` gets commented examples of the two keys (config ticket).
- **Repo:** this repo adds `boundary-budget.toml` and its gate test; the workspace's `orch.toml` sets the keys in the Workflow follow-up.
