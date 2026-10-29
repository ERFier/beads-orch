## ADDED Requirements

### Requirement: Features register their config coverage
orch SHALL keep an ordered feature registry. A feature has a name, the version that added it, the `orch.toml` paths that turn it on, a docs pointer, a summary and optional functions `applies`, `configured` and `check` of the loaded config. Registering a duplicate name or a malformed descriptor SHALL raise `ValueError`. Each built-in feature SHALL be registered in the module that implements it, and plugins SHALL register features the same way.

#### Scenario: Duplicate feature
- **WHEN** a plugin registers a feature named `candidate-ranking`
- **THEN** registration raises `ValueError` naming `candidate-ranking`, and the built-in feature stays registered once

#### Scenario: Malformed descriptor
- **WHEN** a feature is registered with `since = "soon"` or the key `roles..rank`
- **THEN** registration raises `ValueError` naming the feature and the field

#### Scenario: Plugin feature
- **WHEN** a plugin file listed in `[plugins] files` registers a feature `remote-cache` with the key `tools.cache` and the config has no `[tools.cache]`
- **THEN** `orch doctor` shows a `warn` line of `config-coverage` naming `remote-cache`

### Requirement: Doctor reports features the config does not set up
The host check `config-coverage` SHALL give one `warn` line for each registered feature that applies and is not configured, naming the feature, its version and summary, with a hint naming its keys and docs. A feature is configured when one of its keys is present, unless it brings its own `configured`. Without warnings it SHALL report `ok` with the counts. It SHALL never report `fail`.

#### Scenario: Missing rank role
- **WHEN** `orch.toml` has no `[candidates]` table and no `[roles.rank]`
- **THEN** the `config-coverage` line shows `warn` naming `candidate-ranking` and `0.16.0`, its hint names `roles.rank`, and `orch doctor` exits 0 when no other check fails

#### Scenario: Feature that does not apply
- **WHEN** no repo has `integration_branches = true` and no repo sets `integration_test_command`
- **THEN** no line names `gate-scope`, and the `ok` line counts it as not applicable

#### Scenario: Everything set up
- **WHEN** every registered feature that applies is configured and consistent
- **THEN** the check returns one `ok` line with the number of features set up and not applicable

### Requirement: Doctor reports inconsistent feature settings and contains feature errors
For a configured feature, each problem its `check` returns SHALL give one `warn` line naming the feature. When a feature function raises or returns a value of the wrong type, the check SHALL give one `warn` line naming that feature and SHALL still evaluate the other features.

#### Scenario: Propose step without ranking
- **WHEN** `[repos.app.pipeline] steps` lists `propose` and no role of kind `rank` is configured
- **THEN** a `warn` line names `change-pipeline`, the repo `app` and the missing rank role

#### Scenario: Raising plugin feature
- **WHEN** a registered feature's `configured` raises `KeyError`
- **THEN** one `warn` line names that feature and `KeyError`, the lines of the other features still appear, and no line of `config-coverage` shows `fail`

### Requirement: The built-in opt-in features are registered
orch SHALL register the features `candidate-ranking` (`[roles.rank]` or `[candidates] role`), `change-pipeline` (`[repos.<db>.pipeline]`), `follow-up` (the step after `release`), `gate-scope` (`integration_test_command` where `integration_branches = true`) and `notifications` (`[notify] ntfy_url` or a `notify` hook), each with the version of `CHANGELOG.md` that added it.

#### Scenario: Release without follow-up
- **WHEN** `[repos.app.pipeline] steps` lists `release` but not `follow-up`
- **THEN** a `warn` line names `follow-up` and `0.39.0`, and its hint names `repos.*.pipeline.steps`

#### Scenario: Notify hook counts
- **WHEN** `orch.toml` has no `[notify] ntfy_url` and a plugin registered a `notify` hook
- **THEN** no line names `notifications`

#### Scenario: Rank role of another kind
- **WHEN** `orch.toml` has no `[candidates]` table and `[roles.rank]` has `kind = "work"`
- **THEN** a `warn` line names `candidate-ranking` and says that the role `rank` needs kind `rank`
