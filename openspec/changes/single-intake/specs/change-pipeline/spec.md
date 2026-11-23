## ADDED Requirements

### Requirement: propose in a single-intake repo takes only a fresh ranking
REQ-768: Storing a ranking SHALL set `candidates.fresh[db]` to its time for each repo whose pending freed slot it served, and for a manual ranking each repo with a free slot. `propose` of a change-merge or free-slot run in a single-intake repo SHALL take a batch only while `fresh[db]` is set, record it as the run's `ranked_at` and clear it; otherwise wait with `waiting for a fresh ranking`.

#### Scenario: Merge, ranking, propose
- **WHEN** repo `app` has single intake, change `y` merges, and the run of `y` reaches `propose` before the ranking for `y` is stored
- **THEN** the step waits with `waiting for a fresh ranking`, and after that ranking is stored it proposes that ranking's first batch and the run's `ranked_at` is the ranking's time

#### Scenario: Old ranking not used
- **WHEN** a ranking was stored and already used by a `propose` of `app`, and no slot freed since
- **THEN** no run for a free slot starts in `app`, and no `propose` of `app` takes a batch from it

#### Scenario: Failed ranking
- **WHEN** the ranking for `y` fails and its ticket gets needs-human
- **THEN** `propose` keeps waiting, and after `orch candidates rank` stores a ranking it proposes from it

#### Scenario: Repo without single intake
- **WHEN** repo `lib` has no single intake and its run reaches `propose`
- **THEN** it takes a batch from the stored ranking as before

### Requirement: orch expedite opens an expedited run
REQ-769: In a single-intake repo, a mark of `orch expedite` on an open candidate or bug not yet proposed SHALL start, at the next pass and with no ranking, a run of kind `expedited` at `propose`, beside an active run, logged `run <run> started for expedited <id>`. It SHALL take the stored batch holding the id, else a batch of the id alone, run the steps from `propose` through `plan` and end. At most one expedited run per repo.

#### Scenario: Expedited bug with only mini changes in flight
- **WHEN** repo `app` has single intake, `max_changes = 3`, three mini changes hold slots, no run is active, and the user runs `orch expedite app-9` on an open bug in no batch
- **THEN** at the next pass a run of kind `expedited` proposes a batch holding only `app-9`, and no ranking ticket is created

#### Scenario: Beside a run waiting for approval
- **WHEN** the run of change `y` waits at `approve-proposal` and the user expedites candidate `c-1` of stored batch `x`
- **THEN** an expedited run proposes `x`, and the run of `y` keeps waiting at `approve-proposal`

#### Scenario: Every step through plan
- **WHEN** `steps = ["close-candidates", "follow-up", "propose", "approve-proposal", "plan"]` and an expedited run proposes `x`
- **THEN** it waits for `orch approve` on the proposal, plans `x`, and ends; `close-candidates` and `follow-up` run in the run of `x`'s change merge

#### Scenario: Second expedited unit
- **WHEN** an expedited run for `app-9` is active and the user expedites `app-11`
- **THEN** no second expedited run starts until the first ends

#### Scenario: Repo without single intake
- **WHEN** repo `lib` has no single intake and the user expedites `lib-3`
- **THEN** no expedited run starts, and `lib-3` goes first in dispatch as before

## MODIFIED Requirements

### Requirement: Which batch comes next
At `autonomy = 3`, `propose` SHALL take: a batch or parked proposal with an expedited candidate, in mark order; the oldest parked proposal; the rest of the ranking (in a single-intake repo the fresh one, bug batches included), pins first. Otherwise it SHALL wait for `orch pipeline start <batch>`. It SHALL skip with a log line a batch whose candidates are all closed, with an open `blocks` dependency or open `blocked_by` ticket, or already proposed with open candidates.

#### Scenario: Human chooses the batch
- **WHEN** `autonomy = 0` and the pipeline reaches `propose`
- **THEN** it waits, and after `orch pipeline start role-routing` it proposes that batch

#### Scenario: blocked_by names an open ticket
- **WHEN** `autonomy = 3`, the first ranked batch `b` has `blocked_by = ["x-9"]`, `x-9` is open, and the second ranked batch `c` is not blocked
- **THEN** `propose` takes `c`, and the log has `batch b skipped: x-9 named in blocked_by is open`

#### Scenario: blocked_by names a closed ticket
- **WHEN** the first ranked batch `b` has `blocked_by = ["x-9"]` and `x-9` is closed
- **THEN** `propose` takes `b`

#### Scenario: Parked proposal before the rest
- **WHEN** `autonomy = 3`, batch `p` is parked, and the stored ranking has batch `q` with no expedited candidate
- **THEN** `propose` takes the parked proposal of `p`

#### Scenario: Expedited batch before a parked proposal
- **WHEN** `autonomy = 3`, batch `p` is parked, and the stored ranking has batch `x` with an expedited candidate
- **THEN** `propose` takes `x`

#### Scenario: Bug batch from the fresh ranking
- **WHEN** repo `app` has single intake and the fresh ranking's first batch is `bugs:gate-bugs`
- **THEN** `propose` takes `bugs:gate-bugs`

### Requirement: orch starts a run for a free change slot
With `autonomy = 3`, no active run, no queued change merge, no pause, and a batch or parked proposal to take, orch SHALL start a run at `propose`, logged `run <run> started for a free change slot: <n> of <max> changes in flight`, when `n < max_changes` and `n ≥ 1` or the last run skipped `propose` (REQ-577); in a single-intake repo only while `candidates.fresh[db]` is set. Such a run without a proposal SHALL end when a change merge is queued, whose run starts in the same tick.

#### Scenario: Propose early with one slot
- **WHEN** `max_changes = 1`, `autonomy = 3`, and the run that planned change `y` finished
- **THEN** no run starts while `y` is in flight, and the run of `y`'s change merge proposes the next batch

#### Scenario: Two changes in flight
- **WHEN** repo `lib` has no single intake, `max_changes = 2`, `autonomy = 3`, and the run that planned change `y` finished
- **THEN** a run for a free slot starts, the log has `run <run> started for a free change slot: 1 of 2 changes in flight`, it proposes and plans the next batch `z`, both `y` and `z` are in flight, and no further run starts

#### Scenario: Change merge first
- **WHEN** a run for a free slot waits at `propose` with no batch left in the ranking and change `y` merges
- **THEN** the run ends with `run <run> for a free slot ended: change y finished first`, and the run of `y` starts in the same tick with `close-candidates`

#### Scenario: Interleaved merges with one release
- **WHEN** `max_changes = 2`, changes `y` and `z` are planned in that order, `z` merges before `y`, and the steps include `release`
- **THEN** the run of `z` and then the run of `y` each close their own candidates and run `release` one after the other, and no two runs are active at once

#### Scenario: Below autonomy 3
- **WHEN** `autonomy = 2`, `max_changes = 2`, and change `y` is in flight
- **THEN** no run for a free slot starts, and `orch pipeline start z` starts a run that proposes `z`

#### Scenario: Defaults
- **WHEN** a repo does not set `max_changes` and change `y` is in flight
- **THEN** no run for a free slot starts

#### Scenario: Slot freed without a change merge
- **WHEN** repo `lib` has no single intake, `max_changes = 1`, the run of change `y` skipped `propose` because a mini change held the slot, and the mini change ends, so nothing is in flight
- **THEN** a run for a free slot starts and proposes the next batch

#### Scenario: Single intake waits for the fresh ranking
- **WHEN** repo `app` has single intake, `max_changes = 2`, the run that planned `y` finished, and no fresh ranking is set for `app`
- **THEN** no run for a free slot starts until a ranking sets `candidates.fresh` for `app`, and then one starts and proposes from it

### Requirement: Parallel changes need integration branches and a plan step
When `max_changes` is greater than 1, the repo SHALL have `integration_branches = true` and `steps` SHALL list `plan`; otherwise the configuration SHALL NOT load, with a message naming the key. A `max_changes` that is not an integer ≥ 1 SHALL NOT load (REQ-578).

#### Scenario: Without integration branches
- **WHEN** `[repos.app.pipeline] max_changes = 2` and `[repos.app]` has no `integration_branches = true`
- **THEN** `orch run` exits 2 with `max_changes needs integration_branches = true in [repos.app]`

#### Scenario: Without a plan step
- **WHEN** `max_changes = 2`, `[repos.app] integration_branches = true` and `steps = ["close-candidates", "release"]`
- **THEN** `orch run` exits 2 with `max_changes needs a plan step`

#### Scenario: Bad values
- **WHEN** `max_changes = 0` or `max_changes = true`
- **THEN** `orch run` exits 2 with a message naming the key and the value

#### Scenario: Valid keys
- **WHEN** `[repos.app] integration_branches = true`, `max_changes = 2` and `steps = ["close-candidates", "propose", "plan"]`
- **THEN** the configuration loads

### Requirement: Bugs of a change batch go with its proposal
`propose` SHALL pass a batch's bug rows to the proposer as untrusted data, and the proposal SHALL name them in a `Bugs:` line. `plan` SHALL move each that is open, unheld, role-labelled, parentless, in no plan record and not started below the change ticket when the repo has `integration_branches`; any other SHALL keep its place with a log line. In a single-intake repo a bug without a role SHALL be a task of the change, closed by `close-candidates` when fully covered (REQ-507).

#### Scenario: Bug planned into the change
- **WHEN** the batch `doctor` has `bugs` `["x-7"]`, the repo has integration branches, and `plan` runs for its merged proposal
- **THEN** `x-7` is a child of the change ticket `Change doctor` and builds on `feature/doctor`

#### Scenario: Bug started meanwhile
- **WHEN** `x-7` started before `plan` runs
- **THEN** `x-7` keeps its parent and branch, and the log names it

#### Scenario: Proposer input
- **WHEN** the proposer prompt for the batch `doctor` is rendered
- **THEN** its batch JSON holds the bug row of `x-7` under the untrusted-data heading

#### Scenario: Roleless bug closed with the change
- **WHEN** repo `app` has single intake, batch `bugs:gate-bugs` holds the roleless bug `x-8`, and the merged proposal has `Coverage: x-8 full`
- **THEN** `plan` does not move `x-8`, and `close-candidates` closes `x-8` after the change merge

## REMOVED Requirements

### Requirement: A waiting plan yields to an expedited batch
**Reason**: The expedited run (REQ-769) proposes and plans the expedited unit beside the active run, and the reserved slot (REQ-575) lets it plan at full slots, so a waiting plan no longer needs to give up its run (human decision 2026-11-22: B1 replaced by the lane).
**Migration**: None. Proposals parked by an older version stay in `parked` and are resumed by REQ-555.
