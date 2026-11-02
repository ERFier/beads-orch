# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command. Keep these reserved ids: ADDED requirements REQ-494 to REQ-497 (`mechanism-guide`) and REQ-498 (`workspace-doctor`), ADR number ADR-0095. The MODIFIED requirements keep their names, existing scenarios and existing test mapping: workspace-doctor "Features register their config coverage" and "Doctor reports features the config does not set up"; docs-site "The site has the agreed sections", "The CLI reference is generated", "The configuration reference is generated" and "The prompt and role reference is generated".

Where the tests go:
- **Unit:** everything. Feature field validation and `builtin_features()`, the coverage skip, the guide check over synthetic pages and over the real `docs/guide/how/`, the generator links, the prompt rule lines and the navigation are in-process.
- **Integration:** none new. `builtin_features()` in a fresh process is checked with `subprocess` only if an in-process check cannot show that `cli` was not imported; prefer clearing `sys.modules` in a fixture.
- **e2e:** none. No loop behaviour changes. `tests/e2e/test_pipeline_propose.py` and `tests/e2e/test_doctor.py` must pass unchanged.

No test may call a real model or a real `bd`. No existing test is weakened or removed; `test_req306_navigation` is extended to eight sections, not loosened.

New features get `since` = the version of the next release (the first `## [x.y.z]` that `towncrier` will write after `0.46.0` in `CHANGELOG.md`, today `0.47.0`; check it when the task runs).

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0095-mechanism-guide.md` and the requirement index lines.
  - Content: design Decisions 1–9 with their rejected alternatives; the observations of the proposal's Why (sizes and mention counts measured on 2026-11-01, the 11 registered features and their `docs` pointers); the risks (stale content, parallel changes colliding on the check, the exemption list); that no saving is claimed; the candidate `beads-orch-ts27`, REQ-494 to REQ-498 and the modified requirements.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0095` and the areas `docs` and `doctor`. Do not create a decisions file (ADR-0074).
  - `docs/security/security-requirements.md`: index lines in class `spec` for REQ-494 to REQ-497 (`mechanism-guide: <requirement name>`) and REQ-498 (`workspace-doctor: The built-in mechanisms are registered as default-on features`). No threat-model or risk entry: descriptors are code and the guide is static (design "Context").
  - Files: `docs/adr/0095-mechanism-guide.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Registry

- [ ] 2.1 Add the feature fields and `builtin_features()` (modified "Features register their config coverage", design Decisions 2, 3 and 5).
  - `hooks.Feature`: `default_on: bool = False`, `tunes: tuple[str, ...] = ()`, `commands: tuple[str, ...] = ()`, `prompts: tuple[str, ...] = ()`, after the existing fields so positional plugin calls keep working.
  - `register_feature`: `keys` 0..8 when `default_on`, else 1..8; `tunes` 0..16 paths matching `FEATURE_KEY_RE`; `commands` 0..8 matching `[a-z][a-z0-9-]{0,39}`; `prompts` 0..8 matching `[a-z0-9-]{1,40}\.md`; `default_on` a `bool`. Each error names the feature and the field.
  - `register_feature(feature, *, module=None)`: a built-in call passes `module=__name__`; the registry keeps the module per feature name in a private dict.
  - `BUILTIN_FEATURE_MODULES` (the modules registering built-in features today: `beads_orch.candidates`, `.notify`, `.containers`, `.kinds`, `.pipeline`, `.reviewreq`, `.layers`, `.gatebackends`, `.gitops`); `builtin_features()` imports them with `importlib.import_module` and returns the features registered with a module of that list, in registration order. It never calls `load_plugins`. A module that registers a built-in feature and is not in the list fails the check of task 5.1 (its feature is missing from `builtin_features()` while its guide page names it).
  - `features_of_key(path, features)`: the matching rule of Decision 3.
  - Files: `src/beads_orch/hooks.py`, the nine registering modules (only `module=__name__`), `tests/unit/test_feature_registry.py`.
  - Verify (unit): "Malformed new field", "Default-on feature without keys", "Plugin feature without the new fields" and "All built-in features" as `test_req338_…` in `tests/unit/test_feature_registry.py` (the last one with the nine modules and `beads_orch.cli` removed from `sys.modules` in a fixture that restores them); `features_of_key` with exact, prefix and `*` cases. The existing scenarios still pass.
  - Gate: `python -m pytest -q tests/unit/test_feature_registry.py tests/unit/test_doctor_config_coverage.py tests/unit/test_req_layered_catalog.py`

- [ ] 2.2 Skip default-on features in `config-coverage` (modified "Doctor reports features the config does not set up").
  - `doctor._config_coverage`: `continue` before `applies` for a feature with `default_on`; the `ok` line keeps its wording and counts.
  - Files: `src/beads_orch/doctor.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit): "Default-on feature" as `test_req339_…` with a registered default-on feature whose `applies`, `configured` and `check` raise if called; the existing scenarios still pass.
  - Gate: `python -m pytest -q tests/unit/test_doctor_config_coverage.py`

## 3. Site section

- [ ] 3.1 Add the "How orch works" navigation section (modified "The site has the agreed sections").
  - `docs/index.md`: a toctree with caption `How orch works` after `Workflows`, with `:glob:` and `/docs/guide/how/*`; a one-line pointer to it in `docs/guide/getting-started.md`.
  - `tests/unit/test_docs_site.py`: `CAPTIONS` with the eighth caption; "Guide page in the navigation".
  - Files: `docs/index.md`, `docs/guide/getting-started.md`, `tests/unit/test_docs_site.py`.
  - Verify (unit): "Navigation" and "Guide page in the navigation" as `test_req306_…`; the Workflows entries stay as they are.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py`

## 4. Guide pages and registrations

Each task writes the pages of its group in the shape of Decision 1 (five headings, `Features:` line, at most 4 096 bytes, links to `docs/reference/configuration.md`, `docs/reference/cli.md` and an ADR or spec) and registers or updates the features of design Decision 8 in the module that implements each mechanism, with `module=__name__`, `docs` starting with the page, and `tunes`, `commands` and `prompts`. Write from the code, the ADRs and the specs, in plain words; link instead of copying paragraphs from `docs/extending.md`, `docs/architecture.md` or the workflow pages. Each task adds its pages to the "How orch works" toctree (task 3.1 creates it).

- [ ] 4.1 Dispatch pages (REQ-494, REQ-498): `dispatch.md` (`parallel-dispatch`, `schedule-profiles`), `dispatch-order.md` (`expedite`), `pauses.md` (`provider-pause`), `retries.md` (`retries-and-replans`), `roles-and-tools.md` (`roles-and-tools`), `model-tiers.md` (`model-tiers`, existing).
  - Files: the six pages, `docs/index.md`, the implementing modules (for example `pool.py`, `schedule.py`, `dispatch` code in `orch.py`/`kinds.py`, `strategies.py`), `kinds.py` (`model-tiers` `docs`), `tests/unit/test_feature_registry.py`.
  - Verify (unit): "Registered mechanisms" for the features of this task as `test_req498_…`.
  - Gate: `python -m pytest -q tests/unit/test_feature_registry.py tests/unit/test_doctor_config_coverage.py tests/unit/test_docs_site.py`

- [ ] 4.2 Gate pages (REQ-494, REQ-498): `gate.md` (`acceptance-gate`, `gate-backends` existing), `flaky-tests.md` (`flaky-tests`), `gate-debt.md` (`gate-debt`), `test-budget.md` (`test-budget`), `integration-branches.md` (`integration-branches`, `gate-scope` existing).
  - Files: the five pages, `docs/index.md`, the implementing modules (for example `gitops.py`, `gatebackends.py`, the gate-debt and test-budget modules), `tests/unit/test_feature_registry.py`, `tests/unit/test_doctor_config_coverage.py` (hint now names the guide page).
  - Verify (unit): "Gate debt registered" and the features of this task in "Registered mechanisms" as `test_req498_…`.
  - Gate: `python -m pytest -q tests/unit/test_feature_registry.py tests/unit/test_doctor_config_coverage.py tests/unit/test_config_gate_backends.py tests/unit/test_docs_site.py`

- [ ] 4.3 Review and approval pages (REQ-494, REQ-498): `review.md` (`review`), `merge-approval.md` (`merge-approval`), `review-requests.md` (`review-requests` existing), `questions-and-answers.md` (`questions`), `threat-modelling.md` (`threat-modelling`).
  - Files: the five pages, `docs/index.md`, the implementing modules, `reviewreq.py` (`docs`), `tests/unit/test_feature_registry.py`.
  - Verify (unit): the features of this task in "Registered mechanisms" as `test_req498_…`.
  - Gate: `python -m pytest -q tests/unit/test_feature_registry.py tests/unit/test_doctor_config_coverage.py tests/unit/test_docs_site.py`

- [ ] 4.4 Change and candidate pages (REQ-494, REQ-498): `change-pipeline.md` (`change-pipeline`, `follow-up` existing; the release step is a section of it), `candidates.md` (`candidate-ranking` existing), `decision-records.md` (`decision-records`), `id-allocation.md` (`id-allocation`).
  - Files: the four pages, `docs/index.md`, `pipeline.py`, `candidates.py`, the decision-record and id modules, `tests/unit/test_feature_registry.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit): "Doctor hint names the guide page" and the features of this task in "Registered mechanisms" as `test_req498_…`.
  - Gate: `python -m pytest -q tests/unit/test_feature_registry.py tests/unit/test_doctor_config_coverage.py tests/unit/test_docs_site.py`

- [ ] 4.5 Operating and setup pages (REQ-494, REQ-498): `state-in-beads.md` (`state-in-beads`), `flow-graph.md` (`flow-graph`), `doctor.md` (`doctor`), `run-journal.md` (`run-journal`), `notifications.md` (`notifications` existing), `container-engine.md` (`container-engine` existing), `layered-config.md` (`team-config`, `repo-config` existing), `secrets.md` (`secrets`), `prompts-and-plugins.md` (`prompt-overrides`, `plugins`).
  - Files: the nine pages, `docs/index.md`, the implementing modules (`notify.py`, `containers.py`, `layers.py` for `docs`), `tests/unit/test_feature_registry.py`, `tests/unit/test_containers.py` if it pins `docs`.
  - Verify (unit): the features of this task in "Registered mechanisms" and "Doctor output for a plain workspace" as `test_req498_…`.
  - Gate: `python -m pytest -q tests/unit/test_feature_registry.py tests/unit/test_doctor_config_coverage.py tests/unit/test_containers.py tests/unit/test_docs_site.py`

## 5. Check and references

- [ ] 5.1 Add the guide check (REQ-494, REQ-495, REQ-496, design Decision 6).
  - `tests/unit/test_mechanism_guide.py` (new): a pure function `guide_problems(pages: dict[str, str], features, commands, catalog, prompts, exempt) -> list[str]` and one test that runs it over the real tree (`builtin_features()`, `docs/guide/how/*.md`, `cli.build_parser()`, `confkeys.KEYS`, the bundled prompts) and asserts no problem. `EXEMPT` maps each exempt command, key or prompt to its reason (Decision 6).
  - Fix every page, registration or exemption the real-tree test reports.
  - Files: `tests/unit/test_mechanism_guide.py`, the pages, registrations and modules it reports.
  - Verify (unit): every scenario of REQ-494, REQ-495 and REQ-496 on synthetic inputs as `test_req494_…`, `test_req495_…` and `test_req496_…`, plus the real-tree pass.
  - Gate: `python -m pytest -q tests/unit/test_mechanism_guide.py tests/unit/test_feature_registry.py`

- [ ] 5.2 Link the generated references to the guide (modified CLI, configuration and prompt reference requirements, design Decision 7).
  - `docs/_ext/orch_reference.py`: `cli_markdown`, `config_markdown` and `prompts_markdown` take the features (default `hooks.builtin_features()`) and write the guide links; titles come from the page's `#` line.
  - `docs/reference/configuration.md` and `docs/reference/prompts.md`: one sentence each that the Guide column links the short page.
  - Files: `docs/_ext/orch_reference.py`, `docs/reference/configuration.md`, `docs/reference/prompts.md`, `tests/unit/test_docs_reference.py`.
  - Verify (unit): "Guide link of a command", "Guide column", "Key of no feature" and the extended "Role prompt" and "Input fragment" as `test_req309_…`/`test_req310_…`/`test_req311_…` (the existing numbers of those requirements in `tests/unit/test_docs_reference.py`), with synthetic features; the existing scenarios still pass. `test_req310_config_stand_in_comment_keeps_five_columns` checks six columns now: the requirement adds the Guide column, the stand-in check itself stays.
  - Gate: `python -m pytest -q tests/unit/test_docs_reference.py tests/unit/test_docs_site.py`

## 6. Keeping it current

- [ ] 6.1 Add the guide rule to the proposer and planner prompts and this repo's OpenSpec config (REQ-497, design Decision 9).
  - `src/beads_orch/prompts/proposer.md` and `src/beads_orch/prompts/planner.md`: one rule line each below the first line; first lines unchanged.
  - `openspec/config.yaml`: the same rule under `rules.proposal` and `rules.tasks`.
  - Files: the two prompts, `openspec/config.yaml`, `tests/unit/test_proposer_prompt.py`, `tests/unit/test_prompts.py` (or the planner prompt test that exists).
  - Verify (unit): "Rendered proposer prompt" and "Rendered planner prompt" as `test_req497_…`. (e2e, existing): "Fake agent still recognises the roles" by `tests/e2e/test_pipeline_propose.py` passing unchanged.
  - Gate: `python -m pytest -q tests/unit/test_proposer_prompt.py tests/unit/test_prompts.py tests/unit/test_req_prompt_rules.py tests/e2e/test_pipeline_propose.py`

- [ ] 6.2 Update the docs and the changelog.
  - `docs/extending.md`: the feature fields `default_on`, `tunes`, `commands`, `prompts` and `module` for plugin authors, and that a plugin's `docs` is free text.
  - `docs/architecture.md`: the guide check next to the generated-reference checks; `hooks.builtin_features()` in the module map line of `hooks.py`.
  - `docs/guide/operations.md` and the other workflow pages: one link each to the matching guide pages where they already name a mechanism; no paragraph moves.
  - Fragment `changelog.d/+docs-guide.added.md`: "The docs have a "How orch works" section with a short page per mechanism; `orch doctor` hints and the generated CLI, configuration and prompt references link to it."
  - Files: the docs above and the fragment.
  - Verify (unit): the docs-site and docs-reference checks pass. After the repo's gate setup, `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/unit/test_extending.py`

## 7. Integration

- [ ] 7.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate docs-guide --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–6, that `orch doctor` on the bundled templates shows the same `config-coverage` lines as before apart from the guide pages in hints, and that the existing e2e flows pass unchanged.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate docs-guide --strict`

## Workflow follow-up

- After the release that ships this change, build the site (`sphinx-build`, the docs extra) and read three guide pages next to `docs/extending.md`; file a candidate for any page that is wrong or longer to understand than the reference.
- Run `orch doctor` in this workspace and check that `config-coverage` names no default-on feature and that its hints lead to the guide pages.
- Count the mentions measured in the proposal's Why (gate debt, test budget, flaky, admission, follow-up, ranking, expedite, release) in `docs/guide/` again and record them on `beads-orch-ts27`.
- Check whether `agent-context` (or any change merged after this one) mapped its new commands, keys and prompts to features; file a candidate if the exemption list grew without a covering page.
