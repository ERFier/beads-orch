# Proposal

## Why

- **Five scopes, five mechanisms.** On 2026-10-27 the user and the supervisor listed where orch's configuration lives (`beads-orch-h2y9`):
  - package defaults spread over `config.py` and the bundled prompts (20 files);
  - `orch.toml` of the system repo (`config.Config.load`, reloaded by mtime);
  - `machine.toml` (ADR-0045, `schedule.load`, found through `ORCH_MACHINE_CONFIG`, `%APPDATA%` or `XDG_CONFIG_HOME`), which holds only `[host]`, `[schedule]` and `[profiles]` and silently ignores every other table;
  - secrets from the environment or the keyring (ADR-0035, `secrets.py`).
  Each has its own format, discovery, checks and reload rule.
- **No team, user, repo or component file.** There is no team or org scope. The user scope is only `secrets.env`, a convention of docs/development.md that orch never reads. A repo cannot ship its own settings: its gate commands live in `[repos.X]` of the workspace's `orch.toml`. Gate rules (`[[repos.X.gate_rules]]`) are the only per-path setting.
- **Nobody can see the effective value.** No command shows which file set a key or what it overrode. `orch prompts show` (change `prompt-show`) does this for prompts only. `orch doctor`'s `config-coverage` only reports features the config lacks.
- **The trust of a key is decided per module.** For example, `secrets.check_tables` checks secret references, `_check_tool_keys` checks tool commands, and `schedule.py` refuses a schedule in `orch.toml`. No single place says which file may set an approval rule, a tool command or a secret. The candidate asks to decide that once, in the threat model.
- **No saving is claimed.** The change adds one `git rev-parse` per repo with a repo file, and at most one per team source, to each reload check. It adds one `git show` per such source to each load.

Candidates: beads-orch-h2y9

This change takes the candidate `beads-orch-h2y9`.

## What Changes

- **One fixed scope order:** orch → team → user → machine → workspace → repo → component. A later scope wins. Each scope has exactly one source:
  - **orch:** the defaults of a new key catalog.
  - **team:** a file named by `[team]` in `orch.toml`. It is either a file at a pinned commit of a local git checkout or a file of an installed Python distribution of a pinned version. orch never fetches it.
  - **user:** a new file `user.toml`. It is found like `machine.toml`, through `ORCH_USER_CONFIG`.
  - **machine:** `machine.toml`, found exactly as today.
  - **workspace:** `orch.toml`, as today.
  - **repo:** a repo file named by `[repos.X] repo_config` and read from the tip of the repo's base branch.
  - **component:** the repo's gate rules, whose `paths` select the component.
- **One merge rule:**
  - Tables merge key by key ("add").
  - A scalar, an array or an array of tables set again replaces the earlier value ("replace").
  - A scope's `[layer] unset = [...]` removes earlier values of the listed keys ("remove").
  - A scope's `[layer] lock = [...]` makes a later scope that sets a listed key an error ("lock").
- **A key catalog with allowed scopes.** Every key orch reads from any of these files is declared once in the new module `confkeys.py`. Each declaration gives the key's path, its trust class, the scopes allowed to set it, its default (if any) and one line of help. Loading a file checks every key it sets against the declaration, and the message names the key, the file, the line and the allowed scopes. The trust classes decide the trust model once:
  - secrets: user, machine and workspace;
  - commands and programs: machine and workspace;
  - gate commands: workspace and repo;
  - policy (approval, branches, paths, plugins, pipeline): workspace only;
  - machine resources: machine only;
  - personal settings (notification channels and events): team, user, machine and workspace;
  - shared settings: team and workspace, plus repo for per-repo keys.
- **Repo file.**
  - A workspace opts a repo in with `[repos.X] repo_config = ".orch/repo.toml"`. orch reads that path from the base branch tip, never from a worktree.
  - Its top-level keys are the repo's keys; for example, `test_command` means `repos.X.test_command`.
  - An invalid repo file is ignored with a log line and a doctor `fail`. The repo then keeps its workspace values, and the loop goes on.
- **Team scope.**
  - The git form is `[team] path`, `rev` (a full commit id) and `file` (default `orch-team.toml`), read with `git show <rev>:<file>`.
  - The Python form is `[team] package` and `version`. The file is found through `importlib.metadata` without importing the package.
  - A missing commit, another installed version or an absent file fails the load. Nothing is fetched.
- **Reload.** All layers reload together when any source changes: an mtime or size of a file, or a base branch tip of a repo file. A failing reload keeps the previous configuration of every layer, as today for `orch.toml`.
- **`orch config show [--repo R] [--role X] [--path P] [--ticket T] [--key K] [--diff] [--json]`.** It prints each effective key with its value, the scope, file and line that set it, the scopes it overrode, and the lock that holds it, if any.
  - `--ticket` resolves the repo, the role and the changed paths from the ticket.
  - `--diff` keeps only keys that differ from orch's defaults.
  - A secret shows only its source and whether it resolves.
  - The text output and the JSON output (`"v": 1`) carry the same data.
  - The command is read-only and runs beside `orch run`.
- **Doctor:** a new host check `config-layers` reports each scope's source and whether it loaded, was absent or was ignored, plus the team pin and stray tables. The features `repo-config` and `team-config` are registered.
- **Docs:**
  - the new ADR-0086;
  - docs/reference/configuration.md: the scopes, the merge rule and a generated "scopes" column per key;
  - docs/reference/cli.md;
  - docs/architecture.md: the module map, plus the security model for repo gate commands;
  - docs/development.md: `user.toml` beside `machine.toml`;
  - docs/security/threat-model.md;
  - docs/security/security-requirements.md;
  - an `added` and a `changed` fragment.

New:
- `orch.toml` keys: `[team] path`, `rev`, `file`, `package` and `version`; `[repos.X] repo_config`; `[layer] unset` and `lock` in any layer file.
- Files: `user.toml` (`ORCH_USER_CONFIG`), the team file and the repo file.
- CLI command: `orch config show`.
- Doctor check: `config-layers`.
- Features: `repo-config` and `team-config`.

No new state field, journal field, hook event, label or dependency.

Not breaking: every key `orch.toml` accepts today stays allowed there with its meaning. A workspace without `[team]`, `repo_config` or `user.toml` behaves as before.

Changed behaviour (changed fragment): `machine.toml` may now set the keys the catalog allows at machine scope, and orch reads them. Before this change, orch silently ignored tables other than `[host]`, `[schedule]` and `[profiles]`. Top-level tables the catalog does not know stay ignored and get a doctor `warn`. A `[schedule]`, `[profiles]` or `[host]` table in `orch.toml` stays unread and now also gets a doctor `warn`.

Out of scope:
- Per-path keys beyond gate rules (a general `[components."<path>"]` table). It is filed as a follow-up candidate.
- Prompts as a key family selectable per scope: the candidate `beads-orch-yvya` (prompt-purposes), which this change unblocks.
- A system-wide machine file such as `/etc/orch/machine.toml`.
- Fetching team sources from the network.
- Editing configuration through orch (`orch config set`).
- The external UI `beads-orch-izs`; it consumes the JSON output.

## Capabilities

### New Capabilities

- `layered-config`:
  - the fixed scope order (REQ-439) and the scope sources (REQ-440);
  - the merge rule (REQ-441) and locks (REQ-442);
  - the key catalog and its checks (REQ-443) and the trust classes (REQ-444);
  - the repo file (REQ-445) and the team scope (REQ-446);
  - reload of all layers (REQ-447) and existing files keep working (REQ-448).
- `config-show`:
  - effective values with their provenance (REQ-449);
  - selectors that resolve what a run gets (REQ-450);
  - secrets show only their source (REQ-451);
  - one JSON shape, read-only (REQ-452).

### Modified Capabilities

- `workspace-doctor`: `orch doctor` checks the configuration layers (REQ-453, added).

## Impact

- **Code:**
  - New `confkeys.py`: the key catalog, trust classes and allowed scopes.
  - New `layers.py`: scope sources, discovery, the line locator, merge with provenance, `[layer]` unset and lock, and the reload fingerprint.
  - `config.py`: `Config.load` checks and reads the merged layers, keeps every existing check, and `reload_if_changed` uses the fingerprint.
  - `schedule.py`: reads its three tables from the machine layer; discovery is unchanged.
  - `secrets.py`: `check_tables` runs on the merged data.
  - `cli.py`: the `config show` command, with help and completion of its value arguments.
  - `doctor.py`: `config-layers`.
  - Features: `layers.py` registers `repo-config` and `team-config`.
  - No bundled prompt changes; the fake agent needs no change.
- **Tests:** offline.
  - `tests/unit`: the catalog guard (every key the templates, `config.py`, `schedule.py` and `secrets.py` read is declared), the merge, the locks, the line locator and the output rendering.
  - `tests/integration`: the git sources (the team rev and the repo base tip) in temporary repos, a temporary distribution for the package form, reload, `orch config show` with the fake `bd` and the doctor check.
  - No e2e test; the existing e2e flow must keep passing unchanged.
- **Invariants:**
  - No push, tag or branch move is added, and merges still go only through `merge_into`.
  - orch only reads other git checkouts (`git show`, `git rev-parse`) and never fetches.
  - Hooks never stopping the loop is untouched.
  - An invalid repo file never stops the loop.
  - Ticket text selects a configured role or repo only and never becomes a key, a value or an argument.
