# ADR-0086: Layered configuration: seven scopes, one merge rule, a key catalog with trust classes, and `orch config show`

Status: Accepted · Date: 2026-10-31 · Candidate `beads-orch-h2y9` · Spec `openspec/changes/layered-config` · Builds on [ADR-0045](0045-office-hours.md) (`machine.toml`), [ADR-0035](0035-secrets.md) (secrets), [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency), [ADR-0011](0011-gate-setup-and-gate-shell.md) (`gate_setup`, `gate_shell`), [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (merges outside the checkout) and [ADR-0063](0063-prompt-show.md) (`orch prompts show`); ADR-0044 Decision 5 (functional rules go to OpenSpec specs)

## Context

On 2026-10-27 the user and the supervisor listed where orch's configuration lives (`beads-orch-h2y9`). They found four problems.

- **Five scopes, five mechanisms.** Each place below has its own format, discovery, checks and reload rule:
  - package defaults, spread over `config.py` and the 20 bundled prompts;
  - `orch.toml` of the system repo (`config.Config.load`, reloaded by mtime);
  - `machine.toml` ([ADR-0045](0045-office-hours.md), `schedule.load`, found through `ORCH_MACHINE_CONFIG`, `%APPDATA%` or `XDG_CONFIG_HOME`). It holds only `[host]`, `[schedule]` and `[profiles]` and silently ignores every other table;
  - secrets from the environment or the keyring ([ADR-0035](0035-secrets.md), `secrets.py`).
- **No team, user, repo or component file.** There is no team or org scope. The user scope is only `secrets.env`, a convention of docs/development.md that orch never reads. A repo cannot ship its own settings: its gate commands live in `[repos.X]` of the workspace's `orch.toml`. Gate rules (`[[repos.X.gate_rules]]`) are the only per-path setting.
- **Nobody can see the effective value.** No command shows which file set a key or what it overrode. `orch prompts show` ([ADR-0063](0063-prompt-show.md)) does this for prompts only. Doctor's `config-coverage` only reports features the config lacks.
- **The trust of a key is decided per module.** For example, `secrets.check_tables` checks secret references, `_check_tool_keys` checks tool commands, and `schedule.py` refuses a schedule in `orch.toml`. No single place says which file may set an approval rule, a tool command or a secret. The candidate asks to decide that once, in the threat model.

**No saving is claimed.** The change adds work. Each reload check runs one `git rev-parse` per repo with a repo file, and at most one per team source. Each load runs one `git show` per such source.

Facts read from `develop` on 2026-10-31 that the implementation relies on:

- `secrets.source(value, key, service)` returns `"literal"` for a plain value and `"not set"` for no value. For a reference it returns the place, such as `env <NAME>`, from `_lookup`. `orch config show` maps `literal` to the documented `plain` (Decision 10).
- `secrets.SECRET_KEYS` is `(("notify", "ntfy_url"), ("notify", "ntfy_token"))` today.
- `secrets.keyring_service` reads the key `[secrets] keyring_service`. Its class is `secret` (Decision 4).

This ADR takes the candidate `beads-orch-h2y9`.

Goals:
- one scope order, one merge rule and one declaration per key, from which the checks and the trust model follow;
- a repo file and a team file that add no trust in the network or in unreviewed text;
- one command that shows the effective value of every key and where it came from;
- every existing file keeps its meaning.

Non-goals:
- prompts per scope (`beads-orch-yvya`);
- per-path keys beyond gate rules;
- a system-wide machine file such as `/etc/orch/machine.toml`;
- fetching team sources from the network;
- editing configuration through orch (`orch config set`);
- the external UI (`beads-orch-izs`).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/layered-config`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/layered-config). The ADDED requirements have the reserved ids REQ-439..REQ-453. Each has class `spec` in the threat model's Requirement index.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-439 | Configuration scopes have one fixed order | layered-config | ADDED |
| REQ-440 | Each scope has one source | layered-config | ADDED |
| REQ-441 | Layers merge by add, replace and unset | layered-config | ADDED |
| REQ-442 | A scope can lock keys for later scopes | layered-config | ADDED |
| REQ-443 | Each key declares the scopes allowed to set it | layered-config | ADDED |
| REQ-444 | Trust classes decide the allowed scopes | layered-config | ADDED |
| REQ-445 | A repo file is read only when named, from the base branch | layered-config | ADDED |
| REQ-446 | The team scope is a pinned local source | layered-config | ADDED |
| REQ-447 | All layers reload together | layered-config | ADDED |
| REQ-448 | Existing configuration files keep their meaning | layered-config | ADDED |
| REQ-449 | orch config show prints each effective key with its provenance | config-show | ADDED |
| REQ-450 | Selectors show what a run would get | config-show | ADDED |
| REQ-451 | Secret keys show only their source | config-show | ADDED |
| REQ-452 | Text and JSON carry the same data, read-only | config-show | ADDED |
| REQ-453 | Doctor checks the configuration layers | workspace-doctor | ADDED |

## Decision

### Decision 1: Seven scopes in a fixed order, each with one source (REQ-439, REQ-440)

| # | Scope | Source | Named by |
|---|-------|--------|----------|
| 0 | orch | defaults of the key catalog (Decision 3) | the package |
| 1 | team | the team file (Decision 6) | `[team]` in `orch.toml` |
| 2 | user | `$ORCH_USER_CONFIG` if set and non-empty, else `%APPDATA%\orch\user.toml` on Windows, else `orch/user.toml` below `$XDG_CONFIG_HOME` or `~/.config` | discovery |
| 3 | machine | `machine.toml`, discovered exactly as in ADR-0045 | discovery |
| 4 | workspace | `orch.toml`, found as today | `--config` / discovery |
| 5 | repo | the repo file (Decision 5) | `[repos.X] repo_config` |
| 6 | component | the repo's gate rules; each rule's `paths` is the component | the repo's gate rules |

A later scope wins. The workspace names the team scope, but the team scope ranks below user and machine. So a user or machine can adjust a team default without editing the team file. A team that wants to prevent this uses a lock (Decision 2).

orch reads a missing user or machine file as an empty layer, as it does for `machine.toml` today. A user file that exists but cannot be read or parsed fails the load, like `machine.toml`.

The component scope reuses gate rules. They are already orch's per-path configuration, and their selection rule (every changed path covered) stays unchanged. A rule may come from the workspace (`[[repos.X.gate_rules]]`) or from the repo file (`[[gate_rules]]`). The whole `gate_rules` array follows the merge rule of Decision 2.

Rejected:

- **The workspace beats the repo file.** The candidate fixes the order. A workspace that wants the last word locks the key (Decision 2).
- **A general `[components."<path>"]` table now.** Only the gate reads per-path settings, and a key that nothing reads would be dead configuration. It is filed as a follow-up candidate.

### Decision 2: One merge rule: add, replace, unset, lock (REQ-441, REQ-442)

orch merges the layers in scope order:

- **Add.** Tables merge key by key, recursively. This applies to `[roles.*]`, `[tools.*]`, `[notify.events]`, `[repos.X]` and other tables.
- **Replace.** A scalar, an array or an array of tables set in a later scope replaces the earlier value as a whole. Arrays never concatenate, because then an entry could never be removed.
- **Remove.** A layer file may hold `[layer] unset = ["<key>", ...]`. The listed keys lose the values of earlier scopes before the layer's own values apply, so the catalog default (if any) applies again. In a repo file, a key is relative to the repo: `"gate_rules"` means `repos.X.gate_rules`.
- **Lock.** A layer file may hold `[layer] lock = ["<key>", ...]`. It may list only keys that the scope itself may set (Decision 3). A later scope that sets or unsets a locked key, or a key below it, is an error. The message names the key, the file and line of the lock, and the file and line of the setting. Locking a key the scope may not set is an error too.

`[layer]` is reserved in every layer file and never reaches `Config`. It has only `unset` and `lock`, both arrays of dotted keys. Each key must be declared in the catalog, or must be a table prefix of declared keys such as `notify.events`.

Rejected:

- **A merge strategy per key (append for some arrays).** The candidate asks for one rule.
- **A sentinel value such as `"__unset__"` for removal.** It is a valid string for many keys.

### Decision 3: The key catalog `confkeys.py` (REQ-443)

`confkeys.KEYS` declares every key orch reads from a layer file. A declaration has these fields:

- `path`: dotted, with `*` for a name segment, such as `repos.*.test_command` or `roles.*.tools`;
- `cls`: the trust class (Decision 4);
- `scopes`: the allowed scopes. They come from the class unless the declaration narrows them;
- `default`: the value, or the marker "no default";
- `secret`: true for the keys of `secrets.SECRET_KEYS`;
- `help`: one line;
- `since`: the version that added the key.

**The catalog is Python data, and the line locator (Decision 7) is a text scan.** No schema validator and no TOML parser with positions is added. The base install stays standard library only (ADR-0004, amended by ADR-0035).

Loading a layer walks its keys. A key whose declaration does not allow the layer's scope fails the load with:

`<file>:<line>: <key> may not be set in the <scope> scope (allowed: <scopes>)`

In the user, team and repo files, a key the catalog does not know fails the load the same way, with `unknown key`. In `orch.toml`, unknown keys behave as today (Decision 8). In `machine.toml`, unknown top-level tables stay ignored and get a doctor `warn`.

The catalog replaces neither the existing value checks (`_check_gate_rules`, `secrets.check_tables`, `schedule.load` and others) nor their messages. Those checks run on the merged data, so a value is checked once, whichever scope set it. The catalog decides only three things: where a key may be set, its default and its help. A guard test keeps the catalog complete. It requires a declaration for every key in the bundled templates, every key that `config.py`, `schedule.py` and `secrets.py` read, and every registered feature key.

The generated configuration reference (`docs/_ext/orch_reference.py`) gains a "scopes" column from the catalog.

Rejected:

- **Deriving the scopes from the existing check functions.** Those functions do not know scopes.
- **A schema file (JSON Schema, TOML).** It would need a validator dependency or a second interpreter for the schema (ADR-0004).

### Decision 4: Trust classes decide where a key may be set (REQ-444)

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

1. A team or repo scope never sets a key whose value becomes a program, an argument list, a plugin file, a branch move, an approval, a path outside the layer's own root, or a secret.
2. Gate commands are the one exception, and only for the repo scope. A repo's gate already runs the repo's own test code. The repo file is also reviewed: orch reads it only from the base branch, which moves only through approved merges (Decision 5).
3. Machine resources are machine-only, because they describe the host.
4. Every key `orch.toml` accepts today keeps `workspace` among its scopes (Decision 8).

`exec` and `policy` keys do not list the `user` scope. A user file applies to every workspace the user runs, so a global tool command or approval rule would silently change workspaces that never asked for it. The machine file describes one host's programs, so it may set tool commands and `gate_shell`.

Where a key's class is unclear when the catalog is written, the task takes the stricter class and records it in this ADR (section "Class assignments").

Rejected:

- **A team scope that sets tool commands.** A team file is outside the workspace's review, so it would become a way to run programs.
- **`user` for approval rules.** One file could then loosen approvals in every workspace.

### Decision 5: The repo file is opted in and read from the base branch (REQ-445)

`[repos.X] repo_config` names a relative path inside the repo, such as `".orch/repo.toml"`. The path must be relative, have no `..` segment, and be at most 200 characters. orch reads the file with `git -C <repo> show <base>:<path>` from the tip of the repo's base branch, never from a worktree or the working tree. An agent's edit to the file therefore has no effect until a human-approved merge lands it on the base branch.

The file's top-level keys are the repo's keys: `test_command`, `[[gate_rules]]`, `notes` and so on. It may also hold `[layer]`. Keys outside `repos.X` (another repo, `[general]`, `[roles]`) are errors.

orch **ignores the repo file as a whole** when it is missing on the base branch, cannot be parsed, sets a key the repo scope may not set, or breaks a lock. orch logs `<db>: repo config ignored: <reason>` once per base tip, and doctor's `config-layers` reports `fail`. The repo then runs with its workspace values. This is the safe direction, because the operator controls the workspace. It differs from the other scopes on purpose: the repo file reaches the base branch through orch's own merges, and a bad merge must not stop every orch command. Any other layer error fails the load (exit 2), as today.

`layers.py` registers the feature `repo-config` for the key. It `applies` when a repo's base branch holds `.orch/repo.toml` and the repo has no `repo_config`, so doctor points out a repo file that nobody reads.

Rejected:

- **Reading the file from the working tree of the repo checkout.** The file would not be reviewed, and it would differ between worktrees.
- **Finding `.orch/repo.toml` automatically.** A workspace would start running gate commands from a file it never named.

### Decision 6: The team scope is a pinned local source (REQ-446)

`[team]` in `orch.toml` has one of two forms:

- **git:** `path` (a directory relative to `orch.toml` that holds a git checkout), `rev` (a full commit id of 40 or 64 hex digits) and `file` (a relative path, default `orch-team.toml`). orch reads `git -C <path> show <rev>:<file>`. A branch or tag name is rejected, because only a commit id pins the content.
- **package:** `package` (a distribution name) and `version`. orch finds the distribution with `importlib.metadata.distribution(package)`, and its `version` must equal the pin. The file is the one entry of `dist.files` whose name is `file` (default `orch-team.toml`), read through `locate_file`. orch never imports the package, so no team code runs.

orch never fetches. The load fails with exit 2 and a message naming the form and the pin when the commit is missing, another version is installed, no file or several files match, or the file cannot be parsed. A team file may set only `shared` and `personal` keys (Decision 4), plus `[layer]`.

`layers.py` registers the feature `team-config` for `team`. It `applies` only when `[team]` exists, so it never warns a workspace without a team.

Rejected:

- **A URL source that orch fetches.** It is outward-facing and unpinned, and the candidate forbids it.
- **Importing a team module, as plugins are imported.** A team file must not run code.

### Decision 7: Provenance and the line locator (REQ-449)

For every leaf (a scalar, an array, or an array of tables as a whole), the merge keeps:
- the scope, the source and the line that set it;
- the list of earlier settings it replaced (scope, source, line, value);
- the lock that holds it, if any.

`tomllib` reports no positions, so `layers.locate(text)` scans the TOML text. It tracks the current table from `[table]` and `[[array]]` headers and records the line of each `key = ` or `dotted.key = ` assignment. It skips the content of multi-line strings and arrays. A key set inside an inline table gets the line of the enclosing assignment. A key the scan cannot place gets no line, shown as `?`; this never fails the load.

Sources are named:
- by their path, for files;
- as `<path>@<rev12>:<file>`, for a git team source;
- as `<package>==<version>:<file>`, for a package team source;
- as `<db>@<base>:<path>`, for a repo file.

Rejected:

- **A TOML parser with positions.** It would be a new dependency (ADR-0004).

### Decision 8: Existing files keep their meaning (REQ-448)

- **`orch.toml`.** Every key it accepts today keeps `workspace` among its scopes and keeps its meaning. Unknown keys behave exactly as today. A `[schedule]`, `[profiles]` or `[host]` table stays unread, as office-hours requires, and now gets a doctor `warn`. `[repos.X]` sections are the workspace's values for repo X.
- **`machine.toml`.** orch finds it as today, and `schedule.py` keeps owning `[host]`, `[schedule]` and `[profiles]` and their checks. orch now reads the keys of other tables that the catalog allows at machine scope. This is the changed behaviour of the `changed` fragment.
- **Secrets.** They resolve as before (ADR-0035). `secrets.env` stays a shell convention that orch does not read.
- **Prompts.** `prompts_dir` and the bundled prompts are unchanged. Prompts per scope are `beads-orch-yvya`.

`Config` keeps its attributes:
- `Config.raw` becomes the merged data of the team, user, machine, workspace and repo layers.
- `Config.path` stays the `orch.toml` path.
- The new attribute `Config.layers` holds the layer list and the provenance for `orch config show` and doctor.

Catalog defaults are **not** written into `Config.raw`. The code keeps reading its defaults where it does today, and the defaults appear only as the orch scope in provenance and `orch config show`. Otherwise `has_key(cfg.raw, …)` in `config-coverage` would see every key with a default as set. Without user, team or machine keys and without repo files, `Config.raw` therefore equals the parsed `orch.toml` without `[layer]`. All existing `_check_*` functions run on the merged data, so their messages stay.

ADR-0045 and ADR-0035 stay in force. The machine keys (`host.*`, `schedule.*`, `profiles.*`, class `machine`) and the secret keys (`secrets.SECRET_KEYS` and `secrets.keyring_service`, class `secret`) are now declared in the catalog. The catalog adds where these keys may be set; their discovery, checks and resolution stay as those ADRs decide.

Rejected:

- **Moving every key into a new file format.** Every workspace would need a migration, and the candidate asks that today's files stay valid.

### Decision 9: All layers reload together (REQ-447)

`layers.fingerprint()` covers:
- the `(path, mtime_ns, size)` of `orch.toml`, the user file and the machine file;
- the pinned team source. Its pin is part of `orch.toml`, so only `orch.toml` matters, plus the team file's mtime for the package form;
- for each repo with `repo_config`, the commit id of its base branch tip (`git rev-parse`).

`Config.reload_if_changed` compares fingerprints instead of only the `orch.toml` mtime, and rebuilds all layers when any part changed. If any layer fails, it logs `config reload failed: <source>: <reason>` and keeps the previous configuration of every layer. An ignored repo file is not a failure (Decision 5). Plugins are still not reloaded. `schedule.reload_if_changed` reads the machine layer of the current config, so one check carries a machine file change to both.

Rejected:

- **Reloading each file separately, as today.** A key that moved between scopes would see a mix of old and new layers.

### Decision 10: `orch config show` (REQ-449, REQ-450, REQ-451, REQ-452)

`orch config show [--repo R] [--role X] [--path P] [--ticket T] [--key K] [--diff] [--json]` loads the layers as the run does. It prints one line per effective key, in catalog order:

```
repos.app.test_command = "make test"   repo app@develop:.orch/repo.toml:3   overrides workspace orch.toml:71
general.gate_shell = ["bash", "-lc"]   orch default                         locked by team acme==1.4.0:orch-team.toml:2
notify.ntfy_token = <secret env ORCH_SECRET_NTFY_TOKEN, resolves>   user ~/.config/orch/user.toml:4
```

It ends with one line per scope, giving its source and whether it was `loaded`, `absent` or `ignored: <reason>`.

The selectors:

- **`--repo R`** keeps only R's keys below `repos.*`. An unknown repo exits 2 and lists the repos. A single-repo workspace defaults to its repo.
- **`--role X`** keeps only `roles.X.*` below `roles.*`, and only the tools X uses below `tools.*`. An unknown role exits 2 and lists the roles.
- **`--path P`** needs a repo. It adds a component block per gate stage. The block names the gate rules whose globs match P, with their source, and the command that a change touching only P would run.
- **`--ticket T`** takes the repo from T's id, the role from its `role:` label, and the paths from the changed paths of T's branch against its target, if the branch exists. Otherwise it reports that no path is known. A `--repo` or `--role` that differs from the ticket's exits 2, as in `orch prompts show`. Ticket data only selects a configured repo, role or path.
- **`--key K`** keeps K and the keys below it.
- **`--diff`** keeps the keys whose effective value differs from the catalog default, including set keys without a default.

Secret keys never show a value, neither their own nor an overridden one. They show `source` (`env <NAME>`, `keyring <service>/<name>` or `plain`) and `resolves` (true or false). Both come from `secrets.source` and a resolve whose result is dropped. `secrets.source` returns `"literal"` for a plain value; the command prints it as `plain`. Text output masks control characters, as `orch prompts show` does.

`--json` prints:

```
{"v": 1, "selection": {"repo", "role", "path", "ticket", "paths"},
 "scopes": [{"scope", "source", "state", "reason"}],
 "keys": [{"key", "value", "secret", "scope", "source", "line", "default", "allowed", "overrides", "locked_by"}],
 "components": [...]}
```

The text output is rendered from the same records, so both carry the same data. The command writes nothing (no `state.json`, Beads, git, snapshot or hook), takes no lock and runs beside `orch run`. `--ticket` uses only read-only `bd show`. Every value argument declares its completion (cli-help, ADR-0077).

Rejected:

- **Folding this into `orch doctor`.** Doctor reports problems; this command shows values.
- **Printing secret values behind a flag.** It would put values in terminals and logs, against ADR-0035.

### Decision 11: Security model and invariants (REQ-444, REQ-445, REQ-446)

The threat model gains three trust rows:

- **The repo file.** It is untrusted until merged. orch reads it only from the base branch, and it may set only `gate` and `shared` keys. Its gate commands run through `gate_shell`, like the workspace's.
- **The team file.** The operator chooses it. It is pinned, read without running code, and may set only `shared` and `personal` keys and `[layer]`.
- **The user file.** The operator owns it. It cannot set `exec` or `policy` keys.

The security model in docs/architecture.md states that a repo file's gate commands are configuration from the repo's reviewed base branch, not ticket text. The single exception for ticket text (a ticket's gate command) is unchanged.

The security architect owns the threat model and adds these rows, the index lines REQ-439..REQ-453 and the residual risk in `beads-orch-c427.4`.

### Invariants

- No push, tag or branch move is added.
- Merges still go only through `merge_into`.
- orch runs only `git show` and `git rev-parse` on the team checkout and the repos. It never runs `git fetch`, and never `git merge` in a checkout it does not own (ADR-0019).
- Hooks never stopping the loop is untouched.
- An ignored repo file never stops the loop.
- No subprocess uses a shell. The team `path`, `rev` and `file` and the repo `repo_config` reach git as single elements of an argument list, after their format checks.
- Ticket text selects a configured role, repo or path only. It never becomes a key, a value or an argument.

## Class assignments

Design Decision 4: where a key's class is unclear when the catalog is written, the task takes the stricter class and records it here. The catalog ticket `beads-orch-c427.5` (task 2.1) fills in the list below and may append to this section only. Each line names the key, the class taken, the class it was weighed against, and one reason.

- `repos.*.openspec_archive`, `repos.*.openspec_validate`: `exec` rather than `gate`; these become programs and argument lists outside the gate shell. Their literal catalog defaults are checked against `archive.DEFAULT_ARCHIVE` and `archive.DEFAULT_VALIDATE`, keeping the catalog's import direction intact (answer beads-orch-c427.20).
- `tools.*.add_dir_flag`, `tools.*.agent`: `exec` rather than `shared`; the flag becomes an argument and the strategy selects the command builder.
- `tools.*.provider`, `tools.*.family`, `tools.*.model`, `tools.*.coauthor`, `tools.*.max_parallel`: `exec` rather than `shared`; keep tool declarations within the same trusted scopes, including provider pauses, reviewer-family selection and commit attribution.
- `general.security_review_role`, `repos.*.integration_conflict_role`, `repos.*.gate_debt_role`: `policy` rather than `shared` or `gate`; they select roles for security review, conflict resolution and gate-debt work.
- `roles.*.level`, `roles.*.tool`, `roles.*.prompt`, `roles.*.reference`, `roles.*.review_role`, `roles.*.escalate_to`, `roles.*.question_triage`, `roles.*.needs_human_triage`, `roles.*.run_tests`, `roles.*.plannable`, `roles.*.cross_family`: `policy` rather than `shared`; these control dispatch, prompt files, reference paths, review or escalation rules.
- `repos.*.adr_dir`, `repos.*.security_dir`, `repos.*.schemas_dir`, `repos.*.contracts_file`, `repos.*.decisions_file`, `repos.*.changelog_dir`: `policy` rather than `shared`; they name filesystem paths consumed by prompts, approval rules or dispatcher reads.
- `repos.*.attempt_check_command`: `gate` rather than `shared`; it is a gate command and uses the reviewed repo-scope exception.
- `repos.*.reuse_gate_results`, `repos.*.gate_target_s`, `repos.*.gate_target_window`, `repos.*.test_budget_s`, `repos.*.test_budget_e2e`, `repos.*.test_budget_e2e_group`: `gate` rather than `shared`; they control gate reuse, measurements and test budgets.
- `containers.engine`, `containers.compose`, `containers.tls_dir`: `exec` rather than `policy`; they select the program, the compose command and the TLS files orch runs or hands to an engine. `containers.endpoint` is `secret` (ADR-0035); `containers.allow_rootful` and `containers.agent_objects` are `policy` rather than `shared`; they decide which engines orch accepts and what it does with agent-created objects (ADR-0083).
- `repos.*.pipeline.*`: `policy` rather than `shared`, including command and validation settings; the pipeline controls branch moves and release approvals, and is workspace-only as required for the whole pipeline.

## Implementation guidance

The tasks of `openspec/changes/layered-config/tasks.md` cut the work. Their order follows the dependencies:

| Task | Module and files | Decision | Proving tests |
|---|---|---|---|
| 2.1 | `src/beads_orch/confkeys.py`: `SCOPES`, the classes and their scopes, `KEYS`, `lookup(path)`, `allowed(path, scope)` | 3, 4 | `tests/unit/test_req_layered_catalog.py` (guard: every template key, every key read by `config.py`, `schedule.py` and `secrets.py`, every feature key; every `secrets.SECRET_KEYS` key has class `secret`) |
| 2.2 | `src/beads_orch/layers.py`: `locate(text) -> dict[str, int]`, `Layer(scope, source, data, lines, repo=None)`, the merge with provenance, unset and lock | 2, 7 | unit tests of the locator and the merge |
| 3.1 | `config.py`, `schedule.py`, `secrets.py`: load the user, machine and workspace layers; `Config.layers` | 1, 3, 8 | integration tests; existing config tests unchanged |
| 3.2 | `layers.py`: the team scope (git and package forms), feature `team-config` | 6 | integration tests with a temporary repo and a temporary distribution on `sys.path` |
| 3.3 | `layers.py`: the repo file from the base tip, feature `repo-config` | 5 | integration tests with a temporary repo |
| 3.4 | `layers.fingerprint()`, `Config.reload_if_changed`, `schedule.reload_if_changed` | 9 | integration test of reload in a running config |
| 4.1 | `cli.py`: `orch config show` | 10 | `orch config show` as a process with the fake `bd`; unit tests of the rendering from records |
| 5.1 | `doctor.py`: host check `config-layers` | — | doctor parse (unit) and doctor check (integration) |
| 6.1 | docs/reference/configuration.md, docs/reference/cli.md, docs/architecture.md, docs/development.md, `added` and `changed` fragments | 8, 11 | docs-site checks |

Error paths, all named above: a key outside its scopes or unknown in the user, team or repo file fails the load with `<file>:<line>: <key> may not be set in the <scope> scope (allowed: <scopes>)` (Decision 3); a broken lock names both files and lines (Decision 2); a team source error exits 2 naming the form and the pin (Decision 6); a repo file error ignores the file with the log line `<db>: repo config ignored: <reason>` once per base tip (Decision 5); a failing reload logs `config reload failed: <source>: <reason>` and keeps the previous configuration (Decision 9); unknown `--repo` or `--role` and a mismatch with `--ticket` exit 2 (Decision 10).

There is no e2e test; the existing end-to-end flow with the fakes must keep passing unchanged. No bundled prompt changes, so the fake agent needs no change. Tickets that run `git show`/`git rev-parse` (3.2, 3.3, 3.4), parse files (2.2, 3.1) or touch the gate command source (3.3) are `security-sensitive`.

## Consequences

- **New:**
  - `orch.toml` keys: `[team] path`, `rev`, `file`, `package` and `version`; `[repos.X] repo_config`; `[layer] unset` and `lock` in any layer file;
  - files: `user.toml` (`ORCH_USER_CONFIG`), the team file and the repo file;
  - the CLI command `orch config show`, with a JSON output `"v": 1`;
  - the doctor host check `config-layers`, which reports each scope's source and whether it loaded, was absent or was ignored, plus the team pin and stray tables;
  - the features `repo-config` and `team-config`;
  - the modules `confkeys.py` and `layers.py`.

  No new state field, journal field, hook event, label, kind, placeholder, result-file field or dependency.
- **Not BREAKING.** Every key `orch.toml` accepts today stays allowed there with its meaning. A workspace without `[team]`, `repo_config` or `user.toml` behaves as before.
- **Changed behaviour (`changed` fragment).** `machine.toml` may now set the keys the catalog allows at machine scope, and orch reads them. Before this change, orch silently ignored tables other than `[host]`, `[schedule]` and `[profiles]`. Top-level tables the catalog does not know stay ignored and get a doctor `warn`. A `[schedule]`, `[profiles]` or `[host]` table in `orch.toml` stays unread and now also gets a doctor `warn`.
- **Follow-ups (out of scope):**
  - `beads-orch-yvya` (prompt-purposes): prompts as a key family selectable per scope; this change unblocks it;
  - a general `[components."<path>"]` table for per-path keys beyond gate rules, filed as a follow-up candidate;
  - `beads-orch-izs` (orch-ui) consumes `orch config show --json`.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | **Repo gate commands.** A merged repo file can change a repo's gate command without an `orch.toml` edit. | The opt-in `repo_config`, the human approval of the merge, the provenance in doctor and `orch config show`, and a workspace `lock` on gate keys for workspaces that want the last word. |
  | **Line locator gaps.** Exotic TOML (keys in inline tables, quoted dotted keys across tables) may get line `?`. | Provenance still names the scope and the file; a missing line never fails the load. |
  | **More git calls on reload.** One `git rev-parse` per repo with `repo_config` per reload check. | No saving is claimed, and a cost this small needs no measurement. The Workflow follow-up checks that the loop pass log shows no repeated reloads. |
  | **Catalog drift.** A new key added without a declaration would be rejected in the new files. | The guard test (Decision 3) fails before the merge. |

- **Migration:** none needed. Existing workspaces load unchanged. A user may move personal keys (`notify.channels`, secret references) from `orch.toml` to `user.toml`, and a repo may add `.orch/repo.toml` once its workspace opts in. Neither is required.
- **Rollback:** an older orch ignores `[team]`, `repo_config` and `[layer]` in `orch.toml`, does not read `user.toml` or the repo file, and ignores machine keys other than `[schedule]`, `[profiles]` and `[host]`. Settings moved there are then lost until the operator copies them back into `orch.toml`; docs/reference/configuration.md says so.
