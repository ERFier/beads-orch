# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-409 to REQ-415, the ADR has the reserved number ADR-0081 and the new risk the reserved id R-179; keep them. The MODIFIED requirements "orch restores the run's ticket after an agent run" and "Recovery of an interrupted ticket" keep their names.

Where the tests go:
- **Unit:** the record format and check, adoption, the review mapping rule, the instance id, the doctor parse. In-process, with `bd` stubbed.
- **Integration:** writes, claims, release, the guard, recovery and migration with the fake `bd` in a temporary repo; the fakes themselves.
- **e2e, one test:** the loop goes on with counters from Beads after the local ticket records are gone. No lower tier shows that.

No existing test is weakened or removed. Tests that expect the assignee `fake` after orch's own claim change to the instance id; the test of task 2 shows that the fake still uses `fake` without `BEADS_ACTOR`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0081-state-in-beads.md`.
  - Content:
    - design Decisions 1–9, their rejected alternatives, the invariants, the risks and the migration;
    - the observations of the proposal's Why: 649 ticket records, 438 KB of 524 KB, largest 7.5 KB, at most 8 history entries, 1 review mapping (2026-10-30); bd 1.3.1 flags; that no saving is claimed and the Workflow follow-up counts the writes;
    - the user's input of 2026-10-20 (shared vs local) and the classification table of Decision 1, including what moves in later changes;
    - names the candidate `beads-orch-1t6`, the requirements REQ-409 to REQ-415 (added) and the two modified requirements; builds on ADR-0046 (runs, lock order) and ADR-0041 (reviews below their ticket);
    - says the change is BREAKING only in that a ticket claimed by another actor is not dispatched and orch's assignee is its instance id; `state.json` and every `orch.toml` key stay compatible.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0081` and the areas `state` and `beads`. Do not edit `docs/decisions.md` (ADR-0074).
  - Security docs:
    - `docs/security/threat-model.md`: amend row 32 (D2 run's ticket, R-9) with the `orch` metadata; add a row for an agent rewriting another ticket's `orch` record (counters, `branch`, `review_of`, text) with the mitigations of design Decision 3 and 5 and the residual risk **R-179** (a node without a local copy trusts Beads counters; accepted, like labels under F9); add an assessment paragraph in the style of the ADR-0073 one, including that `BEADS_ACTOR` never reaches the agent's environment;
    - `docs/security/security-requirements.md`: the index lines REQ-409 to REQ-414 (class `spec`, `shared-state: <requirement name>`) and REQ-415 (class `spec`, `workspace-doctor: Doctor checks that bd supports metadata and claims`), and a mapping paragraph (status **planned**) naming the tests of tasks 2–9.
  - Files: `docs/adr/0081-state-in-beads.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the doc checks pass.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The fakes

- [ ] 2.1 Teach both fake `bd`s metadata and claims (design Decision 9).
  - `tests/fakes/bd` and `tests/fakes/bd-go/main.go`: `update --set-metadata k=v` (repeatable) and `--unset-metadata k`; a `metadata` object in `show --json` and `list --json` rows (absent when empty, as bd does); `update --claim` sets the assignee to `BEADS_ACTOR` (default `fake`) and `in_progress`, succeeds again for the same actor and exits 1 with `already claimed by <assignee>` for another actor of an `in_progress` ticket; `update --assignee ""` clears it.
  - Rebuild the binaries with `python tests/fakes/bd-go/build.py` and commit the updated `tests/fakes/bin/` and `SOURCE.sha256` (ADR-0005).
  - Files: `tests/fakes/bd`, `tests/fakes/bd-go/main.go`, `tests/fakes/bin/**`, `tests/integration/test_fake_bd.py`.
  - Verify (integration): `test_fake_bd.py` gets parametrized cases (Python and native fake) for set, unset, JSON output, claim, repeated claim, refused claim and clearing; the existing cases pass unchanged, and `ORCH_TEST_FAKE_BD=python` gives the same results.
  - TEST: `python -m pytest -q tests/integration/test_fake_bd.py`

## 3. Instance id and claims

- [ ] 3.1 Add the instance id, `BEADS_ACTOR` and claims (design Decision 6).
  - `shared.py` (new): `instance_id()` reads or creates `<data>/instance` (`orch-` and 12 lowercase hex, `O_EXCL`, a malformed file is replaced and logged).
  - `beads.py`: `bd_env` adds `BEADS_ACTOR`; `claim(db, tid) -> str | None` returns `None` or the holder's assignee; `set_status` clears orch's own assignee in the same update when a claimed ticket leaves `in_progress`; an `unknown flag` refusal falls back to `set_status` and logs once per database.
  - `kinds.py`, `archive.py`: the seven `set_status(..., "in_progress")` become `claim`; a refusal logs `<tid>: claimed by <assignee>, skipped` once per ticket and assignee and returns "retry" without counting an attempt.
  - `agents.py`: assert in the agent environment builder that `BEADS_ACTOR` from orch's env never reaches the agent (it is not in the allow-list today; the test pins it).
  - Files: `src/beads_orch/shared.py`, `src/beads_orch/beads.py`, `src/beads_orch/kinds.py`, `src/beads_orch/archive.py`, `tests/unit/test_shared.py` (new), `tests/integration/test_req_claims.py` (new).
  - Verify:
    - unit `test_req413_instance_id`: created once, reread, malformed replaced;
    - integration `test_req413_claims`, parametrized with the scenarios "Claimed by orch", "Claimed by a person" and "Released"; the existing assignee expectations are updated to the instance id.
  - TEST: `python -m pytest -q tests/unit/test_shared.py tests/integration/test_req_claims.py`

## 4. The record in Beads

- [ ] 4.1 Write the shared ticket record after a save (design Decisions 2 and 4).
  - `shared.py`: `SHARED_FIELDS`, `record_of(entry, review_of=None) -> str` (sorted, compact JSON, last 20 history entries, 16 KiB cap: drop oldest history, then cut `findings`), `write(changed)` with the per-process last-written map, the retry set and the once-per-database unsupported mark.
  - `state.py`: `save_state` collects the changed `tickets` keys and calls `shared.write` after the lock is released; a failure never raises.
  - `kinds.py`: the review ticket's record gets `review_of` when the review is created.
  - Files: `src/beads_orch/shared.py`, `src/beads_orch/state.py`, `src/beads_orch/kinds.py`, `tests/unit/test_shared.py`, `tests/integration/test_req_shared_record.py` (new).
  - Verify:
    - unit `test_req410_record_of`: field set, key order, history cut, size cap;
    - integration `test_req410_write`, parametrized with the scenarios "Attempt recorded", "Write fails" and "Unchanged record", plus `review_of` on a new review; integration `test_req409_local_stays_local` (scenario "Local state stays local") records the fake `bd`'s argv and finds no local field;
    - `tests/unit/test_state.py` passes unchanged.
  - TEST: `python -m pytest -q tests/unit/test_shared.py tests/unit/test_state.py tests/integration/test_req_shared_record.py`

## 5. Reading the record back

- [ ] 5.1 Adopt a valid record at dispatch and in reviews (design Decisions 3 and 5).
  - `shared.py`: `parse(row) -> dict | None` (string or object, `v == 1`, field-by-field types) and `adopt(s, db, row)` with the counter, branch and text rules and their log lines.
  - `loop.py`: call `adopt` with the dispatch row before the processor runs.
  - `kinds.py`: `process_review` falls back to `review_of` of the review's row when it is the dotted parent, else logs and goes to `needs-human` as today; it adopts the reviewed ticket's row.
  - Files: `src/beads_orch/shared.py`, `src/beads_orch/loop.py`, `src/beads_orch/kinds.py`, `tests/unit/test_shared.py`.
  - Verify (unit):
    - `test_req411_adopt`, parametrized with the scenarios "Local copy lost", "Lowered counter", "Foreign branch" and "Malformed record", plus a branch that fails `check-ref-format` and an object instead of a string;
    - `test_req412_review_of`, parametrized with "Mapping from Beads" and "Not the parent".
  - TEST: `python -m pytest -q tests/unit/test_shared.py`

## 6. Guard

- [ ] 6.1 Guard the `orch` metadata of the run's ticket (design Decision 8).
  - `agents.py`: `guarded_state` returns the raw `orch` metadata as a fourth element; `restore_ticket` writes it back or unsets it and reports `orch metadata changed` without the values. Callers unpack four values.
  - Files: `src/beads_orch/agents.py`, `tests/unit/test_agents.py`.
  - Verify (unit, `bd` stubbed): the existing guard tests pass with the new tuple; a new parametrized case covers the scenario "Agent rewrites the record" (changed, added, removed).
  - TEST: `python -m pytest -q tests/unit/test_agents.py`

## 7. Recovery and migration

- [ ] 7.1 Recover tickets claimed by this instance (design Decision 7).
  - `loop.py`: after the `runs` recovery, reset `in_progress` tickets with this instance's assignee (assignee cleared, no attempt) with `recovered interrupted run: <tid> (claim)`; list tickets claimed by another `orch-` id as `claimed by another orch instance <id>` with the possibly-orphaned tickets; `orch status` shows the same.
  - Files: `src/beads_orch/loop.py`, `src/beads_orch/cli.py`, `tests/integration/test_req_claims.py`.
  - Verify (integration, the fake `bd`): `test_recovery_claim`, parametrized with the scenarios "Claim without a record" and "Claim of another orch instance"; the existing recovery scenarios in `tests/e2e/test_flow.py` pass unchanged.
  - TEST: `python -m pytest -q tests/integration/test_req_claims.py`

- [ ] 7.2 Migrate the ticket records at the first start.
  - `shared.py`: `migrate(s)` per database without `beads_migrated[<db>]`, as in Decision 7; `loop.py` calls it at start after recovery; `state.py` adds `beads_migrated` as a top-level key (older versions ignore it).
  - Files: `src/beads_orch/shared.py`, `src/beads_orch/loop.py`, `src/beads_orch/state.py`, `tests/integration/test_req_shared_record.py`.
  - Verify (integration): `test_req414_migration`, parametrized with the scenarios "First start", "Retry after a failure" and "Downgrade" (the last loads the written `state.json` with the `tickets` reader of the previous release's shape: every record unchanged).
  - TEST: `python -m pytest -q tests/integration/test_req_shared_record.py`

## 8. Doctor

- [ ] 8.1 Check the `bd` flags (design Decision 9).
  - `doctor.py`: `_bd` also probes `bd update --help` and fails with `bd lacks --set-metadata` / `bd lacks --claim` and the hint `install bd 1.3.1 or later`.
  - Files: `src/beads_orch/doctor.py`, `tests/unit/test_doctor_parse.py`, `tests/integration/test_doctor_checks.py`.
  - Verify: unit `test_req415_bd_flags`, parametrized with help texts that list both, one or none; integration: the scenario "Current bd" with the fake `bd` (its help lists both flags after task 2) and "Old bd" with a stub `bd` on `PATH` whose `update --help` lacks the flag, where `orch run --once` still dispatches.
  - TEST: `python -m pytest -q tests/unit/test_doctor_parse.py tests/integration/test_doctor_checks.py`

## 9. End to end

- [ ] 9.1 The loop continues from Beads.
  - `tests/e2e/test_shared_state.py` (new): `test_req411_counters_survive_lost_state`. Setup: a workspace with the fake agent and the fake `bd`; a ticket whose first attempt fails the gate. Then the `tickets` and `reviews` sections of `state.json` are removed. Check: the next `orch run --once` counts the second attempt as 2 (from Beads), works on the same branch, and the ticket merges after approval with its record in Beads.
  - Files: `tests/e2e/test_shared_state.py`.
  - Verify: the test passes with the fakes, offline, with no wall-clock assertion.
  - TEST: `python -m pytest -q tests/e2e/test_shared_state.py`

## 10. Docs

- [ ] 10.1 Update the user docs and add the fragments.
  - `docs/architecture.md`: a Shared/Local column in the state table for every row (Decision 1), a row for the `orch` metadata, `beads_migrated` and `<data>/instance`; "Crash recovery" and "Possibly-orphaned tickets" name claims; the module map lists `shared.py`; the sentence "Losing it loses the attempt counters and the review → ticket mapping" says these now come back from Beads.
  - `docs/beads.md`: a section "orch's record and claims" (metadata key `orch`, the instance id as assignee, a person's claim holds a ticket, `bd update <id> --assignee ""` frees it).
  - `docs/reference/labels.md`: the assignee next to the hold labels: who sets it and what may be changed by hand.
  - `changelog.d/+state-in-beads.added.md`: "orch writes each ticket's attempt counters, branch, findings and history to the ticket's Beads metadata (`orch`) and claims the tickets it runs with its own instance id, so another node and other tools can read them."
  - `changelog.d/+state-in-beads.changed.md`: "orch no longer dispatches a ticket that another actor has claimed, and the assignee of a ticket orch runs is its instance id (`orch-<12 hex>`) instead of the git user."
  - Files: `docs/architecture.md`, `docs/beads.md`, `docs/reference/labels.md`, `changelog.d/+state-in-beads.added.md`, `changelog.d/+state-in-beads.changed.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists both fragments; the doc tests pass (unit, plus `tests/integration/test_extending.py`).
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_labels.py tests/integration/test_extending.py`

## 11. Integration

- [ ] 11.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, then `openspec validate state-in-beads --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–9 and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate state-in-beads --strict`

## Workflow follow-up

- After the release that ships this change and `orch run` restarted on it, check the log for `ticket records of beads-orch written to Beads` and that `bd show <an open ticket> --json` has `metadata.orch` with `"v": 1`.
- Check `orch doctor` reports the `bd` line `ok` on this host.
- Measure after one day: the number of `bd update --set-metadata` writes per merged ticket (from the log), and whether the time per loop pass grew compared with the day before (journal). Record both in the Workflow follow-up ticket of this change.
- Check at the first claim refusal or claim recovery that the log line names the ticket and assignee and that no attempt was counted.
