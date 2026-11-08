# ADR-0155: The resume drops a step of an unconfigured repo and an entry stored under another unit's key

Status: Accepted · Date: 2026-11-08 · Candidate `beads-orch-ftxwq` (coverage: full) · Ticket `beads-orch-f0bpt.3` · Spec `openspec/changes/merge-resume-drop` · Capability `merge-service` (ADDED REQ-680) · Amends [ADR-0140](0140-merge-service-rest.md) Decision 5 · Builds on [ADR-0119](0119-target-architecture.md) (layers and ports) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

## Context

[ADR-0140](0140-merge-service-rest.md) Decision 5 says that `app.merge.resume_all` drops and logs a step whose unit no longer exists. `resume_all(s, *, busy)` walks `merge_steps(s).all()`. For each step it skips a busy target key, drops a step whose `pinned` is not a commit id, claims the target key, and calls `_resume_ticket` or `_resume_release`. A `None` from these drops the step through `_drop(s, step)`, which pops `str(step.unit)`. Any exception is logged as `could not resume the merge step` and the step is kept.

`store.merges.StateMergeSteps` keys each entry by `str(unit)` on `put`, `get` and `drop`. `all()` parses every value of the section and ignores the key.

Candidate `beads-orch-ftxwq` (found by `beads-orch-pf93d.16`) names two kinds of stored step that are kept although ADR-0140 Decision 5 and REQ-656 say they are dropped:

1. **A step of a db that is not in `C.repos`.** It reaches `gitops.issue(db, tid)` in `_resume_ticket` (or the pipeline tables in `_release_context`). The lookup raises, so the step is kept and `<unit>: could not resume the merge step: …` is logged again at every pass.
2. **An entry stored under a key other than `str(unit)` of its `unit` field.** `all()` lists it as a step of the unit in its `unit` field. `_drop` pops a key that does not exist, so the entry is never removed. Until then it is resumed as that other unit's step: an entry under `ticket:db:bad` whose unit is `ticket:other:t-9` can run the epilogue of `t-9`.

Two strict-xfail tests in `tests/integration/test_merge_service_security.py` pin both defects: `test_req656_step_of_an_unconfigured_db_is_dropped_and_logged` and `test_req656_entry_stored_under_a_foreign_key_is_dropped_and_logged` (checked on develop `5e9746a3`, 2026-11-08).

Neither case needs a git call to decide: the db is a key of the loaded configuration, and the key and the `unit` field are both in the stored entry.

**No saving is claimed.** The change adds one dictionary lookup per stored step and one key comparison per stored entry. It adds no process start, `bd` call or git call. It removes one repeated log line per pass for each step of an unconfigured db.

Goals: drop and log both kinds, before any claim and any git call; keep every other rule of REQ-655 and REQ-656.

Non-goals: malformed entries (candidate `beads-orch-o40a4`, not in this batch); a grace period for a removed repo; changing the form of the `merges` section.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/merge-resume-drop`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/merge-resume-drop). The id is the reserved one.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-680 | The resume drops steps of no configured unit | merge-service | ADDED |

REQ-655 and REQ-656 keep their text and scenarios. REQ-680 is recorded here, not implemented by this ticket. Its index line and its mapping in `docs/security/security-requirements.md` are a follow-up of the security architect. No new risk id.

## Decision

### Decision 1: The db check comes first in `resume_all`

For each step, `resume_all` first checks `step.unit.db in C.repos`. A step of another db is dropped with `_drop` and logged as:

```text
<unit>: dropped the merge step: its repo is not configured
```

This happens before the busy check, before the `pinned` check, before any claim of a target key and before any git call. The check reads the configuration that `resume_all`'s callers already loaded. It adds no lookup in `bd` or git.

Rejected:

- **Catching the lookup's exception in `_resume_ticket` and returning None.** It would drop a step on any transient failure of `bd` too, and the steps of release kinds take another path (`_resume_release`). The configuration is the one fact that says the unit cannot be resumed here.
- **Keeping the step and logging it once.** REQ-656 and ADR-0140 Decision 5 say a step whose unit no longer exists is dropped. A repo that is not configured has no unit orch can finish.

### Decision 2: The store reads an entry only under its own key

`StateMergeSteps.all()` lists an entry only when its key equals `str(unit)` of its parsed `unit` field. `get`, `put` and `drop` already work by that key, so they do not change. A misfiled entry is therefore never resumed, and a copy of a real step under another key does not list that step twice.

The port `MergeSteps` gains `drop_misfiled() -> tuple[str, ...]`:

- In `StateMergeSteps` it pops every entry that parses as a step but whose key is not `str(unit)`, and returns the popped keys in section order.
- `app.merge._SafeSteps.drop_misfiled` calls it, saves the state once when at least one key was popped, and logs a failed save as `_SafeSteps.drop` does. It never raises.
- `resume_all` calls it once at the start of the pass, before its loop over `all()`, and logs for each returned key:

```text
<key>: dropped the merge step: its key is not its unit
```

The method is internal to the merge service and its store. It is not a configuration key, result-file field, event, kind or prompt placeholder.

Rejected:

- **Popping the stored key in `_drop` instead.** `all()` returns steps, not keys, so `_drop` would need the key passed through every path. Until the drop, the entry would also still be resumed as the other unit's step: the resume could close `t-9` from an entry stored for another unit.
- **Rewriting the entry under `str(unit)`.** The entry's origin is unknown (orch's own `put` never writes one), and it could replace the real step of that unit.

### Decision 3: `drop_misfiled` leaves malformed entries alone

`drop_misfiled` removes only entries that `_step_from` parses. An entry with an unknown kind, a missing field or a value that is not an object stays, and `all()` keeps skipping it silently, as today. That is candidate `beads-orch-o40a4`, outside this batch. Its strict-xfail test `test_req656_unreadable_step_is_dropped_and_logged` must keep failing until that candidate is done.

Rejected:

- **Dropping every unreadable entry here.** It would do `beads-orch-o40a4` without its ticket and make its strict-xfail test pass, which fails the gate.

### What this amends

- [ADR-0140](0140-merge-service-rest.md) Decision 5: "a step whose unit no longer exists is dropped and logged" now also covers a step of a db that is not configured (Decision 1) and an entry stored under a key other than its unit (Decision 2); both are dropped and logged before any claim and any git call. ADR-0140 carries an amendment note below Decision 5.

## Invariants

- **No push, no branch move, no tag.** A drop pops a key from `state.json` and saves the state. It runs no git command and moves no ref.
- **Branch moves only through `merge_into`.** Unchanged. A dropped step is never resumed, so it reaches neither `MergeService.resume` nor any epilogue.
- **Hooks never stop the loop.** No event is added. A failing save is logged by `_SafeSteps` and never stops the pass.
- **Only the merge service and its store write steps (REQ-655).** The new write is a store method called from `app.merge.resume_all`, so `tests/unit/test_merge_service_boundary.py` keeps passing unchanged.
- **Untrusted data.** A planted entry under a foreign key (the R-35 class: a same-uid write to `state.json`) can no longer run another unit's epilogue. This narrows the residual named in the REQ-656 mapping of `docs/security/security-requirements.md`.
- **Layers ([ADR-0119](0119-target-architecture.md)) and dependencies ([ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md)):** no new module, import or dependency. The port method lives in `ports/merge.py`, its adapter in `store/merges.py`, its caller in `app/merge.py`.

## Consequences and risks

- **A repo removed from `orch.toml` loses its steps at the next pass.** If it had a merge in flight (merged, not yet closed), its ticket falls back to the normal recovery when the repo is added again: the unit is reopened as an interrupted run, the same outcome as a crash before the merge. Removing a repo while one of its merges is in flight is rare. The log line names the unit, so the user can close it by hand.
- **A misfiled entry is dropped, not repaired.** orch never writes one itself (`put` keys by `str(unit)`), so only a direct write to `state.json` can make one.
- **Malformed entries stay** until `beads-orch-o40a4` (Decision 3).
- **Security:** narrows the REQ-656 residual (see Invariants); no new trust-boundary crossing, no new class of untrusted input, no new `R-` id. The mapping is the security architect's.

## Migration plan

None. The `merges` section keeps its form. Entries orch wrote are keyed by their unit and are unaffected. No `orch.toml` key, state field, CLI command or option, result-file field, journal line type, hook event, Beads label or dependency is added. No feature registration or guide page changes.

## Implementation guidance

Order (from `openspec/changes/merge-resume-drop/tasks.md`):

1. **Store and port** — `src/beads_orch/ports/merge.py`: add to the `MergeSteps` protocol

   ```python
   def drop_misfiled(self) -> tuple[str, ...]: ...
   ```

   `src/beads_orch/store/merges.py`:
   - `StateMergeSteps.all()` lists an entry only when `key == str(step.unit)` of the parsed step; unparsable entries are skipped as today.
   - `StateMergeSteps.drop_misfiled()` iterates the section in order, pops each key whose value `_step_from` parses and whose key is not `str(step.unit)`, and returns the popped keys as a tuple. It does not save; it leaves unparsable entries in place.
   - The in-memory `MergeSteps` fake in `tests/unit/test_merge_service.py` implements the method (it keys by unit, so it returns `()`).
   - Tests: `tests/unit/test_merge_store.py` (`test_req680_…`: foreign key not listed, copy beside the real step listed once, `drop_misfiled` returns keys in section order and leaves the real step and malformed entries).
2. **Resume** — `src/beads_orch/app/merge.py`:
   - `_SafeSteps.drop_misfiled() -> tuple[str, ...]`: calls the store, saves once when the tuple is not empty, logs a failed save as `drop` does, returns the keys.
   - `resume_all`: first `for key in steps.drop_misfiled(): log(f"{key}: dropped the merge step: its key is not its unit")`; then in the loop, first `if step.unit.db not in C.repos: _drop(s, step); log(f"{step.unit}: dropped the merge step: its repo is not configured"); continue`, before the busy check, the `pinned` check and the claim.
   - Tests: remove the two strict-xfail markers in `tests/integration/test_merge_service_security.py` (the tests then pin the fix: no git command ran, step gone, log line present, the next resume logs nothing for it; no epilogue of `t-9`). `test_req656_unreadable_step_is_dropped_and_logged` keeps its strict-xfail marker.
3. **Docs** — the REQ-680 index line and its mapping in `docs/security/security-requirements.md` (security architect) and a `fixed` changelog fragment.

Error paths:

- `C.repos` lacks the step's db → drop, log, next step; no claim, no git call.
- Key is not `str(unit)` of a parsable entry → popped by `drop_misfiled`, logged; never listed by `all()`.
- Unparsable entry → left in place, skipped by `all()` (Decision 3).
- Saving the state fails in `_SafeSteps.drop_misfiled` → logged; the pass goes on, and the next pass pops the key again.
- No new exception type.

Tickets of steps 1 and 2 change how stored merge steps (untrusted against direct writes, R-35 class) are parsed and resumed and are `security-sensitive`. Gate commands (tasks 2.1 and 3.1): step 1 `python -m pytest -q tests/unit/test_merge_store.py tests/unit/test_merge_service.py tests/unit/test_merge_service_boundary.py && mypy`; step 2 `python -m pytest -q tests/integration/test_merge_service_security.py tests/integration/test_merge_service.py tests/unit/test_merge_store.py`.
