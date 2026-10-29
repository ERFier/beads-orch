## ADDED Requirements

### Requirement: The follow-up step creates the Workflow follow-up after the release
When the run has a tag and an OpenSpec change name, the `follow-up` step SHALL read the section `## Workflow follow-up` of the change's archived `tasks.md` at the run's change merge commit and create one `human-task` ticket `Workflow follow-up of <change> (v<version>)` that quotes it as untrusted text. The ticket SHALL have no parent and no `change:` label, and SHALL be linked `related` to the change ticket. The step SHALL be done without waiting for it.

#### Scenario: Follow-up after a release
- **WHEN** change `x` was archived with a section `## Workflow follow-up` holding `- Measure the docs gate`, and the run of `app` released `v0.40.0`
- **THEN** one open ticket `Workflow follow-up of x (v0.40.0)` exists with label `human-task` and no parent, its description holds `> - Measure the docs gate`, it is related to the change ticket of `x`, and the pipeline goes on to its next step

#### Scenario: Nothing released
- **WHEN** the `release` step of the run was done with `nothing to release`
- **THEN** the `follow-up` step creates no ticket and is done with `follow-up skipped: nothing released in this run`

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
A `follow-up` step SHALL need a `release` step before it in `steps`; otherwise the configuration SHALL NOT load, with a message naming the step.

#### Scenario: follow-up before release
- **WHEN** `steps = ["follow-up", "release"]`
- **THEN** `orch run` exits 2 with an error that `follow-up` needs a release step before it

#### Scenario: follow-up after restart-self
- **WHEN** `steps = ["close-candidates", "release", "command:install", "restart-self", "follow-up", "propose", "plan"]`
- **THEN** the configuration loads
