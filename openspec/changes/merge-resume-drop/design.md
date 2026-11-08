# Design

## Context

`app.merge.resume_all(s, *, busy)` (ADR-0140 Decision 5, REQ-656) walks `merge_steps(s).all()`. For each step it skips a busy target key, drops a step whose `pinned` is not a commit id, claims the target key, and calls `_resume_ticket` or `_resume_release`. A `None` from these drops the step through `_drop(s, step)`, which pops `str(step.unit)`. Any exception is logged as `could not resume the merge step` and the step is kept.

`store.merges.StateMergeSteps` keys each entry by `str(unit)` on `put`, `get` and `drop`. `all()` parses every value of the section and ignores the key.

Two defects follow (candidate `beads-orch-ftxwq`):

1. A step of a db that is not in `C.repos` reaches `gitops.issue(db, tid)` in `_resume_ticket` (or the pipeline tables in `_release_context`). The lookup raises, so the step is kept and logged again at every pass.
2. An entry whose key is not `str(unit)` is listed by `all()` as a step of the unit in its `unit` field. `_drop` then pops the wrong key, so the entry is never removed. Until then it is resumed as that other unit's step.

Goals: drop and log both, before any claim and any git call. Keep every other rule of REQ-655 and REQ-656.

Non-goals: malformed entries (`beads-orch-o40a4`, not in this batch); a grace period for a removed repo; changing the `merges` format.

## Decisions

### Decision 1: The db check comes first in `resume_all`

For each step, `resume_all` first checks `step.unit.db in C.repos`. A step of another db is dropped with `_drop` and logged as `<unit>: dropped the merge step: its repo is not configured`. This happens before the busy check, the `pinned` check, the claim and any git call. The check reads the configuration `resume_all`'s callers already loaded. It adds no lookup in `bd` or git.

Rejected:
- **Catching the lookup's exception in `_resume_ticket` and returning None.** It would drop a step on any transient failure of `bd` too, and the steps of release kinds take another path. The configuration is the one fact that says the unit cannot be resumed here.
- **Keeping the step and logging it once.** REQ-656 and ADR-0140 Decision 5 say a step whose unit no longer exists is dropped. A repo that is not configured has no unit orch can finish.

### Decision 2: The store reads an entry only under its own key

`StateMergeSteps.all()` lists an entry only when its key equals `str(unit)` of its parsed `unit` field. `get`, `put` and `drop` already work by that key, so they do not change. A misfiled entry is therefore never resumed, and a copy of a real step under another key does not list that step twice.

The port `MergeSteps` gains `drop_misfiled() -> tuple[str, ...]`. In `StateMergeSteps` it pops every entry that parses as a step but whose key is not `str(unit)`, and returns the popped keys in section order. `_SafeSteps.drop_misfiled` calls it, saves the state once when a key was popped, and logs a failed save as `_SafeSteps.drop` does. `resume_all` calls it once at the start of the pass and logs `<key>: dropped the merge step: its key is not its unit` for each returned key.

Rejected:
- **Popping the stored key in `_drop` instead.** `all()` returns steps, not keys, so `_drop` would need the key passed through every path. Until the drop, the entry would also still be resumed as the other unit's step: the resume could close `t-9` from an entry stored for another unit.
- **Rewriting the entry under `str(unit)`.** The entry's origin is unknown (orch's own `put` never writes it), and it could replace the real step of that unit.

### Decision 3: `drop_misfiled` leaves malformed entries alone

`drop_misfiled` removes only entries that `_step_from` parses. An entry with an unknown kind, a missing field or a value that is not an object stays, as today. That is candidate `beads-orch-o40a4`, outside this batch, and its strict-xfail test `test_req656_unreadable_step_is_dropped_and_logged` must keep failing until that candidate is done.

Rejected:
- **Dropping every unreadable entry here.** It would do `beads-orch-o40a4` without its ticket and make its strict-xfail test pass, which fails the gate.

## Invariants

- **No push, no branch move, no tag.** A drop pops a key from `state.json` and saves the state. It runs no git command and moves no ref.
- **Branch moves only through `merge_into`.** Unchanged. A dropped step is never resumed, so it reaches neither `MergeService.resume` nor any epilogue.
- **Hooks never stop the loop.** No event is added. A failing save is logged by `_SafeSteps` and never stops the pass.
- **Only the merge service and its store write steps (REQ-655).** The new write is a store method called from `app.merge.resume_all`, so `tests/unit/test_merge_service_boundary.py` keeps passing unchanged.
- **Untrusted data.** A planted entry under a foreign key (the R-35 class: a same-uid write to `state.json`) can no longer run another unit's epilogue. This narrows the residual named in the REQ-656 mapping of `docs/security/security-requirements.md`.

## Risks

- **A repo removed from `orch.toml` loses its steps at the next pass.** If it had a merge in flight (merged, not yet closed), its ticket falls back to the normal recovery when the repo is added again: the unit is reopened as an interrupted run, the same outcome as a crash before the merge. Removing a repo while one of its merges is in flight is rare. The log line names the unit, so the user can close it by hand.
- **A misfiled entry is dropped, not repaired.** orch never writes one itself (`put` keys by `str(unit)`), so only a direct write to `state.json` can make one.

## Migration

None. The `merges` section keeps its form. Entries orch wrote are keyed by their unit and are unaffected.
