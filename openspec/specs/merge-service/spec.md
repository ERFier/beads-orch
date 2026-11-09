# merge-service Specification

## Purpose
TBD - created by archiving change merge-service. Update Purpose after archive.

## Requirements

### Requirement: One merge service runs the ticket merges in a fixed order
REQ-620: A ticket merge into the base or into a change branch SHALL run through `MergeService.merge` in this order: pre-merge checks, sync of the source with its target, head pinned and checked against the approval, gate in the spec's scope, `merge_into`, then the epilogue. A target that moved during the gate SHALL be retried once. Results, kinds, texts and log lines SHALL stay as before.

#### Scenario: Ticket merged into the base
- **WHEN** ticket `t-1` with a passing gate is merged with `do_merge`
- **THEN** it returns `(True, "", "")`, `main` has a merge commit of `t-1`'s branch, and the ticket is closed with reason `Merged into main`

#### Scenario: Target moved during the gate
- **WHEN** `main` moves while the merge gate of `t-1` runs, and again during the second gate
- **THEN** the gate runs twice, two `gate_discarded` journal lines are written, and `do_merge` returns kind `moved`

#### Scenario: Head moved after the approval
- **WHEN** `t-1` was approved at tip `a` and its branch head is `b`, which is no base merge onto `a`
- **THEN** `do_merge` returns kind `approval-moved`, and no gate runs

#### Scenario: Failing gate
- **WHEN** the merge gate of `t-1` fails with a code failure
- **THEN** `do_merge` returns kind `gate` with the text `After merging main: ` and the gate's reason, and `main` does not move

### Requirement: A MergeSpec describes each ticket merge kind
REQ-621: Each merge SHALL be described by a `MergeSpec`: kind, source, target, gate scope, sync rule, approval policy, conflict handling and after-effects. A ticket of a change merging into its change branch SHALL get kind `ticket-into-change-branch`, scope `integration` and decision scope `change:<name>`. The replanned ticket of an open mini change merging into the base SHALL get `mini-change`, every other ticket `ticket-into-base`; both with scope `full` and decision scope `base`.

#### Scenario: Member of a change
- **WHEN** the spec of ticket `t-2` of change `c`, whose integration branch is `feature/c`, is built
- **THEN** it has kind `ticket-into-change-branch`, target `feature/c`, scope `integration` and change key `<db>:<folder of c>`

#### Scenario: Policy merge
- **WHEN** the spec of `t-1` is built for an automatic merge with the decided tip `a`
- **THEN** its approval policy accepts only `a` and is not a human approval

#### Scenario: Replanned ticket of a mini change
- **WHEN** the spec of `x-7`, the epic of the open record `<db>:replan/x-7`, is built for its merge into `develop`
- **THEN** it has kind `mini-change`, scope `full` and decision scope `base`, and after its close the record is done and `fix/replan-x-7` no longer exists

#### Scenario: Ticket without a mini change
- **WHEN** ticket `t-1` without a `replan` record merges into `main`
- **THEN** its spec has kind `ticket-into-base` and no `replan` record is read after its close

### Requirement: The old ticket merge path is removed and one epilogue remains
REQ-622: `gitops.do_merge` SHALL keep its signature and results and hand every ticket and change epic to the merge service. Only the service and `adapters/git.py` SHALL call `merge_into`. `_merge_change`, `_finish_change_merge`, `_finish_replan`, `specs._change_merge`, `finish_merged`, `_merged_into`, `finish_ticket` and `finish_change` SHALL not exist. Every merge and the recovery SHALL share the service's epilogue: after-effects, close, transition, then events.

#### Scenario: Recovery after a crash
- **WHEN** `merge_into` merged `t-1` and orch stopped before the close, and the dispatcher starts again
- **THEN** `t-1` is closed with reason `Merged into main`, and the outbox holds one `UnitMerged` of `t-1`

#### Scenario: Change merge epilogue
- **WHEN** change `c` merges into the base
- **THEN** its epic is closed with reason `Change merged into main` and the outbox holds `UnitMerged` of `change:<db>:c`, as before

#### Scenario: Second path found
- **WHEN** the boundary test scans a module outside the service and `adapters/git.py` that calls `merge_into`, or that defines `_merge_change`, `finish_merged` or a top-level `auto_merge`
- **THEN** the test fails and names the module and line

#### Scenario: Second change close found
- **WHEN** the boundary test scans a module outside the service that closes a ticket with a reason starting `Change merged into`
- **THEN** the test fails and names the module and line

### Requirement: Ticket events carry the saved ticket record version
REQ-623: Before it publishes, a ticket merge or no-change close SHALL write its transition to the ticket record and save the state. Its events SHALL carry the version that save stored. The bus SHALL keep a version above 0 that the caller sets and number only version 0 by the outbox rule. A key already stored SHALL be logged as `events: <key> already stored; not published again`.

#### Scenario: Two jobs advance the same ticket
- **WHEN** two jobs loaded `t-1` at version 7, one writes a review request and saves, and the other merges `t-1`
- **THEN** the merge's events carry version 9, the version its save stored, not 8

#### Scenario: No-change close
- **WHEN** ticket `t-3` closes without a change and its save stores version 4
- **THEN** the outbox holds `UnitClosed@ticket:<db>:t-3#4` with outcome `unchanged`

#### Scenario: Change merge keeps the outbox rule
- **WHEN** change `c` merges for the first time
- **THEN** its events carry version 1

### Requirement: The parity matrix checks the ticket merge kinds
REQ-624: Every row of the parity matrix (`ticket-into-base`, `ticket-into-change-branch`, `change-merge`, `mini-change`, `bug-batch`, `resolution`, `release-into-release-branch` and `release-merge-back`) SHALL merge one unit through the merge service with in-memory ports and check that exactly one `UnitMerged` is published. No row SHALL carry an xfail marker.

#### Scenario: Ticket kinds checked
- **WHEN** the parity test runs
- **THEN** all eight rows pass without an xfail marker

### Requirement: The change merge runs through the merge service
REQ-639: A change merge and a bug batch merge into the base SHALL run through `MergeService.merge`: the integration sync of the change record, then per attempt a temporary detached checkout of the integration branch, head pinned and checked against the approval, full gate, `merge_into`, and one retry when the base moved. The checkout SHALL be removed after each attempt. Results, kinds, texts, log and journal lines SHALL stay as before.

#### Scenario: Change merged
- **WHEN** the epic `e-1` of change `c` with a passing gate is merged with `do_merge`
- **THEN** it returns `(True, "", "")`, `main` has a merge commit of `feature/c`, `feature/c` no longer exists, `e-1` is closed with reason `Change merged into main`, and the record of `c` is done

#### Scenario: Base sync conflicts
- **WHEN** merging `main` into `feature/c` conflicts before the change merge
- **THEN** `do_merge` returns kind `change` with the text `Merging main into feature/c did not finish (conflict).`, no gate runs and `main` does not move

#### Scenario: Base moved during the change gate
- **WHEN** `main` moves while the change merge gate of `e-1` runs, and again during the second gate
- **THEN** the gate runs twice, two `gate_discarded` journal lines are written, `do_merge` returns kind `moved`, and no temporary checkout of `feature/c` is left

#### Scenario: Failing change gate
- **WHEN** the merge gate of `e-1` fails with a code failure
- **THEN** `do_merge` returns kind `gate` with the text `After merging main: ` and the gate's reason, `main` does not move, and the temporary checkout is removed

### Requirement: A MergeSpec describes the change-level merges
REQ-640: The spec of a change epic SHALL have kind `change-merge`, or `bug-batch` for a bug batch record, with the integration branch as source, the base as target, scope `full`, sync `integration`, a detached checkout and decision scope `base`. After the close of a change-level merge orch SHALL mark the record done and delete its integration branch; a failed deletion SHALL be logged.

#### Scenario: Change epic
- **WHEN** the spec of epic `e-1` of change `c` with integration branch `feature/c` is built
- **THEN** it has kind `change-merge`, source `feature/c`, target `main`, scope `full`, sync `integration`, a detached checkout and decision scope `base`

#### Scenario: Bug batch epic
- **WHEN** the spec of the epic of bug batch `gate-bugs` is built
- **THEN** it has kind `bug-batch` and source `fix/bugs-gate-bugs`, and otherwise the values of a change epic

### Requirement: The change merge starts and finishes in one place
REQ-641: A finished folder with an integration branch SHALL be handed to `app.merge`, which records the pending change merge and queues the epic. A folder without one SHALL be finished by `specs._finish` alone. A record left `merged` by a failed close SHALL be finished at the next pass by the service's epilogue; an epic already closed SHALL then be neither closed again nor published.

#### Scenario: Change merge starts
- **WHEN** every ticket of change `c` with integration branch `feature/c` is closed and nothing below its epic `e-1` is open
- **THEN** the record of `c` holds a pending change merge, `e-1`'s branch is `feature/c`, and the log has `<db>:<folder of c>: all tickets merged into feature/c → change merge`

#### Scenario: Failed close retried
- **WHEN** change `c` was merged into `main`, the close of `e-1` failed, and the next pass runs
- **THEN** `e-1` is closed with reason `Change merged into main`, the outbox holds one `UnitMerged` of `change:<db>:c`, the record is done, `feature/c` no longer exists, and no second test-debt candidate is filed

#### Scenario: Epic closed by hand after the merge
- **WHEN** the record of `c` is `merged` and `e-1` is already closed at the next pass
- **THEN** the record is done, `feature/c` no longer exists, and no event is published

#### Scenario: Repo without integration branches
- **WHEN** every ticket of change `c` in a repo without integration branches is closed
- **THEN** `specs._finish` closes the change ticket, the outbox holds `UnitClosed` of `change:<db>:c` with outcome `finished`, and no merge runs

### Requirement: The release merges run through the merge service
REQ-653: The release merge into the release target and the merge-back into the base SHALL run through `MergeService.merge` with kinds `release-into-release-branch` and `release-merge-back`: no merge gate, no retry, no close. Their epilogue SHALL write the merge commit into the release run (`main_merge`, `merged_back`) and publish one `UnitMerged` of the release run. Outcomes, texts, the tag and the log lines of the release step SHALL stay as before.

#### Scenario: Release merged into the release target
- **WHEN** the release step of run `r1` in repo `repo` merges `chore/release-1.2.0` into `main`
- **THEN** `main` has a merge commit of the release commit, the run records it as `main_merge`, the tag `v1.2.0` points at it, and the outbox holds one `UnitMerged` of `release-run:repo:r1` with target `main` and no `UnitClosed`

#### Scenario: Release commit moved
- **WHEN** the tip of `chore/release-1.2.0` is no longer the recorded release commit at the release merge
- **THEN** the step returns today's moved outcome, `main` does not move, and nothing is published

#### Scenario: Merge-back after a moved base
- **WHEN** `develop` moved since the release and merges cleanly into the release branch
- **THEN** the release branch is moved to that merge, `develop` gets a merge commit of the release branch, the run records it as `merged_back`, and the outbox holds a second `UnitMerged` with target `develop`

#### Scenario: Merge-back conflicts
- **WHEN** merging the moved `develop` into the release branch conflicts
- **THEN** the step fails with the text `develop moved since the release and the merge back conflicts in <paths>; merge chore/release-1.2.0 into develop by hand, then orch pipeline skip release`, `develop` does not move, and nothing is published

#### Scenario: No gate in a release merge
- **WHEN** the release merge or the merge-back runs
- **THEN** no merge gate runs and no `gate_discarded` journal line is written

### Requirement: The resolution merge has its own spec and the service builds its automatic merge
REQ-654: A resolution ticket's merge into its change's integration branch SHALL have kind `resolution`, sync `none`, gate scope `integration` and close reason `Merged into <branch>`; it SHALL wait only while the change is blocked. The automatic merge of the resolution review SHALL be built by `MergeService.preview` through `Vcs.auto_merge`, which moves no ref and leaves no checkout.

#### Scenario: Resolution merged
- **WHEN** resolution ticket `x-9` of change `c` in conflict passes its review and merges
- **THEN** its spec has kind `resolution`, no integration sync runs, `feature/c` has a merge commit of `x-9`'s branch, and `x-9` is closed with reason `Merged into feature/c`

#### Scenario: Blocked change holds the resolution
- **WHEN** change `c` is blocked and its resolution ticket `x-9` is ready to merge
- **THEN** the merge returns kind `change` with the text `Change <db>:<folder of c> is held; the merge waits.`

#### Scenario: Automatic merge shown to the reviewer
- **WHEN** the review prompt of `x-9` is built and the automatic merge of `develop` into `feature/c` conflicts in `a.py`
- **THEN** the `## Merge resolution` section names the tree that `MergeService.preview` returned and lists `a.py` as conflicted, and no branch or checkout of it is left

#### Scenario: Automatic merge fails
- **WHEN** `Vcs.auto_merge` returns None
- **THEN** the section says `The automatic merge could not be built.` as before

### Requirement: Every merge saves its step before the target moves
REQ-655: Before `merge_into`, the merge service SHALL save a merge step of the unit (kind, source, target, pinned head) in the `state.json` section `merges`. It SHALL drop the step when `merge_into` does not succeed or when the epilogue has run, and keep it when the close fails. Only the merge service and its store SHALL write steps, apart from the one-time migration.

#### Scenario: Step saved before the target moves
- **WHEN** ticket `t-1` passes its merge gate and `merge_into` is called
- **THEN** the `merges` section already holds the step of `ticket:<db>:t-1` with the pinned head the gate passed

#### Scenario: Step dropped after the merge
- **WHEN** `t-1` merges and is closed
- **THEN** the `merges` section holds no step of `t-1`

#### Scenario: Failed merge_into
- **WHEN** `merge_into` returns a conflict for `t-1` and the retry also fails
- **THEN** the merge returns kind `moved` and no step of `t-1` is stored

#### Scenario: Failed close keeps the step
- **WHEN** `t-1` merged but its close fails
- **THEN** the step of `t-1` stays stored and no event is published

### Requirement: One recovery resumes a unit from its saved merge step
REQ-656: At start and at each pass, orch SHALL resume every stored merge step whose target is free in the merge queue. If the target has a merge commit of the pinned head, orch SHALL run the epilogue of the step's kind with that commit. Otherwise it SHALL drop the step and leave the unit to its normal recovery. A state without `merges` SHALL get steps derived once from interrupted tickets and change records left `merged`.

#### Scenario: Crash after the merge
- **WHEN** `merge_into` merged `t-1` into `main`, orch stopped before the close, and the dispatcher starts again
- **THEN** `t-1` is closed with reason `Merged into main`, the log has `t-1: recovered: merged into <db>/main`, the outbox holds one `UnitMerged` of `t-1`, and the step is gone

#### Scenario: Crash before the merge
- **WHEN** a step of `t-1` is stored, `main` has no merge commit of its pinned head, and the dispatcher starts
- **THEN** the step is dropped and `t-1` is reopened with `recovered interrupted run: t-1` as before

#### Scenario: Failed close retried at the next pass
- **WHEN** the close of `t-1` failed after its merge and the next pass runs
- **THEN** `t-1` is closed with reason `Merged into main` and its events are published once

#### Scenario: Release merge resumed
- **WHEN** orch stopped after the release merge of run `r1` into `main` and before `main_merge` was written, and it starts again
- **THEN** the run records the merge commit as `main_merge`, the next release pass creates the tag on it, and `main` gets no second merge

#### Scenario: Target busy
- **WHEN** a step's target key is held by a running merge job at a pass
- **THEN** the step is not resumed in that pass

#### Scenario: State of an older orch
- **WHEN** the state has no `merges` section, interrupted ticket `t-1`'s branch was merged into `main`, and the dispatcher starts
- **THEN** `t-1` is closed with reason `Merged into main`, and the state then holds an empty `merges` section

### Requirement: The resume drops steps of no configured unit
REQ-680: The merge-step store SHALL read an entry only under the key of its own unit. At each resume, orch SHALL drop and log every entry stored under another key, and every step whose db is not a configured repo, before any claim of a target key and before any git call. Such a step SHALL never be resumed, so no epilogue runs for it.

#### Scenario: Step of an unconfigured db
- **WHEN** the `merges` section holds a step of `ticket:nosuchdb:t-1`, no repo `nosuchdb` is configured, and the resume runs
- **THEN** the step is gone, the log has `ticket:nosuchdb:t-1: dropped the merge step: its repo is not configured`, no git command ran, and the next resume logs nothing for it

#### Scenario: Entry under a foreign key
- **WHEN** the `merges` section holds under the key `ticket:db:bad` an entry whose unit is `ticket:other:t-9`, and the resume runs
- **THEN** the key `ticket:db:bad` is gone, the log has `ticket:db:bad: dropped the merge step: its key is not its unit`, no git command ran, and no epilogue of `t-9` ran

#### Scenario: Misfiled entry next to the real step
- **WHEN** the section holds the step of `ticket:db:t-1` under its own key and a copy of it under the key `ticket:db:bad`
- **THEN** the store lists one step of `t-1`, and the resume drops only the entry under `ticket:db:bad`
