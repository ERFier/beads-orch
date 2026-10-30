# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-357 to REQ-366, and the ADR has the reserved number ADR-0074; keep them.

Test tiers: the field checks, the registry, the selection and the prompt rules are in-process (unit). Records, merges, the empty commit, import, list and accept need git, the fake `bd` or a CLI process (integration), as `tests/integration/test_decision_tree.py` and `tests/integration/test_change_merge.py` do today. No new e2e test. One existing expectation changes because the spec changes the part's source label (task 5.1); no test is weakened or removed beyond it. The fake architects report `decision` instead of writing `decisions.md` (task 7.1); no test reads that file today.

This change's own ADR still gets its line in `docs/decisions.md` (task 1.1): the file is this repo's `decisions_file` until the import of the Workflow follow-up.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0074-decision-records.md`.
  - Content:
    - design Decisions 1–10, their rejected alternatives, the invariants, the risks and the migration;
    - the observations of the proposal's Why (141 KB and 77 entries on 2026-10-29, 65 ADR summaries and 12 decisions without an ADR, the 5000-character tail showing 2 entries, six merge-resolve runs for the file that day), and that no saving is claimed;
    - amends ADR-0014 (the text of the decision-documentation ticket; routing unchanged) and ADR-0058 (the toctree "Ideas and decisions" no longer lists `docs/decisions.md`); names the candidate `beads-orch-x8fk` and the requirements REQ-357 to REQ-366 (added);
    - says the change is not BREAKING and adds one result-file field (`decision`), one state map (`decisions`), the commands `orch decisions import`, `list` and `accept`, the labels `decision` and `area:<name>`, the use of the Beads type `decision` and the dependency type `supersedes`, and the module `decisions.py`; no `orch.toml` key, journal field, hook event, kind, placeholder, environment variable or dependency; `decisions_file` deprecated for one release.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style, and "Amended by ADR-0074 (decision records)" to the status lines of ADR-0014 and ADR-0058.
  - Security docs:
    - `docs/security/threat-model.md`: one STRIDE row for the new flow "result field `decision` → commit body, review ticket, Beads record → prompt part" (tampering: an agent edits or creates `decision` issues, mitigated by the registry digest; elevation: an agent's text becomes a rule, mitigated by review and merge before registration; spoofing: `orch-agent` has no decision command). Take the row id from `orch-agent ids`. It folds into the existing risk of agent output reaching prompts (no new `R-` id unless the assessment rates it outside the band). Add an assessment paragraph in the style of the ADR-0062 one;
    - `docs/security/security-requirements.md`: add the index lines REQ-357 to REQ-366 (class `spec`, `decision-records: <requirement name>`) and a mapping paragraph (status **planned**) naming the tests of tasks 2–7.
  - Files: `docs/adr/0074-decision-records.md`, `docs/adr/0014-single-repo-mode.md`, `docs/adr/0058-docs-site.md`, `docs/decisions.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Records and registry

- [ ] 2.1 Add `decisions.py` with the record and the registry (design Decisions 1 and 2).
  - `src/beads_orch/decisions.py`:
    - `create(db, text, *, source, adr, areas, change) -> tuple[str, str]`: `bd_create` with type `decision`, priority 4, no parent, labels `decision`, `area:<a>` and `change:<c>`, the title and description of Decision 1; then `beads.issue` and the SHA-256 of `title + "\n" + description` as stored; returns `(id, sha)`;
    - `register(s, db, rid, *, sha, date, adr, areas, change, scope, source)`, `registry(s, db)` and `entry_ok(raw)` (field-by-field load: id by the ticket-id rule, `sha` 64 hex digits, `date` `YYYY-MM-DD`, `adr` `ADR-[0-9]{4,6}` or null, `areas` by the area pattern, `scope` `base` or `change:<name>` by `change_value_ok`, `superseded_by` an id or null, `source` a string);
    - `records(db) -> dict[str, dict]`: one `bd list --all --label decision --limit 0 --json`, keyed by id;
    - `state_of(entry, row) -> str`: `ok`, `changed`, `missing` or `superseded by <id>`; `changed` is logged once per id and process.
  - `src/beads_orch/state.py`: `load_state` defaults `decisions` to `{}` and drops bad entries with a log line; `save_state` merges it per entry like the other top-level maps.
  - Files: `src/beads_orch/decisions.py`, `src/beads_orch/state.py`, `tests/unit/test_decisions.py`, `tests/integration/test_decisions_records.py`.
  - Verify:
    - (unit) `test_req358_entry_load`, parametrized: a valid entry loads; a bad id, a short `sha`, a bad `scope`, bad areas or a non-dict is dropped (scenario "Bad registry entry"); a missing map reads as `{}`;
    - (unit) `test_req358_state_of`, parametrized: matching digest `ok`, changed description `changed` (logged once for two calls), no row `missing`, `superseded_by` set, a row of type `task` is not `ok`;
    - (integration) `test_req357_record_fields`: `create` with the fake `bd` gives a `decision` issue with the labels, no parent, the description with the `Source:` line, and the returned digest matches what `bd show` returns.
  - TEST: `python -m pytest -q tests/unit/test_decisions.py tests/integration/test_decisions_records.py`

## 3. The result field

- [ ] 3.1 Check the field and carry it to the commit and the review (design Decisions 3 and 5).
  - `src/beads_orch/decisions.py`: `check(res, db, s) -> dict | None` with the rules of Decision 3; raises `ValueError("decision: <reason>")`.
  - `src/beads_orch/kinds.py` (work path): on a done result, `check` before the commit; a `ValueError` fails the attempt with its message; the checked value goes to `st["decision"]`; the review ticket's description gets `Decision to record: <text>`; the `no change: already on <base>` close is skipped when `st["decision"]` is set.
  - `src/beads_orch/gitops.py`: `commit_all(path, subject, body, *, allow_empty=False)` commits with `--allow-empty` when asked and nothing is staged; `commit_body` adds the paragraph `Decision: <text>` when the ticket state has a decision.
  - Files: `src/beads_orch/decisions.py`, `src/beads_orch/kinds.py`, `src/beads_orch/gitops.py`, `tests/unit/test_decisions.py`, `tests/integration/test_decisions_work.py`.
  - Verify:
    - (unit) `test_req359_check`, parametrized: scenario "Valid field" (the returned value), "Text too long or on two lines" (601 characters, a line break, an empty text), a bad `adr`, six areas, a bad area name, "Unknown record in supersedes", a superseded record in `supersedes`, scenario "Hostile text" (ESC masked, text kept as data), and "Result without the field" (`None`);
    - (integration) `test_req359_commit_and_review`: a fake-agent work run with the field gives the commit body line and the review ticket line (scenario "Valid field"), and a run with a bad field fails the attempt with a `decision:` reason and creates no record;
    - (integration) `test_req361_decision_only`, parametrized: scenario "Document decision without an ADR" up to the review ticket (one empty commit with the paragraph), and scenario "No change and no decision" (closed without review as before).
  - TEST: `python -m pytest -q tests/unit/test_decisions.py tests/integration/test_decisions_work.py`

## 4. Merge and supersession

- [ ] 4.1 Create the record before the merge and register it after it (design Decisions 4 and 6).
  - `src/beads_orch/gitops.py`:
    - `do_merge`: before `merge_into`, `decisions.create` when `st["decision"]` has no `record`; a failure returns `(False, "decision record not created: <Type>", "env")`; after a successful merge, `register` with scope `base` or `change:<name>` and the merge date, supersession, then `bd_close` with `Recorded at the merge of <tid> into <target>` (a failing close is logged);
    - `_merge_change`: after a successful change merge, every entry with scope `change:<name>` gets scope `base` and the merge date;
    - where an integration record is removed without a change merge, its `change:<name>` entries are removed and logged.
  - `src/beads_orch/decisions.py`: `supersede(s, db, new, olds)` with the checks and log line of Decision 6 and `dep_add(db, new, old, "supersedes")`.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/decisions.py`, `tests/integration/test_decisions_merge.py`, `tests/unit/test_pipeline_ast.py` (only if its call allowlist needs the new calls).
  - Verify (integration, temporary git repo and the fake `bd`):
    - `test_req360_merge`, parametrized: scenarios "Merge into the base branch", "Not merged yet", "Merge gate fails after the record was created" (one record, registered only after the second merge) and "Record not created" (a `bd create` stand-in that raises; no merge, nothing registered);
    - `test_req360_change_scope`: scenarios "Ticket inside a change" and "Change merge", and the removal of an integration record without a change merge removes its entries;
    - `test_req361_decision_only_merges`: the empty commit of task 3.1 merges through `merge_into` and the record is registered (scenario "Document decision without an ADR", end to end in one repo);
    - `test_req362_supersede`, parametrized: scenarios "Supersede" and "Superseded meanwhile".
  - TEST: `python -m pytest -q tests/integration/test_decisions_merge.py tests/unit/test_pipeline_ast.py`

## 5. The prompt part

- [ ] 5.1 Select decisions for the prompt (design Decision 7, and the file part of Decision 10).
  - `src/beads_orch/decisions.py`: `select(entries, rows, *, areas, change, limit=DECISIONS_MAX) -> list[str]` with the three groups, the order, the line format, the 400-character cut and the "left out" line; `DECISIONS_MAX = 6000`.
  - `src/beads_orch/state.py`: `decisions_text(db, ticket=None)` uses `records` and `select` per repo of `_dbs_for(db)`; a failing `bd list` gives `- (decision records of <db> not readable)`; the deprecated file tail goes under `### <label> (decisions_file, deprecated)`; pending general answers as today.
  - `src/beads_orch/agents.py`: `ticket_context_parts` passes the ticket; the part's source is `project decisions (Beads decision records)`, plus ` and <decisions_file>` while the key is set.
  - Files: `src/beads_orch/decisions.py`, `src/beads_orch/state.py`, `src/beads_orch/agents.py`, `tests/unit/test_decisions.py`, `tests/unit/test_ticket_context.py`, `tests/integration/test_decisions_prompt.py`.
  - Verify:
    - (unit) `test_req363_select`, parametrized: scenarios "Decision without an ADR", "Area match" and "Bound"; superseded, changed and `change:` entries of another change are left out; newest first within a group;
    - (unit) the existing source assertion of `tests/unit/test_ticket_context.py` (`project decisions D.md`) becomes `project decisions (Beads decision records) and D.md`, because the spec changes the label;
    - (integration) `test_req363_part`, parametrized: scenarios "System decisions", "Records not readable" (a `bd list` stand-in that fails; the run still starts), "Record created by an agent" and "Label added by hand" (REQ-358), and "File still read" (REQ-366).
  - TEST: `python -m pytest -q tests/unit/test_decisions.py tests/unit/test_ticket_context.py tests/integration/test_decisions_prompt.py`

## 6. Commands

- [ ] 6.1 Add `orch decisions import`, `list` and `accept` (design Decision 8).
  - `src/beads_orch/decisions.py`: `entries(path) -> list[Entry]` for a log file and an ADR folder (keys, dates, texts, the 2000-character cut, the ADR date from `git log -1 --format=%cs` with today as fallback), `import_entries(s, db, entries, only, dry_run)`, `accept(s, db, ids)`.
  - `src/beads_orch/cli.py`: the command group `decisions` with `import --repo <db> <path> [--dry-run] [--only <key>]...`, `list --repo <db>` and `accept --repo <db> <id>...`, taking the state lock for writes; exit codes 2 (bad key, bad id, unknown repo) and 1 (failing `bd`); no `orch-agent` counterpart.
  - Files: `src/beads_orch/decisions.py`, `src/beads_orch/cli.py`, `tests/unit/test_decisions.py`, `tests/integration/test_decisions_cli.py`, the generated CLI reference under `docs/reference/` if the docs tests require it to be fresh.
  - Verify:
    - (unit) `test_req364_entries`, parametrized: a log with dated, ADR and plain lines and non-`- ` lines; an ADR folder with numbered and unnumbered files; scenario "Hostile log line" (ESC masked);
    - (integration) `test_req364_import`, parametrized: scenarios "Decision log", "Second run", "ADR folder after the log", "Dry run and selection", an `--only` key not in the source (exit 2), and a `bd create` stand-in that fails on the second entry (exit 1 naming its key, the first entry stays registered, a rerun imports the rest);
    - (integration) `test_req365_list_accept`, parametrized: scenarios "List", "Accept after a lost state" and "Accept a task";
    - (unit) `test_req357_no_agent_command`: scenario "No agent command" over the `orch-agent` parser.
  - TEST: `python -m pytest -q tests/unit/test_decisions.py tests/integration/test_decisions_cli.py`

## 7. Prompts, templates and doctor

- [ ] 7.1 Change the writers and deprecate `decisions_file` (design Decisions 9 and 10).
  - Bundled prompts: `architect.md` item 4 and its finish example, `system-architect.md` item 3, the sequential-id rule of `proposer.md`, `worker.md` and `system-security-architect.md`, one sentence in `planner.md` and `openspec-input.md` on `area:` labels; first lines and the spec-input headings unchanged.
  - `src/beads_orch/state.py`: the text of `add_pending_decision` (Decision 9); title, labels, parent and pending file unchanged.
  - `tests/fakes/agent`: the system and repo architect branches report `decision` instead of writing `decisions.md`.
  - `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`: drop the `decisions_file` lines.
  - `src/beads_orch/doctor.py`: one warning per repo that sets `decisions_file`, with the message of REQ-366.
  - Files: the prompts above, `src/beads_orch/state.py`, `src/beads_orch/doctor.py`, both templates, `tests/fakes/agent`, `tests/unit/test_prompts.py`, `tests/unit/test_req_prompt_rules.py`, `tests/integration/test_decision_tree.py`, `tests/integration/test_doctor_checks.py`, `tests/integration/test_workspace_template.py`.
  - Verify:
    - (unit) `test_req366_bundled_prompts`: scenario "Bundled prompts"; the id-allocation prompt test still passes (every listed prompt still has `$ORCH ids`);
    - (integration) `test_req366_document_decision_ticket` in `tests/integration/test_decision_tree.py`: scenario "Decision documentation ticket"; the existing tree tests pass unchanged;
    - (integration) `test_req366_doctor_warns`: scenario "Doctor warning", and no warning without the key;
    - (integration) the template tests: a fresh `orch init` workspace sets no `decisions_file` and loads;
    - the e2e flow passes unchanged with the fake architects' `decision` field.
  - TEST: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_req_prompt_rules.py tests/integration/test_decision_tree.py tests/integration/test_doctor_checks.py tests/integration/test_workspace_template.py`

## 8. Docs

- [ ] 8.1 Update the user docs, the docs site and the fragments.
  - `docs/index.md`: drop `/docs/decisions` from the toctree "Ideas and decisions"; `docs/conf.py`: exclude `decisions.md` from the build. The section keeps its name.
  - `docs/architecture.md`: the result-file field `decision`, the state map `decisions`, the module `decisions.py` in the module map, and a sentence in the security model that only registered, unchanged records reach the prompt as decisions.
  - `docs/extending.md`: decision records (writers, registry, scopes, selection, the commands, migration from a `decisions_file`); `decisions_file` marked deprecated in the key table.
  - `docs/reference/result-file.md`: the field `decision` and its checks.
  - `docs/reference/labels.md`: rows for `decision` and `area:<name>`, the ticket type `decision` and the dependency type `supersedes`.
  - `docs/agents/architect.md`: this repo's architects report decisions in the result field.
  - `changelog.d/+decision-records.added.md` ("Decisions are Beads records of type `decision`: architects report them in the result field `decision`, orch records them when the ticket merges, and the prompt shows the ones that apply; `orch decisions import`, `list` and `accept` manage them.") and `changelog.d/+decision-records.changed.md` ("`decisions_file` is deprecated: it is still read for one release; import it with `orch decisions import` and remove the key.").
  - Files: `docs/index.md`, `docs/conf.py`, `docs/architecture.md`, `docs/extending.md`, `docs/reference/result-file.md`, `docs/reference/labels.md`, `docs/agents/architect.md`, the two fragments.
  - Verify: `towncrier build --draft --version 0.0.0` lists both fragments. The doc tests pass (unit `tests/unit/test_docs_site.py`, `tests/unit/test_docs_labels.py`, `tests/unit/test_docs_reference.py`, and `tests/integration/test_extending.py`); the strict docs build passes with `docs/decisions.md` excluded.
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_labels.py tests/unit/test_docs_reference.py tests/integration/test_extending.py`

## 9. Integration

- [ ] 9.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate decision-records --strict`. Check that every scenario of the delta spec has a test named in tasks 2–7, and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened beyond the expectation change named at the top.
  - TEST: `openspec validate decision-records --strict`

## Workflow follow-up

- After the release that ships this change, and after `orch run` restarted on it: `orch decisions import --repo beads-orch docs/decisions.md --dry-run`; the human picks the binding entries (the 12 decisions without an ADR at least), runs the import with `--only` for them or without it for all, and checks `orch decisions list --repo beads-orch` shows every imported record `ok`.
- Then remove `decisions_file` from `[repos.beads-orch]` in this repo's `orch.toml`, and check `orch doctor` no longer warns about it.
- File a `docs/` ticket that deletes `docs/decisions.md` and its exclusion in `docs/conf.py`, and replaces "plus a line in docs/decisions.md" in `openspec/config.yaml` with the result field `decision`.
- Check the first agent prompt after the import with `orch prompts show --ticket <id>`: the part "project decisions" lists the imported decisions without an ADR, stays under 6000 characters, and no record shows as changed (this checks that the real `bd list --json` carries the description).
- Check the first change planned after the release: its tickets carry `area:` labels, and an architect ticket's merge registered a record with scope `change:<name>` that the change merge moved to `base`.
- Count merge-resolve runs caused by decisions over the two weeks after the file is removed; expected none (the Why's six runs on 2026-10-29 are the baseline).
