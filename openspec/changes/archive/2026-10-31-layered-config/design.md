# Design

## Context

orch reads its configuration from these places today:

- **`orch.toml`.** `config.find_config`, `Config.load` and its `_check_*` functions read it. `Config.reload_if_changed` reloads it by mtime, and a failed reload keeps the previous config.
- **`machine.toml`** (ADR-0045). `schedule.settings_path` finds it and `schedule.load` reads it. orch reloads it by its own version check, reads only `[host]`, `[schedule]` and `[profiles]`, and ignores other top-level tables.
- **Secret references** (ADR-0035). `secrets.check_tables` checks them and `secrets.resolve` resolves them from the environment, then from the keyring.
- **Bundled defaults:**
  - constants in `config.py`, such as `DEFAULT_GATE_SHELL` and `CANDIDATES_DEFAULTS`;
  - `.get(..., default)` calls across modules;
  - the bundled prompts, which a `prompts_dir` copy overrides.

Gate rules (`[[repos.X.gate_rules]]`) choose gate commands by changed paths (acceptance-gate). The feature registry (`hooks.Feature`) lists opt-in keys for doctor's `config-coverage`. `orch prompts show` already prints a prompt with the source of each part.

## Goals / Non-Goals

Goals:
- one scope order, one merge rule and one declaration per key, from which the checks and the trust model follow;
- a repo file and a team file without new trust in the network or in unreviewed text;
- one command that shows the effective value of every key and where it came from;
- every existing file keeps its meaning.

Non-goals:
- prompts per scope (`beads-orch-yvya`);
- per-path keys beyond gate rules;
- a system-wide machine file;
- editing configuration through orch;
- the external UI.

## Decisions

### Decision 1: Seven scopes in a fixed order, each with one source

| # | Scope | Source | Named by |
|---|-------|--------|----------|
| 0 | orch | defaults of the key catalog (Decision 3) | the package |
| 1 | team | the team file (Decision 6) | `[team]` in `orch.toml` |
| 2 | user | `$ORCH_USER_CONFIG` if set and non-empty, else `%APPDATA%\orch\user.toml` on Windows, else `orch/user.toml` below `$XDG_CONFIG_HOME` or `~/.config` | discovery |
| 3 | machine | `machine.toml`, discovered exactly as in ADR-0045 | discovery |
| 4 | workspace | `orch.toml`, found as today | `--config` / discovery |
| 5 | repo | the repo file (Decision 5) | `[repos.X] repo_config` |
| 6 | component | the repo's gate rules; each rule's `paths` is the component | the repo's gate rules |

A later scope wins. The team scope is named by the workspace but ranks below user and machine. This lets a user or machine adjust a team default without editing the team file. A team can still prevent that with a lock (Decision 2).

orch reads a missing user or machine file as an empty layer, as for `machine.toml` today. A user file that exists but cannot be read or parsed fails the load, like `machine.toml`.

The component scope reuses gate rules: they are already orch's per-path configuration, and their selection rule (every changed path covered) stays unchanged. A rule may come from the workspace (`[[repos.X.gate_rules]]`) or from the repo file (`[[gate_rules]]`). The whole `gate_rules` array follows the merge rule of Decision 2.

Rejected alternatives:
- A precedence where the workspace beats the repo file. The candidate fixes the order, and a workspace that wants the last word locks the key (Decision 2).
- A general `[components."<path>"]` table now. No consumer other than the gate reads per-path settings, and a key with no reader would be dead configuration. It is filed as a follow-up candidate.

### Decision 2: One merge rule: add, replace, unset, lock

orch merges the layers in scope order:

- **Add.** Tables merge key by key, recursively. This applies to `[roles.*]`, `[tools.*]`, `[notify.events]`, `[repos.X]` and so on.
- **Replace.** A scalar, an array or an array of tables set in a later scope replaces the earlier value as a whole. Arrays never concatenate, because concatenation would make removing an entry impossible.
- **Remove.** A layer file may hold `[layer] unset = ["<key>", ...]`. The listed keys lose the values of earlier scopes before the layer's own values apply, so the catalog default (if any) applies again. In a repo file, a key is relative to the repo (`"gate_rules"` means `repos.X.gate_rules`).
- **Lock.** A layer file may hold `[layer] lock = ["<key>", ...]`, listing keys that the scope itself may set (Decision 3). A later scope that sets or unsets a locked key, or a key below it, is an error. The message names the key, the locking file and line, and the setting file and line. Locking a key the scope may not set is an error too.

`[layer]` is reserved in every layer file and never reaches `Config`. It has only `unset` and `lock`, both arrays of dotted keys. Each key must be declared in the catalog, or must be a table prefix of declared keys such as `notify.events`.

Rejected alternatives:
- A per-key merge strategy (append for some arrays). The candidate asks for one rule.
- Using a sentinel value such as `"__unset__"` for removal, because it would be a valid string for many keys.

### Decision 3: The key catalog `confkeys.py`

`confkeys.KEYS` declares every key orch reads from a layer file. A declaration has these fields:

- `path`: dotted, with `*` for a name segment, such as `repos.*.test_command` or `roles.*.tools`;
- `cls`: the trust class (Decision 4);
- `scopes`: the allowed scopes, derived from the class unless the declaration narrows them;
- `default`: the value, or the marker "no default";
- `secret`: true for `secrets.SECRET_KEYS`;
- `help`: one line;
- `since`: the version that added it.

Loading a layer walks its keys. A key whose declaration does not allow the layer's scope fails the load with:

`<file>:<line>: <key> may not be set in the <scope> scope (allowed: <scopes>)`

In the user, team and repo files, a key the catalog does not know fails the load the same way, with `unknown key`. In `orch.toml`, unknown keys behave as today (Decision 8). In `machine.toml`, unknown top-level tables stay ignored and get a doctor `warn`.

The catalog replaces neither the existing value checks (`_check_gate_rules`, `secrets.check_tables`, `schedule.load` and so on) nor their messages. They run on the merged data, so a value is checked once, whichever scope set it. The catalog decides only where a key may be set, its default and its help. A guard test keeps the catalog complete: every key in the bundled templates, every key `config.py`, `schedule.py` and `secrets.py` read, and every registered feature key must be declared.

The generated configuration reference (`docs/_ext/orch_reference.py`) gains a "scopes" column from the catalog.

Rejected alternatives:
- Deriving the scopes from the existing check functions. They do not know scopes.
- A schema file (JSON Schema, TOML). It would need a validator dependency or a second interpreter of it (ADR-0004).

### Decision 4: Trust classes decide where a key may be set

| Class | Allowed scopes | Keys (examples; the catalog is complete) |
|-------|----------------|------------------------------------------|
| `secret` | user, machine, workspace | `notify.ntfy_url`, `notify.ntfy_token` (value or reference), `secrets.keyring_service` |
| `exec` | machine, workspace | `tools.*.cmd`, `tools.*.args`, `general.gate_shell`, `repos.*.gate_backends`, `repos.*.gate_backend_options` |
| `gate` | workspace, repo (component through gate rules) | `repos.*.test_command`, `attempt_test_command`, `integration_test_command`, `gate_setup`, `gate_rules`, `test_budget`, `gate_rerun` |
| `policy` | workspace | `repos.*.approval`, `path`, `base`, `level`, `repo_config`, `integration_branches`, `pipeline`, `[workspace]`, `[plugins]`, `[team]`, `general.branch_prefixes`, `roles.*.tools`, `roles.*.kind` |
| `machine` | machine | `host.*`, `schedule.*`, `profiles.*` |
| `personal` | team, user, machine, workspace | `notify.channels`, `notify.events` (no secret; a team may give defaults) |
| `shared` | team, workspace (and repo for keys below `repos.*`) | `roles.*.description`, `roles.*.notes`, `repos.*.notes`, `repos.*.role_notes_dir`, `candidates.*`, other `general.*` keys |

The rules behind the table:

1. A key whose value becomes a program, an argument list, a plugin file, a branch move, an approval, a path outside the layer's own root, or a secret is never set by a team or repo scope.
2. Gate commands are the one exception, and only for the repo scope. A repo's gate already runs the repo's own test code, and the repo file is reviewed: it is read only from the base branch, which moves only through approved merges (Decision 5).
3. Machine resources are machine-only, because they describe the host.
4. Every key `orch.toml` accepts today keeps `workspace` among its scopes (Decision 8).

orch does not list the `user` scope for `exec` or `policy` keys. A user file applies to every workspace the user runs, and a global tool command or approval rule would silently change workspaces that never asked for it. The machine file, which describes one host's programs, may set tool commands and `gate_shell`.

Where a key's class is unclear when the catalog is written, the task takes the stricter class and records it in the ADR.

Rejected alternatives:
- Letting a team scope set tool commands. A team file is outside the workspace's review, so it would become a path to run programs.
- Allowing `user` for approval rules. One file would then loosen approvals in every workspace.

### Decision 5: The repo file is opted in and read from the base branch

`[repos.X] repo_config` names a relative path inside the repo, such as `".orch/repo.toml"`. The path must be relative, have no `..` segment, and be at most 200 characters. orch reads the file with `git -C <repo> show <base>:<path>` from the repo's base branch tip, never from a worktree or the working tree. An agent's edit to the file therefore has no effect until a human-approved merge lands it on the base branch.

The file's top-level keys are the repo's keys: `test_command`, `[[gate_rules]]`, `notes` and so on. It may also hold `[layer]`. Keys outside `repos.X` (another repo, `[general]`, `[roles]`) are errors.

A repo file that is missing on the base branch, cannot be parsed, sets a key the repo scope may not set, or breaks a lock is **ignored as a whole**. orch logs `<db>: repo config ignored: <reason>` once per base tip, and doctor's `config-layers` reports `fail`. The repo then runs with its workspace values. This is the safe direction, because the workspace is operator-controlled. It also differs from the other scopes on purpose: the repo file reaches the base branch through orch's own merges, and a bad merge must not stop every orch command. Any other layer error fails the load (exit 2) as today.

The feature `repo-config` registers the key in `layers.py`. It `applies` when a repo's base branch holds `.orch/repo.toml` and the repo has no `repo_config`, so doctor points out a repo file nobody reads.

Rejected alternatives:
- Reading the file from the working tree of the repo checkout. The file would not be reviewed, and it would differ between worktrees.
- Discovering `.orch/repo.toml` automatically. A workspace would start running gate commands from a file it never named.

### Decision 6: The team scope is a pinned local source

`[team]` in `orch.toml` has one of two forms:

- **git:** `path` (a directory relative to `orch.toml`, holding a git checkout), `rev` (a full 40- or 64-hex commit id) and `file` (a relative path, default `orch-team.toml`). orch reads `git -C <path> show <rev>:<file>`. A branch or tag name is rejected, because only a commit id pins the content.
- **package:** `package` (a distribution name) and `version`. orch finds the distribution with `importlib.metadata.distribution(package)`. Its `version` must equal the pin. The file is the one entry of `dist.files` whose name is `file` (default `orch-team.toml`), read through `locate_file`. The package is never imported, so no team code runs.

orch never fetches. A missing commit, another installed version, no or several matching files, or a parse error fails the load with exit 2 and a message naming the form and the pin. A team file may set only `shared` and `personal` keys (Decision 4) plus `[layer]`.

The feature `team-config` registers `team` in `layers.py`. It `applies` only when `[team]` exists, so it never warns a workspace without a team.

Rejected alternatives:
- A URL source fetched by orch. It is outward-facing and unpinned, and the candidate forbids it.
- Importing a team module (as plugins do). A team file must not run code.

### Decision 7: Provenance and the line locator

The merge keeps, for every leaf (a scalar, an array, or an array of tables as a whole), the scope, the source and the line that set it. It also keeps the list of earlier settings it replaced (scope, source, line, value) and the lock that holds it, if any.

`tomllib` reports no positions, so `layers.locate(text)` scans the TOML text. It tracks the current table from `[table]` and `[[array]]` headers, records the line of each `key = ` or `dotted.key = ` assignment, and skips the content of multi-line strings and arrays. A key set inside an inline table gets the line of the enclosing assignment. A key the scan cannot place gets no line, shown as `?`; it never fails the load.

Sources are named:
- by their path for files;
- as `<path>@<rev12>:<file>` for a git team source;
- as `<package>==<version>:<file>` for a package team source;
- as `<db>@<base>:<path>` for a repo file.

Rejected alternative: a TOML parser with positions. It would be a new dependency (ADR-0004).

### Decision 8: Existing files keep their meaning

Each existing file keeps its meaning:

- **`orch.toml`.** Every key it accepts today keeps `workspace` among its scopes and its meaning. Unknown keys behave exactly as today. A `[schedule]`, `[profiles]` or `[host]` table stays unread, as office-hours requires, and now gets a doctor `warn`. `[repos.X]` sections are the workspace's values for repo X.
- **`machine.toml`.** It is found as today, and `schedule.py` keeps owning `[host]`, `[schedule]` and `[profiles]` and their checks. Keys of other tables that the catalog allows at machine scope are now read. This is the changed behaviour of the `changed` fragment.
- **Secrets.** They resolve as before (ADR-0035). `secrets.env` stays a shell convention that orch does not read.
- **Prompts.** `prompts_dir` and the bundled prompts are unchanged. Per-scope prompts are `beads-orch-yvya`.

`Config` keeps its attributes. `Config.raw` becomes the merged data of the team, user, machine, workspace and repo layers, and `Config.path` stays the `orch.toml` path. Catalog defaults are **not** written into `Config.raw`. The code keeps reading its defaults where it does today, and the defaults appear only as the orch scope in provenance and `orch config show`. Otherwise `has_key(cfg.raw, …)` in `config-coverage` would see every defaulted key as set. Without user, team, machine keys or repo files, `Config.raw` therefore equals the parsed `orch.toml` without `[layer]`. All existing `_check_*` functions run on the merged data, so their messages stay. A new attribute `Config.layers` holds the layer list and the provenance for `orch config show` and doctor.

Rejected alternative: moving every key into a new file format. Every workspace would need a migration, and the candidate asks that today's files stay valid.

### Decision 9: All layers reload together

`layers.fingerprint()` covers:
- the `(path, mtime_ns, size)` of `orch.toml`, the user file and the machine file;
- the pinned team source (its pin is part of `orch.toml`, so only `orch.toml` matters, plus the team file's mtime for the package form);
- for each repo with `repo_config`, the commit id of its base branch tip (`git rev-parse`).

`Config.reload_if_changed` compares fingerprints instead of the `orch.toml` mtime alone and rebuilds all layers when any part changed. If any layer fails, it logs `config reload failed: <source>: <reason>` and keeps the previous configuration of every layer. An ignored repo file is not a failure (Decision 5). Plugins are still not reloaded. `schedule.reload_if_changed` reads the machine layer of the current config, so a machine file change reaches both through one check.

Rejected alternative: per-file reloads as today. A key that moved between scopes would see a mix of old and new layers.

### Decision 10: `orch config show`

`orch config show [--repo R] [--role X] [--path P] [--ticket T] [--key K] [--diff] [--json]` loads the layers as the run does. It prints one line per effective key in catalog order:

```
repos.app.test_command = "make test"   repo app@develop:.orch/repo.toml:3   overrides workspace orch.toml:71
general.gate_shell = ["bash", "-lc"]   orch default                         locked by team acme==1.4.0:orch-team.toml:2
notify.ntfy_token = <secret env ORCH_SECRET_NTFY_TOKEN, resolves>   user ~/.config/orch/user.toml:4
```

It ends with one line per scope, giving its source and whether it was `loaded`, `absent` or `ignored: <reason>`.

The selectors:

- **`--repo R`:** keeps only R's keys below `repos.*`. An unknown repo exits 2 and lists the repos. A single-repo workspace defaults to its repo.
- **`--role X`:** keeps only `roles.X.*` below `roles.*`, and only the tools X uses below `tools.*`. An unknown role exits 2 and lists the roles.
- **`--path P`** (needs a repo): adds a component block per gate stage. The block names the gate rules whose globs match P, with their source, and the command a change touching only P would run.
- **`--ticket T`:** takes the repo from T's id, the role from its `role:` label, and the paths from the changed paths of T's branch against its target, if the branch exists. Otherwise it reports that no path is known. A `--repo` or `--role` that differs from the ticket's exits 2, as in `orch prompts show`. Ticket data only selects a configured repo, role or path.
- **`--key K`:** keeps K and the keys below it.
- **`--diff`:** keeps the keys whose effective value differs from the catalog default, including keys without a default that are set.

Secret keys never show a value, theirs or an overridden one. They show `source` (`env <NAME>`, `keyring <service>/<name>` or `plain`) and `resolves` (true or false), computed with `secrets.source` and a resolve whose result is dropped. Text output masks control characters as `orch prompts show` does.

`--json` prints:

```
{"v": 1, "selection": {"repo", "role", "path", "ticket", "paths"},
 "scopes": [{"scope", "source", "state", "reason"}],
 "keys": [{"key", "value", "secret", "scope", "source", "line", "default", "allowed", "overrides", "locked_by"}],
 "components": [...]}
```

The text output is rendered from the same records, so both carry the same data. The command writes nothing (no `state.json`, Beads, git, snapshot or hook), takes no lock and runs beside `orch run`. `--ticket` uses read-only `bd show` only. Every value argument declares its completion (cli-help).

Rejected alternatives:
- Folding this into `orch doctor`. Doctor reports problems; this shows values.
- Printing secret values behind a flag. It would put values in terminals and logs, against ADR-0035.

### Decision 11: Security model and invariants

The threat model gains three trust rows:

- **The repo file.** It is untrusted until merged; it is read only from the base branch and limited to `gate` and `shared` keys. Its gate commands run through `gate_shell` like the workspace's.
- **The team file.** It is operator-chosen, pinned and read without running code, and limited to `shared`, `personal` and `[layer]` keys.
- **The user file.** It is operator-owned, and cannot set `exec` or `policy` keys.

The security model in docs/architecture.md states that a repo file's gate commands are configuration from the repo's reviewed base branch, not ticket text. The single exception for ticket text (the gate command of a ticket) is unchanged.

Invariants:
- No push, tag or branch move is added.
- Merges still go only through `merge_into`.
- orch runs only `git show` and `git rev-parse` on the team checkout and the repos, never `git fetch`, and never `git merge` in a checkout it does not own (ADR-0019).
- Hooks never stopping the loop is untouched.
- An ignored repo file never stops the loop.
- No subprocess uses a shell. The team `path`, `rev` and `file` and the repo `repo_config` reach git as single argument-list elements after their format checks.

## Risks / Trade-offs

- **Repo gate commands.** A merged repo file can change a repo's gate command without an `orch.toml` edit. Mitigations: the opt-in `repo_config`, the human approval of the merge, doctor's and `orch config show`'s provenance, and a workspace `lock` on gate keys for workspaces that want the last word.
- **Line locator gaps.** Exotic TOML (keys in inline tables, quoted dotted keys spanning tables) may get line `?`. Provenance still names the scope and file.
- **More git calls on reload.** One `git rev-parse` per repo with `repo_config` per reload check. No saving is claimed, and no measurement is needed for a cost this small. The Workflow follow-up checks that the loop pass log shows no repeated reloads.
- **Catalog drift.** A new key added without a declaration would be rejected in the new files. The guard test (Decision 3) fails before the merge.

## Migration Plan

No migration is needed. Existing workspaces load unchanged. A user may move personal keys (`notify.channels`, secret references) from `orch.toml` to `user.toml`, and a repo may add `.orch/repo.toml` with its workspace opting in. Neither is required.

Rollback: an older orch ignores `[team]`, `repo_config` and `[layer]` in `orch.toml`, does not read `user.toml` or the repo file, and ignores machine keys other than schedule, profiles and host. Settings moved there are then lost until the operator copies them back into `orch.toml`, which docs/reference/configuration.md says.

## Open Questions

None.
