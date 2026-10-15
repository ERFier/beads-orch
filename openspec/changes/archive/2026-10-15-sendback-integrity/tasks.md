# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0018-send-back-integrity.md` with design Decisions 1–8, the rejected alternative (the agent merges the base itself), and the amendments to ADR-0013 and ADR-0006. Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0015.

## 2. Base sync

- [ ] 2.1 Add `sync_with_base(..., leave_conflict=True)` for the start of a work attempt, the conflict finding of design Decision 2, and `ensure_base(db, path)` (Decision 1).
  - Verify with unit tests on temporary git repos:
    - a conflicting base leaves `MERGE_HEAD` and the unmerged path;
    - `ensure_base` returns `ok`, `merged`, or `conflict` with the paths and an aborted merge.
- [ ] 2.2 Add the post-run checks of design Decision 3 to `process_work` (unresolved merge → failed attempt; `commit_all` concludes a resolved merge; `ensure_base` after the commit).
  - Verify with flow tests using the fake agent, covering the base-sync scenarios "Conflict at the start of an attempt", "Agent ignored the conflict" and "Agent resolved the conflict":
    - the fake agent leaves the conflict, so a failed attempt "base merge not resolved: <path>" is counted and no gate runs;
    - the fake agent resolves and stages, so the gate runs and the branch contains the base.

    The fake agent needs a marker to resolve a conflict, for example `FAKE_RESOLVE: ours`. Keep its existing markers.
- [ ] 2.3 Call `ensure_base` before a review run (`process_review`, reopening the implementer on a conflict) and in `do_merge` instead of `sync_with_base` (Decision 4).
  - Verify with flow tests for "Base moved during the review" and "Conflict before the merge gate".

## 3. Send-back bound

- [ ] 3.1 Add `st["sendbacks"]`, the history entry, the `max_sendbacks` check and its config validation (default 3, int ≥ 1) for every send-back path (Decision 5).
  - Verify:
    - a flow test where the merge gate always fails ends at `needs-human` after the third send-back;
    - config tests for `0`, `"3"` and a missing key;
    - escalation and replan do not reset the count.
- [ ] 3.2 Add "no change after send-back" (Decision 6).
  - Verify with flow tests:
    - after a failed merge gate, an unchanged run counts a failed attempt with no gate and no review (the fake bd and a review-count check);
    - with a moved base, the gate runs.
- [ ] 3.3 Document `max_sendbacks` in `docs/extending.md` and the template `orch.toml` (commented, with the default), and the send-back flow in `docs/architecture.md`. Add `changelog.d/+sendback-integrity.changed.md`: ticket loops now end at `needs-human`, and base conflicts are left for the agent.
  - Verify: `orch init` output loads, and `towncrier build --draft --version 0.0.0` lists the fragment.

## 4. Gate output

- [ ] 4.1 Make `util.sh(group=True)` attach the output read so far to `TimeoutExpired`. Use it in `_gate_once`/`_execute_gate` for the timeout finding (Decision 7).
  - Verify: a gate that prints and then sleeps past a short `timeout_s` produces a finding with the printed lines ("Timeout keeps output").
- [ ] 4.2 Add `gate_test_ids` and the finding format with failing tests and "Reproduce with" (Decision 7).
  - Verify with unit tests:
    - `FAILED`/`ERROR` lines;
    - an id with characters outside the set is dropped;
    - more than 10 ids are capped;
    - duplicates are removed;
    - output without summary lines gives none ("Failed tests named", "Output without summary lines").
- [ ] 4.3 Record flaky passes with ids in the log line, the history, the `gate_flaky` hook (`tests=`) and the flaky backlog entry (Decision 8). Document the keyword in `docs/extending.md`.
  - Verify: a flow test whose first gate run fails on a named test and whose rerun passes shows `gate flaky: <id>` in the log and the entry ("Flaky test named in the log"), and a raising handler still lets the gate pass.

## 5. Prompts

- [ ] 5.1 Add the base-merge run rule of Decision 2 to `worker.md` and `tester.md`, keeping first lines and headings.
  - Verify: `tests/test_prompts.py` asserts the rule in both rendered prompts, and the fake agent still recognises every role.

## 6. Integration

- [ ] 6.1 Run the full gate `ruff check . && ruff format --check . && python -m pytest -q` and `openspec validate sendback-integrity --strict`.

## Workflow follow-up

- After archive, close `beads-orch-52r` and `beads-orch-5yp`.
