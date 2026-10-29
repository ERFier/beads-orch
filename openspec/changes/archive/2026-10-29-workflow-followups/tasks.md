# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-326..REQ-329 and the ADR the reserved number ADR-0062; keep them.

There is no new e2e test. Reading the section and building the ticket text are pure functions (unit). The step reads git objects and creates a ticket through `bd`, which an integration test in a temporary git repo with the fake `bd` shows. `tests/fakes/` does not change. No existing test changes its expectations, and none is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0062-workflow-followups.md`.
  - Content:
    - design Decisions 1–6, their rejected alternatives, the invariants and the risks;
    - the observations of the proposal's Why (`beads-orch-16b7.21`, `beads-orch-n32x.17`, the hand-made split into `beads-orch-1ojq`);
    - amends ADR-0026 (a new built-in step kind `follow-up`) and the coverage check of ADR-0012 / `docs/specs.md` (a `bad` line for a follow-up ticket);
    - names the candidate `beads-orch-5szx` and the requirements REQ-326..REQ-329;
    - says the change is not BREAKING and adds one step name (`follow-up`), and no `orch.toml` key, state field, result-file field, journal field, hook event, label, CLI command or option, module or dependency.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style, and "Amended by ADR-0062 (step `follow-up`)" to the status line of ADR-0026.
  - In `docs/security/threat-model.md`:
    - add STRIDE row CP39 to the change-pipeline table: the follow-up section (change text, written by agents) flows into a human-task ticket (**T**, **I**). Mitigations: quoted with `> `, cleaned by `approval.clean`, cut at 8000 characters; the ticket has no role and is never dispatched; the title uses only the checked change name and version. It folds into R-21 (no new `R-` id);
    - add the index lines REQ-326..REQ-329 with class `spec`, and a mapping paragraph in the style of REQ-322..REQ-325 (status **planned**).
  - Files: `docs/adr/0062-workflow-followups.md`, `docs/adr/0026-change-pipeline.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Configuration

- [ ] 2.1 Register the step name and check its order (design Decisions 1 and 2).
  - `hooks.py`: `follow-up` joins `BUILTIN_STEP_KINDS`.
  - `config.py`: `_check_pipeline_table` refuses `follow-up` without `release` before it: `steps: step 'follow-up' needs a release step before it`.
  - Files: `src/beads_orch/hooks.py`, `src/beads_orch/config.py`, `tests/unit/test_config_pipeline.py`, `tests/unit/test_step_kinds.py`.
  - Verify (unit):
    - `test_req327_follow_up_needs_release`, parametrized: `["follow-up", "release"]` and `["follow-up"]` fail `Config.load` with a `ConfigError` naming `follow-up` and `release`; the scenario "follow-up after restart-self" loads.
    - A plugin that registers `follow-up` without `builtin=True` is refused like the other built-in names (extend the existing case in `tests/unit/test_step_kinds.py`).
    - `tests/unit/test_pipeline_ast.py` keeps passing: the new `bd_create` call uses only the label set `["human-task"]`.
  - TEST: `python -m pytest -q tests/unit/test_config_pipeline.py tests/unit/test_step_kinds.py tests/unit/test_pipeline_ast.py`

## 3. The follow-up step

- [ ] 3.1 The section reader and the ticket text as pure functions (design Decisions 3 and 4).
  - `pipeline.py`:
    - `follow_up_section(text: str) -> str | None`: the lines after the first line equal to `## Workflow follow-up` (case-insensitive, trailing spaces ignored) up to the next line starting with `# ` or `## `, stripped; `None` without the heading or for an empty section.
    - `follow_up_text(name, tag, run, path, commit, section) -> str`: the description of design Decision 4. Each section line goes through `approval.clean` and gets the prefix `> `. The quoted part is cut at 8000 characters with `CUT_NOTE`.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_follow_up.py` (new).
  - Verify (unit):
    - `test_req326_section`, parametrized:
      - a section between `## 7. Integration` and the end;
      - a section followed by `## Notes` stops there;
      - `### Detail` inside the section is kept;
      - `## workflow follow-up  ` (case, trailing spaces) is found;
      - no heading → `None`; a heading with only blank lines → `None`;
      - two sections → the first.
    - `test_req326_text`: scenario "Hostile section text". Every line from the section starts with `> `, no line of the description starts with `TEST:`, `Spec:`, `Spec tasks:` or `Candidates:`, the ESC is masked, and `gitops.test_cmd`-style parsing (`TEST:` as the first description line) finds nothing. A section of 20000 characters is cut and ends with `CUT_NOTE`.
  - TEST: `python -m pytest -q tests/unit/test_pipeline_follow_up.py`

- [ ] 3.2 The step kind `follow-up` (design Decisions 2, 3 and 4).
  - `pipeline.py`: `_follow_up(ctx)`, registered with `hooks.step_kind("follow-up", builtin=True)`:
    - the skip checks of Decision 2, in order (no tag; no change name; not OpenSpec), each done with its message and a log line `pipeline <db>: <message>`;
    - read the archived `tasks.md` at `e["commit"]` with `git ls-tree` and `git show` as argument lists (Decision 3);
    - `bd_create(db, f"Workflow follow-up of {name} ({tag})", text, ["human-task"], 2, None, "task")`; a `related` link to the change ticket of the spec record of `e["change"]` when it is a valid id (`_id_or_none`), a refused link only logged;
    - `done` with `created <id>`; a failed `bd_create` is `fail` with `follow-up ticket not created: <Type>`; a failed `git` call other than a missing path is `fail` with `follow-up: git failed: <Type>`.
  - Files: `src/beads_orch/pipeline.py`, `tests/integration/test_pipeline_follow_up.py` (new).
  - Verify (integration, a temporary git repo with an archived change, the fake `bd` and a pipeline entry as the existing `test_pipeline_release.py` builds it):
    - `test_req326_follow_up_after_release`: scenario "Follow-up after a release". `bd show` of the new ticket lists the change ticket as related, it has no parent and no `change:` label, and the entry's index is past `follow-up`.
    - `test_req326_skips`, parametrized: scenarios "Nothing released", "Run without a change", "Spec Kit repo", "No section", and no archive folder (`follow-up: no archived tasks.md of x`). No ticket exists after each.
    - `test_req326_archive_at_change_merge`: a later commit on the base branch that changes the archived `tasks.md` does not change the quoted text.
    - `test_req326_create_fails`: scenario "Ticket not created", with a `bd_create` stand-in that raises; after `orch pipeline resume` with a working `bd` the ticket exists once.
    - `test_req326_no_change_ticket`: a spec record without `change_ticket` creates the ticket without a link and does not fail.
  - TEST: `python -m pytest -q tests/integration/test_pipeline_follow_up.py tests/integration/test_pipeline_release.py`

## 4. Planning

- [ ] 4.1 Send a plan back that files the follow-up (design Decision 5).
  - `specs.py`: in `coverage`, a created ticket whose `Spec tasks:` value is `none (<reason>)` and whose reason matches `workflow[ -]follow-?ups?` (case-insensitive) becomes a `bad` entry with the message of Decision 5. The reason is not stored.
  - `src/beads_orch/prompts/openspec-input.md`: the rule "The section 'Workflow follow-up' of tasks.md gets no ticket; orch creates it as a human task after the release (pipeline step `follow-up`)." The first line of the prompt and its headings stay unchanged.
  - Files: `src/beads_orch/specs.py`, `src/beads_orch/prompts/openspec-input.md`, `tests/unit/test_specs.py`, `tests/unit/test_prompts.py`.
  - Verify (unit):
    - `test_req328_follow_up_ticket_is_bad`, parametrized over `none (workflow follow-up of tasks.md)`, `none (Workflow follow-up)` and `none (workflow followups)`: scenario "Planner files the follow-up".
    - Extend `test_prose_line_and_epic_line_are_bad`'s neighbour cases with scenario "Other reason": no `bad` entry for `none (architect-added; defines the schema)`.
    - `test_req328_planner_rule` (in `tests/unit/test_prompts.py`): the rendered OpenSpec input holds the rule.
  - TEST: `python -m pytest -q tests/unit/test_specs.py tests/unit/test_prompts.py`

- [ ] 4.2 The proposer rule (design Decision 6).
  - `src/beads_orch/prompts/proposer.md`: the rule of Decision 6 under "What you do". The first line stays unchanged.
  - `openspec/config.yaml`: the `tasks` rule on the Workflow follow-up says that a needed `orch.toml` change the installed orch understands is a numbered task, and the section keeps only what comes after the release (checks, measurements, `orch.toml` changes that use what the change adds).
  - Files: `src/beads_orch/prompts/proposer.md`, `openspec/config.yaml`, `tests/unit/test_proposer_prompt.py`.
  - Verify (unit): `test_req329_proposer_rule`, scenario "Proposer prompt". The existing proposer prompt tests pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_proposer_prompt.py tests/unit/test_prompts.py`

## 5. Docs

- [ ] 5.1 Update the user docs, the templates and add the fragment.
  - `docs/extending.md`: the pipeline section lists `follow-up` with its skips, the ticket it creates, that it does not wait, and that it needs `release` before it; "Migration: none".
  - `docs/specs.md`: "Archiving OpenSpec changes" says that the `follow-up` step quotes the archived section after the release; "Agent instructions" says that the Workflow follow-up gets no ticket and that a plan with such a ticket is sent back.
  - `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: the commented `steps` example shows `follow-up` after `restart-self`.
  - `changelog.d/+workflow-followups.added.md`: one `added` fragment ("A new pipeline step `follow-up` turns the Workflow follow-up of a released OpenSpec change into one standalone human task, and a plan that files it as a ticket of the change is sent back.").
  - Files: `docs/extending.md`, `docs/specs.md`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `changelog.d/+workflow-followups.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under added. The existing template and doc tests pass (unit, plus `tests/integration/test_extending.py`).
  - TEST: `python -m pytest -q tests/unit tests/integration/test_extending.py`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate workflow-followups --strict`. Check that every scenario of the delta specs has a test named in tasks 2–4, and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate workflow-followups --strict`

## Workflow follow-up

- Close candidate `beads-orch-5szx` with the change (pipeline step `close-candidates`).
- After the release that ships `follow-up`, and after `orch run` restarted on it, the human adds `"follow-up"` after `"restart-self"` to `[repos.beads-orch.pipeline] steps` in this repo's `orch.toml` (a reviewed ticket). An older orch refuses the unknown step name, so this cannot be a numbered task of this change.
- Remove the supervisor's handover rule "after each release+restart apply the Workflow follow-ups" once the next release created its follow-up ticket.
- Check at the next release with a Workflow follow-up: exactly one ticket `Workflow follow-up of <change> (v<version>)` exists, outside the change's epic, related to the change ticket, and the pipeline went on to `propose` without waiting.
