# Tasks

Each task is one ticket. For each task:
- "Files" lists what the task touches.
- "Gate" is the ticket's gate command.

The reserved ids are REQ-439 to REQ-453 for the ADDED requirements and ADR-0086 for the ADR. Keep them. They map as follows:

- `layered-config`:
  - REQ-439: "Configuration scopes have one fixed order";
  - REQ-440: "Each scope has one source";
  - REQ-441: "Layers merge by add, replace and unset";
  - REQ-442: "A scope can lock keys for later scopes";
  - REQ-443: "Each key declares the scopes allowed to set it";
  - REQ-444: "Trust classes decide the allowed scopes";
  - REQ-445: "A repo file is read only when named, from the base branch";
  - REQ-446: "The team scope is a pinned local source";
  - REQ-447: "All layers reload together";
  - REQ-448: "Existing configuration files keep their meaning".
- `config-show`:
  - REQ-449: "orch config show prints each effective key with its provenance";
  - REQ-450: "Selectors show what a run would get";
  - REQ-451: "Secret keys show only their source";
  - REQ-452: "Text and JSON carry the same data, read-only".
- `workspace-doctor`:
  - REQ-453: "Doctor checks the configuration layers".

Where the tests go:
- **Unit:**
  - the catalog and its guard;
  - the line locator;
  - the merge with provenance, unset and lock;
  - the trust-class checks;
  - the rendering of `orch config show` from records;
  - the doctor parse.
  These tests run in-process on TOML text and dicts.
- **Integration:**
  - the git sources (team rev, repo base tip) in temporary repos;
  - a temporary distribution directory on `sys.path` for the package form;
  - reload in a running config;
  - `orch config show` as a process with the fake `bd`;
  - the doctor check.
- **e2e:** none. The existing end-to-end flow with the fakes must keep passing unchanged.

No existing test is weakened or removed. Existing config tests keep their messages, because the value checks run unchanged on the merged data.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0086-layered-config.md`.
  - Content:
    - design Decisions 1–11 with their rejected alternatives, the invariants, the risks and the migration;
    - the observations of the proposal's Why;
    - that no saving is claimed;
    - the candidate `beads-orch-h2y9`, REQ-439 to REQ-453;
    - that ADR-0045 (machine settings) and ADR-0035 (secrets) stay in force, with the machine and secret keys now declared in the catalog.
    - a section "Class assignments" listing every key whose class was unclear (task 2.1), including `repos.*.openspec_archive` and `repos.*.openspec_validate` (class `exec`, scopes machine and workspace, decision `beads-orch-c427.20`), and the rule that a catalog default whose constant lives in a module `confkeys` may not import is a literal pinned by an equality test.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0086` and the area `config`. Do not edit `docs/decisions.md` (ADR-0074).
  - Security docs:
    - `docs/security/threat-model.md`: trust rows for the repo file, the team file and the user file (design Decision 11), the trust-class table as the place where configuration trust is decided, and the residual risk "a merged repo file changes the repo's gate command" with its mitigations (opt-in, approval, provenance, lock).
    - `docs/security/security-requirements.md`: the index lines for REQ-439 to REQ-452 (class `spec`, `layered-config: <name>` or `config-show: <name>`) and REQ-453 (class `spec`, `workspace-doctor: Doctor checks the configuration layers`), and a mapping paragraph (status **planned**) naming the tests of tasks 2–7.
  - Files: `docs/adr/0086-layered-config.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Catalog and merge

- [ ] 2.1 Add the key catalog `confkeys.py` (REQ-443, REQ-444; design Decisions 3 and 4).
  - `src/beads_orch/confkeys.py`:
    - the scopes `SCOPES = ("orch", "team", "user", "machine", "workspace", "repo", "component")`;
    - the trust classes and their allowed scopes, as in design Decision 4;
    - `KEYS`: one declaration (`path`, `cls`, optional narrower `scopes`, `default`, `secret`, `help`, `since`) for every key read from `orch.toml`, `machine.toml` and the secret tables;
    - `lookup(path)`, which matches `*` segments;
    - `allowed(path, scope)`.
  - Defaults come from the existing constants and `.get` defaults. Where a constant exists (for example `DEFAULT_GATE_SHELL` and `CANDIDATES_DEFAULTS`), reference it instead of copying it.
  - Exception (decision `beads-orch-c427.20`): a constant in a module `confkeys` may not import is copied as a literal and pinned by an equality test. Today this applies only to `archive.py`: `Key("repos.*.openspec_archive", cls="exec", default="openspec archive {name} --yes", ...)` and `Key("repos.*.openspec_validate", cls="exec", default="openspec validate --all", ...)`. Both are listed in the ADR-0086 section "Class assignments". `test_req439_openspec_defaults_match_archive` in `tests/unit/test_req_layered_catalog.py` imports `beads_orch.archive` and asserts `lookup(...).default == archive.DEFAULT_ARCHIVE` and `archive.DEFAULT_VALIDATE`. `archive.py` keeps its own `.get` fallbacks.
  - Where a key's class is unclear, take the stricter class and list it for the ADR (task 1.1).
  - Every key `orch.toml` accepts today keeps `workspace` (REQ-448).
  - The guard test reads:
    - every key of the bundled templates (`src/beads_orch/templates/*.toml`);
    - every literal key `config.py`, `schedule.py` and `secrets.py` read from their tables (by scanning `.get("…")` and `["…"]` on the known table variables);
    - every key of `hooks.FEATURES`.
    It fails naming any undeclared key.
  - Files: `src/beads_orch/confkeys.py`, `tests/unit/test_req_layered_catalog.py`.
  - Verify (unit):
    - the scenarios "Catalog is complete" and the class assignments of REQ-444 ("Tool command in the team file", "Approval in the user file" at catalog level), named `test_req443_…` and `test_req444_…`;
    - one test that every key in `secrets.SECRET_KEYS` has class `secret`.
    - `test_req439_openspec_defaults_match_archive`: the catalog defaults of `repos.*.openspec_archive` and `repos.*.openspec_validate` equal `archive.DEFAULT_ARCHIVE` and `archive.DEFAULT_VALIDATE`.
  - Gate: `python -m pytest -q tests/unit/test_req_layered_catalog.py`

- [ ] 2.2 Add the line locator and the merge with provenance (REQ-439, REQ-441, REQ-442; design Decisions 2 and 7).
  - `src/beads_orch/layers.py`:
    - `locate(text) -> dict[str, int]`, the line of each assigned key path (the table headers, dotted keys and arrays of tables, with the content of multi-line strings and arrays skipped);
    - `Layer(scope, source, data, lines, repo=None)`;
    - `merge(layers) -> Merged`, which returns the merged dict and, per leaf, a `Setting(scope, source, line, value)` with its `overrides` and `locked_by`. It applies `[layer] unset` before the layer's values and checks `[layer] lock` against later layers.
    - `LayerError(source, line, key, message)` with the message format of REQ-443 and REQ-442.
  - The scope check of each key against `confkeys.allowed` runs per layer before the merge.
  - `[layer]` is stripped from the merged data.
  - Files: `src/beads_orch/layers.py`, `tests/unit/test_req_layered_merge.py`, `tests/unit/test_layers_locate.py`.
  - Verify (unit):
    - the scenarios of REQ-439 ("Machine beats team", "Default from the catalog"), REQ-441 (all four) and REQ-442 ("Team locks the gate shell", "Lock below a table") on in-memory layers, named `test_req439_…`, `test_req441_…` and `test_req442_…`;
    - the locator on headers, dotted keys, inline tables (line of the enclosing assignment), arrays of tables and multi-line strings, including a key it cannot place (line `None`, no error).
  - Gate: `python -m pytest -q tests/unit/test_req_layered_merge.py tests/unit/test_layers_locate.py`

## 3. Sources

- [ ] 3.1 Load the user, machine and workspace layers into `Config` (REQ-440, REQ-443, REQ-448; design Decisions 1, 3 and 8).
  - `layers.py`:
    - `user_path(env)`, mirroring `schedule.settings_path` with `ORCH_USER_CONFIG` and `user.toml`;
    - `load_layers(orch_toml)`, which builds the layers orch, user, machine and workspace (team and repo come in tasks 3.2 and 3.3).
  - `config.py`: `Config.load` takes `raw` from the merged data and keeps every existing check and attribute. `Config.layers` holds the `Merged` result, and a `LayerError` becomes a `ConfigError` with the same text.
  - `orch.toml`: unknown keys stay as today, and `[schedule]`, `[profiles]` and `[host]` are not merged and are recorded for doctor.
  - `machine.toml`: unknown top-level tables are recorded for doctor and not merged.
  - `schedule.py` reads `[host]`, `[schedule]` and `[profiles]` from the machine layer when a config is loaded, and from its file as today when not (for `orch` commands that load no config). Its checks and messages are unchanged.
  - Files: `src/beads_orch/layers.py`, `src/beads_orch/config.py`, `src/beads_orch/schedule.py`, `tests/unit/test_req_layered_sources.py`, `tests/integration/test_req_layered_config.py`.
  - Verify:
    - (unit) the scenarios of REQ-440, "Gate command in the user file" and "Unknown key in the team file" with a user file standing in for the scope check, "Tool command in the machine file", and "Unknown table in machine.toml" (merge part);
    - (integration) "Unchanged workspace": for each bundled template and the `orch.toml` of the e2e fixture, with no user file and an empty machine file, `Config.raw` equals `tomllib` of the file, and the attributes `general`, `repos`, `roles`, `tools`, `notify`, `gate_shell` and `pipelines` equal those built from that dict (catalog defaults never enter `raw`, design Decision 8);
    - the existing `tests/unit/test_config*.py` and `tests/unit/test_schedule.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_req_layered_sources.py tests/integration/test_req_layered_config.py tests/unit/test_schedule.py tests/unit/test_config.py`

- [ ] 3.2 Add the team scope (REQ-446; design Decision 6).
  - `layers.py`: read `[team]`:
    - the git form: `path`, `rev` (a full commit id; a branch or tag name is rejected) and `file`, read with `git -C <path> show <rev>:<file>` as one argument list, never `fetch`;
    - the package form: `package`, `version` and `file`, through `importlib.metadata.distribution`, with a version comparison and `dist.files`/`locate_file`, never importing the package.
  - Any failure raises `LayerError` naming the form and the pin.
  - Register the feature `team-config` (keys `team`, `applies` only with `[team]`, `check` names an unreadable pin) in `layers.py`.
  - Files: `src/beads_orch/layers.py`, `src/beads_orch/confkeys.py` (the `team.*` keys, class `policy`), `tests/integration/test_req_layered_team.py`.
  - Verify (integration): every scenario of REQ-446, named `test_req446_…`. The git form uses a temporary repo, with a git call log for "No fetch". The package form uses a temporary `.dist-info` directory on `sys.path` whose package `__init__.py` would raise if imported.
  - Gate: `python -m pytest -q tests/integration/test_req_layered_team.py`

- [ ] 3.3 Add the repo file (REQ-445; design Decision 5).
  - `layers.py`:
    - check `repos.*.repo_config` (relative, no `..`, at most 200 characters);
    - read it with `git -C <repo> show <base>:<path>`;
    - prefix its keys with `repos.<db>.`.
    On any problem, drop that repo layer, log `<db>: repo config ignored: <reason>` once per base tip, and record the reason for doctor and `orch config show`. The loop never stops.
  - Register the feature `repo-config` (key `repos.*.repo_config`, `applies` when the base branch holds `.orch/repo.toml` and the repo has no `repo_config`).
  - Files: `src/beads_orch/layers.py`, `src/beads_orch/confkeys.py`, `tests/integration/test_req_layered_repo.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify:
    - (integration) every scenario of REQ-445 and "Repo beats workspace" of REQ-439, "Array replaced" and "Unset" of REQ-441, "Workspace locks a gate command" of REQ-442, "Value check across scopes" of REQ-443 and "Secret in the repo file" of REQ-444, with temporary repos and gates of `orch run --once`;
    - (unit) the `repo-config` feature's coverage line.
  - Gate: `python -m pytest -q tests/integration/test_req_layered_repo.py tests/unit/test_doctor_config_coverage.py`

- [ ] 3.4 Reload all layers together (REQ-447; design Decision 9).
  - `layers.fingerprint(cfg)` covers the file stats, the package team file's stat and the base tips of repos with `repo_config`.
  - `Config.reload_if_changed` compares fingerprints, rebuilds all layers, logs `config reload failed: <source>: <reason>` and keeps the previous configuration on any non-repo layer error. Plugins are still not reloaded.
  - `schedule.reload_if_changed` reads the current config's machine layer when one is loaded.
  - Files: `src/beads_orch/config.py`, `src/beads_orch/layers.py`, `src/beads_orch/schedule.py`, `tests/integration/test_req_layered_reload.py`.
  - Verify (integration): both scenarios of REQ-447, named `test_req447_…`. The existing reload tests (`tests/integration/test_config_*_reload.py`, the office-hours reload tests) pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_req_layered_reload.py tests/integration/test_config_gate_scope_reload.py tests/integration/test_config_roles_reload.py`

## 4. orch config show

- [ ] 4.1 Add `orch config show` (REQ-449 to REQ-452; design Decision 10).
  - `layers.py`: `records(merged, selection) -> list[KeyRecord]`, built from the provenance, and `render_text(records, scopes)`, with control characters masked as `orch prompts show` does. Secret keys get `secret = {"source", "resolves"}` from `secrets.source` and a resolve whose value is dropped, and no value in the record or its overrides.
  - `cli.py`: the `config` command with the subcommand `show` and the options `--repo`, `--role`, `--path`, `--ticket`, `--key`, `--diff` and `--json`, with help for each and completion declarations (repos, roles, tickets, keys from the catalog). It exits 2 for:
    - unknown names, listing the configured ones;
    - a `--path` without a repo in multi-repo mode;
    - a `--ticket` whose repo or role differs from `--repo` or `--role`.
  - `--ticket` reads the ticket with read-only `bd show`, takes the role from its `role:` label (only as a lookup key into `roles`) and takes the paths from `git diff --name-only <target>...<branch>` when the branch exists.
  - The command writes nothing and takes no lock.
  - Files: `src/beads_orch/layers.py`, `src/beads_orch/cli.py`, `tests/unit/test_req_config_show.py`, `tests/integration/test_req_config_show.py`.
  - Verify:
    - (unit) every scenario of REQ-449, REQ-451 and "Same data" of REQ-452, on records, named `test_req449_…`, `test_req451_…` and `test_req452_…`;
    - (integration) every scenario of REQ-450 and "Beside the dispatcher" of REQ-452, with the fake `bd` and a temporary repo, named `test_req450_…` and `test_req452_…`;
    - the existing `tests/unit/test_cli_help.py` and `tests/unit/test_completion_declared.py` pass with the new command.
  - Gate: `python -m pytest -q tests/unit/test_req_config_show.py tests/integration/test_req_config_show.py tests/unit/test_cli_help.py tests/unit/test_completion_declared.py`

## 5. Doctor

- [ ] 5.1 Add the host check `config-layers` (REQ-453).
  - `doctor.py`: register `config-layers`. It gives one line per scope (source and `loaded`/`absent`/`ignored`):
    - `fail` for an ignored repo file or an unreadable team pin, with the reason;
    - `warn` for unknown top-level tables of `machine.toml` and for `[schedule]`, `[profiles]` or `[host]` in `orch.toml`, with the hint naming `machine.toml`;
    - `ok` otherwise.
    Doctor never raises out of it.
  - Files: `src/beads_orch/doctor.py`, `tests/unit/test_doctor_parse.py`, `tests/integration/test_doctor_checks.py`.
  - Verify (integration): the three scenarios of REQ-453 and "Unknown table in machine.toml" of REQ-448, named `test_req453_…`. The registry test lists the new check.
  - Gate: `python -m pytest -q tests/integration/test_doctor_checks.py tests/unit/test_doctor_registry.py tests/unit/test_doctor_parse.py`

## 6. Docs and changelog

- [ ] 6.1 Update the docs.
  - `docs/reference/configuration.md`:
    - a section "Scopes and layers": the order, the sources, the merge rule with `[layer] unset` and `lock`, the trust classes, the repo file, the team file, `user.toml`, and the rollback note of the design's Migration Plan;
    - `docs/_ext/orch_reference.py`: a "scopes" column in the generated key table, from `confkeys.KEYS`.
  - `docs/reference/cli.md`: `orch config show` with its options and the JSON shape.
  - `docs/architecture.md`: the module map entries for `confkeys` and `layers`, and the security model sentence on repo-file gate commands (design Decision 11).
  - `docs/development.md`: `user.toml` beside `machine.toml` in the `beads-orch-config` volume, and which file holds what.
  - `docs/extending.md`: one sentence saying that keys a plugin reads are not in the catalog. Like every key the catalog does not know, they are read from `orch.toml` only, as today, and a user, team or repo file that sets them fails or is ignored (design Decisions 3 and 5).
  - Fragments:
    - `changelog.d/+layered-config.added.md`: "Configuration now has the scopes orch, team, user, machine, workspace, repo and component, in this order. Each key declares the scopes allowed to set it. New: the optional `user.toml`, a pinned team file (`[team]`), a reviewed repo file (`[repos.X] repo_config`), `[layer] unset`/`lock`, and `orch config show`, which prints each effective value with the file and line that set it."
    - `changelog.d/+layered-config.changed.md`: "`machine.toml` may now set the keys the catalog allows at machine scope, such as tool commands and `gate_shell`; other unknown tables stay ignored and `orch doctor` warns about them and about `[schedule]`, `[profiles]` or `[host]` in `orch.toml`."
  - Files: the docs above and the two fragments.
  - Verify (unit): the docs-site, docs-reference and docs-gates checks pass, and `towncrier build --draft --version 0.0.0` after the repo's gate setup shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/unit/test_docs_gates.py`

## 7. Integration

- [ ] 7.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, then `openspec validate layered-config --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–5, that the e2e flow passes unchanged, and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate layered-config --strict`

## Workflow follow-up

- After the release that ships this change and a restart of `orch run` on it, check that `orch doctor` shows `config-layers` as `ok` on this host. Also check that it warns about nothing in `machine.toml`.
- Run `orch config show --diff` and `orch config show --json` on this workspace. Check that every key set in `orch.toml` and `machine.toml` names its file and a line (no `?`), and that no secret value appears. Record keys with line `?` in the follow-up ticket.
- Check the run log of the first day for repeated `config reloaded` lines without a source change. Record their count in the follow-up ticket.
- Ask the user whether this workspace should move personal notification settings into `user.toml`, or opt `beads-orch` into a repo file with `[repos.beads-orch] repo_config`. Both are `orch.toml` changes that use keys this change adds, and both are optional.
