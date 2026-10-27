# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADR (task 1.1) assigns the requirement numbers (`REQ-<n>`): the next free numbers after the highest one in `docs/` (REQ-274 at the time of writing, unless a change merged in between takes it), in spec order:
- `n`: merge-approval "Files orch loads always need a human";
- `n+1`: merge-approval "The approved tip is shown";
- `n+2`: change-pipeline "A close during an agent run waits for a human";
- `n+3`: change-pipeline "orch pipeline resume confirms a close".

The tests below use the names `test_req<n>_…` from there. There is no new e2e test. The rule is shown by unit tests of `decide` and `policy`, the output by the existing integration tests of `orch approve` and `orch pending`, and the close check by unit tests of the step kinds with an injected record of agent runs and the fake `bd`'s `FAKE_BD_NOW` (ADR-0020). `tests/fakes/` does not change.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0047-threat-model-measures.md` (the next free number).
  - Content: design Decisions 1–4, their rejected alternatives, the invariants, the risks and the requirement numbers. It amends ADR-0030 Decisions 2 and 6 (the output lines) and ADR-0024 Decision 2 (the rule list).
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - Add the four requirement ids to the "Requirement index" of `docs/security/threat-model.md`, with class `spec` and where `merge-approval` or `change-pipeline`.
  - Files: `docs/adr/0047-threat-model-measures.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify: the ADR names the candidates `beads-orch-04xt`, `beads-orch-u1nr` and `beads-orch-328c`, the rule `loaded-file`, the new output lines, the state key `close_check` with its two states, `agents.ran_during`, and says the change is not BREAKING for `orch.toml`, `state.json` or result files. Doc checks and the requirement-index guard (unit) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Loaded-file rule

- [ ] 2.1 Add the `loaded-file` rule (design Decision 1).
  - `approval.Policy` gets `loaded: tuple[tuple[str, str], ...]`; `approval.policy(db)` fills it from `C.plugins.get("files", [])` and `C.prompts_dir`, resolved from `C.home` and kept only when inside `repo_path(db)`.
  - `approval.decide` adds `loaded-file:<path>` for each match (file equal, or below the directory through `_in_dir`) and sets the `contract-files` points. `RULES` gets `loaded-file` after `orch-toml`.
  - Files: `src/beads_orch/approval.py`, `tests/unit/test_approval_decide.py`, `tests/unit/test_config_approval.py`.
  - Verify:
    - unit (`tests/unit/test_approval_decide.py`, `Policy` built directly): `test_req<n>_…` parametrized over "Plugin file changed" and "Prompt override changed": `human` is True, the rule string is exactly `loaded-file:<path>`, and `contract-files` is among the contributions. A diff that touches neither keeps today's result.
    - unit (`tests/unit/test_config_approval.py`, a temp `orch.toml` loaded): `policy(db)` gives the repo-relative entries, and an empty `loaded` for a plugin file outside the repo ("Plugin file outside the repo").
  - TEST: `python -m pytest -q tests/unit/test_approval_decide.py tests/unit/test_config_approval.py`

## 3. The tip in the output

- [ ] 3.1 Show the tip in `orch approve`, `orch pending` and `orch status` (design Decision 2).
  - `cli.cmd_approve`: the two new lines with `tip[:12]`.
  - `cli._approved_text`: `approved by <by> at <at> (tip <tip12>), merges at the next pass of orch run`.
  - `cli.cmd_pending`: below each row, `   tip <tip12>` from `approval_tip(...)`, or `   tip unreadable`.
  - Files: `src/beads_orch/cli.py`, `tests/integration/test_approve_records.py`, `tests/integration/test_approval_show.py`, `tests/integration/test_req_status_text.py`, `tests/integration/test_manual_pause.py`.
  - Verify (integration, real git repos and the fake `bd`):
    - `tests/integration/test_approve_records.py`: `test_req<n+1>_…` "Approve prints the tip". The tip in the line equals `git rev-parse` of the branch, cut to 12.
    - `tests/integration/test_approval_show.py`: "Pending shows the tip before approval" and "Branch moved after the approval".
    - The existing assertions on the old lines change to the new lines and keep their strength. `tests/unit/test_short_commands.py` passes unchanged.
  - TEST: `python -m pytest -q tests/integration/test_approve_records.py tests/integration/test_approval_show.py tests/integration/test_req_status_text.py tests/integration/test_manual_pause.py tests/unit/test_short_commands.py`

## 4. Pipeline close check

- [ ] 4.1 Record agent-run intervals (design Decision 3, "Record of agent runs").
  - `agents.py`: the lock-protected interval list and the process start time, filled in `run_agent` (`end` set in `finally`), pruned after 8 days. Add `ran_during(t)` with the rules of the design.
  - Files: `src/beads_orch/agents.py`, `tests/unit/test_agents.py`.
  - Verify (unit, `tests/unit/test_agents.py`, intervals injected through a reset helper, no process): `ran_during` for `None`, a time before the process start, inside a finished interval, within one second after its end, after the start of a running run, and outside every interval. A run that raises still records its `end` (monkeypatched `_run_once`).
  - TEST: `python -m pytest -q tests/unit/test_agents.py`
- [ ] 4.2 Wait for a confirmation in `_human` and `_check_hold` (design Decision 3, "The check", "Confirmation", "State").
  - `pipeline._defaults` and `_entry` get `close_check`, normalized as in the design.
  - `_human` and `_check_hold` read `closed_at`, call `agents.ran_during`, and set `close_check`, the waiting message, the log line and the notification once.
  - `_apply_one`: `resume` confirms an `unconfirmed` check and clears it for a held run. `skip` clears it.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_step_kinds.py`, `tests/unit/test_pipeline_hold.py`, `tests/unit/test_pipeline_state.py`, `tests/integration/test_pipeline_cli.py`.
  - Verify:
    - unit (`tests/unit/test_step_kinds.py`, fake `bd` with `FAKE_BD_NOW`, `ran_during` monkeypatched): `test_req<n+2>_…` covers "Agent closes the human task", "Human closes between agent runs" and "Close before orch started", with exactly one log line and one notification across two passes.
    - unit (`tests/unit/test_pipeline_hold.py`): `test_req<n+2>_…` "Hold ticket closed during an agent run".
    - unit (`tests/unit/test_pipeline_state.py`): `close_check` round-trips, and malformed values and a missing key read as `null`.
    - unit (`tests/unit/test_step_kinds.py`): `test_req<n+3>_…` covers "Human confirms" through a `resume` request, and "Ticket reopened".
    - integration (`tests/integration/test_pipeline_cli.py`): "Confirmation from an agent run": `orch pipeline resume` in an agent environment is refused and `close_check` stays `unconfirmed`.
  - TEST: `python -m pytest -q tests/unit/test_step_kinds.py tests/unit/test_pipeline_hold.py tests/unit/test_pipeline_state.py tests/integration/test_pipeline_cli.py`

## 5. Docs

- [ ] 5.1 Document the measures.
  - `docs/extending.md`:
    - the approval policy rules get `loaded-file`, with the note that `[plugins] modules`, `AGENTS.md`, tests and CI files still need `paths`;
    - the `human:` step and hold sections say that a close during an agent run waits for `orch pipeline resume <repo>`;
    - the `orch approve` and `orch pending` examples show the tip.
  - `docs/architecture.md`: the approval rules, the pipeline wait and `agents.ran_during`.
  - `docs/security/threat-model.md`: update R-88, R-118 and R-143 and STRIDE AP8, CP27 and SC10 with the new control, and re-rate them under ADR-0044 Decision 2 (design Decision 4).
  - Write `changelog.d/+threat-model-measures.added.md`: under `"policy"`, changes to `[plugins] files` and `prompts_dir` always wait for a human; `orch approve`, `orch pending` and `orch status` show the tip.
  - Write `changelog.d/+threat-model-measures.changed.md`: a pipeline human task or hold ticket closed during an agent run waits for `orch pipeline resume <repo>`; the new `orch approve` lines.
  - Files: `docs/extending.md`, `docs/architecture.md`, `docs/security/threat-model.md`, `changelog.d/+threat-model-measures.added.md`, `changelog.d/+threat-model-measures.changed.md`.
  - Verify: doc checks and the requirement-index guard (unit) pass.
  - TEST: `python -m pytest -q tests/unit`

## 6. Integration

- [ ] 6.1 Run the merge gate of the change and `openspec validate threat-model-measures --strict`. Check that:
  - the docs, the ADR, the changelog fragments and the code name the same rule string, output lines and state key;
  - `git grep -n "close_check"` finds `pipeline.py`, the ADR and the tests;
  - no file under `tests/fakes/` changed, and `pyproject.toml` still has `dependencies = []`.
  - Files: none beyond fixes the checks find.
  - Verify: the merge gate passes, and the validation passes.
  - TEST: `ruff check . && ruff format --check . && mypy && openspec validate threat-model-measures --strict && python -m pytest -q -n auto -m "not serial" && python -m pytest -q -m serial`

## Workflow follow-up

- After archive, close `beads-orch-04xt`, `beads-orch-u1nr` and `beads-orch-328c` (done by `close-candidates`).
- This repo keeps `require_approval = false`, so the `loaded-file` rule has no effect here; no `orch.toml` change.
- Checks after the release: run `orch pending` with a waiting ticket and compare its `tip` with `git rev-parse --short=12 <branch>`. At the next `human:` step closed during an agent run, check that the log line, the notification and `orch pipeline` name `orch pipeline resume <repo>`, and that the step is done after it.
