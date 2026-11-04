# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-556 to REQ-562;
- ADR number ADR-0113;
- risk R-210.

Where the tests go:
- **Unit:** the grouping, the window, the recorded time, the threshold, the open-ticket rule, the cap of three, the fixed text, the keys, the doctor warning, the journal field and the notification catalogue. `bd` is stubbed, and journal lines are built in memory. All of these run in-process.
- **Integration:** a gate that fails and passes on its rerun, through a real gate shell in a temporary git repo, writes `flaky_tests`; the check files one ticket through the fake `bd`.
- **e2e:** none. Every behaviour shows at a lower tier.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`. No test asserts a wall-clock time; the window tests use a fixed `now`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0113-flaky-debt.md` and the security docs.
  - The ADR records:
    - design Decisions 1–8 with their rejected alternatives, the invariants, R-210 and the migration;
    - the observations of the proposal's Why: 18 flakes of one test in about four hours on 2026-11-01, the sink `beads-orch-24n4` at 230 KB, and 111 flaky out of 235 rerun lines of beads-orch from 2026-10-28 to 2026-11-04, none with test ids;
    - that no saving is claimed;
    - the candidate `beads-orch-9tio`, REQ-556 to REQ-562, and the modified capabilities `run-journal` and `notifications`.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0113` and the areas `gate` and `journal`.
  - Security docs:
    - `docs/security/threat-model.md`: a section `## flaky debt (ADR-0113)`. It covers test ids and gate commands as untrusted data in the title and the escaped JSON block, the orch-key as a digest, and the bounds (threshold, window, one open ticket per test, three per check).
    - `docs/security/security-requirements.md`: index lines for REQ-556 to REQ-562, as `<capability>: <requirement name>`.
    - `docs/security/risk-register.md`: R-210, "forged or noisy test ids in gate output file priority 1 tickets", with the mitigations of design "Risks".
  - Files: `docs/adr/0113-flaky-debt.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Journal

- [ ] 2.1 Record the flaky test ids on the rerun line (REQ-561, design Decision 1).
  - `gitops.GateRun` gets `flaky_tests: tuple[str, ...] = ()`. `_execute_gate` and `gatebackends.run_stage` put the first run's `failed_tests` on the passing rerun's `GateRun`.
  - `gitops._journal_run` passes them to `journal.append_gate`. That gets the keyword `flaky_tests: Sequence[str] = ()` and writes the field only when `flaky` is true and at least one id is left, after it keeps at most 10 ids that fullmatch `gitops._ID_OK`, do not start with `-`, and are cut to `_NAME`.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/gatebackends.py`, `src/beads_orch/journal.py`, `tests/unit/test_journal.py`, `tests/integration/test_req_gate_flaky.py`.
  - Verify (unit): "Flaky rerun without test ids", "Failed rerun" and "Older lines" as `test_req561_…`, and an id starting with `-` or with a line break is dropped. (integration): "Flaky rerun with test ids" through a real gate shell, whose first run prints a pytest `FAILED` line and whose rerun passes, as `test_req561_…`. The existing flaky gate tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_journal.py tests/integration/test_req_gate_flaky.py`

## 3. Flaky debt

- [ ] 3.1 Add the keys and the doctor warning (REQ-556, design Decision 4).
  - `confkeys.py`: `repos.*.flaky_debt_threshold` (no default), `repos.*.flaky_debt_window_days` (default 7) and `repos.*.flaky_debt_role` (default `impl-complex`), next to the gate-target keys and with the same class.
  - `config.py`: `_check_flaky_debt(repos, roles)`, beside `_check_gate_target`. It checks the types and ranges (threshold an integer of at least 1, window an integer from 1 to 90, no bool) and, only with a threshold, the role (kind `work`). Each error names `[repos.<db>]` and the key.
  - `doctor.py`: a repo check `flaky-debt` that warns when the threshold is set and `[general] journal = false` or `gate_rerun` is empty or unset, with the fix in the hint.
  - Files: `src/beads_orch/confkeys.py`, `src/beads_orch/config.py`, `src/beads_orch/doctor.py`, `tests/unit/test_config_flaky_debt.py` (new), `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit): every scenario of REQ-556 as `test_req556_…`. The layered-config catalog, config-show and doctor coverage tests pass with the new keys and check.
  - Gate: `python -m pytest -q tests/unit/test_config_flaky_debt.py tests/unit/test_doctor_config_coverage.py tests/unit/test_req_layered_catalog.py tests/unit/test_req_config_show.py`

- [ ] 3.2 Count flakes per test and write the ticket text (REQ-557, REQ-559, design Decisions 2, 3 and 5).
  - `src/beads_orch/flakydebt.py` (new, stdlib only):
    - `group(test_id)`: the id without a trailing `[...]`;
    - `counts(lines, db, now, window_days, recorded)`: per group, the counted lines (stage `rerun`, `flaky` true, a `flaky_tests` list, `start` within the window and after the group's recorded time; a line counts once per group), newest first;
    - `ticket_text(db, group, lines, threshold, window_days)`: the fixed description with the heading `## Flaky test`, the rules of Decision 5, and the JSON block (`group`, `cases`, `flakes` newest 10 as `{ticket, start, stage, command}`), written with `json.dumps(..., ensure_ascii=True, indent=1, sort_keys=True)`;
    - `title(group)`: `Fix flaky test <group>`, with the group cut to 120 characters.
  - Malformed journal lines and fields are skipped, never raised.
  - Files: `src/beads_orch/flakydebt.py`, `tests/unit/test_flaky_debt.py` (new).
  - Verify (unit, with a fixed `now`): every scenario of REQ-557 as `test_req557_…`; "Fixed text" and "Gate command that looks like a gate line" as `test_req559_…`, the latter also checked with `gitops.gate_command` on the description, which finds none; a growth check that counting 10 000 lines takes at most twenty times the CPU time of 1 000.
  - Gate: `python -m pytest -q tests/unit/test_flaky_debt.py`

- [ ] 3.3 File the tickets after the merge pass and notify (REQ-558, REQ-560, REQ-562, design Decisions 3, 4 and 8).
  - `flakydebt.check(s)`: for each repo with `flaky_debt_threshold`, read the state entry `s["flaky_debt"][db][group]` (a malformed entry is logged and counts as absent), count, and for each group at the threshold (highest count first, then by group id; at most three new tickets per repo):
    - file through `beads.ensure_ticket(db, f"flaky-debt:{db}:{key_part(group)}", title, text, ["flaky-debt", f"role:{role}"], 1, None, "bug", create=bd_create, closed_ok=False)`;
    - when it returned a new ticket, record `{ticket, filed}`, log `<db>: filed <id> (flaky test <group>: <n> flakes in <d> days)` and send `notify_event("flaky-debt", ...)`;
    - when it returned the recorded open ticket, set `filed` to now and send nothing.
  - The check also drops entries whose `filed` lies before the window. It reads the journal once per call. It skips when the journal signature and the config mtime are unchanged, as `_gate_debt` does, but records the signature only when no group was held back by the cap. It catches and logs every error per repo and overall.
  - `loop.py`: call `flakydebt.check(s)` right after `_gate_debt(s)`.
  - `config.NOTIFY_EVENTS`: `"flaky-debt": ("info", "Flaky test ticket")`.
  - `flakydebt.py` registers the Feature `flaky-debt` (`default_on=False`, key `repos.*.flaky_debt_threshold`, tunes `repos.*.flaky_debt_window_days` and `repos.*.flaky_debt_role`, docs `docs/guide/how/flaky-debt.md, docs/reference/configuration.md`).
  - Files: `src/beads_orch/flakydebt.py`, `src/beads_orch/loop.py`, `src/beads_orch/config.py`, `tests/unit/test_flaky_debt.py`, `tests/unit/test_config_notify.py`, `tests/integration/test_flaky_debt.py` (new).
  - Verify (unit, with `bd` and `notify_event` stubbed): every scenario of REQ-558 as `test_req558_…`, every scenario of REQ-560 as `test_req560_…`, and both scenarios of REQ-562 as `test_req562_…`. The catalogue scenario "Groups of the catalogue" is updated for `flaky-debt`, and the other notification tests pass unchanged. (integration, fake `bd`): three journaled flakes of one test file exactly one ticket, with priority 1, type `bug` and both labels, and a second check files none, as `test_req558_…`; "Attempt gate of the ticket" with `gitops.test_cmd` on the created ticket as `test_req559_…`.
  - Gate: `python -m pytest -q tests/unit/test_flaky_debt.py tests/unit/test_config_notify.py tests/integration/test_flaky_debt.py tests/unit/test_feature_registry.py tests/unit/test_feature_registry_fields.py tests/unit/test_feature_registry_module.py`

## 4. Docs and changelog

- [ ] 4.1 Update the docs, the templates and the changelog.
  - `docs/guide/how/flaky-debt.md` (new, the mechanism-guide form: "What it does", "When it acts", "What you see", "What you can decide", "Details") with `Features: flaky-debt`. Add it to the guide's index where `gate-debt.md` is listed.
  - `docs/guide/how/flaky-tests.md`: one line under "What you see" pointing to the new page for repeated flakes.
  - `docs/architecture.md`: the flaky-debt check next to the gate-debt check, the field `flaky_tests` and the state entry `flaky_debt`.
  - `docs/reference/configuration.md`: regenerated for the three keys.
  - `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: the three keys commented next to the gate-target keys.
  - `changelog.d/+flaky-debt.added.md`: "With `[repos.<db>] flaky_debt_threshold`, orch files one priority 1 ticket `Fix flaky test <test>` (label `flaky-debt`, role `flaky_debt_role`) when a test passed only on its gate rerun that many times within `flaky_debt_window_days`, and sends the notification `flaky-debt`. Flaky rerun lines in the journal name their tests in `flaky_tests`."
  - Files: the docs, the templates and the fragment above.
  - Verify (unit/integration): the docs-site, docs-reference and workspace-template checks pass. After the repo's gate setup, `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/integration/test_workspace_template.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate flaky-debt --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–3. Check also that a repo without `flaky_debt_threshold` files no ticket and that its journal lines differ only by `flaky_tests` on flaky reruns, and that no subprocess uses `shell=True`.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate flaky-debt --strict`

## Workflow follow-up

- After the release, set `flaky_debt_threshold = 3` (and keep `flaky_debt_window_days` and `flaky_debt_role` at their defaults, or name an existing work role) in `[repos.beads-orch]` of this repo's `orch.toml`. Check with `orch config show` and `orch doctor`, which must show no `flaky-debt` warning.
- After the next flaky gate, check that its rerun line in `runs.jsonl` has `flaky_tests`.
- After two weeks, report from the journal the number of flaky rerun lines per week before and after the setting, the tickets filed with label `flaky-debt`, and how each was closed. If tickets were filed for noise or a test flaked often without a ticket, propose a new threshold or window through a candidate.
