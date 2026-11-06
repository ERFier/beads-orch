# tracker-vcs-ports Specification

## Purpose
TBD - created by archiving change ports-tracker-vcs. Update Purpose after archive.

## Requirements

### Requirement: The Tracker port covers what orch does with Beads
REQ-593: `ports.tracker.Tracker` SHALL declare every issue operation orch performs: read one or several issues, list ready, open and all issues (optionally by label), create, claim, set status, reopen, set the assignee, add and remove labels, set and unset metadata, comment, append notes, set title, priority and parent, add a dependency, close, and read the memories. Issue rows SHALL stay untrusted data.

#### Scenario: Create and read back
- **WHEN** a tracker creates an issue with title `T`, label `role:coder` and priority 1, and reads it by the returned id
- **THEN** the issue has title `T`, the label `role:coder`, priority 1 and status `open`

#### Scenario: Ready excludes blocked issues
- **WHEN** issue `b` blocks issue `a` and both are open
- **THEN** `ready()` lists `b` and not `a`, and lists `a` after `b` is closed

#### Scenario: Claim held by another
- **WHEN** an issue is claimed by another agent and the tracker claims it
- **THEN** `claim` returns that agent's name and the issue keeps its holder

### Requirement: The Beads adapter is the only way past beads.py to bd
REQ-594: `adapters.beads.BeadsTracker` SHALL implement `Tracker` over the functions of `beads.py`, so the pass cache, call counting and per-database lock apply to every call. No module other than `beads.py` SHALL call `beads.bd`; the calls outside it SHALL go through the adapter with their arguments and failure handling unchanged.

#### Scenario: Raw bd call found
- **WHEN** a module other than `beads.py` contains `bd(db, "reopen", tid)` with `bd` imported from `beads`
- **THEN** the boundary test fails and names the module and line

#### Scenario: Restore after a failed attempt
- **WHEN** an agent closed its ticket and orch restores the ticket's status, assignee, orch metadata and labels
- **THEN** the fake `bd` log has the same commands in the same order as before the change

### Requirement: The Vcs port and the git adapter cover refs, worktrees and merges
REQ-595: `ports.vcs.Vcs` SHALL declare revision lookup, ancestry, the checkouts of a branch, a worktree of a branch, a compare-and-swap ref update that creates without overwriting when no old value is given, a ref delete, the branch move and `merge_into`. `adapters.git.GitVcs` SHALL implement it with today's refusals, outcome kinds and messages.

#### Scenario: Create-only ref
- **WHEN** `update_ref` is called with no old value for a ref that already exists
- **THEN** it returns false and the ref keeps its commit

#### Scenario: Target moved
- **WHEN** `merge_into(source, target)` runs and `target` is not an ancestor of `source`
- **THEN** the outcome is not ok, its kind is `conflict` and the target is unchanged

#### Scenario: Target not allowed
- **WHEN** `merge_into` or `move_branch` runs for a target the `allowed` predicate rejects
- **THEN** the outcome kind is `refused` and no ref changes

### Requirement: Branch refs are written only by the git adapter
REQ-596: `gitops.merge_into`, `gitops._move_branch` and `gitops.checkouts_of` SHALL not exist. Every branch move, merge and orch ref write SHALL go through `adapters.git.GitVcs`, and no module other than `adapters/git.py` SHALL pass `update-ref` or `commit-tree` to `git`. A test in the gate SHALL check this for every module.

#### Scenario: Ticket merge through the adapter
- **WHEN** an approved ticket is merged into its base branch
- **THEN** the base branch points to a two-parent merge commit built by `GitVcs.merge_into`, as before the change

#### Scenario: Ref write outside the adapter
- **WHEN** a module other than `adapters/git.py` calls `git("update-ref", ...)`
- **THEN** the boundary test fails and names the module and line

### Requirement: Test fakes implement the ports
REQ-597: The test suite SHALL provide `MemoryTracker` and `MemoryVcs`, in-memory implementations of `Tracker` and `Vcs` that start no process. Each public method of a fake and of its adapter SHALL have the signature the Protocol declares.

#### Scenario: Signature drift
- **WHEN** a Protocol method gains a parameter that the fake or the adapter lacks
- **THEN** the contract suite of that port fails and names the method

#### Scenario: Fake starts no process
- **WHEN** a contract case runs against `MemoryTracker` or `MemoryVcs`
- **THEN** no `bd` or `git` process is started

### Requirement: Contract tests run against the adapter and the fake
REQ-598: Each port SHALL have one contract suite whose cases state behaviour only through the port and run against both the adapter (over the fake `bd` or a temporary git repo) and the in-memory fake. The suites SHALL run in every gate.

#### Scenario: Same case, both implementations
- **WHEN** the Vcs contract case "create-only ref" runs
- **THEN** it runs once against `GitVcs` on a temporary repo and once against `MemoryVcs`, and both pass

#### Scenario: Fake behaves differently
- **WHEN** `MemoryTracker.ready()` lists a blocked issue
- **THEN** the tracker contract suite fails for the fake parameter only
