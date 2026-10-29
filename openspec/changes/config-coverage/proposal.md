# Proposal

## Why

- **Opt-in features need hand-made `orch.toml` edits that nothing checks.** Since 0.16.0 almost every release added a feature that stays off until the operator adds settings by hand: candidate ranking (`[roles.rank]`, `[candidates]`, 0.16.0), the change pipeline (`[repos.<db>.pipeline]`, 0.17.0), role descriptions (0.18.0), `integration_test_command` for gate scopes (0.19.0), the `follow-up` step (0.39.0). Each change listed these edits in the "Workflow follow-up" of its `tasks.md`, so they reach the operator only as text.
- **A missed setting fails silently or late.** `orch candidates rank` failed because `[roles.rank]` was missing (user report on `beads-orch-pgi3`, 2026-10-20). `orch.toml` is still valid without the setting, so `Config.load` and the `config` doctor check stay quiet. A pipeline with a `propose` step also loads without a rank role. It then waits with `no candidate ranking yet` (`pipeline.next_batch`).
- **Only one doctor check knows about a feature's settings.** `role-catalog` warns about plannable roles without a description. No other check compares the config with what the installed version offers.
- **No saving is claimed.** The change adds warnings. It claims no time or process saving.

This change takes the candidate `beads-orch-pgi3`.

Candidates: beads-orch-pgi3

## What Changes

- **A feature registry next to the other extension points.** `hooks.py` gets the frozen dataclass `Feature` and `hooks.register_feature(feature)`. A feature has:
  - a name;
  - `since`, the version that added it;
  - `keys`, the `orch.toml` paths that turn it on;
  - `docs`, a pointer to its documentation;
  - a one-line `summary`;
  - three optional functions of the loaded `Config`: `applies` (does the feature matter for this workspace), `configured` (default: one of `keys` is present) and `check` (consistency problems of settings that belong together).
  - Registration works like `doctor.register`: in order, unique names, a `ValueError` for a duplicate or malformed descriptor.
  - Each built-in feature is registered in the module that implements it. A plugin registers its own the same way.
- **A new host doctor check `config-coverage`.** It runs every registered feature that applies:
  - a feature that is not configured gives a `warn` line naming the feature, its version and summary, with a hint naming the keys and the docs;
  - each consistency problem gives a `warn` line;
  - a feature function that raises or returns a wrong type gives a `warn` line naming the feature, and the other features still run;
  - without such lines it reports `ok` with the counts.
  - The check never fails, so `orch doctor` keeps its exit code.
- **Five built-in features:**
  - `candidate-ranking` (`candidates.py`): `[roles.rank]` / `[candidates] role`. It also warns about a role `rank` whose kind is not `rank` when `[candidates]` is absent.
  - `change-pipeline` (`pipeline.py`): `[repos.<db>.pipeline]`. It warns about a `propose` step without a rank role.
  - `follow-up` (`pipeline.py`): the step `follow-up` in each pipeline that has `release`.
  - `gate-scope` (`gitops.py`): `integration_test_command` in each repo with `integration_branches = true`.
  - `notifications` (`notify.py`): `[notify] ntfy_url` or a plugin `notify` hook.
- **Rule for later changes.** A change that adds an opt-in `orch.toml` setting registers a feature for it in the module that implements it (`openspec/config.yaml` and `docs/extending.md`).
- **Docs:** ADR-0065 and its line in `docs/decisions.md`; the REQ index lines in `docs/security/threat-model.md`; the doctor and plugin sections of `docs/extending.md`; the `hooks` line of the module map in `docs/architecture.md`; one `added` fragment.

New: the doctor check `config-coverage` and the plugin API `hooks.Feature` / `hooks.register_feature`. No new `orch.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command or option, module of `beads_orch` or dependency. Not BREAKING: the check only adds `warn` lines, and `orch doctor` exits as before.

Out of scope:
- Role descriptions. The existing `role-catalog` check already covers them, and this change does not duplicate it.
- Writing `orch.toml`. orch never edits it; the hint says what to add.
- A `fail` for a missing feature, and a switch to silence one warning. Features stay opt-in.
- Running the check in preflight at `orch run` start, and a `--features` listing.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `workspace-doctor`:
  - features register their config coverage (REQ-338);
  - the `config-coverage` check reports missing settings (REQ-339);
  - it reports inconsistent settings and contains feature errors (REQ-340);
  - the built-in features are registered (REQ-341).

## Impact

- **Code:**
  - `hooks.py`: `Feature`, `FEATURES`, `register_feature`, `features()`, the pure helper `has_key(raw, path)`.
  - `doctor.py`: the check `config-coverage`, and an import of `pipeline` so that the built-in features are registered before it runs.
  - `candidates.py`, `pipeline.py`, `gitops.py`, `notify.py`: one `register_feature` call each (two in `pipeline.py`).
- **Tests:** offline, in `tests/unit`: the registry, the check with stand-in features, the built-in features against small configs, a plugin file loaded by `orch doctor`. No integration or e2e test. `tests/fakes/` unchanged. No existing test changes its expectations.
- **Docs:** ADR-0065, `docs/decisions.md`, `docs/security/threat-model.md`, `docs/extending.md`, `docs/architecture.md`, `openspec/config.yaml`, `changelog.d/+config-coverage.added.md`.
- **Invariants:**
  - The check reads the loaded config and the registries only. It writes nothing and runs no command.
  - Hooks never stopping the loop is untouched: features run only in `orch doctor`, never in `orch run`.
  - No push, merge or branch move.
