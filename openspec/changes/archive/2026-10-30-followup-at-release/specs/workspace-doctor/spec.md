## MODIFIED Requirements

### Requirement: The built-in opt-in features are registered
orch SHALL register the features `candidate-ranking` (`[roles.rank]` or `[candidates] role`), `change-pipeline` (`[repos.<db>.pipeline]`), `follow-up` (the step in every repo pipeline), `gate-scope` (`integration_test_command` where `integration_branches = true`) and `notifications` (`[notify] ntfy_url`, `[notify] channels` or a `notify` hook; it warns about a channel name of `orch.toml` that no module registered), each with the version of `CHANGELOG.md` that added it.

#### Scenario: Release without follow-up
- **WHEN** `[repos.app.pipeline] steps` lists `release` but not `follow-up`
- **THEN** a `warn` line names `follow-up` and `0.39.0`, and its hint names `repos.*.pipeline.steps`

#### Scenario: Pipeline without release and follow-up
- **WHEN** `[repos.app.pipeline] steps = ["close-candidates", "propose", "plan"]`
- **THEN** a `warn` line names `follow-up` and `0.39.0`

#### Scenario: Notify hook counts
- **WHEN** `orch.toml` has no `[notify] ntfy_url` and a plugin registered a `notify` hook
- **THEN** no line names `notifications`

#### Scenario: Rank role of another kind
- **WHEN** `orch.toml` has no `[candidates]` table and `[roles.rank]` has `kind = "work"`
- **THEN** a `warn` line names `candidate-ranking` and says that the role `rank` needs kind `rank`

#### Scenario: Channels count
- **WHEN** `orch.toml` has no `[notify] ntfy_url`, no `notify` hook is registered and `[notify] channels = ["chat"]` names a channel a plugin registered
- **THEN** no line names `notifications`

#### Scenario: Unregistered channel
- **WHEN** `orch.toml` sets `[notify] ntfy_url`, `[notify.events.question] channels = ["chta"]` and no module registered `chta`
- **THEN** a `warn` line names `notifications` and `chta`
