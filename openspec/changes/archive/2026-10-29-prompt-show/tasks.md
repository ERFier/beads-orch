# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-330..REQ-333 and the ADR the reserved number ADR-0063; keep them.

There is no new e2e test. The parts, their sources, the output form and the doctor check are in-process behaviour (unit). Only `orch prompts show --ticket` as a command against the fake `bd` and a temporary workspace needs a process (integration). `tests/fakes/` does not change. No existing test changes its expectations, and none is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0063-prompt-show.md`.
  - Content:
    - design Decisions 1–7, their rejected alternatives, the invariants and the risks;
    - the observations of the proposal's Why (the four places a prompt is assembled, `orch prompts` only lists and copies, a `prompts_dir` copy silently falls behind);
    - builds on ADR-0023 (doctor check registry), ADR-0032 (prompt rules) and ADR-0057 (read-only `orch queue`);
    - names the candidate `beads-orch-xhzd` and the requirements REQ-330..REQ-333;
    - says the change is not BREAKING and adds the CLI action `orch prompts show` (options `--repo`, `--ticket`, `--json`) and the doctor check `prompts-dir`, and no `orch.toml` key, state field, result-file field, journal field, hook event, label, module or dependency; `--path` is left to layered-config.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - In `docs/security/threat-model.md`, add a section "Prompt-show assessment (ADR-0063)" in the style of "Runtime-visibility assessment (ADR-0057)" with these STRIDE rows; no new `R-` id:
    - PS1 (**T, I**): ticket text, notes, memories, role notes or a `prompts_dir` copy carry control characters or a forged source header into the terminal. Mitigation: `approval.clean`, the gutter `│ ` on every content line, `json.dumps` for `--json` (REQ-331, REQ-332);
    - PS2 (**T, E**): `show` changes state or the loop (writes `state.json`, Beads, git or a snapshot, takes `orch.lock` or a lease, emits a hook), or ticket text becomes a `bd` option. Mitigation: read-only process, the id checked by `_check_ticket_id` and given to `bd` only as an argument (REQ-332);
    - PS3 (**T**): the shown prompt differs from the run's, so a reviewer approves a prompt no agent gets. Mitigation: one part list for both, equality tests (REQ-332);
    - PS4 (**S, I**): an agent runs `show` from its shell. Mitigation: it learns only what it can already read (`bd show`, the repo files, `state.json`); not refused, like `orch queue` (RV9);
    - PS5 (**D**): a FIFO or a huge file in `prompts_dir` blocks or slows `orch doctor`. Mitigation: `_read_regular` with a 1 MiB limit (REQ-333).
  - Add the index lines REQ-330..REQ-333 with class `spec` and a requirement ↔ test mapping paragraph in the style of the workflow-followups one (status **planned**).
  - Files: `docs/adr/0063-prompt-show.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Prompt parts

- [ ] 2.1 Split the role prompt and the ticket context into parts (design Decisions 2 and 3).
  - `agents.py`:
    - a record `Part(source: str, kind: str, text: str)` and `render_parts(rc, db, refs=(), snap=None, run_time=frozenset(), **kw) -> list[Part]` (role prompt part, role notes part when present); the role prompt part carries the placeholders its text uses and the source of each value (design Decision 2);
    - `render_parts` keeps every name in `run_time` as a literal `$NAME`, and `repos_overview` writes `$SNAPSHOT/<db>` when `SNAPSHOT` is in `run_time`;
    - `ticket_context_parts(db, i, st, *, change_tickets=False) -> list[Part]`, one part per section of today's `ticket_context`, in the same order;
    - `render` and `ticket_context` join their parts; their text does not change.
  - Files: `src/beads_orch/agents.py`, `tests/unit/test_agents.py`, `tests/unit/test_ticket_context.py`.
  - Verify (unit):
    - `test_req332_render_parts_join`, parametrized over a bundled prompt, a `prompts_dir` copy, a role with and without role notes, a prompt using `$ROLES`: `"".join` of the parts equals `render(...)` for the same inputs, and the sources are those of design Decision 2 (bundled with `__version__`; copy with "same as bundled" / "differs").
    - `test_req332_ticket_context_parts_join`, parametrized over an empty ticket, notes, answered questions, findings, history, the replan change section, decisions and memory: the joined parts equal `ticket_context(...)`.
    - `test_req330_run_time_placeholders`: with `run_time` set, `$BRANCH`, `$RESULT_PATH`, `$REFERENCE`, `$SNAPSHOT` and `$SYSTEM_DIR` stay literal and `$REPOS` names `$SNAPSHOT/<db>`; scenario "Repo notes line": the `$REPOS` source names `[repos.*] notes`.
    - The existing tests of `test_agents.py` and `test_ticket_context.py` pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_agents.py tests/unit/test_ticket_context.py`

- [ ] 2.2 Assemble the `work` and `plan`/`replan` prompts from parts (design Decision 2).
  - `kinds.py`: `work_prompt_parts(...)` (role prompt, role notes, ticket context, earlier attempt refs) and `meta_prompt_parts(...)` (role prompt, role notes, spec input, ticket context; the replan "Earlier attempt of this ticket" part only when a kept ref is passed). `_process_work` and `_process_meta` send `"".join` of them. Separators belong to the following part.
  - Files: `src/beads_orch/kinds.py`, `tests/unit/test_prompt_parts.py` (new).
  - Verify (unit): `test_req332_kind_prompt_unchanged`, parametrized over `work` with and without kept replan refs of an ancestor, `plan` with and without a `Spec:` line, and `replan` with a kept ref: the joined parts equal the text the kind built before this change (the old expression computed in the test from `render`, `specs.prompt_section`, `ticket_context` and `_earlier_attempt`). The existing kind tests pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_prompt_parts.py tests/unit/test_agents.py`

## 3. The command

- [ ] 3.1 `orch prompts show` (design Decisions 1, 3, 4, 5 and 6).
  - `cli.py`:
    - `prompts` gets the optional sub-action `show` (sub-parser, `required=False`) with the positional `role` (optional with `--ticket`), `--repo`, `--ticket` and `--json`, each with a help text; `orch prompts` and `orch prompts --copy` keep their behaviour;
    - selection and exit codes of Decision 4; parts from `render_parts` (role) or `work_prompt_parts`/`meta_prompt_parts` (ticket) with `run_time` of Decision 3, `BASE` from `ticket_base` or `base_of`; the spec input part as `(filled at run time from <spec ref>)`;
    - output of Decision 5: header `── <n>. <source> ──`, the placeholder line after the role prompt's header, every content line through `approval.clean` behind `│ `, a last `run time:` line; `--json` one object through `json.dumps`;
    - read-only per Decision 6: no `save_state`, no `orch.lock`, no lease, no Beads or git write, no hook.
  - Files: `src/beads_orch/cli.py`, `tests/unit/test_prompt_show.py` (new), `tests/integration/test_prompt_show_cli.py` (new), `tests/unit/test_cli_help.py`.
  - Verify:
    - unit, `test_req330_role`, parametrized over the scenarios "Bundled role prompt with role notes", "Copy in prompts_dir", "Role in several repos", "Unknown role", an unknown repo, a repo of another level and an agentless role (exit codes and messages of Decision 4);
    - unit, `test_req331_output_form`: scenario "Hostile ticket text" with ESC, CR, U+2028 and a forged header line: every content line starts with `│ `, no ESC reaches stdout, and the `--json` `text` is exact;
    - integration (temporary workspace, git repo, the fake `bd`): `test_req331_ticket`, parametrized over the scenarios "Work ticket", "Review role", "Ticket without a role", a role or `--repo` that differs from the ticket's, a `plan` ticket with a `Spec:` line (spec part placeholder) and an unreadable ticket (exit 1);
    - integration, `test_req332_same_as_run`: scenario "Same text as the run". A `work` run of `app-12` with `kinds.run_agent` replaced by a stand-in that records its prompt (the fake agent and `tests/fakes/` stay unchanged) sends a text equal to the joined `--json` texts of `show --ticket app-12`, taken before the run, with the run's branch, result path, reference list and snapshot paths replaced by their `$NAME` placeholders;
    - integration, `test_req332_read_only`: scenario "Nothing written": with `orch.lock` held by the test, `show --ticket` exits 0, and `state.json` bytes, the fake `bd` database files and `git for-each-ref` output are unchanged;
    - unit, `tests/unit/test_cli_help.py` keeps passing: every new option has a help text.
  - TEST: `python -m pytest -q tests/unit/test_prompt_show.py tests/unit/test_cli_help.py tests/integration/test_prompt_show_cli.py`

## 4. Doctor

- [ ] 4.1 The check `prompts-dir` (design Decision 7).
  - `doctor.py`: `Check("prompts-dir", "host", _prompts_dir, doc="prompts_dir copies match the bundled prompts.")`; each `*.md` directly in `prompts_dir` with a bundled prompt of the same name is read with `_read_regular` (1 MiB) and compared; message and hint of Decision 7.
  - Files: `src/beads_orch/doctor.py`, `tests/unit/test_doctor_prompts_dir.py` (new), `tests/unit/test_doctor_registry.py`.
  - Verify (unit): `test_req333_prompts_dir`, parametrized over the scenarios "Stale copy", "Matching copy and own prompt", "Unreadable copy" (a FIFO; the check returns without blocking) and no `prompts_dir` (`ok`); the registry test lists `prompts-dir` with scope `host`.
  - TEST: `python -m pytest -q tests/unit/test_doctor_prompts_dir.py tests/unit/test_doctor_registry.py`

## 5. Docs

- [ ] 5.1 Update the user docs and add the fragment.
  - `docs/extending.md`, section "Custom prompts": `orch prompts show <role>` and `--ticket`, the part sources, the run-time placeholders, the gutter and `--json`; that `--ticket` covers `work`, `plan` and `replan` roles; that a copy in `prompts_dir` gets no bundled changes and `orch doctor` warns about it; "Migration: none".
  - The doctor section of `docs/extending.md` (or the page that lists the doctor checks): the check `prompts-dir`.
  - `changelog.d/+prompt-show.added.md`: one `added` fragment ("`orch prompts show` prints the prompt a role or a ticket's next run gets, each part with its source, and `orch doctor` warns about a `prompts_dir` copy that differs from the bundled prompt.").
  - Files: `docs/extending.md`, `changelog.d/+prompt-show.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under added (after the repo's `gate_setup`). The existing doc tests pass (unit, plus `tests/integration/test_extending.py`).
  - TEST: `python -m pytest -q tests/unit tests/integration/test_extending.py`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate prompt-show --strict`. Check that every scenario of the delta specs has a test named in tasks 2–4, and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate prompt-show --strict`

## Workflow follow-up

- After the release that ships `orch prompts show`, run `orch doctor` in this workspace and decide for each `prompts-dir` warning whether the copy is still wanted; record the decision in a ticket, not in `orch.toml`.
- Check at the next `role:worker` dispatch in this repo: `orch prompts show --ticket <id> --json`, taken just before the run, joins to the prompt the run sent (the fake-free check of REQ-332 on a real workspace, with the human's approval per AGENTS.md must-do 6).
