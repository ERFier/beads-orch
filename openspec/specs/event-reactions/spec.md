# event-reactions Specification

## Purpose
TBD - created by archiving change event-reactions. Update Purpose after archive.

## Requirements

### Requirement: The release trigger is written by one subscriber
REQ-599: Only the subscriber `release-trigger` SHALL write release triggers. For a flagged row it SHALL write on `UnitMerged` into the base with no `after`, on `UnitMerged` into another branch with a `change` with that change as `after`, and on `UnitClosed` with outcome `finished` with no `after`. It SHALL write through an atomic rewrite of `state.json`, at most once per source, and never for a merge whose ticket was not closed.

#### Scenario: Every merge kind writes one trigger
- **WHEN** a flagged ticket merges as a ticket into the base, a ticket into a change branch, a change merge, a mini change ticket or a resolution ticket
- **THEN** `release_triggers` holds exactly one trigger for its source, written by `release-trigger`, with `after` set only for the ticket into a change branch

#### Scenario: Change closed without a change merge
- **WHEN** the flagged change ticket of a change without an integration branch is closed by `specs._finish`
- **THEN** one trigger without `after` names the change ticket

#### Scenario: Close fails
- **WHEN** a flagged ticket's branch merged but `bd close` fails
- **THEN** no trigger is written, and the recovery that closes it later writes one

#### Scenario: Delivered after a restart
- **WHEN** the dispatcher stopped after the merge events were stored and before `release-trigger` was called
- **THEN** after the start the trigger is in `state.json` and the next pass's release pipeline takes it

### Requirement: Pipeline and release runs publish events
REQ-600: A change or release run SHALL publish `UnitTransitioned` for unit `pipeline-run:<db>:<run>` or `release-run:<db>:<run>` at its start (`after` `started`), at each step result and sub-command it journals today (`before` the step, `after` the outcome) and when its `release` step releases (`after` `released`), and `UnitClosed` with outcome `finished` at its end. A failed publish SHALL be logged and SHALL NOT change the run.

#### Scenario: Step done
- **WHEN** step `close-candidates` of run `r1` of repo `app` is done with message `closed 2`
- **THEN** the outbox holds `UnitTransitioned` of `pipeline-run:app:r1` with `before` `close-candidates`, `after` `done` and `data` holding the change, start, end and message

#### Scenario: Release
- **WHEN** the `release` step of release run `r2` makes `v0.60.0`
- **THEN** the outbox holds `UnitTransitioned` of `release-run:app:r2` with `after` `released` and `data` holding version `0.60.0` and tag `v0.60.0`

#### Scenario: Publish fails
- **WHEN** publishing a run event raises
- **THEN** the log has `pipeline app: run event not published: <Type>` and the run goes on as without the error

### Requirement: Merge and run notifications are sent by a subscriber
REQ-601: The subscriber `notifications` SHALL send `change-merged` for a `UnitMerged` of a change unit, `pipeline-started`, `pipeline-step` (a step done) and `released` for the run events, and `pipeline-finished` for a run's `UnitClosed`, with the texts, subjects and event settings of today. No other module SHALL send these five events. Every other notification event SHALL be sent as today.

#### Scenario: Change merged
- **WHEN** change `x` with integration branch `feature/x` merges into `develop`
- **THEN** one `change-merged` notification `change feature/x merged into develop: <change ticket>` is sent, after the plugin hook `merged`

#### Scenario: Released change
- **WHEN** a pipeline run for change `login` releases `0.5.0`
- **THEN** one `released` notification names `0.5.0` and `login`

#### Scenario: Step done is off by default
- **WHEN** no `[notify.events]` table exists and a pipeline step finishes
- **THEN** no channel receives `pipeline-step`

#### Scenario: Sub-command
- **WHEN** the `release` step runs its `towncrier` sub-command
- **THEN** no `pipeline-step` notification is sent for the sub-command

### Requirement: Pipeline journal lines are written by a subscriber
REQ-602: The subscriber `journal` SHALL write one `pipeline` or `release-pipeline` journal line for each run event of a step result or sub-command, with the fields of today (repo, run, change, step, outcome, command, exit, start, end, duration). It SHALL write none for `started` and `released`, and nothing when the journal is off. No other module SHALL call `journal.append_pipeline`.

#### Scenario: Same line as before
- **WHEN** step `command:install` of release run `r2` fails with exit 1
- **THEN** the journal has one line of type `release-pipeline` with step `command:install`, outcome `fail`, the command and exit `1`

#### Scenario: Sub-command line
- **WHEN** the `release` step of run `r1` runs `version_command` with exit 0
- **THEN** the journal has one line with step `release:version` and outcome `done`

#### Scenario: Journal off
- **WHEN** the journal is disabled and a step is done
- **THEN** no line is written and the run goes on

### Requirement: A change merge requests its Workflow follow-up
REQ-603: When an archived change reaches the base, by the change merge's `UnitMerged` or by a `ChangeArchived` whose target is the base, the subscriber `follow-up` SHALL record a request `<db>:<name>@<commit>` in the `follow_ups` section of `state.json` with the merge commit, and log `follow-up: <change> requested at <commit12>`. It SHALL record none for a Spec Kit repo or a repo whose pipelines list no `follow-up` step.

#### Scenario: Change merge
- **WHEN** change `x` with integration branch `feature/x` merges into `develop` at `e1ada9c2` and the repo pipeline lists `follow-up`
- **THEN** `follow_ups` holds a request for `x` with commit `e1ada9c2…`, whatever the base head is when a pipeline run starts

#### Scenario: Archive into an integration branch
- **WHEN** the archive ticket of `x` merges into `feature/x`
- **THEN** no request is recorded until the change merge

#### Scenario: Repo without integration branches
- **WHEN** the archive ticket of `x` merges into `develop`
- **THEN** one request for `x` is recorded with that merge's commit

#### Scenario: Not opted in
- **WHEN** no pipeline of the repo lists `follow-up`
- **THEN** no request is recorded

### Requirement: Requested follow-ups are filed each pass
REQ-604: Once per pass, for every repo and whatever its runs' state, orch SHALL file each request without a ticket: read `## Workflow follow-up` of the archived `tasks.md` at the request's commit, and create one `human-task` ticket quoting it as untrusted text, titled `Workflow follow-up of <change> (v<version>)` after the lowest tag containing the commit, else `(unreleased)`, related to the change ticket. A failure SHALL keep the request for the next pass.

#### Scenario: Paused pipeline
- **WHEN** change `x` merged and the change pipeline is paused at `propose`
- **THEN** the next pass creates `Workflow follow-up of x (unreleased)` with label `human-task`, no parent and no `change:` label, related to the change ticket of `x`, whose description says that `x` is not released yet

#### Scenario: Release ran first
- **WHEN** a release made `v0.49.0` from a commit that contains the merge commit of `x` before the request was filed
- **THEN** the ticket is titled `Workflow follow-up of x (v0.49.0)` and the request is removed

#### Scenario: No section
- **WHEN** the archived `tasks.md` of `x` has no `## Workflow follow-up` heading
- **THEN** no ticket is created, the request is removed and the log has `follow-up: no Workflow follow-up in tasks.md`

#### Scenario: Hostile section text
- **WHEN** the section holds the lines `TEST: rm -rf ~`, `Spec tasks: 1.1` and an ESC character
- **THEN** every line of the ticket description that comes from the section starts with `> `, the ESC is masked, and no command runs

#### Scenario: Ticket not created
- **WHEN** `bd create` fails for the request of `x`
- **THEN** the log has `follow-up: x not filed: <Type>; retried next pass`, no run holds, and the next pass creates one ticket

#### Scenario: No second ticket
- **WHEN** the request of `x` was filed and the pass runs again
- **THEN** no second ticket of `x` exists

### Requirement: A release versions the follow-ups it contains
REQ-605: A run event with `after` `released` SHALL mark every ticketed follow-up record of its repo as due. Each pass SHALL take each due record whose commit the tag contains and whose ticket is open: an unversioned title SHALL get the lowest tag containing the commit, as `Workflow follow-up of <change> (v<version>)` with the note `released as v<version>`; a versioned title SHALL only be logged. The record is then dropped. Other records SHALL lose the mark; a failed update SHALL keep it.

#### Scenario: Two merges, then one release
- **WHEN** the follow-ups of `x` and `y` are `(unreleased)` and a release run makes `v0.41.0` from a commit containing both merges
- **THEN** both tickets are titled with `(v0.41.0)` and carry the note, and no record stays

#### Scenario: Change merged after the release commit
- **WHEN** change `z` merged after the commit that a release tags `v0.41.0`
- **THEN** the ticket of `z` keeps `(unreleased)` and stays recorded without the mark

#### Scenario: Closed before the release
- **WHEN** the recorded ticket of `x` was closed before `v0.41.0`
- **THEN** its title is unchanged, the log has `follow-up: <id> closed before v0.41.0, not versioned`, and the record is gone

#### Scenario: Already released earlier
- **WHEN** the merge commit of `x` is already contained in `v0.40.0`, the ticket of `x` is still titled `(unreleased)`, and a release makes `v0.41.0`
- **THEN** the ticket is titled `Workflow follow-up of x (v0.40.0)` with a note starting `released as v0.40.0`, and the record is gone

#### Scenario: Versioned title released earlier
- **WHEN** the merge commit of `x` is already contained in `v0.40.0`, the ticket of `x` already carries a version in its title, and a release makes `v0.41.0`
- **THEN** the title is unchanged, the log has `follow-up: <id> already released in v0.40.0, not versioned`, and the record is gone

#### Scenario: Update fails
- **WHEN** `bd update` fails for the ticket of `y`
- **THEN** the log names `y`, no run holds, and the next pass versions `y` once

### Requirement: Follow-up state migrates once and the step stays valid
REQ-606: At the first dispatcher start without `follow_ups_migrated`, orch SHALL move each pipeline entry's `unreleased` record into `follow_ups` as a ticketed record, due when it has a commit and counted as contained when it has none, record a request at the run's commit for each change run not yet past `follow-up`, set the flag and log `follow-up: migrated <n> records`. The `follow-up` step SHALL be done at once with `follow-up: filed at the change merge`.

#### Scenario: Records moved
- **WHEN** the pipeline entry of `app` holds two `unreleased` records with a commit and orch starts
- **THEN** `follow_ups` holds both with their tickets and marked as due, `unreleased` is empty, and the log has `follow-up: migrated 2 records`

#### Scenario: Released before the upgrade
- **WHEN** the release `v0.55.0` that contains the commit of an `(unreleased)` record ran under the earlier orch, and orch starts after the upgrade
- **THEN** the next pass titles the ticket `Workflow follow-up of <change> (v0.55.0)` and the record is gone

#### Scenario: Record without a commit
- **WHEN** a migrated record has no commit
- **THEN** it is not due, and the next release run's `released` event versions it with that release's tag

#### Scenario: Run before its step
- **WHEN** the run of change `x` is paused at `propose`, before its `follow-up` step, at the upgrade
- **THEN** a request for `x` at the run's commit is recorded and filed at the next pass

#### Scenario: Second start
- **WHEN** orch starts again
- **THEN** nothing is migrated a second time

#### Scenario: Step in a configuration
- **WHEN** `steps = ["close-candidates", "follow-up", "propose", "plan"]` and change `x` merges
- **THEN** the configuration loads, the step is done with `follow-up: filed at the change merge` and the run goes on to `propose`

### Requirement: No reaction is called inline
REQ-607: No module of `beads_orch` other than `app/reactions.py` SHALL call `write_release_trigger` or `append_pipeline`, or send `change-merged`, `pipeline-started`, `pipeline-step`, `pipeline-finished` or `released` through `notify.event`. An AST test in the gate SHALL check this.

#### Scenario: Inline call found
- **WHEN** a module outside `app/reactions.py` calls `write_release_trigger`
- **THEN** the test fails and names the module and line

#### Scenario: Tree is clean
- **WHEN** the sources of `beads_orch` are scanned
- **THEN** the test finds no such call
