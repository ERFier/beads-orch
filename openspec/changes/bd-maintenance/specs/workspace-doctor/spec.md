## MODIFIED Requirements

### Requirement: The built-in opt-in features are registered
orch SHALL register the features `candidate-ranking` (`[roles.rank]` or `[candidates] role`), `change-pipeline` (`[repos.<db>.pipeline]`), `container-engine` (`[containers]`), `follow-up` (the step in every repo pipeline), `gate-scope` (`integration_test_command` where `integration_branches = true`), `notifications` (`[notify] ntfy_url`, `[notify] channels` or a `notify` hook; warning about a channel name no module registered), `review-requests` (`[repos.<db>.review_requests]`) and `bd-maintenance` (`[repos.<db>.bd_gc]`, no coverage warning), each with the version that added it.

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

#### Scenario: Review requests not configured
- **WHEN** repo `app` has `require_approval = "policy"` and no repo has a `review_requests` table
- **THEN** a `warn` line names `review-requests` and its version, and its hint names `repos.*.review_requests`

#### Scenario: Review requests without human approval
- **WHEN** every repo has `require_approval = false` and none has a `review_requests` table
- **THEN** no line names `review-requests`

#### Scenario: Engine not configured
- **WHEN** `orch.toml` has no `[containers]` table
- **THEN** no line names `container-engine`

#### Scenario: Store collection not configured
- **WHEN** no repo has a `bd_gc` table
- **THEN** no `config-coverage` line names `bd-maintenance`, and `builtin_features()` contains `bd-maintenance` with `default_on` false and `docs` starting with `docs/guide/how/bd-maintenance.md`
