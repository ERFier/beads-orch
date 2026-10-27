## ADDED Requirements

### Requirement: Files orch loads always need a human
With `"policy"`, a merge into the base branch SHALL need a human when its diff touches a configured `[plugins] files` entry or a file below `[workspace] prompts_dir`, whatever `paths` says. Both SHALL be resolved from the directory of `orch.toml` and count only in the repo that contains them. The matched rule SHALL be shown as `loaded-file:<path>` with the configured path, and SHALL add the contract-file points to the score.

#### Scenario: Plugin file changed
- **WHEN** `[plugins] files = ["plugins/notify_team.py"]`, the repo uses `"policy"` with no `paths`, and a ticket changes 3 lines in `plugins/notify_team.py`
- **THEN** it waits for `orch approve` and `orch status` shows the rule `loaded-file:plugins/notify_team.py`

#### Scenario: Prompt override changed
- **WHEN** `prompts_dir = "prompts"` and a ticket changes `prompts/worker.md`
- **THEN** it waits for `orch approve` with the rule `loaded-file:prompts`

#### Scenario: Plugin file outside the repo
- **WHEN** a plugin file lies outside repo `app` and a ticket of `app` changes a file of the same name inside `app`
- **THEN** no `loaded-file` rule matches for that ticket

### Requirement: The approved tip is shown
`orch approve` SHALL print the first 12 hex characters of the tip it binds in its `approved` and `already approved` lines. The approval line of `orch status` and `orch pending` SHALL name the stored tip the same way. `orch pending` SHALL show, for every `ready-to-merge` row, the tip that `orch approve` would bind now, or that it cannot be read. Both commands SHALL stay read-only apart from the approval itself.

#### Scenario: Approve prints the tip
- **WHEN** the user runs `orch approve T` and T's branch tip is `3f9c2a71b0d4e5…`
- **THEN** the command prints `T: approved at 3f9c2a71b0d4; orch run merges it at its next pass.`

#### Scenario: Pending shows the tip before approval
- **WHEN** T carries `ready-to-merge`, has no approval, and its branch tip is `3f9c2a71b0d4e5…`
- **THEN** `orch pending` lists T with the line `tip 3f9c2a71b0d4`

#### Scenario: Branch moved after the approval
- **WHEN** T was approved at `3f9c2a71b0d4…` and a commit `8e1d07c4aa92…` then lands on T's branch
- **THEN** `orch pending` shows the approval with `tip 3f9c2a71b0d4` and the current `tip 8e1d07c4aa92`
