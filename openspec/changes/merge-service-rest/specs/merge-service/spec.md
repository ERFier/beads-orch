## ADDED Requirements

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

## MODIFIED Requirements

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

### Requirement: The parity matrix checks the ticket merge kinds
REQ-624: Every row of the parity matrix (`ticket-into-base`, `ticket-into-change-branch`, `change-merge`, `mini-change`, `bug-batch`, `resolution`, `release-into-release-branch` and `release-merge-back`) SHALL merge one unit through the merge service with in-memory ports and check that exactly one `UnitMerged` is published. No row SHALL carry an xfail marker.

#### Scenario: Ticket kinds checked
- **WHEN** the parity test runs
- **THEN** all eight rows pass without an xfail marker
