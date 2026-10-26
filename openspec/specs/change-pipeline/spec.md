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
