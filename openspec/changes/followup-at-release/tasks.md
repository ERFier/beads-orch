# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirement has the reserved id REQ-356, the MODIFIED requirements keep REQ-326, REQ-327 and REQ-341, and the ADR has the reserved number ADR-0073; keep them.

There is no new e2e test. The ticket text, the entry field and the config check are in-process (unit). Filing, recording and versioning go through git objects and `bd`, which integration tests in a temporary git repo with the fake `bd` show, as `tests/integration/test_pipeline_follow_up.py` does today. Two existing expectations change because the spec changes, and no other test is weakened or removed:
- the `["follow-up"]` case of `test_req327_follow_up_needs_release` now loads (scenario "follow-up without release");
- the `{"tag": None}` case of `test_req326_skips` now creates an `(unreleased)` ticket (scenario "Nothing released") and moves to the new test of task 4.1.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0073-followup-at-release.md`.
  - Content:
    - design Decisions 1–5, their rejected alternatives, the invariants, the risks and the migration;
    - the observations of the proposal's Why (releases on demand since 2026-10-29, `steps = ["close-candidates", "propose", "plan"]`, the follow-ups of `host-in-journal` and `notification-routing` filed by hand);
    - amends ADR-0062 (Decision 2 "only after a real release" and the config check) and names the candidate `beads-orch-kfbx` and the requirements REQ-326, REQ-327, REQ-341 (modified) and REQ-356 (added);
    - says the change is not BREAKING and adds one state field (`unreleased` in the pipeline entry) and no `orch.toml` key, step name, result-file field, journal field, hook event, kind, label, CLI command or option, module or dependency; `tests/fakes/` gains `bd update --title`.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style, and "Amended by ADR-0073 (filing at the change merge)" to the status line of ADR-0062.
  - Security docs:
    - `docs/security/threat-model.md`: amend STRIDE row CP39: the step also files `(unreleased)` tickets and later sets their title and appends a note. Title and note come only from the recorded name (checked by `check_change_name`), the tag (`VERSION_RE`) and orch's run id. The record in `state.json` holds only checked values; ticket text is never read back except the status. It still folds into R-21 (no new `R-` id). Add an assessment paragraph in the style of the ADR-0062 one;
    - `docs/security/security-requirements.md`: add the index line REQ-356 (class `spec`, `change-pipeline: A release versions the unreleased follow-ups`) and a mapping paragraph (status **planned**) naming the tests of tasks 3–5.
  - Files: `docs/adr/0073-followup-at-release.md`, `docs/adr/0062-workflow-followups.md`, `docs/decisions.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Fakes

- [ ] 2.1 Teach both fake `bd` programs `update --title` (design Decision 3).
  - `tests/fakes/bd` and `tests/fakes/bd-go/main.go`: `bd update <id> --title <text>` sets the title; it combines with `--append-notes` in one call, as the real `bd` does. Rebuild the binaries and the manifest with `python tests/fakes/bd-go/build.py`.
  - `src/beads_orch/beads.py`: `title_set(db, tid, title, note)` runs `bd update <id> --title <title> --append-notes <note>` as one argument list.
  - Files: `tests/fakes/bd`, `tests/fakes/bd-go/main.go`, `tests/fakes/bin/**`, `src/beads_orch/beads.py`, `tests/integration/test_fake_bd.py`, `tests/unit/test_beads.py`.
  - Verify:
    - (integration) extend the parity steps of `tests/integration/test_fake_bd.py` with `update --title ... --append-notes ...`; both fakes give the same stdout and `db.json`, and the freshness check of `SOURCE.sha256` passes;
    - (unit) `tests/unit/test_beads.py`: `title_set` passes exactly `["update", <id>, "--title", <title>, "--append-notes", <note>]` (extend the existing `notes_append` case).
  - TEST: `python -m pytest -q tests/integration/test_fake_bd.py tests/unit/test_beads.py`

## 3. Configuration

- [ ] 3.1 Relax the order check and the doctor feature (design Decision 5).
  - `config.py`: `_check_pipeline_table` refuses `follow-up` only when `steps` also lists `release` and `release` is not before it; the message stays `steps: step 'follow-up' needs a release step before it`.
  - `pipeline.py`: the feature `follow-up` applies to every repo with a pipeline and is configured when every pipeline lists `follow-up`; summary "a repo pipeline lists the follow-up step"; since `0.39.0` unchanged.
  - Files: `src/beads_orch/config.py`, `src/beads_orch/pipeline.py`, `tests/unit/test_config_pipeline.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit):
    - `test_req327_follow_up_needs_release` keeps `["follow-up", "release"]` (scenario "follow-up before release") and loses `["follow-up"]`; `test_req327_follow_up_after_restart_self_loads` is parametrized with scenario "follow-up without release" (`["close-candidates", "follow-up", "propose", "plan"]` loads);
    - `tests/unit/test_doctor_config_coverage.py`: the existing "Release without follow-up" case passes unchanged; add scenario "Pipeline without release and follow-up" (`test_req341_follow_up_without_release`) as a parametrized case of the same test; a pipeline listing `follow-up` without `release` gives no `follow-up` line.
  - TEST: `python -m pytest -q tests/unit/test_config_pipeline.py tests/unit/test_doctor_config_coverage.py`

## 4. The follow-up step

- [ ] 4.1 File `(unreleased)` tickets and record them (design Decisions 1, 2 and 4).
  - `pipeline.py`:
    - `follow_up_text(name, tag, run, path, commit, section)` takes `tag: str | None`; with `None` the header of Decision 1, with a tag exactly today's text;
    - the entry field `unreleased` (`_defaults` `[]`; `_entry` loads only checked items, last `UNRELEASED_MAX = 50`; a record dropped by the cap is logged `pipeline <db>: follow-up: <id> no longer tracked`; `_begin` keeps it);
    - `_follow_up` without a tag: no skip; the other checks as today; a record with the current run id → done with `created <id>` of it, no ticket; else `bd_create` with the title `Workflow follow-up of <name> (unreleased)`, the record `{"ticket", "name", "run"}` appended right after it, the `related` link as today.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_follow_up.py`, `tests/unit/test_pipeline_state.py`, `tests/integration/test_pipeline_follow_up.py`.
  - Verify:
    - (unit) `test_req326_text` gets a case with `tag=None`: the header says not released yet and names the commit and run, the quoted lines are unchanged; the hostile-text assertions hold for both headers;
    - (unit) `test_req356_entry_unreleased` in `tests/unit/test_pipeline_state.py`, parametrized: a valid record loads; a bad ticket id, a bad change name, a non-string run or a non-dict is dropped; 51 records keep the last 50; a missing field reads as `[]`; `_begin` keeps the list;
    - (integration) `test_req326_unreleased`: scenario "Nothing released" and scenario "No release step" (a run whose steps are `["follow-up"]`); the ticket is related to the change ticket, has label `human-task` only and no parent, and the entry records it;
    - (integration) `test_req356_resume_files_no_second_ticket`: scenario "Resume files no second ticket";
    - the remaining cases of `test_req326_skips` and the other `test_req326_*` tests pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_pipeline_follow_up.py tests/unit/test_pipeline_state.py tests/integration/test_pipeline_follow_up.py`

- [ ] 4.2 Version the recorded tickets in a run with a tag (design Decision 3).
  - `pipeline.py`: in `_follow_up`, with a tag and before its own checks, each record in order: `beads.issue`; closed → drop, log `pipeline <db>: follow-up: <id> closed before <tag>, not versioned`; else `beads.title_set(db, id, f"Workflow follow-up of {name} ({tag})", f"released as {tag} (pipeline run {run})")`, drop the record, log `pipeline <db>: follow-up: <id> versioned as <tag>`; a failing `bd` call is `fail` with `follow-up: <id> not versioned: <Type>`, records already handled stay dropped. Then the own part as today.
  - Files: `src/beads_orch/pipeline.py`, `tests/integration/test_pipeline_follow_up.py`, `tests/unit/test_pipeline_ast.py` (only if its call allowlist needs `title_set`).
  - Verify (integration, the fake `bd`):
    - `test_req356_two_merges_then_release`: scenario "Two merges, then one release" — two runs without a tag, then a run with tag `v1.0.0`: three tickets, all titled with `(v1.0.0)`, the two earlier with the note, `unreleased` empty;
    - `test_req356_skips_and_keeps`, parametrized: scenarios "Closed before the release", "Nothing released keeps the record" and "Release without a change";
    - `test_req356_update_fails`: scenario "Update fails" with a `title_set` stand-in that raises for the second record; after the resume both are versioned and each note appears once;
    - `test_req326_follow_up_after_release` passes unchanged (a release after every change gives today's result, nothing recorded).
  - TEST: `python -m pytest -q tests/integration/test_pipeline_follow_up.py tests/unit/test_pipeline_ast.py`

## 5. Docs

- [ ] 5.1 Update the user docs and add the fragment.
  - `docs/extending.md`: "Workflow follow-up" says that the step files `(unreleased)` tickets in a run without a tag, records them and versions the open ones at the next release, drops closed ones, and needs `release` before it only when both are listed; the step table row and the config error row say the same; "Migration: none", with the downgrade note of the design.
  - `docs/architecture.md`: the state table row of the change pipeline lists `unreleased` (`ticket`, `name`, `run`; at most 50; older versions ignore it).
  - `changelog.d/+followup-at-release.changed.md`: one `changed` fragment ("The pipeline step `follow-up` no longer needs a release: a change merged without a release gets its Workflow follow-up as an `(unreleased)` ticket, and the next release adds its version.").
  - Files: `docs/extending.md`, `docs/architecture.md`, `changelog.d/+followup-at-release.changed.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under changed. The doc tests pass (unit, plus `tests/integration/test_extending.py`).
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py tests/integration/test_extending.py`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate followup-at-release --strict`. Check that every scenario of the delta specs has a test named in tasks 3–4, and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened beyond the two expectation changes named at the top.
  - TEST: `openspec validate followup-at-release --strict`

## Workflow follow-up

- After the release that ships this change, and after `orch run` restarted on it, the human adds `"follow-up"` to `[repos.beads-orch.pipeline] steps` in this repo's `orch.toml` after `"close-candidates"` (`["close-candidates", "follow-up", "propose", "plan"]`), and the supervisor's releasing set keeps `follow-up` after `restart-self`. An older orch refuses `follow-up` without `release`, so this cannot be a numbered task of this change.
- Remove the supervisor's rule that files the follow-ups of unreleased change merges by hand once the next release versioned a recorded ticket.
- Check at the first change merge without a release: one ticket `Workflow follow-up of <change> (unreleased)` exists outside the change's epic, related to the change ticket, and the pipeline went on to `propose`.
- Check at the next release: every open `(unreleased)` ticket of this repo now carries `(v<version>)` and the note `released as v<version> (pipeline run <run>)`, and the field `unreleased` of the repo's pipeline entry in `state.json` is empty.
