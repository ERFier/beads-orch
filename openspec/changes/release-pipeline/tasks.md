# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command.

Keep these reserved ids:
- ADDED requirements REQ-510 to REQ-517 (`release-pipeline`, in spec order) and REQ-518 to REQ-520 (`change-pipeline`, in spec order);
- ADR number ADR-0103;
- risk R-202.

No existing requirement changes its text. Every existing `change-pipeline` test passes unchanged. A test that asserts the old step-list rules (for example `follow-up` after `release`) keeps its meaning for the change pipeline.

Where the tests go:
- **Unit:** configuration checks, the state entry of both kinds, requests, triggers and coalescing, the follow-up containment decision with stubbed git, and CLI argument checks and refusals. All in-process.
- **Integration:** temporary git repos and the fake `bd`:
  - a release run (`release`, `command:`, `restart-self`, `follow-up`);
  - nothing to release;
  - a held release beside a running change pipeline;
  - the flag writes in `do_merge` and `specs._finish`;
  - `orch release` and `orch release after`.
- **e2e:** one flow: a flagged ticket merged by the loop starts a release run that tags, while the change pipeline proposes. No lower tier runs both pipelines and a merge in the same loop.

No test may call a real model or a real `bd`. Requirement tests are named `test_req<n>_…`. No existing test is weakened or removed.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0103-release-pipeline.md` and the security docs.
  - The ADR content:
    - design Decisions 1–8 with their rejected alternatives, the invariants, the risks and the migration;
    - the observations of the proposal's Why (the `orch.toml` round trips `2eadebe6`/`6f7e76a1`, `b1e62988`/`17dc212a`, `1dca44b5`/`83b251e6`; `beads-orch-utbq`), with the 4-hour hold of 0.47.0 marked as reported by the candidate;
    - that no saving is claimed;
    - the candidate `beads-orch-8cs4` and REQ-510 to REQ-520.
  - The ADR amends:
    - ADR-0026: a second pipeline kind; Decisions 1, 6, 7 and 9 now apply per kind; `release` in the change pipeline is deprecated;
    - ADR-0050: its rules apply to the release kind;
    - ADR-0073: versioning by containment.
  - Add one line `Amended by ADR-0103 (…)` under the status line of `docs/adr/0026-change-pipeline.md`, `docs/adr/0050-release-step-holds.md` and `docs/adr/0073-followup-at-release.md`. Change no other text of them.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0103` and the areas `pipeline` and `release`. Do not create a decisions file.
  - `docs/security/security-requirements.md`: index lines in class `spec` for REQ-510 to REQ-520, as `<capability>: <requirement name>`.
  - `docs/security/risk-register.md` and `docs/security/threat-model.md`: R-202 (an agent sets `release_after_merge` through its own `bd` access; L2 × I1, Accept, with the mitigations of design "Risks"). No new DFD element: the flows are the existing merge and pipeline flows.
  - Files: `docs/adr/0103-release-pipeline.md`, `docs/adr/0026-change-pipeline.md`, `docs/adr/0050-release-step-holds.md`, `docs/adr/0073-followup-at-release.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`, `docs/security/threat-model.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Configuration

- [ ] 2.1 Load `[repos.<db>.release]`, `trigger-release` and the deprecation (REQ-510, REQ-518, REQ-519; design Decisions 2 and 7).
  - `config.py`:
    - a checker for the release table, giving `Config.releases` (dict by repo): the keys of design Decision 2, the allowed step kinds, `release` required, the order checks shared with the pipeline table, placeholders `{version}`, `{tag}`, `{repo}` only, and `release_branch` differing from `base_branch`;
    - `trigger-release` in `[repos.<db>.pipeline] steps` needs the release table;
    - `release` in both tables does not load;
    - `release` only in the change pipeline loads and logs the deprecation warning once per process.
  - `confkeys.py`: catalog entries for `repos.*.release` and its keys (ADR-0086).
  - `pipeline.py`: register the Feature `release-pipeline` (keys `repos.*.release`) with a `check` that returns the deprecation text, and resolve `trigger-release` in `check_steps`.
  - Files: `src/beads_orch/config.py`, `src/beads_orch/confkeys.py`, `src/beads_orch/pipeline.py`, `tests/unit/test_config_pipeline.py`, `tests/unit/test_config_release.py` (new).
  - Verify (unit): every scenario of REQ-510, the "No release pipeline" scenario of REQ-518 and both scenarios of REQ-519 as `test_req510_…`, `test_req518_…`, `test_req519_…`; the existing `tests/unit/test_config_pipeline.py` tests pass unchanged; the catalog guard of ADR-0086 passes.
  - Gate: `python -m pytest -q tests/unit/test_config_pipeline.py tests/unit/test_config_release.py tests/unit/test_req_layered_catalog.py`

## 3. The release pipeline state machine

- [ ] 3.1 Run the state machine per pipeline kind (REQ-511, REQ-516; design Decisions 1 and 3).
  - `pipeline.py`:
    - the `Kind` descriptor (`CHANGE`, `RELEASE`) with state section, requests section, config tables, log prefix, hold title and journal type;
    - `entry`, `_tick_repo`, `_apply_requests`, `_check_hold`, `_begin`, `note_start`, `restart_cancelled` and `restart_failed` take the kind; `Restart` carries it;
    - the release kind has no start condition from spec records and no early run;
    - it collects ready `release_triggers` into `pending` (sorted, unique, at most 20 sources), starts a run when none is active, and records `by` and `last`;
    - the agent hold is keyed by `(db, kind)`;
    - `tick` runs the change kind, then the release kind, per repo.
  - `state.py`: `release_pipeline`, `release_requests` and `release_triggers` join `_DICT_SECTIONS`.
  - `journal.py`: the line type `release-pipeline`.
  - `loop.py`: the restart and the restart cleanup pass the kind.
  - Files: `src/beads_orch/pipeline.py`, `src/beads_orch/state.py`, `src/beads_orch/journal.py`, `src/beads_orch/loop.py`, `tests/unit/test_release_pipeline_state.py` (new), `tests/unit/test_pipeline_state.py`, `tests/unit/test_pipeline_agent_hold.py`.
  - Verify (unit): the scenarios "Two flags before the start" and "Request during a run" of REQ-511 and "Change pipeline paused" of REQ-516 as `test_req511_…` and `test_req516_…`, with stubbed step kinds; an old state without the new sections loads unchanged; a release `command:` step's agent hold is not released by the change tick; the existing tests of the touched files pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_release_pipeline_state.py tests/unit/test_pipeline_state.py tests/unit/test_pipeline_agent_hold.py`

- [ ] 3.2 Release runs from the base tip, with steps and holds of their own (REQ-512, REQ-516; design Decision 4).
  - `pipeline.py`:
    - the `release`, `command:`, `restart-self` and `follow-up` step kinds read their table (`release_branch`, `version_command`, `timeout_s`, `commands`, `human`) from the kind that runs them;
    - the hold ticket of the release kind is titled `Release pipeline of <db> held at <step>`;
    - `skip release` keeps the tag for the release kind as for the change kind (REQ-287).
  - Files: `src/beads_orch/pipeline.py`, `tests/integration/test_release_pipeline.py` (new).
  - Verify (integration, temporary git repo, fake `bd`): every scenario of REQ-512 and the scenarios "Release held" and "Skip in the release pipeline" of REQ-516 as `test_req512_…` and `test_req516_…`; `tests/integration/test_pipeline_release.py` passes unchanged.
  - Gate: `python -m pytest -q tests/integration/test_release_pipeline.py tests/integration/test_pipeline_release.py`

## 4. Steps between the pipelines

- [ ] 4.1 Add `trigger-release` and versioning by containment (REQ-513, REQ-518, REQ-520; design Decision 5).
  - `pipeline.py`:
    - the built-in step `trigger-release` writes the trigger `<db>:run:<run>` and is done with `release requested`;
    - `_follow_up_version` versions a record only when its `commit` is an ancestor of the tag (a record without `commit` counts as contained);
    - the change kind's `follow-up` in a run without a tag titles with the lowest `v<x>.<y>.<z>` tag containing the run's commit, else records `{"ticket", "name", "run", "commit"}`;
    - the release tick updates only `unreleased` of the change entry, through one helper.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_follow_up.py`, `tests/integration/test_pipeline_follow_up.py`.
  - Verify: (unit) the containment choice with stubbed git; (integration, temporary git repo with tags) every scenario of REQ-513 and REQ-520 and the scenarios "Release after every change" and "Release held" of REQ-518, as `test_req513_…`, `test_req518_…`, `test_req520_…`. The existing follow-up tests pass unchanged; a record without `commit` is versioned as before.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_follow_up.py tests/integration/test_pipeline_follow_up.py`

## 5. The flag and the command

- [ ] 5.1 Write triggers from flagged merges (REQ-515; design Decision 6).
  - `gitops.do_merge`: after a successful merge, for an issue whose metadata `release_after_merge` is the string `"true"`, write `release_triggers["<db>:<id>"]` once:
    - `after = null` into the base;
    - `after` = the change's spec record key into an integration branch.
  - `specs._finish`: before closing the epic (the change ticket), write the trigger with `after = null` when the epic carries the flag.
  - The release tick logs `release <db>: flag of <id> ignored: no release pipeline` and drops the trigger when the repo has no release table.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/specs.py`, `src/beads_orch/pipeline.py`, `tests/integration/test_release_flag.py` (new).
  - Verify (integration, temporary git repo, fake `bd` with metadata): every scenario of REQ-515 as `test_req515_…`; a second pass writes no second trigger; a value other than `"true"` writes none.
  - Gate: `python -m pytest -q tests/integration/test_release_flag.py`

- [ ] 5.2 Add `orch release` (REQ-511, REQ-514, REQ-516, REQ-517; design Decisions 6 and 8).
  - `cli.py`:
    - `orch release [--repo R] [--json]` shows the fields of design Decision 8;
    - `start`, `pause`, `resume` and `skip <step>` write `release_requests`;
    - `after <id> [--off]` checks the release table, the open status and `metadata_support`, then sets and reads back, or unsets, `release_after_merge`;
    - the five actions join `REFUSED_ACTIONS_IN_AGENT_RUN`;
    - help and completion registry entries (ADR-0023).
  - `beads.py`: the constant `RELEASE_AFTER_KEY = "release_after_merge"`.
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/beads.py`, `tests/unit/test_cli_release.py` (new), `tests/integration/test_release_cli.py` (new).
  - Verify: (unit) argument parsing and the agent-run refusals ("Refused in an agent run" of REQ-511); (integration, fake `bd`) the scenario "Started by a human" of REQ-511, every scenario of REQ-514 and REQ-517, as `test_req511_…`, `test_req514_…`, `test_req517_…`; the CLI help and completion guards pass.
  - Gate: `python -m pytest -q tests/unit/test_cli_release.py tests/integration/test_release_cli.py tests/unit/test_cli_help.py`

## 6. End to end

- [ ] 6.1 Run a flagged merge through the loop with both pipelines.
  - `tests/e2e/test_release_pipeline_flow.py` (new):
    - a workspace with `[repos.<db>.pipeline]` (`close-candidates`, `follow-up`, `propose`) and `[repos.<db>.release]` (`release`, `follow-up`), the fake agent and the fake `bd`;
    - a flagged direct ticket with an `added` fragment is merged by the loop;
    - a release run tags `v<next>`, while the change pipeline proposes its batch.
  - Files: `tests/e2e/test_release_pipeline_flow.py`.
  - Verify (e2e): the tag exists on the release branch, the base contains the release branch, nothing is pushed, and the proposal ticket exists. Ordering is asserted by events, never by durations.
  - Gate: `python -m pytest -q tests/e2e/test_release_pipeline_flow.py`

## 7. Docs and integration

- [ ] 7.1 Update the docs and add the fragments.
  - `docs/extending.md`:
    - a section "Release pipeline (`[repos.<db>.release]`)" with the keys, allowed steps, requests, the flag and `orch release`;
    - the step `trigger-release` in "Built-in step kinds";
    - the deprecation note in "The release";
    - the `[repos.<db>.pipeline]` text no longer describes adding and removing release steps.
  - `docs/architecture.md`: the module row of `pipeline.py` (two kinds), the state sections and the security model note on the flag.
  - `docs/guide/operations.md` ("Releases"): `orch release start`, `orch release after`.
  - `docs/guide/candidates.md`: the pipeline item names `trigger-release` instead of the `release` step.
  - `README.md`: the change pipeline example, only if it lists `release`.
  - `AGENTS.md`: the non-negotiable on the release widening names "the `release` step of the change or release pipeline (ADR-0026, ADR-0103)"; no other change of meaning.
  - `src/beads_orch/templates/orch.toml`: a commented `[repos.<db>.release]` example, if the template shows the release steps today.
  - Fragments:
    - `changelog.d/+beads-orch-8cs4.added.md`: "A release pipeline per repo (`[repos.<db>.release]`) releases what is on the base branch when `orch release start`, the step `trigger-release` or a merged ticket flagged with `orch release after` requests it; its holds no longer hold the change pipeline.";
    - `changelog.d/+beads-orch-8cs4.changed.md`: "The `release` step in `[repos.<db>.pipeline] steps` is deprecated: it still works and logs a warning; move it to `[repos.<db>.release]`.".
  - Files: the docs above, the template and the fragments.
  - Verify (unit): the docs-site, docs-reference and template checks pass. After the repo's gate setup, `towncrier build --draft --version 0.0.0` shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py`

- [ ] 7.2 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate release-pipeline --strict`.
  - Check that every scenario of both delta specs has a test named in tasks 2.1–6.1, and that the existing pipeline tests in `tests/unit`, `tests/integration` and `tests/e2e` pass unchanged.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate release-pipeline --strict`

## Workflow follow-up

- After the release that ships this change, move the release out of this repo's change pipeline in `orch.toml`:
  - add `[repos.beads-orch.release]` with `steps = ["release", "command:install", "restart-self", "follow-up"]`, `release_branch = "main"` and the `install` command moved from `[repos.beads-orch.pipeline.commands]`;
  - remove `release_branch` from `[repos.beads-orch.pipeline]`, together with the comment lines that describe adding and removing the release steps by hand;
  - keep `steps = ["close-candidates", "follow-up", "propose", "plan"]` without `trigger-release`, because releases here are on demand (user decision of 2026-10-29);
  - check with `orch doctor --only config` that no deprecation warning is shown.
- Remove the procedure "edit `orch.toml` before and after a release" from the supervisor handover (`/workspaces/orch-supervisor/HANDOVER.md` and `bd recall supervisor-handover`), and name `orch release start` and `orch release after <id>` instead.
- For the next two releases, check that no `orch.toml` edit was needed, that `orch release` named what requested each run, and that the change pipeline proposed or planned while the release run ran or held. Record the results on the change ticket.
- Check that the open `(unreleased)` follow-ups are versioned by the first release run, and that a follow-up of a change merged after a release run started keeps `(unreleased)`.
