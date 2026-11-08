# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command.

Reserved ids:
- ADDED requirements REQ-684, REQ-685 and REQ-686 (new capability `fix-command`);
- ADR number ADR-0160.

If a function this file names (for example `process_work`'s commit sites, `_gate_once` or `_check_gate_keys`) moved on develop before a task starts, the task uses the new place and says so in the PR.

Where the tests go:
- **Unit:** the config check, the catalog default and template line, the feature registration, `run_fix` without a key (no process start, through a monkeypatched `_gate_once`).
- **Integration:** `process_work` with the fake agent, the fake `bd` and temporary git repos (the fixer's changes in the commit, setup, a failing fixer, the defect path, a resolution ticket, a failed result), and the doctor probe.
- **e2e:** none. No loop behaviour needs a whole program run that the integration tier cannot show.

No test may call a real model or a real `bd`. Requirement tests are named `test_req<n>_…`. No test is weakened or removed. A fix command in a test is plain shell (`sed`, `touch`, `test`), never a real formatter.

Task order:
- 2.1 depends on 1.1.
- 3.1 depends on 2.1.
- 4.1 depends on 3.1.
- 5.1 depends on 2.1.
- 6.1 depends on 3.1.
- 7.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0160-fix-command.md` and the security index.
  - The ADR records design Decisions 1–5 with their rejected alternatives, the invariants and the risks. It states the facts of the proposal's Why (the 2026-11-08 attempt-failure counts by cause for `impl-simple` and `impl-complex`, and the failure rates per tool), names the candidate `beads-orch-1agv2` (full), REQ-684 to REQ-686 and the key `repos.*.fix_command`, and says that no saving is claimed until the Workflow follow-up measures it.
  - It says that the fix command is a second configured command, after the pipeline commands of ADR-0026 Decision 5, that runs through the gate shell, and that its text comes only from `orch.toml`.
  - `docs/security/security-requirements.md`: the index lines `| REQ-684 | spec | fix-command: A repo's fix command runs before the agent's commit |`, `| REQ-685 | spec | fix-command: A failing fix command never fails the run |` and `| REQ-686 | spec | fix-command: fix_command is validated, probed and registered |`. Add one mapping paragraph: they are the ADDED requirements of `fix-command` (class `spec`), status **planned**. No risk, STRIDE row or `security` REQ is added, because the command comes only from `orch.toml` and runs where the attempt gate already runs the agent's code.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0160` and the areas `gate` and `config`.
  - Files: `docs/adr/0160-fix-command.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index, docs-site and spec checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py tests/unit/test_specs.py`

## 2. Key, check and feature

- [ ] 2.1 Add the key `repos.*.fix_command`, its check and the feature `fix-command` (REQ-686; design Decisions 1 and 5).
  - `confkeys.py`: `Key("repos.*.fix_command", "gate", default="", help="Autofix command before each agent commit.", since=<next version>)`, next to `attempt_check_command`.
  - `config.py`: `_check_gate_keys` rejects a non-string `fix_command` with the message form of the other gate commands (repo and key named).
  - `gitops.py`: `register_feature(Feature("fix-command", since=<next version>, keys=("repos.*.fix_command",), docs="docs/guide/how/fix-command.md, docs/reference/configuration.md", summary="a per-repo autofix command runs before each agent commit"), module=__name__)`.
  - `docs/guide/how/fix-command.md` (new, under the 4096-byte guard, in the form of the other pages): what it does, when it acts (after a committed `done` or `defect` result, before the commit; not after `failed`, not for reviews), what you see (the log and history line of a failing fixer; the fixer's changes in the agent's commit), what you can decide (`fix_command`, `gate_setup`, `general.gate_shell`, `general.timeout_s`; an example `ruff check --fix --exit-zero . && ruff format .` and `gofmt -w .`; run it once on the base first; a hanging fixer holds the run up to `timeout_s`), and Details (ADR-0160 and the spec `fix-command`). This page is created here because the feature's `docs` must exist for the feature-coverage guard.
  - `templates/orch.toml` and `templates/orch-workspace.toml`: a comment line `# fix_command: autofix before each agent commit; a failure is logged, the attempt gate decides` with the other gate key comments, and a commented example `# fix_command = "ruff check --fix --exit-zero . && ruff format ."`.
  - Tests:
    - unit `test_req686_…` in `tests/unit/test_config.py`: the "Non-string value" scenario, parametrized with the existing `attempt_check_command` cases where they fit;
    - in `tests/unit/test_confkeys_defaults.py`: the default `""`; the template line is covered by the existing template checks of `tests/unit/test_req_layered_catalog.py`;
    - unit `test_req686_…` in `tests/unit/test_feature_registry.py`: the "Feature registered" scenario.
  - Files: `src/beads_orch/confkeys.py`, `src/beads_orch/config.py`, `src/beads_orch/gitops.py`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `docs/guide/how/fix-command.md`, `tests/unit/test_config.py`, `tests/unit/test_confkeys_defaults.py`, `tests/unit/test_feature_registry.py`.
  - Verify (unit): the tests above, the template catalog checks, the feature-coverage guard, the doctor config coverage and the configuration reference pass.
  - Gate: `python -m pytest -q tests/unit/test_config.py tests/unit/test_confkeys_defaults.py tests/unit/test_feature_registry.py tests/unit/test_mechanism_guide.py tests/unit/test_doctor_config_coverage.py tests/unit/test_docs_reference.py tests/unit/test_req_layered_catalog.py && mypy`

## 3. Run the fix command

- [ ] 3.1 Add `gitops.run_fix` and call it in `kinds.process_work` (REQ-684, REQ-685; design Decisions 2, 3 and 4).
  - `gitops.py`: `run_fix(db, path, ticket) -> str | None`. Without a non-empty string `fix_command` it returns `None` and starts no process. Otherwise it calls `_gate_once(db, path, gate_setup, fix_command, timeout_s, ticket=ticket)` without a stage and without a check, and returns `None` on success or the cause `exit N`, `timed out` or `gate_setup failed`. It writes no journal gate line, no `last_gate` and no fingerprint.
  - `kinds.py` (`process_work`): call `run_fix` right before the `commit_all` of the `defect` path, and on the `done` path after the unresolved-merge check and right before `commit_all`. On a cause, log `<tid>: fix command failed (<cause>)` and append `Fix command failed (<cause>)` to `st["history"]`; then continue unchanged.
  - Tests:
    - unit in `tests/unit/test_gate.py`: `run_fix` with no key and with `""` calls no `_gate_once` (the "Key missing or empty" scenario as `test_req684_…`);
    - integration `tests/integration/test_req_fix_command.py` (fake agent, fake `bd`, temporary git repos, through `process_work`): each REQ-684 scenario except "Key missing or empty" as `test_req684_…`, and both REQ-685 scenarios as `test_req685_…`, including that no attempt is counted for the fixer.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/kinds.py`, `tests/unit/test_gate.py`, `tests/integration/test_req_fix_command.py`.
  - Verify (unit, integration): the tests above and the existing gate and integration-conflict tests pass.
  - Gate: `python -m pytest -q tests/unit/test_gate.py tests/integration/test_req_fix_command.py tests/integration/test_req_gate_output.py tests/integration/test_req_gate_rerun.py tests/integration/test_req_integration_conflicts.py && mypy`

## 4. Doctor probe

- [ ] 4.1 Probe the fix command in `orch doctor --gate` (REQ-686; design Decision 5).
  - `doctor.py`: add `fix_command` to `_GATE_FIELDS`.
  - Tests: integration `test_req686_…` in `tests/integration/test_doctor_gate_live.py`: the "Doctor probes the fix command" scenario, next to `test_req238_b_doctor_probes_attempt_check_command`.
  - Files: `src/beads_orch/doctor.py`, `tests/integration/test_doctor_gate_live.py`.
  - Verify (integration): the doctor gate tests pass.
  - Gate: `python -m pytest -q tests/integration/test_doctor_gate_live.py tests/integration/test_doctor_gate.py`

## 5. Docs

- [ ] 5.1 Update the gate page and the reference prose.
  - `docs/guide/how/gate.md`: one sentence under "When it acts" that a repo's `fix_command` runs before the commit the attempt gate tests, linking [The fix command](fix-command.md). The page stays under the 4096-byte guard.
  - `docs/extending.md`: `fix_command` in the gate keys section (string, default `""`; when it runs; a failure is logged and never fails the run; it is not a gate and is not reused or journaled as one).
  - `docs/architecture.md`: the run sequence names the fix command before the commit, and the security model names it next to the gate and the pipeline commands as a command from `orch.toml` run through the gate shell.
  - Files: `docs/guide/how/gate.md`, `docs/extending.md`, `docs/architecture.md`.
  - Verify (unit): the mechanism-guide, docs-site and gate-docs checks pass.
  - Gate: `python -m pytest -q tests/unit/test_mechanism_guide.py tests/unit/test_docs_site.py tests/unit/test_docs_gates.py`

## 6. Changelog

- [ ] 6.1 Add the changelog fragment.
  - Add `changelog.d/+<ticket>.added.md`, where `<ticket>` is this task's ticket id: the new optional `[repos.<db>] fix_command` runs a formatter or autofix in the ticket's worktree before orch commits an agent's work; its changes are part of the commit, a failure is logged and the attempt gate still decides; `orch doctor --gate` probes it.
  - Files: `changelog.d/+<ticket>.added.md`.
  - Verify (unit): the changelog draft builds.
  - Gate: `towncrier build --draft --version 0.0.0`

## 7. Integration

- [ ] 7.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate fix-command --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate fix-command --strict`

## Workflow follow-up

- After the release, set `fix_command = "ruff check --fix --exit-zero . && ruff format ."` in `[repos.beads-orch]` of this repo's `orch.toml`, and run `orch doctor --gate` and the unit tests that read `orch.toml` before merging that edit.
- Four weeks after that edit, count from the ticket histories in `state.json`, per role and tool, the failed attempt gates by cause (formatting only, lint, tests, other), the escalations from `impl-simple` to `impl-complex`, the `impl-simple` share of finished work tickets, and the `fix command failed` lines in the orch log. Compare with the 2026-11-08 numbers of the proposal's Why and add the result to the candidate `beads-orch-1agv2`'s change record. If formatting-only failures did not drop, file a candidate with the counts.
