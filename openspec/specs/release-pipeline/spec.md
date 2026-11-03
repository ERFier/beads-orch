# release-pipeline Specification

## Purpose
TBD - created by archiving change release-pipeline. Update Purpose after archive.

## Requirements

### Requirement: The release pipeline is configured per repo
`[repos.<db>.release]` SHALL hold `steps` and the keys `commands`, `human`, `release_branch`, `version_command` and `timeout_s` with their pipeline meaning. `steps` SHALL list `release` and only `release`, `command:<name>`, `human:<name>`, `restart-self`, `follow-up` or plugin kinds, with the change pipeline's order rules. A command SHALL use only `{version}`, `{tag}` and `{repo}`. Otherwise the configuration SHALL NOT load. Without the table no release run starts (REQ-510).

#### Scenario: Valid table
- **WHEN** `[repos.app.release] steps = ["release", "command:install", "restart-self", "follow-up"]` and `commands.install` uses `{tag}`
- **THEN** the configuration loads and no release run starts until one is requested

#### Scenario: Change step in the release pipeline
- **WHEN** `[repos.app.release] steps = ["release", "propose"]`
- **THEN** `orch run` exits 2 with an error that `propose` is not allowed in the release pipeline

#### Scenario: No release step
- **WHEN** `[repos.app.release] steps = ["command:install", "restart-self"]`
- **THEN** `orch run` exits 2 with an error that the release pipeline needs a `release` step

#### Scenario: Change placeholder
- **WHEN** a command of `[repos.app.release.commands]` uses `{change}`
- **THEN** `orch run` exits 2 with an error naming the command and `{change}`

### Requirement: A release run starts on request
A release run SHALL be requested by `orch release start`, by a `trigger-release` step or by a flagged merge. With no active run, the next pass SHALL start one run for every request made until then. A request during an active run SHALL be kept as pending, and one run SHALL start after that run ends. A run SHALL record what requested it, and a repeated request from the same ticket SHALL count once (REQ-511).

#### Scenario: Started by a human
- **WHEN** no release run of `app` is active and the user runs `orch release start --repo app`
- **THEN** at the next pass a release run of `app` starts at its first step, and the log names `orch release start`

#### Scenario: Two flags before the start
- **WHEN** flagged tickets `t-1` and `t-2` merge into `develop` before the next pass
- **THEN** one release run starts and names `t-1` and `t-2`

#### Scenario: Request during a run
- **WHEN** a release run of `app` is at `release` and flagged ticket `t-3` merges
- **THEN** the active run goes on unchanged, and exactly one more run starts after it ends

#### Scenario: Refused in an agent run
- **WHEN** an agent run calls `orch release start`
- **THEN** the command is refused and no run is requested

### Requirement: A release run releases the base branch at its start
A release run SHALL take the base tip at its start as its commit, so the `release` step releases every changelog fragment merged until then, with the rules of the change pipeline's `release`, `command:` and `restart-self` steps. Without `version_command` and without a fragment, the run SHALL be done with `nothing to release` and make no tag. A run SHALL never hold, pause or wait for the change pipeline (REQ-512).

#### Scenario: Release of merged fragments
- **WHEN** `develop` has an `added` and a `fixed` fragment from two merged changes, the last tag is `v0.48.0`, and a release run starts
- **THEN** `main` gets the release merge, tag `v0.49.0` exists, `develop` contains `main`, and nothing is pushed

#### Scenario: Nothing to release
- **WHEN** a release run starts and `develop` has no changelog fragment
- **THEN** the run is done with `nothing to release`, no tag exists, `command:install` that uses `{tag}` does not run, and orch is not restarted

#### Scenario: Change pipeline runs meanwhile
- **WHEN** the release run of `app` runs its release gate and the change pipeline of `app` reaches `propose`
- **THEN** the change pipeline proposes as usual

### Requirement: A release run versions the unreleased follow-ups
A release run's `follow-up` step SHALL version each recorded `(unreleased)` follow-up ticket of the repo whose change merge is contained in the run's tag, as the change pipeline does, and keep every other record. It SHALL file no ticket. A record written before this change, without a commit, SHALL count as contained (REQ-513).

#### Scenario: Earlier merges
- **WHEN** the follow-ups of changes `x` and `y` are recorded `(unreleased)` and a release run makes `v0.49.0` from a commit that contains both change merges
- **THEN** both tickets are titled with `(v0.49.0)` and the step is done with `follow-up skipped: no change in this run`

#### Scenario: Change merged after the run started
- **WHEN** change `z` merges after the release run started and its follow-up is recorded before the run's `follow-up` step
- **THEN** the ticket of `z` keeps `(unreleased)` and stays recorded

### Requirement: The release-after-merge flag
`orch release after <id>` SHALL set the issue metadata `release_after_merge` to `true` on an open ticket, and `--off` SHALL remove it. It SHALL be refused inside an agent run, for a closed ticket, for a repo without a release pipeline, and when bd has no issue metadata, with a message naming the reason (REQ-514).

#### Scenario: Flag set
- **WHEN** the user runs `orch release after app-7` and `app-7` is open
- **THEN** `app-7` has metadata `release_after_merge` = `true`

#### Scenario: Closed ticket
- **WHEN** the user runs `orch release after app-8` and `app-8` is closed
- **THEN** the command exits non-zero with a message that `app-8` is closed and to use `orch release start`

#### Scenario: Flag removed
- **WHEN** the user runs `orch release after app-7 --off`
- **THEN** `app-7` has no metadata `release_after_merge`

### Requirement: A flagged merge requests a release once
A ticket with the flag merged into the base branch SHALL request a release run when its merge is done. A flagged ticket merged into an integration branch SHALL request one when its change merge is done. A flagged change ticket SHALL request one right before orch closes it after the change merge. Each ticket SHALL request at most once. A repo without a release pipeline SHALL log that the flag is ignored (REQ-515).

#### Scenario: Direct ticket
- **WHEN** bug `app-7` with the flag merges into `develop`
- **THEN** a release run of `app` starts at the next pass and names `app-7`

#### Scenario: Work ticket of a change
- **WHEN** `app-9.2` with the flag merges into `feature/x`
- **THEN** no release run starts until change `x` merges into `develop`, and then one starts and names `app-9.2`

#### Scenario: Change ticket
- **WHEN** the change ticket `app-9` of change `x` has the flag and the change merge of `x` is done
- **THEN** a release run is requested before `app-9` is closed

#### Scenario: Merge without flag
- **WHEN** a ticket without the flag merges into `develop`
- **THEN** no release run is requested

### Requirement: Release holds stay out of the change pipeline
A failed release step SHALL hold only the release pipeline, with a hold ticket `Release pipeline of <db> held at <step>`. `orch release pause`, `resume` and `skip <step>` SHALL control only the release pipeline, and `orch pipeline pause`, `resume` and `skip` only the change pipeline. All of them SHALL be refused inside an agent run (REQ-516).

#### Scenario: Release held
- **WHEN** the release run of `app` holds at `command:install`
- **THEN** the change pipeline of `app` proposes and plans its next batch, and `orch release resume --repo app` retries `command:install`

#### Scenario: Change pipeline paused
- **WHEN** the user runs `orch pipeline pause` for `app` and a release is requested
- **THEN** the release run starts and runs its steps

#### Scenario: Skip in the release pipeline
- **WHEN** the release run of `app` holds at `release` after its tag was created and the user runs `orch release skip release --repo app`
- **THEN** `command:install` runs with that tag, as a skipped release in the change pipeline does

### Requirement: orch release shows the release pipeline
`orch release` SHALL show, per repo with a release pipeline: the active run and what requested it, its current step and state, a pending request, and the last tag a release run made. `--json` SHALL give the same fields (REQ-517).

#### Scenario: Pending request
- **WHEN** the release run of `app` waits at `human:approve` and flagged ticket `app-7` merged meanwhile
- **THEN** `orch release` shows `app`, `human:approve`, `waiting` and a pending request by `app-7`

#### Scenario: No run yet
- **WHEN** `app` has a release pipeline and no run was ever requested
- **THEN** `orch release` shows `app` with no active run and no last tag
