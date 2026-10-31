# config-show Specification

## Purpose
TBD - created by archiving change layered-config. Update Purpose after archive.

## Requirements

### Requirement: orch config show prints each effective key with its provenance
`orch config show` SHALL print one line per effective key in catalog order, with its value, the scope, source and line that set it (`orch default` for catalog defaults), the earlier settings it overrode and the lock that holds it. It SHALL end with one line per scope giving its source and `loaded`, `absent` or `ignored: <reason>`. Control characters SHALL be masked.

#### Scenario: Repo value over a workspace value
- **WHEN** `orch.toml` line 71 sets `repos.app.test_command = "make test"` and line 3 of `app`'s repo file sets `test_command = "make check"`
- **THEN** the line of `repos.app.test_command` shows `"make check"`, scope `repo`, the source `app@<base>:.orch/repo.toml:3` and `overrides workspace orch.toml:71`

#### Scenario: Locked key
- **WHEN** the team file locks `notify.events` and sets `notify.events.merged.enabled = false`
- **THEN** the line of `notify.events.merged.enabled` names the team source and its line after `locked by`

#### Scenario: Ignored repo file
- **WHEN** `app`'s repo file is ignored because it sets `general.gate_shell`
- **THEN** the scope lines show the repo scope of `app` as `ignored:` naming `general.gate_shell`, and no key line names that file

### Requirement: Selectors show what a run would get
`--repo R` SHALL keep only R below `repos.*`; `--role X` only X below `roles.*` and X's tools below `tools.*`; `--key K` only K and keys below it; `--diff` only keys whose value differs from the catalog default. `--path P` SHALL add, per gate stage, the gate rules matching P and the command a change of only P runs. `--ticket T` SHALL take the repo from T's id, the role from its `role:` label and the paths from T's branch. Unknown names SHALL exit 2.

#### Scenario: Ticket selection
- **WHEN** ticket `app-12` has `role:worker` and its branch changed `docs/a.md`, and a gate rule `docs` covers `docs/**` for stage `attempt`
- **THEN** `orch config show --ticket app-12` shows only `app` below `repos.*`, only `worker` below `roles.*`, and a component block naming rule `docs` and its command for `attempt`

#### Scenario: Conflicting selector
- **WHEN** ticket `app-12` has `role:worker` and `orch config show --ticket app-12 --role review` runs
- **THEN** it exits 2 naming `worker` and `review`

#### Scenario: Unknown repo
- **WHEN** `orch config show --repo nope` runs and no repo `nope` is configured
- **THEN** it exits 2 and lists the configured repos

#### Scenario: Only differences
- **WHEN** `orch.toml` sets `general.gate_shell = ["bash", "-lc"]`, equal to the default, and `general.max_attempts = 5`
- **THEN** `orch config show --diff` shows `general.max_attempts` and not `general.gate_shell`

#### Scenario: Hostile role label
- **WHEN** ticket `app-14` has the label `role:$(touch x)`
- **THEN** `orch config show --ticket app-14` exits 2 saying no such role is configured, and no file `x` is created

### Requirement: Secret keys show only their source
For a secret key, `orch config show` SHALL show the source (`env <NAME>`, `keyring <service>/<name>` or `plain`) and whether it resolves, and never the value of the effective or of any overridden setting, in text and JSON.

#### Scenario: Environment reference
- **WHEN** the user file sets `notify.ntfy_token = { env = "ORCH_SECRET_NTFY" }` and `ORCH_SECRET_NTFY=tk_123` is set
- **THEN** the line shows `env ORCH_SECRET_NTFY` and `resolves`, and neither the text nor the `--json` output contains `tk_123`

#### Scenario: Plain value overridden
- **WHEN** `orch.toml` sets `notify.ntfy_token = "old_456"` and the user file sets a reference
- **THEN** the overrides of the key name `orch.toml` and its line, and the output does not contain `old_456`

### Requirement: Text and JSON carry the same data, read-only
`--json` SHALL print one object with `v` 1, `selection`, `scopes`, `keys` and `components`, from the same records as the text output. `orch config show` SHALL write nothing to `state.json`, Beads, git or a snapshot, take no lock, emit no hook or notification, and run beside `orch run`.

#### Scenario: Same data
- **WHEN** `orch config show` and `orch config show --json` run on the same configuration
- **THEN** each text key line matches one `keys` entry with the same key, value, scope, source, line and overrides

#### Scenario: Beside the dispatcher
- **WHEN** `orch config show --ticket app-12` runs while `orch run` holds `orch.lock`
- **THEN** it exits 0, and `state.json`, the Beads database and the repo's refs are unchanged afterwards
