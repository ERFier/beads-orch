# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-367 to REQ-370 and the ADR has the reserved number ADR-0075; keep them. The MODIFIED requirements "Which batch comes next" and "orch pipeline shows and controls the pipeline" keep their names.

Where the tests go:
- **Unit:** the config check, the entry fields, the batch choice, the slot rule and the early-start rule. They are in-process, with `issue`, `plan_change` and the spec records stubbed, as `tests/unit/test_pipeline_batch.py` and `tests/unit/test_pipeline_state.py` do today.
- **Integration:** `orch pipeline` and `orch status` output, with the fake `bd`.
- **e2e, one test:** the loop drives two changes in flight with the fakes and merges them in the opposite order of planning, with one release per change merge. No lower tier can show that.

Base-conflict resolution between two integration branches is not tested again. It is the existing integration-branch conflict path (ADR-0019, ADR-0038), and its tests stay as they are. No existing test is weakened or removed.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0075-parallel-changes.md`.
  - Content:
    - design Decisions 1–7, their rejected alternatives, the invariants, the risks and the migration;
    - the observations of the proposal's Why: concurrency 1.10 on 2026-10-29, 10–15 min of proposal and plan after each change merge, eight change merges that day. Say that no saving is claimed and that the Workflow follow-up measures it;
    - the user's decision of 2026-10-29 that only recorded dependencies choose the second change, with no overlap hint;
    - amends ADR-0026 ("one run at a time per repo" stays; the `plan` step gets a slot limit; early runs). Name the candidate `beads-orch-qe0f` and the requirements REQ-367 to REQ-370 (added) and "Which batch comes next" and "orch pipeline shows and controls the pipeline" (modified);
    - says the change is not BREAKING. It adds two optional `orch.toml` keys (`max_changes`, `propose_early`) and two state fields (`in_flight`, `early`). It adds no step name, result-file field, journal field, hook event, kind, label, CLI command or option, module or dependency.
  - Add "Amended by ADR-0075 (changes in flight, early runs)" to the status line of ADR-0026.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0075` and the areas `pipeline` and `candidates`. Do not edit `docs/decisions.md` (ADR-0074).
  - Security docs:
    - `docs/security/threat-model.md`:
      - amend CP22: at autonomy 3, an early run now also starts a proposal without a change merge, bounded by `max_changes`, `propose_early` and a change in flight;
      - amend CP29: the entry fields `in_flight` and `early` hold only checked names, ids, spec keys and run ids, and an older orch ignores them;
      - both still fold into the existing `R-` ids (no new id). Add an assessment paragraph in the style of the ADR-0073 one;
    - `docs/security/security-requirements.md`:
      - add the index lines REQ-367, REQ-368, REQ-369 (class `spec`, `change-pipeline: <requirement name>`) and REQ-370 (class `spec`, `status-report: Changes in flight are shown`);
      - add a mapping paragraph (status **planned**) that names the tests of tasks 2–7.
  - Files: `docs/adr/0075-parallel-changes.md`, `docs/adr/0026-*.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the doc checks pass.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Configuration

- [ ] 2.1 Add `max_changes` and `propose_early` (design Decision 6).
  - `config.py`:
    - `PIPELINE_DEFAULTS` gets `max_changes: 1` and `propose_early: False`;
    - `_check_pipeline_table` checks the types and refuses the keys without a `plan` step or without `integration_branches = true` of the repo, with the messages of Decision 6;
    - the unknown-key message lists both keys.
  - `docs/extending.md`: the two rows of the key table of "Keys and validation" and the four rows of its message table, so the doctor's config coverage stays complete.
  - Files: `src/beads_orch/config.py`, `docs/extending.md`, `tests/unit/test_config_pipeline.py`.
  - Verify (unit):
    - `test_req369_parallel_keys` in `tests/unit/test_config_pipeline.py`, parametrized with the scenarios "Without integration branches", "Without a plan step", "Bad values" (`0`, `true`, `"yes"`) and "Valid keys";
    - the defaults load as `1` and `False`;
    - the existing cases of the file pass unchanged;
    - `tests/unit/test_doctor_config_coverage.py` passes.
  - TEST: `python -m pytest -q tests/unit/test_config_pipeline.py tests/unit/test_doctor_config_coverage.py`

## 3. The entry fields

- [ ] 3.1 Add `in_flight` and `early` to the pipeline entry (design Decision 2).
  - `pipeline.py`:
    - `_defaults` gets `in_flight: []` and `early: False`;
    - `_entry` loads only checked `in_flight` items (`name` by `check_change_name`, `key` starting with `<db>:`, `plan` an id, `change_ticket` an id or null, `run` 12 hex digits) and keeps the last `IN_FLIGHT_MAX = 20`. `early` is `True` only for a literal `true`;
    - `_begin` keeps `in_flight` and resets `early` to `False`;
    - a helper `_prune_in_flight(s, db, e, *, read_tickets)` drops entries whose spec record is `done` or missing, with the log line `pipeline <db>: change <name> no longer in flight`. Only with `read_tickets`, it also drops entries whose change ticket `bd show` reports `closed`. A `bd` failure keeps the entry;
    - `_tick_repo` calls it without `read_tickets` at every tick.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_state.py`.
  - Verify (unit):
    - `test_req367_entry_in_flight`, parametrized: a valid item loads; a bad name, a key of another repo, a bad plan id or a bad run is dropped; 21 items keep the last 20; a missing field reads as `[]`; `_begin` keeps the list and resets `early`;
    - `test_req367_prune`, parametrized: record `done`, record missing, change ticket closed (only with `read_tickets`), and a `bd` failure keeps the entry.
  - TEST: `python -m pytest -q tests/unit/test_pipeline_state.py`

## 4. The batch choice

- [ ] 4.1 Read `blocked_by` in the live batch choice (design Decision 5).
  - `pipeline.py`: `_batch_skip` (live) skips a batch while an id of its `blocked_by` is open (any status but `closed`). The reason is `<id> named in blocked_by is open`. An id that `bd show` does not find does not block.
  - `src/beads_orch/prompts/ranker.md`: one sentence saying that orch does not propose a batch while a ticket in its `blocked_by` is open, so list only the ids it really waits for. The first line is unchanged.
  - Files: `src/beads_orch/pipeline.py`, `src/beads_orch/prompts/ranker.md`, `tests/unit/test_pipeline_batch.py`.
  - Verify (unit):
    - `test_req156_g_live_skips_all_closed_and_blocked_and_reports_exhaustion` gets the scenarios "blocked_by names an open ticket" and "blocked_by names a closed ticket", plus an unknown id, as parametrized cases;
    - with `live=False`, `blocked_by` is not read;
    - the prompt tests (`tests/unit/test_prompts.py`) pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_pipeline_batch.py tests/unit/test_prompts.py`

## 5. Slots and early runs

- [ ] 5.1 The `plan` step waits for a change slot and records the change (design Decision 3).
  - `pipeline.py`: in `_plan`, before `plan_change`, a change merge's run or an early run prunes with `read_tickets` and waits with `waiting for a change slot: <n> of <max> in flight (<names>)` while `n >= max_changes`. A run started by `orch pipeline start` (no `change`, not `early`) does not wait. After `plan_change`, the step appends `{"name", "key", "change_ticket", "plan", "run"}` to `in_flight`.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_parallel.py` (new).
  - Verify (unit, `plan_change`, `issue` and the spec records stubbed):
    - `test_req367_slot`, parametrized with the scenarios "Default is unchanged", "Slot taken", "Slot freed by a merge", "Abandoned change" and "Started by a human";
    - the wait message is logged once over three ticks.
  - TEST: `python -m pytest -q tests/unit/test_pipeline_parallel.py`

- [ ] 5.2 Start and end early runs (design Decision 4).
  - `pipeline.py`:
    - in `_tick_repo`, after `_start_condition` and `_check_hold`, start an early run when the rule of Decision 4 holds. Prune with `read_tickets` only when the rest of the rule already holds;
    - log `pipeline <db>: run <run> started early: <n> of <max> changes in flight`;
    - in `_start_condition`, end an early run without a proposal when a change is queued, with `pipeline <db>: early run <run> ended: change <name> finished first`, and begin the queued run in the same tick.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_parallel.py`.
  - Verify (unit):
    - `test_req368_early_start`, parametrized with the scenarios "Propose early with one slot", "Two changes in flight", "Below autonomy 3" and "Defaults", plus a queued change, a paused pipeline, no batch in the ranking (`next_batch` returns none), and steps without `plan`;
    - `test_req368_change_merge_first`: scenario "Change merge first". An early run with a proposal is not ended;
    - `orch pipeline start <batch>` on an active early run sets its batch and keeps `early`.
  - TEST: `python -m pytest -q tests/unit/test_pipeline_parallel.py`

## 6. Showing the changes in flight

- [ ] 6.1 Show early runs and changes in flight in `orch pipeline` and `orch status` (design Decision 7).
  - `cli.py`:
    - `_pl_table`: the early head line, and `In flight (<n> of <max>): <name> (plan <id>), ...`;
    - `_pl_json`: `early`, `max_changes` and `in_flight`;
    - the status output: one `Changes in flight: <db> <n>/<max> (<names>)` line per configured repo with a non-empty list, after the `Pipeline:` stage line. Neither view prunes or reads tickets.
  - Files: `src/beads_orch/cli.py`, `tests/integration/test_pipeline_cli.py`, `tests/integration/test_status_pipeline.py`.
  - Verify (integration, the fake `bd`):
    - `test_req370_changes_in_flight`, parametrized with the scenarios "Two changes in flight" and "None in flight";
    - the scenario "Early run and changes in flight" in `tests/integration/test_pipeline_cli.py`, as text and as `--json`. A hostile change name in a hand-edited state is dropped by the loader and never printed;
    - the existing status and pipeline-view tests pass unchanged.
  - TEST: `python -m pytest -q tests/integration/test_pipeline_cli.py tests/integration/test_status_pipeline.py`

## 7. End to end

- [ ] 7.1 Two changes in flight through the loop.
  - `tests/e2e/test_pipeline_parallel.py` (new): `test_req368_interleaved_merges_one_release_each`, the scenario "Interleaved merges with one release".
    - Setup: a workspace with `integration_branches = true`, `autonomy = 3`, `max_changes = 2` and steps `["close-candidates", "release", "propose", "plan"]`, the fake agent and the fake `bd`.
    - Flow: two ranked batches are proposed and planned without a change merge between them, and the second change merges first.
    - Check: each change merge's run closes only its own candidates and releases once; the two releases run one after the other; `in_flight` is empty at the end; no two runs were active at once (from the journal's run ids and step order).
  - Files: `tests/e2e/test_pipeline_parallel.py`.
  - Verify: the test passes with the fakes, offline, with no wall-clock assertion.
  - TEST: `python -m pytest -q tests/e2e/test_pipeline_parallel.py`

## 8. Docs

- [ ] 8.1 Update the user docs and add the fragments.
  - `docs/extending.md`, under "Change pipeline":
    - "When a run starts": a change in flight, early runs and when they end, the slot wait of `plan`, and the run started by `orch pipeline start` that does not wait;
    - "One run at a time per repo" stays and says that early runs share the one run slot;
    - the `blocked_by` rule under the batch choice;
    - `orch pipeline` shows the early marker and the changes in flight;
    - a short "Parallel changes" example (`max_changes = 2`, `integration_branches = true`, `integration_conflict_role` recommended), with the `approve-proposal` trade-off of the design's risk table;
    - "Migration: none", with the downgrade note of the design.
  - `docs/architecture.md`: the state table row of the change pipeline lists `in_flight` (`name`, `key`, `change_ticket`, `plan`, `run`; at most 20) and `early`; the loop-step text names the early-run start.
  - `changelog.d/+parallel-changes.added.md`: "A change pipeline can keep more than one change in flight: `max_changes` lets `plan` plan up to that many changes at once, and `propose_early` proposes the next change while the current ones are still worked (needs `integration_branches = true` and autonomy 3)."
  - `changelog.d/+parallel-changes.changed.md`: "The change pipeline no longer proposes a batch while a ticket named in its `blocked_by` is open."
  - Files: `docs/extending.md`, `docs/architecture.md`, `changelog.d/+parallel-changes.added.md`, `changelog.d/+parallel-changes.changed.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists both fragments. The doc tests pass (unit, plus `tests/integration/test_extending.py`).
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py tests/integration/test_extending.py`

## 9. Integration

- [ ] 9.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, then `openspec validate parallel-changes --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–7, and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate parallel-changes --strict`

## Workflow follow-up

- After the release that ships this change, and after `orch run` restarted on it, the human sets `max_changes` and `propose_early` in `[repos.beads-orch.pipeline]` of this repo's `orch.toml`. Start with `propose_early = true` and `max_changes = 1`, the part that is useful alone, and keep `integration_branches = true`. An older orch refuses the keys, so this cannot be a numbered task of this change.
- Measure after one day with `propose_early = true`, from the journal, in the same way as the 2026-10-29 baseline:
  - the average agent concurrency (agent time over wall time with an agent running; baseline 1.10);
  - the time from a change merge until the next change's plan ticket exists (baseline 10–15 min).
  - Record both numbers in the Workflow follow-up ticket of this change.
- Only if the concurrency stays below 1.5, try `max_changes = 2` for a day and measure again, including gate-slot busy time (baseline 9.4 h a day with `max_gates 1`).
- Check at the first early run: the log has `started early`, `orch pipeline` shows the early marker and the change in flight, and the next change merge's run closes only its own candidates.
