# change-pipeline Specification

## Purpose
Defines the steps orch runs between two changes in a repo: what starts them, the built-in step kinds, how the next batch is chosen, how failures hold the pipeline, and how a human sees and controls it.

## Requirements

### Requirement: The pipeline is configured per repo
`[repos.<db>.pipeline] steps` SHALL be an ordered list of step names. Each name SHALL be a built-in kind, `command:<name>`, `human:<name>` or a kind a plugin registered; an unknown name, or a `command:<name>` without an entry in `[repos.<db>.pipeline.commands]`, SHALL stop the configuration from loading with a message naming the step. Without the section, orch SHALL run no pipeline.

#### Scenario: No pipeline
- **WHEN** a repo has no `pipeline` section and a change is merged
- **THEN** orch runs no step and behaves as before

#### Scenario: Unknown step
- **WHEN** `steps` contains `deploy:staging` and no plugin registers it
- **THEN** `orch run` exits 2 with an error naming `deploy:staging`

### Requirement: The pipeline starts after a change merge
When a change is merged into the base branch and no ticket of it is open, orch SHALL start the repo's pipeline for that change and run its steps in order, one step at a time, between ticket runs. A step that waits (for a human, an approval or a ticket) SHALL not block dispatching other tickets.

#### Scenario: Steps after a change
- **WHEN** change `x` is merged into `develop` in a repo with `steps = ["close-candidates", "human:check"]`
- **THEN** orch closes `x`'s candidates, then creates the human task and waits until it is closed

### Requirement: Failed steps hold the pipeline
A step that fails SHALL hold the pipeline at that step with `needs-human` on a pipeline ticket that names the step and the error; it SHALL count no attempt and SHALL NOT stop the loop or affect other tickets. `orch pipeline resume` SHALL retry the step, and `orch pipeline skip <step>` SHALL continue after it.

#### Scenario: Command fails
- **WHEN** `command:install` exits non-zero
- **THEN** the pipeline holds at `command:install`, a pipeline ticket gets `needs-human` with the command's output tail, and other tickets keep running

### Requirement: Commands come only from the operator
A `command:<name>` step SHALL run the command configured for it through the gate shell in an orch-owned worktree of the base branch. The placeholders `{version}`, `{tag}`, `{change}` and `{repo}` SHALL be filled only from orch's own values, and no ticket, candidate or agent text SHALL become part of a command.

#### Scenario: Placeholders
- **WHEN** `install = "pipx install --force 'beads-orch @ git+file://{repo}@{tag}'"` runs after release `v0.17.0`
- **THEN** `{tag}` is `v0.17.0`, `{repo}` is the repo path, and no other text is substituted

### Requirement: The release step
The `release` step SHALL compute the version (from the changelog fragment types, or `version_command`), run the full gate, build the changelog on an orch-owned release branch, merge it into `release_branch` (default `main`) and `release_branch` back into the base branch only through orch's compare-and-swap merge, and create a new annotated tag `v<version>`. It SHALL never push, never move or delete an existing tag, and hold when the tag already exists.

#### Scenario: Release after a change
- **WHEN** the release step runs with an `added` fragment and the last tag `v0.16.0`
- **THEN** `main` gets the release merge, tag `v0.17.0` exists on it, `develop` contains `main`, and nothing is pushed

#### Scenario: Tag exists
- **WHEN** tag `v0.17.0` already exists
- **THEN** the pipeline holds at `release` and the existing tag is unchanged

### Requirement: Restart of orch itself
The `restart-self` step SHALL wait until no ticket is running, then re-execute orch with the same command line and environment, and continue the pipeline after the restart.

#### Scenario: Restart after install
- **WHEN** `restart-self` follows an install step and a ticket is running
- **THEN** orch first finishes that ticket, then restarts, and the next step runs in the new process

### Requirement: Proposing the next batch
The `propose` step SHALL take the next batch, create its change ticket, and run the `propose` role with the candidates as untrusted input in a proposal ticket below it, merging the folder through the normal ticket flow (validate command, review, merge gate). `approve-proposal` SHALL wait for `orch approve` on the proposal ticket unless removed from `steps`. `plan` SHALL plan the merged change below the change ticket and note the plan ticket on the batch's candidates.

#### Scenario: Proposal waits for approval
- **WHEN** the propose step has merged change `y` and `approve-proposal` is the next step
- **THEN** no plan ticket exists until the user runs `orch approve` on the proposal ticket

#### Scenario: Plan below the change ticket
- **WHEN** the user runs `orch approve` on the merged proposal of change `y` and the `plan` step runs
- **THEN** the plan ticket and the proposal ticket are both children of the change ticket `Change y`

### Requirement: Which batch comes next
With `[candidates] autonomy = 3`, `propose` SHALL take the first batch of the stored ranking, after pins and expedited roots. Otherwise it SHALL wait until the user runs `orch pipeline start <batch>`. A batch whose candidates are all closed or that is blocked SHALL be skipped with a log line.

#### Scenario: Human chooses the batch
- **WHEN** `autonomy = 0` and the pipeline reaches `propose`
- **THEN** it waits, and after `orch pipeline start role-routing` it proposes that batch

### Requirement: orch pipeline shows and controls the pipeline
`orch pipeline` SHALL show per repo the change that started the pipeline, the current step and its state, and the next batch. `start <batch>` (which also starts a run at the first `propose` step when none is active), `pause`, `resume` and `skip <step>` SHALL control it and SHALL be refused inside an agent run.

#### Scenario: Start without a finished change
- **WHEN** no pipeline run is active in repo `r` and the user runs `orch pipeline start role-routing`
- **THEN** orch starts a run of `r`'s pipeline at its first `propose` step for batch `role-routing`, and the steps after it run as usual

#### Scenario: Status
- **WHEN** the pipeline of repo `r` waits at `approve-proposal` for ticket `p`
- **THEN** `orch pipeline` shows `r`, the change, `approve-proposal` and `p`

### Requirement: A close during an agent run waits for a human
When the human task of a waiting `human:` step or the hold ticket of a held run is closed, orch SHALL advance or resume only when its `closed_at` lies outside every agent run of the running `orch run` and after its start. Otherwise the pipeline SHALL wait, log once and notify once, naming the ticket and `orch pipeline resume <repo>`, and `orch pipeline` SHALL show that text. A missing or unreadable `closed_at` SHALL count as inside a run.

#### Scenario: Agent closes the human task
- **WHEN** the pipeline of `r` waits at `human:check` for ticket `h` and an agent run closes `h` with `bd close`
- **THEN** the pipeline stays at `human:check`, the log and one notification name `h` and `orch pipeline resume r`, and the next step does not run

#### Scenario: Human closes between agent runs
- **WHEN** no agent run is running and none ran when `h` was closed
- **THEN** the pipeline continues after `human:check` at its next pass, as before this change

#### Scenario: Hold ticket closed during an agent run
- **WHEN** the pipeline of `r` is held at `command:install` and its hold ticket is closed while an agent run is running
- **THEN** the run stays held and the log names `orch pipeline resume r`

#### Scenario: Close before orch started
- **WHEN** `h` was closed before the running `orch run` started
- **THEN** the pipeline waits for `orch pipeline resume r`

### Requirement: orch pipeline resume confirms a close
`orch pipeline resume` SHALL accept a close that waits for a human: at the next pass a waiting `human:` step SHALL be done and a held run SHALL resume. A ticket found open again SHALL drop the wait for confirmation. The confirmation SHALL be kept in the repo's pipeline entry in `state.json`, and an entry without it SHALL load as before.

#### Scenario: Human confirms
- **WHEN** the pipeline of `r` waits because `h` was closed during an agent run and the user runs `orch pipeline resume r`
- **THEN** at the next pass `human:check` is done and the next step runs

#### Scenario: Confirmation from an agent run
- **WHEN** an agent run calls `orch pipeline resume r` while the pipeline waits for a confirmation
- **THEN** the command is refused and the pipeline keeps waiting

#### Scenario: Ticket reopened
- **WHEN** `h` was closed during an agent run and is then reopened
- **THEN** the pipeline waits for `h` as for any open human task, and closing `h` later outside every agent run lets it continue

### Requirement: The merge back follows a moved base
When the base branch moved since the run started, the `release` step SHALL merge the base into its own release branch in its own release worktree, with git hooks off, and then merge that branch into the base only through orch's compare-and-swap merge. It SHALL hold only on a real conflict, naming the paths, or when the result changes the base outside the changelog file and the fragment directory. A base that did not move SHALL be merged back as before.

#### Scenario: Ticket merged during the release
- **WHEN** ticket `t` merges `other.txt` into `develop` after the run started and the release step makes `v0.17.0`
- **THEN** the step is done, `develop` contains `main` and `other.txt`, `develop` moved only by orch's compare-and-swap merge, and the changelog commit is the only change it brought into `develop`

#### Scenario: Conflict in the merge back
- **WHEN** a ticket merged into `develop` after the run started changes a fragment that the release commit deletes
- **THEN** the pipeline holds at `release`, the message names the fragment and `orch pipeline skip release`, and `main` and tag `v0.17.0` are unchanged

#### Scenario: Base moves again before the merge
- **WHEN** another ticket merges into `develop` after orch merged `develop` into the release branch and before the merge back
- **THEN** the step waits, merges `develop` into the release branch again at its next pass, and then merges back without a hold

#### Scenario: Base did not move
- **WHEN** no ticket merged into `develop` since the run started
- **THEN** orch merges `main` into `develop` as before and runs no `git merge`

### Requirement: A change without fragments releases nothing
Without `version_command`, a `release` step that finds no changelog fragment SHALL be done with `nothing to release` and make no gate run, branch, merge or tag. In that run a `command:` step whose command uses `{version}` or `{tag}` SHALL be done without running, and `restart-self` SHALL be done without a restart unless a step changed orch's installation; each SHALL log that it was skipped. All other steps SHALL run as usual.

#### Scenario: Gate-debt change
- **WHEN** a change without a changelog fragment is merged in a repo with `steps = ["release", "command:install", "restart-self", "propose"]` and `install` uses `{tag}`
- **THEN** `release`, `command:install` and `restart-self` are done without a hold, no tag exists, orch is not restarted, and the pipeline reaches `propose`

#### Scenario: Command without release values
- **WHEN** the same run has a step `command:notify` whose command uses only `{change}`
- **THEN** `command:notify` runs as usual

#### Scenario: Placeholder without a release step
- **WHEN** a run without a `release` step reaches `command:install` that uses `{tag}`
- **THEN** the pipeline holds at `command:install` with `{tag} has no value in this run`, as before

### Requirement: A skipped release keeps its tag
`orch pipeline skip release` SHALL keep `{version}` and `{tag}` for the later steps of the run when the run's release record names a tag that exists and points at the recorded release merge, and log that it kept the tag. Otherwise the skip SHALL leave both without a value, as before.

#### Scenario: Skip after the tag
- **WHEN** the pipeline holds at `release` after tag `v0.17.0` was created on the release merge and the user runs `orch pipeline skip release`
- **THEN** `command:install` runs with `{tag}` `v0.17.0` at the release merge

#### Scenario: Skip before the tag
- **WHEN** the pipeline holds at `release` before any tag was created and the user runs `orch pipeline skip release`
- **THEN** `command:install` that uses `{tag}` holds with `{tag} has no value in this run`

#### Scenario: Tag not on the release merge
- **WHEN** the run's release record names `v0.17.0` but that tag points at another commit
- **THEN** the skip keeps no value and the tag is unchanged

### Requirement: Steps and release sub-steps log their start
The pipeline SHALL log `pipeline <db>: <step> started` when it enters a step and when a step resumes after a hold, not on the ticks of a waiting step. The `release` step SHALL log a start line for each sub-step it runs: `release: version`, `release: release gate and changelog on <branch>`, `release: merge into <release_branch>`, `release: tag v<version>` and `release: merge back into <base>`. A sub-step already recorded SHALL log nothing.

#### Scenario: Release with all sub-steps
- **WHEN** the `release` step of `app` releases `0.19.0` from `develop` into `main`
- **THEN** the log has, in this order, `pipeline app: release started`, the five sub-step start lines with `chore/release-0.19.0`, `main`, `v0.19.0` and `develop`, and then `pipeline app: release done: released v0.19.0`

#### Scenario: Waiting step
- **WHEN** the step `human:approve` of `app` returns `wait` on three ticks in a row
- **THEN** the log has `pipeline app: human:approve started` once

#### Scenario: Resumed release
- **WHEN** the `release` step resumes after a hold with the release commit already recorded
- **THEN** the log has `pipeline app: release started` again and no line `release: release gate and changelog on chore/release-0.19.0`

### Requirement: The release start is notified
Right before the release gate runs, the `release` step SHALL send one notification `pipeline <db>: release <version> started: running the release gate` through orch's notification path. A failed notification SHALL be logged as `pipeline <db>: notification failed: <Type>` and SHALL not change the step's outcome.

#### Scenario: Release gate starts
- **WHEN** the `release` step of `app` starts the release gate for `0.19.0`
- **THEN** one notification `pipeline app: release 0.19.0 started: running the release gate` is sent

#### Scenario: Notification fails
- **WHEN** the notification raises an error
- **THEN** the log has `pipeline app: notification failed: <Type>` and the release goes on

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
