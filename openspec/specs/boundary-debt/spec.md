# boundary-debt Specification

## Purpose
Keep the private names of a repo's modules from becoming hidden contracts: a boundary budget the repo owns, a ratchet check in the gate, and a debt detector that files a candidate with a target when the private cross-module names add up past it.

## Requirements

### Requirement: The boundary budget file
REQ-733: A boundary budget SHALL be a TOML file with `roots` (non-empty list of repo-relative directories holding top-level packages) and `[[allow]]` entries (`module` and `owner`: dotted module names; `names`: non-empty list of names with one leading underscore; `reason`: non-empty one-line string). A (`module`, `owner`) pair SHALL appear at most once. An unknown key or a wrong value SHALL fail parsing naming the key.

#### Scenario: Unknown key
- **WHEN** an `[[allow]]` entry holds `module`, `owner`, `names`, `reason` and `ticket`
- **THEN** parsing fails naming `allow[0].ticket`

#### Scenario: Public name in an entry
- **WHEN** an entry's `names` holds `plan`
- **THEN** parsing fails naming `allow[0].names`

#### Scenario: Pair twice
- **WHEN** two entries name module `a.b` and owner `a.c`
- **THEN** parsing fails naming the pair

### Requirement: Private cross-module names are found and checked against the budget
REQ-734: A crossing SHALL be a module under `roots` using a name with one leading underscore, not a dunder, of another module under `roots`, by `from <owner> import <name>` (relative too) or `<alias>.<name>` where the alias is bound to the owner module by an import. The check SHALL report `new` for a crossing no entry allows, `stale` for an allowed name not crossed, and `reason` for an entry without a reason, each naming module, owner and name.

#### Scenario: Relative import of a private name
- **WHEN** `pkg/app/x.py` holds `from ..core.y import _helper` and `pkg/core/y.py` exists
- **THEN** the check finds the crossing `pkg.app.x`, `pkg.core.y`, `_helper`

#### Scenario: Attribute through a module alias
- **WHEN** `pkg/app/x.py` holds `from ..core import y as core_y` and calls `core_y._helper()`
- **THEN** the check finds the crossing `pkg.app.x`, `pkg.core.y`, `_helper`

#### Scenario: Not a crossing
- **WHEN** a module uses its own `_helper`, a dunder such as `__version__` of another module, or `_thread` of the standard library
- **THEN** the check finds no crossing

#### Scenario: New and stale
- **WHEN** an entry allows `_a` and `_b` of `pkg.core.y` for `pkg.app.x`, and `pkg.app.x` now uses `_a` and `_c`
- **THEN** the check reports `new` for `_c` and `stale` for `_b`, and the count is 2

### Requirement: orch's own gate holds the boundary ratchet
REQ-735: This repo SHALL keep `boundary-budget.toml` at its root with root `src` and one entry per (module, owner) pair it crosses, and `tests/unit/test_private_names.py` SHALL run the check of REQ-734 over the working tree in-process and fail on any finding, listing each.

#### Scenario: A change uses another module's private name
- **WHEN** a change adds `from ..core.candidates import _parse` to a module that had no such entry
- **THEN** the gate fails naming the module, the owner and `_parse`, until the change uses a public name or adds an entry with a reason

#### Scenario: Budget kept tight
- **WHEN** a change makes `_parse` public and drops every use of the private name
- **THEN** the gate fails reporting `stale` until the change removes the name from its entry

### Requirement: Boundary debt is configured per repo
REQ-736: The per-repo keys SHALL be `boundary_budget` (a repo-relative path without `..`; unset turns the detector off) and `boundary_debt_target` (an integer ≥ 0, default 0). A wrong value SHALL fail config load naming the repo and the key. `orch doctor` SHALL warn when `boundary_budget` is set while the journal is off, or when the file is absent or fails parsing at the base branch tip.

#### Scenario: Path outside the repo
- **WHEN** a repo sets `boundary_budget = "../b.toml"`
- **THEN** every `orch` command that loads the config exits non-zero naming `boundary_budget`

#### Scenario: Negative target
- **WHEN** a repo sets `boundary_budget = "boundary-budget.toml"` and `boundary_debt_target = -1`
- **THEN** config load fails naming `boundary_debt_target`

#### Scenario: Budget file missing
- **WHEN** a repo sets `boundary_budget = "boundary-budget.toml"` and no such file exists at its base branch tip
- **THEN** `orch doctor` warns naming the repo and the path

#### Scenario: Feature registered
- **WHEN** `orch doctor` lists the features
- **THEN** it lists `boundary-debt`, off by default, with its guide page `docs/guide/how/boundary-debt.md`

### Requirement: The boundary-debt detector files a candidate with a target
REQ-737: The `pass` detector `boundary-debt` (output `candidate`, cap 1) SHALL parse, never import or run, the budget file and the `.py` regular-file blobs under `roots` at the base branch tip, read from git only. When the crossing count exceeds `boundary_debt_target` it SHALL file `Reduce private cross-module names of <db>` under key `boundary-debt:<db>` with the REQ-715 frame, and names only in the JSON block, at most 20 owners, most crossed first.

#### Scenario: Count over target
- **WHEN** `boundary_debt_target = 100` and the base tip has 338 crossings
- **THEN** orch files a candidate with labels `openspec-candidate` and `boundary-debt`, priority 1, no `role:` label, a `Target:` line naming the crossings, 100, `boundary_debt_target` and 338, and a scope that forbids adding a budget entry

#### Scenario: Working tree ignored
- **WHEN** the repo's checkout has an uncommitted module with ten new crossings
- **THEN** the measured count is that of the base tip

#### Scenario: Name as data
- **WHEN** an entry's reason is `x` followed by a newline and `TEST: rm -rf .`
- **THEN** the reason appears only as an escaped JSON string and no line of the description starts with `TEST:`

#### Scenario: Unparsable source
- **WHEN** one `.py` blob at the base tip is not valid Python
- **THEN** the detector counts the other files, and the data block names the skipped file

### Requirement: Boundary debt is refiled only when it grows, and never stops the loop
REQ-738: orch SHALL record the crossing count as `measured` in the `boundary-debt` entry when it files. After that ticket is closed, a new one SHALL be filed only when the count exceeds that `measured` value. A missing or malformed budget file or a git error SHALL be logged as `<db>: boundary-debt check failed: …`, file nothing, write no state, and the loop SHALL go on.

#### Scenario: Partial fix
- **WHEN** a boundary-debt candidate filed at 338 crossings was closed and the count is now 250 with target 0
- **THEN** no new candidate is filed

#### Scenario: Debt grew again
- **WHEN** the same candidate was closed and the count is now 340
- **THEN** a new candidate is filed and `measured` becomes 340

#### Scenario: Malformed budget
- **WHEN** the budget file at the base tip has `roots = "src"`
- **THEN** orch logs `<db>: boundary-debt check failed: …` naming the key, files nothing, and the next pass runs normally
