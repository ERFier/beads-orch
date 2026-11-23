# Configuration reference

This reference lists the keys in the bundled configuration templates; see
[Extending orch](../extending.md) for the rest of the configuration contract. The "Scopes" column
shows where each key may be set; it is generated from the key catalog (`confkeys.KEYS`, ADR-0086),
and `-` would mark a key the catalog does not declare. [Scopes and layers](#scopes-and-layers)
explains the columns' meaning.
The Guide column links to the feature's short guide page.

## Scopes and layers

orch merges its configuration from seven scopes, in this order; a later scope wins
([ADR-0086](../adr/0086-layered-config.md)):

| # | Scope | Source | Named by |
|---|-------|--------|----------|
| 0 | orch | the defaults of the key catalog | the package |
| 1 | team | the team file (below) | `[team]` in `orch.toml` |
| 2 | user | `$ORCH_USER_CONFIG` if set and non-empty, else `%APPDATA%\orch\user.toml` on Windows, else `orch/user.toml` below `$XDG_CONFIG_HOME` or `~/.config` | discovery |
| 3 | machine | `machine.toml`, found as before (`ORCH_MACHINE_CONFIG`, `%APPDATA%`, `XDG_CONFIG_HOME`) | discovery |
| 4 | workspace | `orch.toml` | `--config` or discovery |
| 5 | repo | the repo file (below) | `[repos.X] repo_config` |
| 6 | component | the repo's gate rules; each rule's `paths` is the component | the gate rules |

A missing user or machine file is an empty layer. A user file that exists but cannot be read or
parsed fails the load, as `machine.toml` does.

### The merge rule

- **Tables add.** They merge key by key, recursively (`[roles.*]`, `[tools.*]`, `[notify.events]`,
  `[repos.X]`).
- **Leaves replace.** A scalar, an array or an array of tables set in a later scope replaces the
  earlier value as a whole. Arrays never concatenate; `gate_rules` is one such array.
- **`[layer] unset = ["<key>", ...]`** removes the values of earlier scopes before the layer's own
  values apply, so the catalog default applies again. In a repo file a key is relative to the repo
  (`"gate_rules"` means `repos.X.gate_rules`).
- **`[layer] lock = ["<key>", ...]`** lists keys the scope itself may set. A later scope that sets or
  unsets a locked key, or a key below it, is an error naming both files and lines. Locking a key
  the scope may not set is an error too.

`[layer]` is reserved in every layer file, has only `unset` and `lock`, and never reaches the
configuration. Each listed key must be declared in the catalog or be a table prefix of declared keys
such as `notify.events`.

### Trust classes

Each key has a trust class, which decides the scopes that may set it. A key set in a scope the class
does not allow fails the load: `<file>:<line>: <key> may not be set in the <scope> scope (allowed: ...)`.
In the user, team and repo files an undeclared key fails the same way (`unknown key`); in `orch.toml`
unknown keys behave as before.

| Class | Allowed scopes | Examples |
|-------|----------------|----------|
| `secret` | user, machine, workspace | `notify.ntfy_url`, `notify.ntfy_token`, `secrets.keyring_service` |
| `exec` | machine, workspace | `tools.*.cmd`, `tools.*.args`, `general.gate_shell`, `repos.*.gate_backends` |
| `gate` | workspace, repo (component through gate rules) | `repos.*.test_command`, `gate_setup`, `gate_rules`, `test_budget`, `gate_rerun` |
| `policy` | workspace | `repos.*.approval`, `path`, `base`, `level`, `repo_config`, `[workspace]`, `[plugins]`, `[team]`, `roles.*.tools` |
| `machine` | machine | `host.*`, `schedule.*`, `profiles.*` |
| `personal` | team, user, machine, workspace | `notify.channels`, `notify.events` |
| `shared` | team, workspace (and repo for keys below `repos.*`) | `roles.*.description`, `roles.*.notes`, `candidates.*`, other `general.*` keys |

A key whose value becomes a program, an argument list, a plugin file, a branch move, an approval, a
path outside the layer's root or a secret is never set by a team or repo scope. Gate commands are the
one exception, and only for the repo scope: the repo file is reviewed, because orch reads it only
from the repo's base branch. Every key `orch.toml` accepts keeps `workspace` among its scopes.

### The repo file

`[repos.X] repo_config` names a relative path inside the repo, such as `".orch/repo.toml"` (no `..`
segment, at most 200 characters). orch reads it with `git show <base>:<path>` from the tip of the
repo's base branch, never from a worktree, so an agent's edit has no effect until a human-approved
merge lands it. Its top-level keys are the repo's keys (`test_command`, `[[gate_rules]]`, `notes`);
it may hold `[layer]`. Keys outside the repo are errors.

A repo file that is missing on the base branch, does not parse, sets a key the repo scope may not set
or breaks a lock is **ignored as a whole**: orch logs `<db>: repo config ignored: <reason>` once per
base tip, `orch doctor` (`config-layers`) reports `fail`, and the repo runs with its workspace values.
orch does not discover `.orch/repo.toml` by itself; doctor points out one that nobody reads.

### The team file

`[team]` in `orch.toml` has one of two forms. orch never fetches anything.

- **git:** `path` (a directory relative to `orch.toml`, holding a git checkout), `rev` (a full 40- or
  64-hex commit id; a branch or tag name is rejected) and `file` (default `orch-team.toml`). orch
  reads `git -C <path> show <rev>:<file>`.
- **package:** `package` (a distribution name) and `version`, which must equal the installed
  version. The file is the one entry of the distribution's files named `file` (default
  `orch-team.toml`). The package is never imported, so no team code runs.

A missing commit, another installed version, no or several matching files, or a parse error fails
the load (exit 2). A team file may set only `shared` and `personal` keys, plus `[layer]`.

### The user file

`user.toml` (`ORCH_USER_CONFIG`, see the table above) holds a person's settings for every workspace
they run: `personal` keys such as `notify.channels` and `notify.events`, and `secret` keys. It cannot
set `exec` or `policy` keys, because one file would then change workspaces that never asked for it.

### Inspecting the result

`orch config show` prints each effective key with the scope, file and line that set it, and what it
overrides or is locked by. See the [CLI reference](cli.md#orch-config-show).

### Rollback

An older orch ignores `[team]`, `repo_config` and `[layer]` in `orch.toml`, does not read
`user.toml` or the repo file, and ignores machine keys other than schedule, profiles and host.
Settings moved there are then lost until the operator copies them back into `orch.toml`.

## Per-repo tables

### `[repos.<db>.architecture_review]`

The periodic architecture review of one repo ([ADR-0164](../adr/0164-architecture-review.md); guide:
[Architecture review](../guide/how/architecture-review.md)). It is off unless `every` or `on` is set.
A wrong value fails the config load and names the repo and the key.

| Key | Default | Meaning |
| --- | --- | --- |
| `every` | unset | Integer of 1 or more: review after this many merged units. Unset: no count trigger. |
| `on` | `[]` | List of `"release"` and `"debt"`: events that start a review. |
| `role` | `"arch"` | Role that does the review; it must be of kind `work` when the review is on. |
| `target` | `"docs/architecture-target.md"` | Repo-relative path of the target document; no `..` segment. |
| `approval` | `"human"` | `"human"` or `"repo"`: who approves the review result. |

### `repos.<db>.gate_target_s`, `gate_target_window`, `gate_trend_pct` and `gate_debt_role`

The gate-debt detector of one repo ([ADR-0028](../adr/0028-gate-scope-and-test-debt.md), amended by
[ADR-0176](../adr/0176-gate-debt-trend.md); guide: [Gate debt](../guide/how/gate-debt.md)). It is
off unless `gate_target_s` is set. A wrong value fails the config load and names the repo and the
key. `gate_trend_pct` has no effect without `gate_target_s`; `orch doctor` warns about that.

| Key | Default | Meaning |
| --- | --- | --- |
| `gate_target_s` | unset | Integer of 1 or more: the target median in seconds of the full merge gate. Unset: the check is off. |
| `gate_target_window` | `10` | Integer of 1 or more: passing full merge gates per median. |
| `gate_trend_pct` | unset | Integer from 1 to 1000: files the candidate while the median is at most the target when it rises by more than this percentage over the window before it. Unset: the trend is off. |
| `gate_debt_role` | `"test"` | Ignored since the debt framework (ADR-0166); `orch doctor` warns when it is set. |

### `[[repos.<db>.gate_rules]]`

The gate rules of one repo choose the gate command by the paths a gate's diff changes ([ADR-0061](../adr/0061-path-gates.md); full syntax in [Gate rules](../extending.md#gate-rules-reposdbgate_rules-adr-0061)). Each rule has `name`, `paths`, `command` and the optional `stages`. The optional `light` key (boolean, default `false`) declares that the rule runs no test suite, such as a linter or a docs build. It lowers the admission need of a gate the rule chooses; it does not change the command that runs. Set `light = true` only on a rule that runs no test suite.

A rule gate is admitted in one of three ways, in this order:

1. **Own history.** When the gate's key (all selected rule names and the complete command) has past runs, their estimate is used and nothing else is. The gate takes no `max_gates` slot when that estimate is below 1 core and below 512 MB.
2. **Declared light.** With no history and every selected rule declaring `light = true`, the gate is admitted at 256 MB and 0.5 core and takes no `max_gates` slot.
3. **Full-gate fallback.** Otherwise the gate is admitted on the full-gate estimate and takes a `max_gates` slot.

The gate CPU share and the memory checks apply in all three cases. Full gates never borrow estimates from rule-chosen runs. Admission is described in [Admission of rule gates](../extending.md#admission-of-rule-gates).

### `repos.<db>.size_budget` and `repos.<db>.size_debt_target`

The size-debt detector of one repo ([ADR-0169](../adr/0169-size-debt.md), REQ-730). It is off unless
`size_budget` is set. A wrong value fails the config load and names the repo and the key.

| Key | Default | Meaning |
| --- | --- | --- |
| `size_budget` | unset | Repo-relative path of the size-budget file; no `..` segment, not absolute, no backslash. Unset: the detector is off. |
| `size_debt_target` | `0` | Integer of 0 or more: excess lines over the size limits that the detector tolerates before it files a ticket. |

### `repos.<db>.standalone_test_command` and `repos.<db>.base_gate_every`

The standalone gate scope and the base gate of one repo ([ADR-0175](../adr/0175-gate-selection.md),
REQ-748, REQ-749). Both are off unless `standalone_test_command` is set. A wrong value fails the
config load and names the repo and the key.

| Key | Default | Meaning |
| --- | --- | --- |
| `standalone_test_command` | unset | Non-empty string: the gate command of a ticket merge into the base (scope `standalone`). Unset: those merges run `test_command`. |
| `base_gate_every` | `10` | Integer of 1 or more: the standalone merges after which orch runs `test_command` on the base tip (the base gate). Read only with `standalone_test_command`. |

### `repos.<db>.path_registry` and `repos.<db>.path_debt_target`

The path-debt detector of one repo ([ADR-0173](../adr/0173-path-debt.md), REQ-742). It is off
unless `path_registry` is set. A wrong value fails the config load and names the repo and the key.

| Key | Default | Meaning |
| --- | --- | --- |
| `path_registry` | unset | Repo-relative path of the path registry; no `..` segment, not absolute, no drive letter, no backslash. Unset: the detector is off. |
| `path_debt_target` | `0` | Integer of 0 or more: second paths that the detector tolerates before it files a ticket. |

### `repos.<db>.boundary_budget` and `repos.<db>.boundary_debt_target`

The boundary-debt detector of one repo ([ADR-0170](../adr/0170-boundary-debt.md), REQ-736; guide:
[Boundary debt](../guide/how/boundary-debt.md)). It is off unless `boundary_budget` is set. When it
is on, it counts the private cross-module names at the base tip and files one candidate when the
count is above `boundary_debt_target`; a new candidate is filed only after the count has grown past
the value recorded at the last filing. A wrong value fails the config load and names the repo and
the key.

| Key | Default | Meaning |
| --- | --- | --- |
| `boundary_budget` | unset | Repo-relative path of the boundary-budget file; no `..` segment, not absolute, no backslash. Unset: the detector is off. |
| `boundary_debt_target` | `0` | Integer of 0 or more: private cross-module names that the detector tolerates before it files a candidate. Read only with `boundary_budget`. |

## Template keys

```{include} generated/configuration.md
```
