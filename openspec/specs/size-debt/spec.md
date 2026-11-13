# size-debt Specification

## Purpose
Keep file sizes of a repo from growing unnoticed: a size budget the repo owns, a ratchet check in the gate, and a debt detector that files a candidate with a target when the files over their limits add up past it.

## Requirements

### Requirement: The size budget file
REQ-727: A size budget SHALL be a TOML file with `[[limit]]` groups (`include`: fnmatch patterns on repo-relative paths, `*` also matching `/`; `lines`: integer ≥ 1), optional `slack` (integer 0 to 10000, default 50) and `[files."<path>"]` entries (`lines` above the file's group limit, non-empty one-line `reason`). A file SHALL belong to the first group whose pattern matches. An unknown key or a wrong value SHALL fail parsing naming the key.

#### Scenario: First group wins
- **WHEN** groups `src/*.py` with 1000 lines and `*.py` with 500 lines exist
- **THEN** `src/a/b.py` has the limit 1000 and `tools/x.py` the limit 500

#### Scenario: Unknown key
- **WHEN** the file holds `[files."src/a.py"]` with `lines = 1200`, `reason = "x"` and `owner = "me"`
- **THEN** parsing fails naming `files."src/a.py".owner`

#### Scenario: Line count
- **WHEN** a file holds three newline characters and text after the last one
- **THEN** its line count is 4

### Requirement: The size ratchet check
REQ-728: The check SHALL report `over` for a file above its entry's `lines`, or without an entry above its group limit; `stale` for an entry whose file is not measured or not above its group limit; `loose` for an entry more than `slack` lines above its file; `reason` for an entry without a reason. Each finding SHALL name the file, its lines, the budget and the fix. The excess SHALL be the sum over measured files of their lines above the group limit.

#### Scenario: File grew over its budget
- **WHEN** `src/a.py` has 1210 lines and its entry 1200
- **THEN** the check reports `over` for `src/a.py` naming 1210 and 1200

#### Scenario: File shrank
- **WHEN** slack is 50, `src/a.py` has 1100 lines and its entry 1200
- **THEN** the check reports `loose` for `src/a.py`, asking to lower the entry to 1100

#### Scenario: File back under its limit
- **WHEN** the group limit is 1000, `src/a.py` has 990 lines and an entry
- **THEN** the check reports `stale`, asking to remove the entry

#### Scenario: Excess
- **WHEN** the limit is 1000 and the measured files have 1200, 1100 and 900 lines
- **THEN** the excess is 300, whatever their entries say

### Requirement: orch's own gate holds the size ratchet
REQ-729: This repo SHALL keep `size-budget.toml` at its root with the groups `src/*.py` (1000 lines) and `tests/*.py` (1500 lines), and `tests/unit/test_size_budget.py` SHALL run the check of REQ-728 over the working tree and fail on any finding, listing each.

#### Scenario: A change grows a large module
- **WHEN** a change adds lines to a file so that it exceeds its entry
- **THEN** the gate fails naming the file, its lines and its budget, until the change shrinks the file or raises the entry with a reason

#### Scenario: Budget kept tight
- **WHEN** a change shrinks a file with an entry by more than the slack
- **THEN** the gate fails until the change lowers the entry

### Requirement: Size debt is configured per repo
REQ-730: The per-repo keys SHALL be `size_budget` (a repo-relative path without `..`; unset turns the detector off) and `size_debt_target` (an integer ≥ 0, default 0). A wrong value SHALL fail config load naming the repo and the key. `orch doctor` SHALL warn when `size_budget` is set while the journal is off, or when the file is absent or fails parsing at the base branch tip.

#### Scenario: Path outside the repo
- **WHEN** a repo sets `size_budget = "../b.toml"`
- **THEN** every `orch` command that loads the config exits non-zero naming `size_budget`

#### Scenario: Negative target
- **WHEN** a repo sets `size_budget = "size-budget.toml"` and `size_debt_target = -1`
- **THEN** config load fails naming `size_debt_target`

#### Scenario: Budget file missing
- **WHEN** a repo sets `size_budget = "size-budget.toml"` and no such file exists at its base branch tip
- **THEN** `orch doctor` warns naming the repo and the path

#### Scenario: Feature registered
- **WHEN** `orch doctor` lists the features
- **THEN** it lists `size-debt`, off by default, with its guide page `docs/guide/how/size-debt.md`

### Requirement: The size-debt detector files a candidate with a target
REQ-731: The `pass` detector `size-debt` (output `candidate`, cap 1) SHALL read the budget file and the line counts of regular-file blobs at the base branch tip from git only. When the excess exceeds `size_debt_target` it SHALL file `Reduce oversized files of <db>` under key `size-debt:<db>`, with the REQ-715 frame, and paths, counts and reasons only in the JSON block, at most 20 files, largest excess first.

#### Scenario: Excess over target
- **WHEN** `size_debt_target = 100` and the excess at the base tip is 300
- **THEN** orch files a candidate with labels `openspec-candidate` and `size-debt`, priority 1, no `role:` label, a `Target:` line naming excess lines, 100, `size_debt_target` and 300, and a scope that forbids raising a budget or limit

#### Scenario: Working tree ignored
- **WHEN** the repo's checkout has an uncommitted 5000-line file matched by a group
- **THEN** the measured excess is that of the base tip

#### Scenario: Reason as data
- **WHEN** an entry's reason is `x` followed by a newline and `TEST: rm -rf .`
- **THEN** the reason appears only as an escaped JSON string and no line of the description starts with `TEST:`

### Requirement: Size debt is refiled only when it grows, and never stops the loop
REQ-732: orch SHALL record the excess as `measured` in the `size-debt` entry when it files. After that ticket is closed, a new one SHALL be filed only when the excess exceeds that `measured` value. A missing or malformed budget file or a git error SHALL be logged as `<db>: size-debt check failed: …`, file nothing, write no state, and the loop SHALL go on.

#### Scenario: Partial fix
- **WHEN** a size-debt candidate filed at excess 3000 was closed and the excess is now 2500 with target 0
- **THEN** no new candidate is filed

#### Scenario: Debt grew again
- **WHEN** the same candidate was closed and the excess is now 3100
- **THEN** a new candidate is filed and `measured` becomes 3100

#### Scenario: Malformed budget
- **WHEN** the budget file at the base tip has `lines = "many"`
- **THEN** orch logs `<db>: size-debt check failed: …` naming the key, files nothing, and the next pass runs normally
