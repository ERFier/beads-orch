# layered-config Specification

## Purpose
TBD - created by archiving change layered-config. Update Purpose after archive.

## Requirements

### Requirement: Configuration scopes have one fixed order
orch SHALL build its configuration from the scopes orch, team, user, machine, workspace, repo and component, in this order, and a value set in a later scope SHALL win over the same key of an earlier scope. The orch scope SHALL be the defaults of the key catalog. The component scope SHALL be the repo's gate rules, selected by their `paths`.

#### Scenario: Machine beats team
- **WHEN** the team file sets `notify.channels = ["ntfy"]` and `machine.toml` sets `notify.channels = []`
- **THEN** the effective `notify.channels` is empty, its scope is `machine`, and its overrides name the team source

#### Scenario: Repo beats workspace
- **WHEN** `[repos.app] test_command = "make test"` is in `orch.toml` and the repo file of `app` sets `test_command = "make check"`
- **THEN** the merge gate of `app` runs `make check`

#### Scenario: Default from the catalog
- **WHEN** no layer sets `general.gate_shell`
- **THEN** the effective value is `["bash", "-lc"]` with scope `orch`

### Requirement: Each scope has one source
The user file SHALL be `$ORCH_USER_CONFIG` when set and non-empty, else `%APPDATA%\orch\user.toml` on Windows, else `orch/user.toml` below `$XDG_CONFIG_HOME` or `~/.config`. The machine file SHALL be found as before this change, and the workspace file SHALL be `orch.toml`. A missing user or machine file SHALL be an empty layer; an unreadable or unparsable one SHALL fail the load naming the file.

#### Scenario: User file from the environment
- **WHEN** `ORCH_USER_CONFIG` names a file that sets `notify.channels = ["ntfy"]`
- **THEN** that value is effective with scope `user`, and no file in the user's config directory is read

#### Scenario: No user file
- **WHEN** no user file exists
- **THEN** the configuration equals the one without the user scope and the user scope is reported `absent`

#### Scenario: Broken user file
- **WHEN** the user file holds `notify = [`
- **THEN** `orch status` exits 2 with a message naming the user file

### Requirement: Layers merge by add, replace and unset
Tables SHALL merge key by key. A scalar, an array or an array of tables set again SHALL replace the earlier value whole. A layer's `[layer] unset` SHALL remove the earlier values of each listed key before the layer's own values apply, so the catalog default applies again. `[layer]` SHALL accept only `unset` and `lock`, arrays of declared keys or table prefixes, and SHALL never reach the loaded configuration.

#### Scenario: Roles added from two scopes
- **WHEN** the team file defines `[roles.review] description = "x"` and `orch.toml` defines `[roles.review] tools = ["claude"]` and `[roles.worker]`
- **THEN** the effective `roles.review` has both keys and `roles.worker` exists

#### Scenario: Array replaced
- **WHEN** `orch.toml` sets `[[repos.app.gate_rules]]` named `docs` and `code`, and the repo file sets one `[[gate_rules]]` named `all`
- **THEN** the effective gate rules of `app` are only `all`

#### Scenario: Unset
- **WHEN** `orch.toml` sets `repos.app.attempt_test_command = "pytest -x"` and the repo file has `[layer] unset = ["attempt_test_command"]`
- **THEN** `repos.app.attempt_test_command` is not set and its provenance names the unset

#### Scenario: Unknown layer key
- **WHEN** a layer has `[layer] drop = ["x"]`
- **THEN** the load fails naming the file and `layer.drop`

### Requirement: A scope can lock keys for later scopes
A layer's `[layer] lock` SHALL list keys the scope may set. A later scope that sets or unsets a locked key or a key below it SHALL be an error naming the key, the locking source and line, and the setting source and line. Locking a key the scope may not set SHALL be an error.

#### Scenario: Workspace locks a gate command
- **WHEN** `orch.toml` sets `repos.app.test_command` and `[layer] lock = ["repos.app.test_command"]`, and the repo file sets `test_command`
- **THEN** the repo file of `app` is ignored, the log names `repos.app.test_command` and `orch.toml`, and the merge gate runs the workspace's command

#### Scenario: Team locks the gate shell
- **WHEN** the team file locks `general.gate_shell`
- **THEN** the load fails because the team scope may not set `general.gate_shell`, naming the team file and the allowed scopes

#### Scenario: Lock below a table
- **WHEN** the team file locks `notify.events` and `orch.toml` sets `[notify.events.merged] enabled = false`
- **THEN** the load fails naming `notify.events.merged.enabled` and the team source

### Requirement: Each key declares the scopes allowed to set it
orch SHALL keep one catalog declaring each key's path, trust class, allowed scopes, default and help. Loading a layer SHALL fail when it sets a key outside the key's scopes, with `<source>:<line>: <key> may not be set in the <scope> scope (allowed: <scopes>)`. In the user, team and repo files an undeclared key SHALL fail the same way. The existing value checks SHALL run on the merged data.

#### Scenario: Gate command in the user file
- **WHEN** the user file sets `[repos.app] test_command = "true"`
- **THEN** the load fails with a message naming the user file, its line, `repos.app.test_command`, `user` and the allowed scopes `workspace, repo`

#### Scenario: Unknown key in the team file
- **WHEN** the team file sets `general.max_attemps = 3`
- **THEN** the load fails naming the team source, `general.max_attemps` and `unknown key`

#### Scenario: Value check across scopes
- **WHEN** the repo file sets a gate rule whose `stages` lists `nightly`
- **THEN** the repo file is ignored with the existing gate-rule message naming `nightly`

#### Scenario: Catalog is complete
- **WHEN** the guard test reads the bundled templates, the keys read by `config.py`, `schedule.py` and `secrets.py`, and the registered feature keys
- **THEN** every key is declared in the catalog

### Requirement: Trust classes decide the allowed scopes
Secret keys SHALL be allowed only in user, machine and workspace scope. Keys that name a program, argument list or gate backend SHALL be allowed only in machine and workspace scope. Gate commands SHALL be allowed only in workspace and repo scope. Approval, branch, path, plugin, pipeline and team keys SHALL be workspace-only. Schedule, profile and host keys SHALL be machine-only. No team or repo scope SHALL set a secret, a program or an approval.

#### Scenario: Secret in the repo file
- **WHEN** the repo file of `app` sets `notify.ntfy_token = "abc"`
- **THEN** the repo file is ignored and the log names `notify.ntfy_token` and `repo`, and no value is logged

#### Scenario: Tool command in the machine file
- **WHEN** `machine.toml` sets `[tools.claude] cmd = ["/opt/claude/bin/claude"]`
- **THEN** that command is effective with scope `machine`

#### Scenario: Tool command in the team file
- **WHEN** the team file sets `[tools.claude] cmd = ["sh"]`
- **THEN** the load fails naming `tools.claude.cmd`, `team` and the allowed scopes `machine, workspace`

#### Scenario: Approval in the user file
- **WHEN** the user file sets `[repos.app.approval] auto = true`
- **THEN** the load fails naming `repos.app.approval` and the allowed scope `workspace`

### Requirement: A repo file is read only when named, from the base branch
`[repos.X] repo_config` SHALL name a relative path without `..`. orch SHALL read that path from the tip of X's base branch, never from a worktree, and treat its top-level keys as X's keys. A repo file that is missing, unparsable or violates a scope or lock SHALL be ignored as a whole with one log line `<X>: repo config ignored: <reason>` per base tip, and the loop SHALL go on with X's workspace values.

#### Scenario: Agent edits the repo file
- **WHEN** a worker run of `app-3` changes `.orch/repo.toml` in its worktree to `test_command = "true"` and the merge is not approved
- **THEN** the gates of other tickets of `app` run the base branch's `test_command`

#### Scenario: Not named
- **WHEN** `app`'s base branch holds `.orch/repo.toml` and `[repos.app]` has no `repo_config`
- **THEN** the file is not read and doctor's `config-coverage` warns naming `repo-config`

#### Scenario: Invalid repo file
- **WHEN** the repo file on the base branch sets `[general] gate_shell = ["sh", "-c"]`
- **THEN** `orch run --once` logs `app: repo config ignored:` naming `general.gate_shell`, keeps running, and uses the workspace values of `app`

#### Scenario: Path outside the repo
- **WHEN** `[repos.app] repo_config = "../x.toml"`
- **THEN** the load fails naming `repos.app.repo_config`

### Requirement: The team scope is a pinned local source
`[team]` SHALL name either `path`, `rev` and an optional `file` (default `orch-team.toml`), read with `git show <rev>:<file>`, with `rev` a full commit id; or `package`, `version` and an optional `file`, read from the installed distribution's files without importing it. orch SHALL never fetch. A missing commit, another version or a missing file SHALL fail the load naming the pin.

#### Scenario: Git team source
- **WHEN** `[team] path = "../org"` and `rev` names a commit of that checkout whose `orch-team.toml` sets `roles.review.description = "x"`
- **THEN** that value is effective with a source naming the path, the first 12 characters of `rev` and `orch-team.toml`

#### Scenario: Branch name as rev
- **WHEN** `[team] rev = "main"`
- **THEN** the load fails naming `team.rev` and saying a full commit id is needed

#### Scenario: Other installed version
- **WHEN** `[team] package = "acme-orch"` and `version = "1.4.0"` and version 1.5.0 is installed
- **THEN** the load fails naming `acme-orch`, `1.4.0` and `1.5.0`, and the package is not imported

#### Scenario: No fetch
- **WHEN** `rev` names a commit absent from the checkout
- **THEN** the load fails naming the commit, and the git call log has no `fetch`

### Requirement: All layers reload together
A running dispatcher SHALL reload all layers when the mtime or size of `orch.toml`, the user file or the machine file changes, or the base branch tip of a repo with `repo_config` moves. When any layer other than a repo file fails, it SHALL log `config reload failed: <source>: <reason>` and keep the previous configuration of every layer. Plugins SHALL not be reloaded.

#### Scenario: Merge changes the repo file
- **WHEN** orch merges a ticket that changes `test_command` in `app`'s repo file
- **THEN** the next pass logs `config reloaded` and the next merge gate of `app` runs the new command

#### Scenario: Broken user file on reload
- **WHEN** a running dispatcher's user file is rewritten with a TOML syntax error
- **THEN** the log has `config reload failed:` naming the user file, and every effective value stays as before

### Requirement: Existing configuration files keep their meaning
Every key `orch.toml` accepts before this change SHALL stay allowed there with its meaning, and unknown `orch.toml` keys SHALL behave as before. `[repos.X]` SHALL be X's workspace values. `[schedule]`, `[profiles]` and `[host]` in `orch.toml` SHALL stay unread. In `machine.toml`, catalog keys allowed at machine scope SHALL be read and other unknown top-level tables ignored.

#### Scenario: Unchanged workspace
- **WHEN** an `orch.toml` valid before this change is loaded with no user, team or repo file
- **THEN** every `Config` attribute equals the value the version before this change loaded

#### Scenario: Unknown table in machine.toml
- **WHEN** `machine.toml` has a table `[misc]`
- **THEN** the load succeeds and doctor's `config-layers` shows a `warn` naming `misc`
