## ADDED Requirements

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
