# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-416 to REQ-420 and the ADR has the reserved number ADR-0082; keep them. The MODIFIED requirements "Attempt gate command" and "Planners write TEST lines as test selections" (acceptance-gate), "Shipped gate examples name several languages" (bundled-content, REQ-380) and "orch restores the run's ticket after an agent run" (ticket-lifecycle-guard) keep their names and existing scenarios.

Ticket descriptions planned from these tasks must not start any line with the word TEST followed by a colon other than the ticket's own gate line: this change is planned and built while orch still reads that line (project memory `ticket-test-line`). Quote such text inside a sentence or behind `> `.

Where the tests go:
- **Unit:** the accessor `gate_command`, the `test_commands` entry check, the prompt section, the doctor parse. In-process, with `bd` stubbed.
- **Integration:** the fakes themselves; writes with read-back and fallback, the proposal ticket, plan result processing, the guard and the doctor check with the fake `bd` in a temporary repo.
- **e2e:** none. The existing end-to-end flow with the fake agent must keep passing; it exercises both sources once task 2.2 is done.

No existing test is weakened or removed. Tests that assert a `TEST:` line in the proposal ticket's description change to assert `metadata.test`, and keep asserting the description fallback with a fake `bd` without metadata.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0082-gate-command-field.md`.
  - Content: design Decisions 1–9 with their rejected alternatives, the invariants, the risks and the migration; the observations of the proposal's Why (2026-10-30 `beads-orch-ovbm.5`, 2026-10-16 `beads-orch-08l.27`/`.28`, bd 1.3.1 flags); that no saving is claimed; names the candidate `beads-orch-ritb`, REQ-416 to REQ-420 and the four modified requirements; states the new wording of the security-model exception (the `TEST:` line becomes the gate command field with the description fallback).
  - Report the decision in the result-file field `decision` with `adr` `ADR-0082` and the areas `gate` and `beads`. Do not edit `docs/decisions.md` (ADR-0074).
  - Security docs:
    - `docs/security/threat-model.md`: the trust row of the ticket's `TEST:` line and row G16 name the gate command field and its fallback (design Decision 8): writers (orch from checked input, humans, agents on tickets other than their run's ticket), the guard of the run's ticket, the single-line check of `test_commands`, and that the residual risk is unchanged and accepted.
    - `docs/security/security-requirements.md`: the index lines REQ-416 to REQ-419 (class `spec`, `gate-command-field: <requirement name>`) and REQ-420 (class `spec`, `workspace-doctor: Doctor checks that bd supports issue metadata`), and a mapping paragraph (status **planned**) naming the tests of tasks 2–8.
  - Files: `docs/adr/0082-gate-command-field.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The fakes

- [ ] 2.1 Teach both fake `bd`s issue metadata (design Decision 9).
  - `tests/fakes/bd` and `tests/fakes/bd-go/main.go`: `create --metadata <json object>`; `update --set-metadata k=v` (repeatable, split at the first `=`, value stored as a string) and `--unset-metadata k`; a `metadata` object in `show --json` and `list --json` rows, absent when empty as bd does; `create --help` and `update --help` list the flags. An environment switch of the fake (for example `ORCH_FAKE_BD_NO_METADATA=1`) hides the flags and rejects them, and a second one stores `true`, `false` and numbers as JSON values, for the fallback tests. Rebuild the Go binary per ADR-0005. If the change `state-in-beads` already added any of this, extend it instead of adding a second copy.
  - Files: `tests/fakes/bd`, `tests/fakes/bd-go/main.go`, the fake binary, `tests/integration/test_fake_bd.py`.
  - Verify (integration): round trip of create, set, unset, show and list for both fakes; the two switches.
  - Gate: `python -m pytest -q tests/integration/test_fake_bd.py`

- [ ] 2.2 The fake agent's planner hands `test_commands`.
  - `tests/fakes/agent`: the plan branches that create tickets with a description gate line put that command into the result's `test_commands` instead and drop the line, except one ticket of the account-deletion plan, which keeps its description line so the fallback stays covered end to end. Role recognition by first prompt line is unchanged.
  - Files: `tests/fakes/agent`, `tests/integration/test_fake_agent.py`.
  - Verify (integration): the fake planner's result has `test_commands` for the tickets it created; the e2e flow still passes.
  - Gate: `python -m pytest -q tests/integration/test_fake_agent.py`

## 3. Reading the gate command

- [ ] 3.1 Add `gitops.gate_command(i)` and use it everywhere (REQ-416, design Decision 2).
  - `gitops.py`: `gate_command(i) -> tuple[str, str] | None` returns the command and its source (`field` or `description`); a non-string `metadata.test` is logged once per ticket and ignored. `_selected_cmd`, the gate-rule condition in `run_gate` and `FixCandidate` use it; `test_line` stays as a thin wrapper returning only the command. The attempt gate's log line names the source (`gate command from field` or `from description`). `agents.py`: the open-tickets list uses it. Check every caller that passes a row: a row from `bd list`/`bd ready` without a `metadata` key is replaced by `beads.issue(db, tid)` before the gate.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/agents.py`, `tests/unit/test_req_gate_command_field.py`, `tests/integration/test_req_gate_command_field.py`.
  - Verify (unit): every scenario of "The gate command field takes precedence over the description" and the new scenario "Field wins over the TEST line" of "Attempt gate command", named `test_req416_…`; the existing scenarios of "Attempt gate command" still pass unchanged. (integration): one attempt gate with the fake `bd` reads `metadata.test` from a ticket that a `bd ready` row listed.
  - Gate: `python -m pytest -q tests/unit/test_req_gate_command_field.py tests/integration/test_req_gate_command_field.py tests/unit/test_gate_commands.py`

## 4. Writing the gate command

- [ ] 4.1 Add the metadata helpers and the doctor check (REQ-420, design Decisions 3 and 7).
  - `beads.py`: `bd_create(..., metadata=None)` passes `--metadata <json>` (encoded by orch); `set_metadata`, `unset_metadata`; `metadata_support(db)` probes `bd create --help` and `bd update --help` once per database and process and logs `<db>: bd has no issue metadata; gate commands stay TEST: lines` once; `write_gate_command(db, tid, cmd)` writes, reads back, and on any mismatch or failure unsets the key and prepends the gate line to the description, logging `<tid>: gate command written as TEST: line (<reason>)`. No `bd` failure is raised to the loop. `doctor.py`: the `bd` check fails with `bd lacks <flag>` and the hint `install bd 1.3.1 or later`; if `state-in-beads` added a probe, extend its flag list.
  - Files: `src/beads_orch/beads.py`, `src/beads_orch/doctor.py`, `tests/unit/test_doctor_parse.py`, `tests/integration/test_beads.py`, `tests/integration/test_doctor_checks.py`.
  - Verify (unit): the doctor parse of both help texts. (integration): REQ-420's scenarios as `test_req420_…`; `write_gate_command` with the fake `bd` in its three modes (stored, typed value, no metadata).
  - Gate: `python -m pytest -q tests/unit/test_doctor_parse.py tests/integration/test_beads.py tests/integration/test_doctor_checks.py`

- [ ] 4.2 Write the proposal ticket's gate command to the field (REQ-417).
  - `pipeline.py`: the proposal ticket is created with `metadata={"test": <validate command>}` when `metadata_support` is true and is checked by read-back; `proposal_text` writes no gate line in that case and still refuses a description with a line it did not write; without support or on a failed read-back it behaves as today. The proposer's `TEST:` mentions keep working through the prompt section of task 6.1.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_proposal.py`, `tests/integration/test_pipeline_propose.py`.
  - Verify (unit): `proposal_text` with and without the gate line. (integration): the scenarios of REQ-417 as `test_req417_…` with the fake `bd`.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_proposal.py tests/integration/test_pipeline_propose.py`

## 5. Planner results

- [ ] 5.1 Process `test_commands` of plan and replan results (REQ-418, design Decision 4).
  - `kinds.py`: after the created tickets of a `plan` or `replan` run are accepted, each `test_commands` entry is checked (id created and accepted by this run; string, 1 to 2000 characters after stripping spaces and backticks, no C0 control character or DEL) and written with `write_gate_command`; other entries and a non-object field are skipped with a log line without values. The plan never fails because of the field.
  - Files: `src/beads_orch/kinds.py`, `tests/unit/test_req_gate_command_field.py`, `tests/integration/test_req_gate_command_field.py`.
  - Verify (unit): the entry check, one case per rule. (integration): the scenarios of REQ-418 as `test_req418_…`, for a plan and a replan run.
  - Gate: `python -m pytest -q tests/unit/test_req_gate_command_field.py tests/integration/test_req_gate_command_field.py`

## 6. Prompts

- [ ] 6.1 Show the gate command in agent prompts (REQ-419, design Decision 5).
  - `agents.py`: after the ticket's description, a `## Gate command` section with the single gate line when `gate_command` returns a non-empty command. `worker.md`, `tester.md`, `proposer.md`: one sentence each that the line under `## Gate command` is the command and a gate line elsewhere in the ticket text is not; first lines unchanged.
  - Files: `src/beads_orch/agents.py`, `src/beads_orch/prompts/worker.md`, `src/beads_orch/prompts/tester.md`, `src/beads_orch/prompts/proposer.md`, `tests/unit/test_prompt_parts.py`, `tests/unit/test_req_prompt_rules.py`.
  - Verify (unit): the scenarios of REQ-419 as `test_req419_…`; the existing prompt-rule tests still pass.
  - Gate: `python -m pytest -q tests/unit/test_prompt_parts.py tests/unit/test_req_prompt_rules.py tests/unit/test_proposer_prompt.py`

- [ ] 6.2 Move the planner's test selection into `test_commands` (modified "Planners write TEST lines as test selections" and REQ-380).
  - `planner.md`: the ticket format loses its gate line; the result example has `"test_commands": {"<id>": "<command>"}`; the field's description carries the five runner examples, the gate-setup sentence, the "never copy from project documents" rule, the narrowest-tier rule and "documents-only tickets have none", and says never to start a description line with the gate prefix. `replanner.md`: its format list and its "Open tickets" hint refer to `test_commands` and the gate command. First lines unchanged.
  - Files: `src/beads_orch/prompts/planner.md`, `src/beads_orch/prompts/replanner.md`, `tests/unit/test_prompts.py`, `tests/integration/test_gate_setup_prompt.py`.
  - Verify (unit/integration): the modified scenarios "Planner instruction" and "Planner examples"; "Repo overview" and "Role marker kept" still pass.
  - Gate: `python -m pytest -q tests/unit/test_prompts.py tests/integration/test_gate_setup_prompt.py tests/integration/test_prompts.py`

## 7. Guard

- [ ] 7.1 Guard the run's ticket's `test` field (modified "orch restores the run's ticket after an agent run", design Decision 6).
  - `agents.py`: `guarded_state` also returns the run's ticket's `metadata.test` (or `None`); `restore_ticket` sets or unsets it when it differs and reports `test field changed` without values. Callers unpack the new tuple. If `state-in-beads` already added a metadata element, extend it.
  - Files: `src/beads_orch/agents.py`, `tests/unit/test_unit_guard.py`, `tests/integration/test_req_lifecycle_guard.py`.
  - Verify (integration): the scenarios "Agent rewrites its gate command" and "Agent adds a gate command"; the existing guard scenarios still pass.
  - Gate: `python -m pytest -q tests/unit/test_unit_guard.py tests/integration/test_req_lifecycle_guard.py`

## 8. Docs and changelog

- [ ] 8.1 Update the docs.
  - `docs/architecture.md`: the security model's exception is the gate command field with the description fallback (Decision 8); the gate section names the field; the module map lists `gate_command` and `write_gate_command`. `docs/beads.md`: a section "Gate command field" (set with `bd update <id> --set-metadata test=<command>`, show with `bd show <id> --json`, remove with `--unset-metadata test`, precedence over description lines). `docs/agents/architect.md`: planners hand `test_commands`. `docs/reference/` pages that describe result fields list `test_commands`.
  - `changelog.d/+gate-command-field.added.md`: "A ticket's gate command can live in its Beads metadata key `test`; orch writes it for the tickets it and its planners create, and quoted `TEST:` lines in such a ticket's description no longer run."
  - `changelog.d/+gate-command-field.changed.md`: "Planners hand each ticket's test selection in the result field `test_commands` instead of a description line; a ticket with the `test` field ignores `TEST:` lines in its description."
  - Files: the docs above, the two fragments.
  - Verify (unit): the docs-site and docs-gates checks pass; `towncrier build --draft --version 0.0.0` after the repo's gate setup shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_gates.py`

## 9. Integration

- [ ] 9.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, then `openspec validate gate-command-field --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–7 and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate gate-command-field --strict`

## Workflow follow-up

- After the release that ships this change and `orch run` restarted on it, check that `orch doctor` reports the `bd` line `ok` on this host.
- At the first proposal ticket the pipeline creates afterwards, check that `bd show <ticket> --json` has `metadata.test` equal to the validate command, its description has no gate line, and the log has no `gate command written as TEST: line` for it. If the log has that line with a read-back mismatch, record how bd 1.3.1 stored the value in the follow-up ticket and file a fix.
- At the first plan run afterwards, check that its tickets have `metadata.test` and no description gate line, and that their attempt gates ran the field's command (gate log).
- Count after 14 days, from the log, the gates whose command came from a description line, split into tickets created before and after the release. Record the numbers in the follow-up ticket; when no ticket created after the release used the fallback, file a candidate to end the fallback and to relax the project-memory rule `ticket-test-line`.
