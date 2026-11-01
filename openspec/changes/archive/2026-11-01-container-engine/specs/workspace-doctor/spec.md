## ADDED Requirements

### Requirement: Doctor checks the container engine
`orch doctor` SHALL run a host check `containers`. Without `[containers]` it SHALL report `skip`. Otherwise it SHALL report `fail` when the engine program does not resolve, `info` does not answer through the endpoint, the variant is refused or rootful without `allow_rootful`, or compose `version` fails; `warn` naming the risk when rootful with the opt-in; and `ok` with the variant otherwise.

#### Scenario: Rootless engine
- **WHEN** `[containers] engine = "podman"` and the fake engine reports rootless
- **THEN** the `containers` line is `ok` and names `rootless-local`

#### Scenario: Engine missing
- **WHEN** `[containers] engine = "podman"` and no `podman` is on `PATH`
- **THEN** the `containers` line is `fail` and names `podman`

#### Scenario: Rootful with opt-in
- **WHEN** `allow_rootful = true` and the fake engine reports rootful
- **THEN** the `containers` line is `warn` and says that agents with the operator's uid can reach a rootful engine

#### Scenario: Not configured
- **WHEN** `orch.toml` has no `[containers]` table
- **THEN** the `containers` line is `skip` and no engine program runs

## MODIFIED Requirements

### Requirement: The built-in opt-in features are registered
orch SHALL register the features `candidate-ranking` (`[roles.rank]` or `[candidates] role`), `change-pipeline` (`[repos.<db>.pipeline]`), `container-engine` (`[containers]`), `follow-up` (the step in every repo pipeline), `gate-scope` (`integration_test_command` where `integration_branches = true`), `notifications` (`[notify] ntfy_url`, `[notify] channels` or a `notify` hook; warning about a channel name no module registered) and `review-requests` (`[repos.<db>.review_requests]`), each with the version that added it.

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
