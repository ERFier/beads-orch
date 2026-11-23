# workspace-doctor Specification

## Purpose
Defines `orch doctor`, the read-only command that says whether orch can run on this host or container with this workspace, and the check registry that preflight and later changes share.

## Requirements

### Requirement: orch doctor reports every check
`orch doctor` SHALL run every registered check and print one line per check with its name, `ok`, `warn` or `fail`, and for `warn` and `fail` a hint how to fix it. It SHALL exit 1 when any check fails and 0 otherwise. It SHALL write nothing to Beads, git or orch's state.

#### Scenario: Healthy workspace
- **WHEN** every check passes
- **THEN** every line shows `ok` and the command exits 0

#### Scenario: Missing tool
- **WHEN** the program of a configured tool is not on `PATH`
- **THEN** that tool's line shows `fail` with the program name and the hint to install it or fix `PATH`, the other checks still run, and the command exits 1

### Requirement: The orch on PATH is the installed one
`orch doctor` SHALL report `fail` when the first `orch` on `PATH` cannot import its package, and `warn` when more than one `orch` is on `PATH` or the first one is an editable install, naming each path found.

#### Scenario: Stale editable install
- **WHEN** `~/.local/bin/orch` comes first on `PATH` and its editable install points to a removed directory
- **THEN** the check fails and names that path and the working install further down `PATH`

### Requirement: Host and repo checks
`orch doctor` SHALL check the Python version, that the configuration loads, the git version, that every repo path is a git repository with its base branch, that the worktree and snapshot roots are writable, and that the gate shell resolves and keeps the working directory.

#### Scenario: Base branch missing
- **WHEN** a repo's `base_branch` does not exist in its git repository
- **THEN** the repo check fails and names the repo and the branch

### Requirement: Program and tool checks
`orch doctor` SHALL check that `bd` is on `PATH`, Dolt-based and can read each repo's database, that `openspec` is on `PATH` when a repo configures an OpenSpec command, and for every configured tool that its program is found, with its version and, where the tool's CLI offers one, its login status.

#### Scenario: Tool not logged in
- **WHEN** a tool's CLI reports that it is not logged in
- **THEN** that tool's line shows `fail` with the CLI's login command as the hint

### Requirement: Optional deeper checks
`orch doctor --gate` SHALL additionally run each repo's `gate_setup` through the gate shell in a temporary directory and check that the first program of each gate command resolves there. `orch doctor --live` SHALL additionally send one short prompt to each configured tool and report whether it answered. Neither SHALL run by default.

#### Scenario: Gate tool missing in the gate venv
- **WHEN** `orch doctor --gate` runs and `gate_setup` activates a venv without `pytest`
- **THEN** the gate check of that repo fails and names `pytest` and the repo

#### Scenario: Live checks off by default
- **WHEN** the user runs `orch doctor` without `--live`
- **THEN** no agent tool receives a prompt

### Requirement: Checks are registered
Each check SHALL be registered with a unique name and a scope (`host`, `repo` or `tool`). `orch doctor --list` SHALL list the registered checks, and `orch doctor --only <name>` SHALL run only that check. Plugins SHALL be able to register checks. A check that raises SHALL be reported as that check's `fail` without stopping the others.

#### Scenario: Plugin check
- **WHEN** a plugin registers a check `remote-access` for scope `repo`
- **THEN** `orch doctor --list` shows it and `orch doctor` runs it for each repo

#### Scenario: Raising check
- **WHEN** a registered check raises an exception
- **THEN** its line shows `fail` with the exception's message and the other checks still run

### Requirement: Preflight uses the registered checks
Preflight at the start of `orch run` SHALL use the registered checks for program resolution and the gate shell, with its current output and exit code.

#### Scenario: Preflight unchanged
- **WHEN** `orch run` starts and a configured tool's program is missing
- **THEN** it prints the preflight failure and exits 2, as before

### Requirement: Doctor warns about a prompts_dir copy that differs from the bundled prompt
`orch doctor` SHALL warn for each file in `prompts_dir` whose name is a bundled prompt and whose text differs from the bundled prompt of the installed orch, naming the file and orch's version and saying the copy gets no bundled changes. It SHALL not compare files without a bundled prompt of their name, and SHALL report `ok` when every copy matches or no `prompts_dir` is set.

#### Scenario: Stale copy
- **WHEN** `prompts_dir` holds a `worker.md` that differs from the bundled `worker.md`
- **THEN** the `prompts-dir` line shows `warn`, names `worker.md` and the installed version, its hint names the bundled file, and `orch doctor` still exits 0 when no check fails

#### Scenario: Matching copy and own prompt
- **WHEN** `prompts_dir` holds a `worker.md` equal to the bundled one and a `custom.md` with no bundled prompt of that name
- **THEN** the `prompts-dir` line shows `ok`

#### Scenario: Unreadable copy
- **WHEN** `prompts_dir/worker.md` is a FIFO
- **THEN** the check does not block, and its line shows `warn` naming `worker.md` as not a readable regular file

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

### Requirement: Doctor reports inconsistent feature settings and contains feature errors
For a configured feature, each problem its `check` returns SHALL give one `warn` line naming the feature. When a feature function raises or returns a value of the wrong type, the check SHALL give one `warn` line naming that feature and SHALL still evaluate the other features.

#### Scenario: Propose step without ranking
- **WHEN** `[repos.app.pipeline] steps` lists `propose` and no role of kind `rank` is configured
- **THEN** a `warn` line names `change-pipeline`, the repo `app` and the missing rank role

#### Scenario: Raising plugin feature
- **WHEN** a registered feature's `configured` raises `KeyError`
- **THEN** one `warn` line names that feature and `KeyError`, the lines of the other features still appear, and no line of `config-coverage` shows `fail`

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

### Requirement: Doctor checks that bd supports issue metadata
`orch doctor` SHALL report `fail` with the hint `install bd 1.3.1 or later` when `bd create --help` does not list `--metadata` or `bd update --help` does not list `--set-metadata` or `--unset-metadata`, naming the missing flag and stating that orch cannot set gate commands. Without these flags orch SHALL still run and log once per database `bd has no issue metadata; orch cannot set gate commands`; it SHALL NOT write description lines as a gate command fallback.

#### Scenario: Old bd
- **WHEN** the `bd` on `PATH` has no `--set-metadata` flag
- **THEN** the `bd` line shows `fail` with `bd lacks --set-metadata` and `orch cannot set gate commands`, and a ticket whose description holds a `TEST:` line has no gate command from it

#### Scenario: Current bd
- **WHEN** `bd create --help` lists `--metadata` and `bd update --help` lists `--set-metadata` and `--unset-metadata`
- **THEN** the `bd` line shows `ok`

### Requirement: Doctor checks that bd supports metadata and claims
`orch doctor` SHALL report `fail` with the hint `install bd 1.3.1 or later` when `bd update --help` does not list `--set-metadata` or `--claim`, naming the missing flag. Without these flags orch SHALL still run, log once per database that shared state stays local, and keep the behaviour it had before shared state.

#### Scenario: Old bd
- **WHEN** the `bd` on `PATH` has no `--set-metadata` flag
- **THEN** the `bd` line shows `fail` with `bd lacks --set-metadata`, and `orch run --once` still dispatches with `state.json` only

#### Scenario: Current bd
- **WHEN** `bd update --help` lists both flags
- **THEN** the `bd` line shows `ok`

### Requirement: Doctor checks the configuration layers
The host check `config-layers` SHALL report one line per scope with its source and state. It SHALL report `fail` for an ignored repo file or an unresolved team pin, naming the reason. It SHALL report `warn` for an unknown top-level table in `machine.toml` and for `[schedule]`, `[profiles]` or `[host]` in `orch.toml`, and `ok` otherwise.

#### Scenario: Ignored repo file
- **WHEN** `app`'s repo file sets a key the repo scope may not set
- **THEN** the `config-layers` line of `app`'s repo scope shows `fail` naming the key, and `orch doctor` exits 1

#### Scenario: Schedule in orch.toml
- **WHEN** `orch.toml` holds a `[schedule]` table
- **THEN** a `config-layers` line shows `warn` saying `[schedule]` belongs in `machine.toml`

#### Scenario: All layers fine
- **WHEN** the user file is absent and `orch.toml` and `machine.toml` load without stray tables
- **THEN** `config-layers` shows `ok` lines and the user scope as `absent`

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
