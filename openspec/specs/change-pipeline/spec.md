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
With `[candidates] autonomy = 3`, `propose` SHALL take, in this order: a batch or parked proposal with an expedited candidate, in mark order; the oldest parked proposal; the rest of the stored ranking, pins first. Otherwise it SHALL wait for `orch pipeline start <batch>`. A batch SHALL be skipped with a log line if all its candidates are closed, a candidate has an open Beads `blocks` dependency, a ticket in its `blocked_by` is open, or it was already proposed and its candidates are still open.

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

### Requirement: orch pipeline shows and controls the pipeline
`orch pipeline` SHALL show, per repo:
- the change that started the run, or that orch started it for a free slot;
- the current step and its state;
- the next batch;
- the units holding a change slot (REQ-571) against `max_changes`, each with its plan ticket or kind, and the units waiting for one.

`start <batch>`, `pause`, `resume` and `skip <step>` SHALL control the pipeline and SHALL be refused inside an agent run. `start <batch>` also starts a run at the first `propose` step when none is active.

#### Scenario: Start without a finished change
- **WHEN** no pipeline run is active in repo `r` and the user runs `orch pipeline start role-routing`
- **THEN** orch starts a run of `r`'s pipeline at its first `propose` step for batch `role-routing`, and the steps after it run as usual

#### Scenario: Status
- **WHEN** the pipeline of repo `r` waits at `approve-proposal` for ticket `p`
- **THEN** `orch pipeline` shows `r`, the change, `approve-proposal` and `p`

#### Scenario: Early run and changes in flight
- **WHEN** repo `r` has `max_changes = 1` and change `x` in flight with plan ticket `p`, and a run for a free slot waits at `plan`
- **THEN** `orch pipeline` shows `run <run> for a free slot`, a line `In flight (1 of 1): x (plan p)`, and `plan` waiting for a change slot; `orch pipeline --json` has `"early": true`, `"max_changes": 1` and one `in_flight` entry named `x`

#### Scenario: Every kind shown
- **WHEN** repo `r` has `max_changes = 3`, change `x` with plan ticket `p`, bug batch `gate-output` and mini change `replan/r-7` hold slots, and bug batch `docs-fixes` waits
- **THEN** `orch pipeline` shows `In flight (3 of 3): x (plan p), bugs-gate-output (bug batch), replan-r-7 (mini change)` and `Waiting for a slot: bugs-docs-fixes`; `orch pipeline --json` has three `in_flight` entries with `kind` `change`, `bugs` and `replan`, and one `slot_waiting` entry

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

### Requirement: The plan step waits for a change slot
`max_changes` SHALL be an optional pipeline key, an integer ≥ 1, default 1, and SHALL limit the units of REQ-571. The `plan` step SHALL wait with `waiting for a change slot: <n> of <max> in flight (<names>)` while the units fill `max_changes` or a waiting unit ranks before it (REQ-572). A batch that an expedite mark covers SHALL NOT wait (REQ-575). This does not apply in a run started by `orch pipeline start`.

#### Scenario: Default is unchanged
- **WHEN** a repo has no `max_changes`, no bug batch or mini change is open, and change `x` merges in a run with `steps = ["close-candidates", "propose", "plan"]`
- **THEN** the run proposes and plans the next change `y` without waiting, and `y` is in flight

#### Scenario: Slot taken
- **WHEN** `max_changes = 1`, change `y` is in flight, and a run reaches `plan` for change `z`
- **THEN** the step waits with `waiting for a change slot: 1 of 1 in flight (y)`, and no plan ticket for `z` exists

#### Scenario: Slot freed by a merge
- **WHEN** the `plan` step of `z` waits for a slot, no other unit waits, and `y` merges, so its spec record is `done`
- **THEN** at the next tick `y` is no longer in flight, the log has `change y no longer in flight`, and `z` is planned and in flight

#### Scenario: Abandoned change
- **WHEN** the change ticket of the in-flight change `y` is closed while its spec record is not `done`
- **THEN** the `plan` step of `z` no longer counts `y` and plans `z`

#### Scenario: Started by a human
- **WHEN** `max_changes = 1`, `y` is in flight, and the user runs `orch pipeline start z` with no run active
- **THEN** the run plans `z` without waiting

#### Scenario: Bug batch takes the slot
- **WHEN** `max_changes = 1`, no change is in flight, bug batch `gate-output` holds a slot, and a run reaches `plan` for change `z`
- **THEN** the step waits with `waiting for a change slot: 1 of 1 in flight (bugs-gate-output)`

### Requirement: orch starts a run for a free change slot
With `autonomy = 3`, no active run, no queued change merge, no pause, and a batch or parked proposal to take, orch SHALL start a run at `propose`, logged `run <run> started for a free change slot: <n> of <max> changes in flight`, when `n < max_changes` and either `n ≥ 1` or the last run skipped `propose` (REQ-577). It SHALL NOT start one at `n = max_changes`. Such a run without a proposal SHALL end when a change merge is queued, and that merge's run SHALL start in the same tick.

#### Scenario: Propose early with one slot
- **WHEN** `max_changes = 1`, `propose_early = true`, `autonomy = 3`, and the run that planned change `y` finished
- **THEN** no run starts while `y` is in flight, and the run of `y`'s change merge proposes the next batch

#### Scenario: Two changes in flight
- **WHEN** `max_changes = 2`, `autonomy = 3`, and the run that planned change `y` finished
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
- **WHEN** `max_changes = 1`, the run of change `y` skipped `propose` because a mini change held the slot, and the mini change ends, so nothing is in flight
- **THEN** a run for a free slot starts and proposes the next batch

### Requirement: Parallel changes need integration branches and a plan step
When `max_changes` is greater than 1, the repo SHALL have `integration_branches = true` and `steps` SHALL list `plan`; otherwise the configuration SHALL NOT load, with a message naming the key. A `max_changes` that is not an integer ≥ 1 SHALL NOT load. `propose_early` SHALL count for neither rule (REQ-578).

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
The `propose` step SHALL pass a batch's `bugs` rows to the proposer as untrusted data, and the proposal SHALL name them in a `Bugs:` line. The `plan` step SHALL move each of them that is open, unheld, role-labelled, parentless, in no plan record and not started below the change ticket when the repo has `integration_branches`; any other SHALL keep the direct path with a log line (REQ-507).

#### Scenario: Bug planned into the change
- **WHEN** the batch `doctor` has `bugs` `["x-7"]`, the repo has integration branches, and `plan` runs for its merged proposal
- **THEN** `x-7` is a child of the change ticket `Change doctor` and builds on `feature/doctor`

#### Scenario: Bug started meanwhile
- **WHEN** `x-7` started before `plan` runs
- **THEN** `x-7` keeps its parent and branch, and the log names it

#### Scenario: Proposer input
- **WHEN** the proposer prompt for the batch `doctor` is rendered
- **THEN** its batch JSON holds the bug row of `x-7` under the untrusted-data heading

### Requirement: The trigger-release step requests a release
The built-in step `trigger-release` SHALL request a run of the repo's release pipeline and be done at once with `release requested`, without waiting for the release run or its outcome. A change pipeline that lists `trigger-release` without a `[repos.<db>.release]` table SHALL NOT load, with a message naming the step (REQ-518).

#### Scenario: Release after every change
- **WHEN** `steps = ["close-candidates", "follow-up", "trigger-release", "propose", "plan"]` and change `x` merges
- **THEN** the change run is done with `trigger-release` and goes on to `propose`, and a release run of the repo starts and names the change run

#### Scenario: Release held
- **WHEN** the release run requested by `trigger-release` holds at `release`
- **THEN** the change run that requested it goes on and plans its next batch

#### Scenario: No release pipeline
- **WHEN** `steps` lists `trigger-release` and the repo has no `[repos.<db>.release]` table
- **THEN** `orch run` exits 2 with an error that `trigger-release` needs `[repos.<db>.release]`

### Requirement: Release steps in the change pipeline are deprecated
A change pipeline whose `steps` lists `release` SHALL keep working as before and SHALL warn once per process at load, and in `orch doctor`, that release steps in the change pipeline are deprecated and belong in `[repos.<db>.release]`. When the repo also has a `[repos.<db>.release]` table, the configuration SHALL NOT load, with a message naming `release` (REQ-519).

#### Scenario: Old configuration
- **WHEN** `steps = ["close-candidates", "release", "command:install", "restart-self", "follow-up", "propose", "plan"]` and the repo has no release table
- **THEN** the configuration loads, the log has one deprecation warning naming `[repos.<db>.release]`, and a change merge releases as before

#### Scenario: Both places
- **WHEN** `[repos.app.pipeline] steps` lists `release` and `[repos.app.release]` exists
- **THEN** `orch run` exits 2 with an error that `release` belongs in only one of the two tables

### Requirement: A follow-up names the release that already contains its change
When the change pipeline's `follow-up` step creates a ticket in a run without a tag, it SHALL title it with the lowest `v<version>` tag that contains the run's commit, if one exists, instead of `(unreleased)`, and not record it. An `(unreleased)` record SHALL keep the run's commit (REQ-520).

#### Scenario: Release ran first
- **WHEN** change `x` merges, a release run makes `v0.49.0` from a commit that contains the change run's commit, and the change run's `follow-up` step runs after that
- **THEN** the ticket is titled `Workflow follow-up of x (v0.49.0)` and is not recorded as unreleased

#### Scenario: Not yet released
- **WHEN** no tag contains the change run's commit
- **THEN** the ticket is titled `Workflow follow-up of x (unreleased)` and its record holds the run's commit

### Requirement: A waiting plan yields to an expedited batch
REQ-554: When the `plan` step of a run started by a change merge or by orch for a free slot would wait for a change slot, no candidate of its batch is expedited, and `propose` would take a batch or parked proposal with an expedited candidate, orch SHALL park the run: add its merged proposal to `parked`, log `run <run> parked: batch <b> yields to expedited batch <x>`, end the run and start a run for a free slot at `propose` in the same tick. A run started by `orch pipeline start` SHALL NOT yield.

#### Scenario: Waiting plan yields
- **WHEN** `max_changes = 1`, change `y` is in flight, the run for a free slot of batch `p` waits at `plan`, and the user expedites candidate `c-1` of ranked batch `x`
- **THEN** the run of `p` is parked with the log line `run <run> parked: batch p yields to expedited batch x`, and a run for a free slot proposes `x` in the same tick

#### Scenario: Expedited batch takes the slot
- **WHEN** the run of `p` is parked, the proposal of `x` merged, and its `plan` step runs while `y` is in flight
- **THEN** `x` is planned and in flight at once, over the limit (REQ-575), and `p` stays parked

#### Scenario: Expedited batch does not yield
- **WHEN** the run for a free slot of batch `p` with expedited candidate `c-2` reaches `plan` while `y` fills the only slot, and the user expedited candidate `c-1` of batch `x`
- **THEN** `p` is planned over the limit and nothing is parked

#### Scenario: No eligible expedited batch
- **WHEN** the run for a free slot of `p` waits at `plan`, and the expedited candidate `c-1` is in no stored batch, or its batch is blocked
- **THEN** the run of `p` keeps waiting and nothing is parked

#### Scenario: Started by a human
- **WHEN** the user ran `orch pipeline start p`, and batch `x` with an expedited candidate is in the ranking
- **THEN** the run of `p` does not yield

### Requirement: A parked proposal is planned later
REQ-555: `propose` SHALL take a parked proposal without a new proposal ticket, end with `resumed parked proposal <ticket>`, and go on to `plan` with its batch, proposal and change ticket. A run for a free slot SHALL also start for a parked proposal (REQ-368). A parked proposal whose change ticket is closed, or whose candidates are all closed, SHALL be dropped with a log line naming the reason. `orch pipeline` SHALL list the parked proposals.

#### Scenario: Parked proposal resumed
- **WHEN** batch `p` is parked, no batch has an expedited candidate, and a run reaches `propose`
- **THEN** no new proposal ticket is created, the step is done with `resumed parked proposal <ticket of p>`, and `plan` plans the change of `p`

#### Scenario: Early run for a parked proposal
- **WHEN** `max_changes = 2`, `autonomy = 3`, one change is in flight, the ranking has no eligible batch, and batch `p` is parked
- **THEN** a run for a free slot starts, resumes the parked proposal of `p` and plans it

#### Scenario: Abandoned parked proposal
- **WHEN** batch `p` is parked and its change ticket is closed
- **THEN** the next `propose` drops it with `parked proposal <ticket> dropped: change ticket closed` and does not plan it

#### Scenario: orch pipeline shows parked proposals
- **WHEN** batch `p` is parked
- **THEN** `orch pipeline` lists `parked: p (<proposal ticket>)` for the repo

### Requirement: A run proposes only into a free change slot
REQ-577: In a run that a change merge started, or that orch started for a free slot, `propose` SHALL run only when fewer than `max_changes` changes are in flight, after pruning, or when the batch or parked proposal it would take holds an expedited candidate. Otherwise the run SHALL skip every step from `propose` through `plan`, log `run <run> skips propose: <n> of <max> changes in flight (<names>)`, and go on after `plan`. A run of `orch pipeline start` SHALL NOT be checked.

#### Scenario: Slots full at the change merge
- **WHEN** `max_changes = 3`, change `y` merges, the waiting plan of an earlier run takes the slot `y` freed, and the run of `y` reaches `propose` with 3 of 3 in flight
- **THEN** the run logs `run <run> skips propose: 3 of 3 changes in flight (<names>)`, creates no change ticket and no proposal ticket, and ends after its last step

#### Scenario: Free slot at the change merge
- **WHEN** `max_changes = 3`, 3 changes are in flight, and change `y` of them merges
- **THEN** the run of `y` reaches `propose` with 2 of 3 in flight and proposes the next batch from the ranking that the merge of `y` requested with `on_change_merged = true`

#### Scenario: Steps after plan still run
- **WHEN** `steps = ["close-candidates", "propose", "approve-proposal", "plan", "human:check"]` and the run of change `y` skips `propose`
- **THEN** `approve-proposal` and `plan` do not run, and the run creates the human task of `human:check`

#### Scenario: Expedited batch at full slots
- **WHEN** all slots are full and the batch `propose` would take holds an expedited candidate
- **THEN** `propose` runs and proposes that batch

#### Scenario: Started by a human
- **WHEN** all slots are full, no run is active, and the user runs `orch pipeline start z`
- **THEN** the run proposes `z` without the check

### Requirement: propose_early is removed and ignored
REQ-578: A `[repos.<db>.pipeline]` table that sets `propose_early`, with any value, SHALL load, and orch SHALL ignore the key. The load SHALL warn once per process, and `orch doctor` SHALL warn, `[repos.<db>.pipeline] propose_early is removed and ignored (ADR-0118)`. `propose_early` SHALL NOT start a run or change when `propose` runs.

#### Scenario: Old configuration
- **WHEN** `[repos.app.pipeline]` sets `propose_early = true`, `max_changes = 1` and `integration_branches = true`
- **THEN** the configuration loads, the log has the warning once, `orch doctor` shows it, and the repo behaves as without the key

#### Scenario: Any value
- **WHEN** `[repos.app.pipeline]` sets `propose_early = "yes"`
- **THEN** the configuration loads with the same warning

#### Scenario: Without the key
- **WHEN** `[repos.app.pipeline]` does not set `propose_early`
- **THEN** neither the load nor `orch doctor` warns about it

### Requirement: release after propose in the change pipeline warns
REQ-579: A change pipeline whose `steps` lists `release` after `propose` SHALL load and SHALL warn once per process at load, and in `orch doctor`, `[repos.<db>.pipeline] steps: release after propose runs only in a change merge's run; move it before propose or to [repos.<db>.release] (ADR-0118)`. A `release` before `propose` SHALL NOT get this warning.

#### Scenario: Release after plan
- **WHEN** `steps = ["close-candidates", "propose", "plan", "release"]` and the repo has no release table
- **THEN** the configuration loads, and the log and `orch doctor` show the warning once besides the deprecation warning of release steps

#### Scenario: Release before propose
- **WHEN** `steps = ["close-candidates", "release", "propose", "plan"]`
- **THEN** only the deprecation warning of release steps is shown

### Requirement: A run without a change merge skips release
REQ-580: When a run that no change merge started (a run for a free slot, a run after a park or a run of `orch pipeline start`) reaches `release`, the step SHALL be done without a version, merge, merge-back or tag, and the log SHALL have `run <run> skips release: no change merge in this run`. A run that a change merge started SHALL release as before.

#### Scenario: Run for a free slot
- **WHEN** `steps = ["close-candidates", "propose", "plan", "release"]`, `max_changes = 2`, and a run for a free slot plans batch `z`
- **THEN** the run logs `run <run> skips release: no change merge in this run`, no tag is created, and the release branch does not move

#### Scenario: Change merge run
- **WHEN** the same steps and change `y` merges
- **THEN** the run of `y` runs `release` as before
