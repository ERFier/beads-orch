## MODIFIED Requirements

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
