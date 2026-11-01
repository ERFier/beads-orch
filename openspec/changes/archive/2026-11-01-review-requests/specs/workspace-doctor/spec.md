## ADDED Requirements

### Requirement: Doctor checks review-request access
A repo check `review-requests` SHALL report `skip` for a repo without `review_requests`. Otherwise it SHALL check that the provider is registered, the remote exists, the token resolves and `approvers` is set (`warn` when empty). `orch doctor --live` SHALL also check that `git ls-remote` reaches the remote and that the provider grants the token push access to the project. No check SHALL push. (REQ-468)

#### Scenario: Not configured
- **WHEN** repo `app` has no `review_requests` table
- **THEN** the `review-requests` line of `app` is `skip` and no `git` or provider call ran for it

#### Scenario: Token missing
- **WHEN** `token = { secret = "gh" }` resolves neither from the environment nor from the keyring
- **THEN** the line is `fail` and names `gh` and where orch looked, without a value

#### Scenario: No push access
- **WHEN** `orch doctor --live` runs and the fake GitHub reports the token without push permission on the project
- **THEN** the line is `fail` and names the project

#### Scenario: Live checks off by default
- **WHEN** `orch doctor` runs without `--live` for a repo with `review_requests`
- **THEN** no `git ls-remote` and no provider request ran

## MODIFIED Requirements

### Requirement: The built-in opt-in features are registered
orch SHALL register the features `candidate-ranking` (`[roles.rank]` or `[candidates] role`), `change-pipeline` (`[repos.<db>.pipeline]`), `follow-up` (the step in every repo pipeline), `gate-scope` (`integration_test_command` where `integration_branches = true`), `notifications` (`[notify] ntfy_url`, `[notify] channels` or a `notify` hook; warning about a channel name no module registered) and `review-requests` (`[repos.<db>.review_requests]`), each with the version that added it.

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
