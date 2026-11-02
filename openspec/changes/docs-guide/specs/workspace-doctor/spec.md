## MODIFIED Requirements

### Requirement: Features register their config coverage
orch SHALL keep an ordered feature registry. A feature has a name, the version that added it, the `orch.toml` paths that turn it on, a docs pointer, a summary and optional functions `applies`, `configured` and `check` of the loaded config. It SHALL also have the optional fields `default_on` (false by default), `tunes` (0 to 16 `orch.toml` paths that tune it without turning it on), `commands` (0 to 8 top-level `orch` command names) and `prompts` (0 to 8 bundled prompt file names). An opt-in feature SHALL have 1 to 8 keys; a feature with `default_on` SHALL have 0 to 8. Registering a duplicate name or a malformed descriptor SHALL raise `ValueError`. Each built-in feature SHALL be registered in the module that implements it, and plugins SHALL register features the same way. `hooks.builtin_features()` SHALL return the built-in features without loading plugins, including those of modules `cli` does not import.

#### Scenario: Duplicate feature
- **WHEN** a plugin registers a feature named `candidate-ranking`
- **THEN** registration raises `ValueError` naming `candidate-ranking`, and the built-in feature stays registered once

#### Scenario: Malformed descriptor
- **WHEN** a feature is registered with `since = "soon"` or the key `roles..rank`
- **THEN** registration raises `ValueError` naming the feature and the field

#### Scenario: Plugin feature
- **WHEN** a plugin file listed in `[plugins] files` registers a feature `remote-cache` with the key `tools.cache` and the config has no `[tools.cache]`
- **THEN** `orch doctor` shows a `warn` line of `config-coverage` naming `remote-cache`

#### Scenario: Malformed new field
- **WHEN** a feature is registered with `commands = ("Run",)`, `prompts = ("worker",)`, the tuned key `general..wip_limit` or 17 tuned keys
- **THEN** registration raises `ValueError` naming the feature and the field

#### Scenario: Default-on feature without keys
- **WHEN** a feature with `default_on = True` and `keys = ()` is registered
- **THEN** registration succeeds, while the same descriptor without `default_on` raises `ValueError` naming `keys`

#### Scenario: Plugin feature without the new fields
- **WHEN** a plugin registers a feature with only `name`, `since`, `keys`, `docs` and `summary`
- **THEN** registration succeeds with `default_on` false and empty `tunes`, `commands` and `prompts`

#### Scenario: All built-in features
- **WHEN** a fresh process imports only `beads_orch.hooks` and calls `builtin_features()`
- **THEN** the result contains `team-config`, `repo-config` and `review-requests`, and no plugin was loaded

### Requirement: Doctor reports features the config does not set up
The host check `config-coverage` SHALL give one `warn` line for each registered feature that applies and is not configured, naming the feature, its version and summary, with a hint naming its keys and docs. A feature is configured when one of its keys is present, unless it brings its own `configured`. A feature with `default_on` SHALL be skipped: no line, no count and no call of its functions. Without warnings it SHALL report `ok` with the counts. It SHALL never report `fail`.

#### Scenario: Missing rank role
- **WHEN** `orch.toml` has no `[candidates]` table and no `[roles.rank]`
- **THEN** the `config-coverage` line shows `warn` naming `candidate-ranking` and `0.16.0`, its hint names `roles.rank`, and `orch doctor` exits 0 when no other check fails

#### Scenario: Feature that does not apply
- **WHEN** no repo has `integration_branches = true` and no repo sets `integration_test_command`
- **THEN** no line names `gate-scope`, and the `ok` line counts it as not applicable

#### Scenario: Everything set up
- **WHEN** every registered feature that applies is configured and consistent
- **THEN** the check returns one `ok` line with the number of features set up and not applicable

#### Scenario: Default-on feature
- **WHEN** the registry holds `gate-debt` with `default_on = True` and `orch.toml` sets none of its tuned keys
- **THEN** no line names `gate-debt`, and the counts of the `ok` line are those without it

## ADDED Requirements

### Requirement: The built-in mechanisms are registered as default-on features
orch SHALL register every user-visible built-in mechanism that works without configuration as a feature with `default_on = True` and the version that shipped its registration (REQ-498). The `docs` pointer of every built-in feature, opt-in or default-on, SHALL start with its page in `docs/guide/how/`.

#### Scenario: Registered mechanisms
- **WHEN** `builtin_features()` is called
- **THEN** it contains, each with `default_on` true, `parallel-dispatch`, `schedule-profiles`, `expedite`, `provider-pause`, `acceptance-gate`, `flaky-tests`, `gate-debt`, `test-budget`, `integration-branches`, `review`, `merge-approval`, `questions`, `retries-and-replans`, `roles-and-tools`, `threat-modelling`, `decision-records`, `id-allocation`, `state-in-beads`, `flow-graph`, `doctor`, `run-journal`, `secrets`, `prompt-overrides` and `plugins`

#### Scenario: Gate debt registered
- **WHEN** `builtin_features()` is called
- **THEN** it contains `gate-debt` with `default_on` true, `tunes` covering `repos.*.gate_target_s`, and `docs` starting with `docs/guide/how/gate-debt.md`

#### Scenario: Doctor hint names the guide page
- **WHEN** `orch.toml` has no `[candidates]` table and no `[roles.rank]`
- **THEN** the hint of the `candidate-ranking` line of `config-coverage` contains `docs/guide/how/candidates.md`

#### Scenario: Doctor output for a plain workspace
- **WHEN** `orch doctor` runs on the bundled single-repo template
- **THEN** `config-coverage` names no default-on feature
