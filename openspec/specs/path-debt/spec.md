# path-debt Specification

## Purpose
Keep each operation on one code path: a registry the repo owns declares its protected operations, their owners and the known second paths; a ratchet check in the gate fails on a new second path; and a debt detector files a candidate with a target when the second paths add up past it.

## Requirements

### Requirement: The path registry file
REQ-739: A path registry SHALL be a TOML file with `roots` (repo-relative source directories), `[[operation]]` entries (`name`, at least one of `calls`, `methods`, `literals`, non-empty `owners` of dotted module names, a one-line `why`) and `[[allow]]` entries (`operation`, `caller` module, a one-line `reason`). An operation name and an (operation, caller) pair SHALL appear once. An unknown key or a wrong value SHALL fail parsing naming the key.

#### Scenario: Unknown key
- **WHEN** an `[[allow]]` entry holds `operation`, `caller`, `reason` and `ticket`
- **THEN** parsing fails naming `allow[0].ticket`

#### Scenario: Operation without a matcher
- **WHEN** an `[[operation]]` entry has `name`, `owners` and `why` but none of `calls`, `methods` and `literals`
- **THEN** parsing fails naming `operation[0]`

#### Scenario: Pair twice
- **WHEN** two entries allow operation `atomic-replace` for caller `pkg.app.x`
- **THEN** parsing fails naming the pair

### Requirement: Call sites of declared operations are found and checked against the registry
REQ-740: A call site SHALL be a module under `roots` calling a declared operation by a `calls` name resolved through its imports, a `methods` attribute name, or a `literals` string as a positional argument or list or tuple element. A site outside the owners and their submodules is a second path. The check SHALL report `new`, `stale`, `reason`, `unknown` and `unmatched` (design Decision 3), each naming operation and module.

#### Scenario: Call through an import alias
- **WHEN** `pkg/app/x.py` holds `import os as o` and calls `o.replace(a, b)`, and `atomic-replace` declares `calls = ["os.replace"]` with owner `pkg.platform.util`
- **THEN** the check finds the second path `atomic-replace`, `pkg.app.x`

#### Scenario: Owner submodule and command word
- **WHEN** `branch-move` declares `literals = ["update-ref"]` with owner `pkg.adapters.git`, and `pkg/adapters/git/ops.py` calls `git("update-ref", ref)`
- **THEN** the check finds a call site and no second path

#### Scenario: New and stale
- **WHEN** an entry allows `atomic-replace` for `pkg.app.x`, `pkg.app.x` no longer calls `os.replace`, and `pkg.app.y` now does
- **THEN** the check reports `new` for `pkg.app.y` and `stale` for `pkg.app.x`

#### Scenario: Guard renamed away
- **WHEN** `branch-move` declares `methods = ["merge_into"]` and no module calls a method of that name
- **THEN** the check reports `unmatched` for `branch-move`

### Requirement: orch's own gate holds the path registry
REQ-741: This repo SHALL keep `path-registry.toml` at its root with root `src`, the operations `branch-move`, `atomic-replace`, `process-start` and `ticket-create`, and one `[[allow]]` entry per second path it has, and `tests/unit/test_single_paths.py` SHALL run the check of REQ-740 over the working tree in-process and fail on any finding, listing each.

#### Scenario: A change adds a second path
- **WHEN** a change adds a call of `subprocess.run` to a module outside `beads_orch.platform.util` that has no entry
- **THEN** the gate fails naming `process-start` and the module, until the change goes through the owner or adds an entry with a reason

#### Scenario: Registry kept tight
- **WHEN** a change routes `adapters/skills.py` through `util.atomic_write`
- **THEN** the gate fails reporting `stale` until the change removes that entry

### Requirement: Path debt is configured per repo
REQ-742: The per-repo keys SHALL be `path_registry` (a repo-relative path without `..`; unset turns the detector off) and `path_debt_target` (an integer ≥ 0, default 0). A wrong value SHALL fail config load naming the repo and the key. `orch doctor` SHALL warn when `path_registry` is set while the journal is off, or when the file is absent or fails parsing at the base branch tip.

#### Scenario: Path outside the repo
- **WHEN** a repo sets `path_registry = "../p.toml"`
- **THEN** every `orch` command that loads the config exits non-zero naming `path_registry`

#### Scenario: Negative target
- **WHEN** a repo sets `path_registry = "path-registry.toml"` and `path_debt_target = -1`
- **THEN** config load fails naming `path_debt_target`

#### Scenario: Registry file missing
- **WHEN** a repo sets `path_registry = "path-registry.toml"` and no such file exists at its base branch tip
- **THEN** `orch doctor` warns naming the repo and the path

#### Scenario: Feature registered
- **WHEN** `orch doctor` lists the features
- **THEN** it lists `path-debt`, off by default, with its guide page `docs/guide/how/path-debt.md`

### Requirement: The path-debt detector files a candidate with a target
REQ-743: The `pass` detector `path-debt` (output `candidate`, cap 1) SHALL parse, never import or run, the registry and the `.py` regular-file blobs under `roots` at the base branch tip, read from git only. When the count of second paths exceeds `path_debt_target` it SHALL file `Remove second code paths of <db>` under key `path-debt:<db>` with the REQ-715 frame, and names and reasons only in the JSON block.

#### Scenario: Count over target
- **WHEN** `path_debt_target = 2` and the base tip has 5 second paths
- **THEN** orch files a candidate with labels `openspec-candidate` and `path-debt`, priority 1, no `role:` label, a `Target:` line naming the second code paths, 2, `path_debt_target` and 5, and a scope that forbids adding an entry or owner without an accepted reason

#### Scenario: Working tree ignored
- **WHEN** the repo's checkout has an uncommitted module with three new second paths
- **THEN** the measured count is that of the base tip

#### Scenario: Reason as data
- **WHEN** an entry's reason is `x` followed by a newline and `TEST: rm -rf .`
- **THEN** the reason appears only as an escaped JSON string and no line of the description starts with `TEST:`

#### Scenario: Unparsable source
- **WHEN** one `.py` blob at the base tip is not valid Python
- **THEN** the detector counts the other files, and the data block names the skipped file

### Requirement: Path debt is refiled only when it grows, and never stops the loop
REQ-744: orch SHALL record the count of second paths as `measured` in the `path-debt` entry when it files. After that ticket is closed, a new one SHALL be filed only when the count exceeds that `measured` value. A missing or malformed registry or a git error SHALL be logged as `<db>: path-debt check failed: …`, file nothing, write no state, and the loop SHALL go on.

#### Scenario: Partial fix
- **WHEN** a path-debt candidate filed at 5 second paths was closed and the count is now 3 with target 0
- **THEN** no new candidate is filed

#### Scenario: Debt grew again
- **WHEN** the same candidate was closed and the count is now 6
- **THEN** a new candidate is filed and `measured` becomes 6

#### Scenario: Malformed registry
- **WHEN** the registry at the base tip has `roots = "src"`
- **THEN** orch logs `<db>: path-debt check failed: …` naming the key, files nothing, and the next pass runs normally
