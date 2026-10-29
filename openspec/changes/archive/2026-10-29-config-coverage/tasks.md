# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-338..REQ-341 and the ADR the reserved number ADR-0065; keep them.

All new tests are unit tests. The registry, the check and the built-in features work on in-process objects: a `Config` loaded from a temporary `orch.toml`, or stand-in features. The plugin scenario loads a plugin file in-process through `cli.main(["doctor", ...])`. No process, git or fake is needed, so there is no integration or e2e test. `tests/fakes/` does not change. No existing test changes its expectations, and none is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0065-config-coverage.md`.
  - Content:
    - design Decisions 1–6, their rejected alternatives, the invariants and the risks;
    - the observations of the proposal's Why (the hand-made settings of 0.16.0–0.39.0, the `orch candidates rank` failure reported on `beads-orch-pgi3`);
    - amends ADR-0023 (a new built-in check `config-coverage`, a feature registry for plugins);
    - names the candidate `beads-orch-pgi3` and the requirements REQ-338..REQ-341;
    - says the change is not BREAKING and adds one doctor check and the plugin API `hooks.Feature` / `hooks.register_feature`. It adds no `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, CLI command or option, module or dependency.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style, and "Amended by ADR-0065 (check `config-coverage`, feature registry)" to the status line of ADR-0023.
  - In `docs/security/threat-model.md`, add the index lines REQ-338..REQ-341 with class `spec`, and an assessment paragraph in the style of the ADR-0064 one: no new trust-boundary crossing, no new class of untrusted input, no new `security` REQ, no new `R-` id. Feature descriptors are operator code (built-in or plugin, as plugin checks of ADR-0023). Config values in messages go through `doctor._line`.
  - Files: `docs/adr/0065-config-coverage.md`, `docs/adr/0023-orch-doctor-and-check-registry.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. The feature registry

- [ ] 2.1 `Feature`, `register_feature`, `features` and `has_key` in `hooks.py` (design Decision 1).
  - `hooks.py`:
    - the frozen dataclass `Feature` and the patterns `FEATURE_NAME_RE`, `FEATURE_SINCE_RE` and `FEATURE_KEY_RE` of Decision 1;
    - `FEATURES: list[Feature]`, `register_feature(feature) -> Feature` (validation and `ValueError` messages naming the feature and the field, duplicate names refused, order kept), and `features()` returning a copy;
    - the pure `has_key(raw: dict, path: str) -> bool`.
  - Files: `src/beads_orch/hooks.py`, `tests/unit/test_feature_registry.py` (new).
  - Verify (unit):
    - `test_req338_register_keeps_order_and_copy`: two features come back in order; clearing the returned list leaves the registry unchanged.
    - `test_req338_duplicate`: scenario "Duplicate feature". The first registration stays, the second raises `ValueError` naming the name.
    - `test_req338_malformed`, parametrized over a bad name, `since = "soon"`, `since = ""`, the key `roles..rank`, no keys, nine keys, empty `docs`, `docs` with a line break, an empty `summary`, and `check = 3`: scenario "Malformed descriptor". Each raises `ValueError` naming the field, and nothing is registered.
    - `test_req338_has_key`, parametrized:
      - `roles.rank` with and without the table;
      - `repos.*.pipeline` with one of two repos having it;
      - `repos.*.pipeline.steps`;
      - a path through a non-table value (`notify.ntfy_url.x`) → `False`;
      - `*` on an empty table → `False`;
      - a key present with value `false` → `True`.
    - The registry tests save and restore `hooks.FEATURES` like `tests/unit/test_doctor_registry.py` does with `doctor._REGISTRY`.
  - TEST: `python -m pytest -q tests/unit/test_feature_registry.py`

## 3. The doctor check

- [ ] 3.1 The host check `config-coverage` (design Decisions 2, 3 and 4).
  - `doctor.py`:
    - `_config_coverage(ctx)` with the order, messages and hints of Decision 2 and the containment of Decision 3 (`bool` for `applies` and `configured`, a list of `str` for `check`);
    - registered as a built-in `Check("config-coverage", "host", ...)` right after `role-catalog`;
    - `from . import pipeline as _pipeline  # noqa: F401  (registers the built-in features)` next to the `strategies` import.
  - Files: `src/beads_orch/doctor.py`, `tests/unit/test_doctor_config_coverage.py` (new).
  - Verify (unit, with stand-in features on a saved and restored `hooks.FEATURES` and a `Config` loaded from a temporary `orch.toml`):
    - `test_req339_missing`: a feature with key `tools.cache` on a config without it gives one `warn` whose message holds the name, `since` and summary, and whose hint holds `tools.cache` and the docs.
    - `test_req339_not_applicable`: `applies` returning `False` gives no line, and the `ok` line counts it as not applicable.
    - `test_req339_ok_counts`: scenario "Everything set up". The message is `<c> features set up, <n> not applicable`.
    - `test_req339_never_fail`: with missing, inconsistent and raising features at once, no line of the check is `fail`, and `doctor.run` with `only=["config-coverage"]` gives only `ok`/`warn` lines.
    - `test_req340_check_problems`: each string of `check` gives one `warn` line `<name>: <problem>`; `check` is not called for a feature that is not configured.
    - `test_req340_contained`, parametrized over `configured` raising `KeyError`, `applies` returning `"yes"` and `check` returning `[1]`: scenario "Raising plugin feature". One `warn` line names the feature (and `KeyError` for the first case), and a second, valid feature still gets its line.
    - `test_req339_cleaned`: a summary with an ESC character shows `?` in the line.
    - The existing `tests/unit/test_doctor_registry.py` keeps passing; `orch doctor --list` shows `config-coverage`.
  - TEST: `python -m pytest -q tests/unit/test_doctor_config_coverage.py tests/unit/test_doctor_registry.py tests/unit/test_feature_registry.py`

## 4. Built-in features

- [ ] 4.1 Register the five built-in features (design Decision 5).
  - `candidates.py`: `candidate-ranking`.
  - `pipeline.py`: `change-pipeline` and `follow-up`.
  - `gitops.py`: `gate-scope`.
  - `notify.py`: `notifications`.
  - Each is a module-level `hooks.register_feature(Feature(...))` with the keys, `since`, `applies`, `configured` and `check` of the Decision 5 table. The `docs` pointer names the section of `docs/extending.md` (for `notifications`, the `[notify]` part of `README.md`).
  - Files: `src/beads_orch/candidates.py`, `src/beads_orch/pipeline.py`, `src/beads_orch/gitops.py`, `src/beads_orch/notify.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit, `Config` loaded from small temporary `orch.toml` files, with `doctor.run(..., only=["config-coverage"])`):
    - `test_req341_registered`: `[f.name for f in hooks.features()]` holds the five names after `import beads_orch.doctor`.
    - `test_req341_since_in_changelog`: each built-in `since` is a `## [<since>]` heading of `CHANGELOG.md`.
    - `test_req339_missing_rank_role`: scenario "Missing rank role".
    - `test_req339_gate_scope_not_applicable`: scenario "Feature that does not apply". Also, with `integration_branches = true` on one of two repos, a missing `integration_test_command` there gives a `gate-scope` warning.
    - `test_req340_propose_without_ranking`: scenario "Propose step without ranking".
    - `test_req341_release_without_follow_up`: scenario "Release without follow-up". With `follow-up` after `release`, no line names `follow-up`.
    - `test_req341_notify_hook_counts`: scenario "Notify hook counts", with a hook added to a saved and restored `hooks.HOOKS["notify"]`.
    - `test_req341_rank_role_other_kind`: scenario "Rank role of another kind".
    - A config of this repo's shape (rank role, pipeline with `release` and `follow-up`, `integration_test_command` where `integration_branches = true`, `ntfy_url`) gives the `ok` line.
  - TEST: `python -m pytest -q tests/unit/test_doctor_config_coverage.py`

- [ ] 4.2 A plugin feature in `orch doctor` (design Decision 1).
  - Files: `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit): `test_req338_plugin_feature` covers scenario "Plugin feature". A plugin file in the temporary workspace, listed in `[plugins] files`, registers `remote-cache` with key `tools.cache`. `cli.main(["--config", <path>, "doctor", "--only", "config-coverage"])` prints a `warn` line naming `remote-cache`. The test resets `hooks._loaded` and restores `hooks.FEATURES` afterwards.
  - TEST: `python -m pytest -q tests/unit/test_doctor_config_coverage.py`

## 5. Docs

- [ ] 5.1 Update the user docs and add the fragment.
  - `docs/extending.md`:
    - in "3. Plugins: new kinds and hooks", a short part "Plugin features" with an example `hooks.register_feature(hooks.Feature(...))` and the rule of Decision 6;
    - a paragraph on the `config-coverage` check after the role catalog's "Doctor checks" paragraph: its messages, that it only warns, and the five built-in features;
    - "Migration: none".
  - `docs/architecture.md`: the `hooks.py` line of the module map adds the feature registry, and the `doctor.py` line adds `config-coverage`.
  - `openspec/config.yaml`: the `design` rule of Decision 6 (a change that adds an opt-in `orch.toml` setting registers a `Feature` in the module that implements it).
  - `changelog.d/+config-coverage.added.md`: one `added` fragment ("`orch doctor` warns about features of the installed orch that `orch.toml` does not set up (check `config-coverage`): candidate ranking, the change pipeline, the `follow-up` step, gate scopes and notifications; plugins can register their own features with `hooks.register_feature`.").
  - Files: `docs/extending.md`, `docs/architecture.md`, `openspec/config.yaml`, `changelog.d/+config-coverage.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under added. The existing doc tests pass (unit, plus `tests/integration/test_extending.py`).
  - TEST: `python -m pytest -q tests/unit tests/integration/test_extending.py`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate config-coverage --strict`.
  - Check that every scenario of the delta spec has a test named in tasks 2–4, and that the docs build passes.
  - Run `orch doctor --only config-coverage` against a temporary copy of the test config (not a real workspace) and check that it exits 0.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate config-coverage --strict`

## Workflow follow-up

- Close candidate `beads-orch-pgi3` with the change (pipeline step `close-candidates`).
- After the release that ships `config-coverage`, and after `orch run` restarted on it, run `orch doctor --only config-coverage` in this workspace. Add any setting it reports as missing that this repo wants, as a reviewed ticket, or record why the warning stays.
- At the next change that adds an opt-in `orch.toml` setting, check that its proposal registers a feature for it (Decision 6).
