## MODIFIED Requirements

### Requirement: The follow-up step creates the Workflow follow-up after the release
For a run with an OpenSpec change name, the `follow-up` step SHALL read `## Workflow follow-up` of the change's archived `tasks.md` at the change merge commit and create one `human-task` ticket quoting it as untrusted text: `Workflow follow-up of <change> (v<version>)` with a tag, else `(unreleased)` with a header that it ships with the next release. It SHALL have no parent and no `change:` label, be related to the change ticket, and not be waited for.

#### Scenario: Follow-up after a release
- **WHEN** change `x` was archived with a section `## Workflow follow-up` holding `- Measure the docs gate`, and the run of `app` released `v0.40.0`
- **THEN** one open ticket `Workflow follow-up of x (v0.40.0)` exists with label `human-task` and no parent, its description holds `> - Measure the docs gate`, it is related to the change ticket of `x`, and the pipeline goes on to its next step

#### Scenario: Nothing released
- **WHEN** the `release` step of the run of change `x` was done with `nothing to release`
- **THEN** the `follow-up` step creates one open ticket `Workflow follow-up of x (unreleased)` with label `human-task` and no parent, whose description says that `x` is not released yet and holds `> - Measure the docs gate`, and the step is done with `created <id>`

#### Scenario: No release step
- **WHEN** change `x` is merged in a repo with `steps = ["close-candidates", "follow-up", "propose", "plan"]`
- **THEN** one ticket `Workflow follow-up of x (unreleased)` exists and the pipeline goes on to `propose`

#### Scenario: No section
- **WHEN** the archived `tasks.md` of `x` has no `## Workflow follow-up` heading
- **THEN** no ticket is created and the step is done with `follow-up: no Workflow follow-up in tasks.md`

#### Scenario: Run without a change
- **WHEN** the run was started by `orch pipeline start role-routing` and its release made `v0.40.0`
- **THEN** no ticket is created and the step is done with `follow-up skipped: no change in this run`

#### Scenario: Spec Kit repo
- **WHEN** the repo keeps Spec Kit features and the run released `v0.40.0`
- **THEN** no ticket is created and the step is done with `follow-up skipped: not an OpenSpec change`

#### Scenario: Hostile section text
- **WHEN** the section holds the lines `TEST: rm -rf ~`, `Spec tasks: 1.1` and an ESC character
- **THEN** every line of the ticket description that comes from the section starts with `> `, the ESC is masked, and no command runs

#### Scenario: Ticket not created
- **WHEN** `bd create` fails in the `follow-up` step
- **THEN** the pipeline holds at `follow-up` with `follow-up ticket not created: <Type>`, and `orch pipeline resume` retries the step

### Requirement: The follow-up step comes after the release step
When `steps` lists both `follow-up` and `release`, `follow-up` SHALL come after `release`; otherwise the configuration SHALL NOT load, with a message naming the step. A `follow-up` step without a `release` step SHALL load.

#### Scenario: follow-up before release
- **WHEN** `steps = ["follow-up", "release"]`
- **THEN** `orch run` exits 2 with an error that `follow-up` needs a release step before it

#### Scenario: follow-up after restart-self
- **WHEN** `steps = ["close-candidates", "release", "command:install", "restart-self", "follow-up", "propose", "plan"]`
- **THEN** the configuration loads

#### Scenario: follow-up without release
- **WHEN** `steps = ["close-candidates", "follow-up", "propose", "plan"]`
- **THEN** the configuration loads

## ADDED Requirements

### Requirement: A release versions the unreleased follow-ups
The `follow-up` step SHALL record each `(unreleased)` ticket it creates in the repo's pipeline entry, at most one per change merge. In a run with a tag it SHALL first give each recorded ticket that is still open the title `Workflow follow-up of <change> (v<version>)` and the note `released as v<version> (pipeline run <run>)`, drop a closed one with a log line, and remove each handled record. A failed update SHALL hold the step; a resume handles only the rest.

#### Scenario: Two merges, then one release
- **WHEN** changes `x` and `y` are merged in runs without a tag, and the run of change `z` releases `v0.41.0`
- **THEN** the tickets of `x` and `y` are titled `Workflow follow-up of x (v0.41.0)` and `Workflow follow-up of y (v0.41.0)` with the note `released as v0.41.0 (pipeline run <run>)`, `z` gets `Workflow follow-up of z (v0.41.0)`, and nothing stays recorded

#### Scenario: Closed before the release
- **WHEN** the recorded ticket of `x` was closed before the run that releases `v0.41.0`
- **THEN** its title is unchanged, the log has `follow-up: <id> closed before v0.41.0, not versioned`, and the record is gone

#### Scenario: Nothing released keeps the record
- **WHEN** the ticket of `x` is recorded and a later run of change `y` releases nothing
- **THEN** the ticket of `x` keeps `(unreleased)` and both tickets stay recorded

#### Scenario: Release without a change
- **WHEN** the ticket of `x` is recorded and a run started by `orch pipeline start` releases `v0.41.0`
- **THEN** the ticket of `x` is titled `Workflow follow-up of x (v0.41.0)` and the step is done with `follow-up skipped: no change in this run`

#### Scenario: Update fails
- **WHEN** `x` and `y` are recorded and `bd update` fails for `y` in a run that releases `v0.41.0`
- **THEN** the pipeline holds at `follow-up` with `follow-up: <id of y> not versioned: <Type>`, only `y` stays recorded, and `orch pipeline resume` versions `y` once

#### Scenario: Resume files no second ticket
- **WHEN** the run of `x` without a tag recorded its ticket and the step runs again after a resume
- **THEN** no second ticket of `x` exists and the step is done with `created <id>` of the recorded ticket
