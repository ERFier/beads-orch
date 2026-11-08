# Proposal

## Why

- **Candidate `beads-orch-ftxwq` (filed 2026-11-08, found by `beads-orch-pf93d.16`).** `app.merge.resume_all` keeps two kinds of stored merge step that REQ-656 and ADR-0140 Decision 5 ("a step whose unit no longer exists … is dropped and logged") say it drops:
  - **A step of a db that is not configured.** `put_step` with unit `ticket:nosuchdb:t-1`, then `resume_all`: the lookup of the ticket raises, the `except` branch logs `ticket:nosuchdb:t-1: could not resume the merge step: …`, and the step stays. Every later pass logs the same line again.
  - **An entry stored under a key that is not its unit.** An entry under the key `ticket:db:bad` whose `unit` field is `ticket:other:t-9` is read by `StateMergeSteps.all()` as a step of `ticket:other:t-9`. `_drop` pops `str(step.unit)`, a key that does not exist, so the entry under `ticket:db:bad` stays for good. While it stays, it is resumed as a step of another unit.
- **Two strict-xfail tests pin both defects** in `tests/integration/test_merge_service_security.py`: `test_req656_step_of_an_unconfigured_db_is_dropped_and_logged` and `test_req656_entry_stored_under_a_foreign_key_is_dropped_and_logged` (checked on develop `5e9746a3`, 2026-11-08).
- **Neither case needs a git call to decide.** The db is a key of the loaded configuration, and the key and the `unit` field are both in the stored entry.

**No saving is claimed.** The change adds one dictionary lookup per stored step and one key comparison per stored entry. It adds no process start, `bd` call or git call. It removes one repeated log line per pass for each step of an unconfigured db.

Candidates: beads-orch-ftxwq

Coverage: beads-orch-ftxwq full

## What Changes

- **A step of an unconfigured db is dropped (new REQ-680).** `resume_all` checks the step's db against the configured repos first, before the busy check, any claim and any git call. A step of another db is dropped and logged as `<unit>: dropped the merge step: its repo is not configured`.
- **A misfiled entry is dropped (REQ-680).** The merge-step store reads an entry only under the key `str(unit)` of its own `unit` field. `StateMergeSteps.all()` skips an entry stored under another key, so such an entry is never resumed as another unit's step. The new store method `drop_misfiled()` removes these entries and returns their keys. `resume_all` calls it first in each pass and logs `<key>: dropped the merge step: its key is not its unit` for each key.
- **ADR-0155** records both rules and amends ADR-0140 Decision 5.
- **Tests.** The two strict-xfail markers are removed, so the existing tests pin the fix. The store and the in-memory fake of the port get tests for `drop_misfiled`.
- **Docs.** The REQ-680 index line and its mapping in `docs/security/security-requirements.md`, and a `fixed` changelog fragment.

New: the port method `MergeSteps.drop_misfiled()` (internal) and two log line texts. No `orch.toml` key, state field, CLI command or option, result-file field, journal line type, hook event, Beads label or dependency. The `merges` section keeps its form. No feature registration or guide page changes: the merge-step recovery has no guide page of its own and no setting, and its user-visible behaviour (a unit recovered after a crash) does not change.

Out of scope:
- **Malformed entries** (unknown kind, missing field, a value that is not an object). `StateMergeSteps.all()` still skips them silently. That is backlog ticket `beads-orch-o40a4`, which is not in this batch. Its strict-xfail test `test_req656_unreadable_step_is_dropped_and_logged` stays as it is. `drop_misfiled` touches only entries that parse as a step (design Decision 3).
- **Keeping a step of a db that was removed from `orch.toml` for later.** A removed repo loses its steps at the next pass (design "Risks").
- **Changing the validation of `pinned`, source and target, the busy check or the migration** (REQ-656 stays as it is).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `merge-service`: ADDED REQ-680 "The resume drops steps of no configured unit". REQ-655 and REQ-656 keep their text and scenarios.

## Impact

- **Code:** `src/beads_orch/store/merges.py` (`all`, new `drop_misfiled`), `src/beads_orch/ports/merge.py` (`MergeSteps.drop_misfiled`), `src/beads_orch/app/merge.py` (`resume_all`, `_SafeSteps.drop_misfiled`).
- **Tests:**
  - unit: `tests/unit/test_merge_store.py` for the store, and the in-memory `MergeSteps` fake in `tests/unit/test_merge_service.py`, which must implement the new method;
  - integration: `tests/integration/test_merge_service_security.py`, the two strict-xfail markers removed.
- **Docs:** `docs/adr/0155-merge-resume-drop.md`, an amendment note in `docs/adr/0140-merge-service-rest.md`, `docs/security/security-requirements.md`, and a `fixed` changelog fragment.
- **Invariants:** none widened. A drop moves no ref and runs no git command. No push, tag, branch move, merge or hook event is added. The write stays inside the merge service and its store (REQ-655).
