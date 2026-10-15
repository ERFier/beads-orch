# Proposal

## Why

Two kinds of send-back can loop without bound, and an agent often cannot see why it was sent back.

- **Base conflicts are dropped (`beads-orch-52r`, observed 2026-10-07 on `7gh.21`).** `gitops.sync_with_base` merges the base branch into the ticket branch before each attempt. On a conflict it runs `git merge --abort` and only appends a finding: "Merging develop into your branch conflicts: run `git merge develop` and resolve." Nothing checks afterwards whether the agent merged. In `7gh.21` the next agent added tests instead. The gate ran green on the old base, the reviewer approved, and approve failed again with the same conflict, in a cycle that only a human ended. A conflict found before the merge gate (`do_merge`) is also sent back without any count.
- **Merge-gate send-backs are unbounded (`beads-orch-5yp`, observed 2026-10-13/14 on `4ie.25`).** After merging develop, the merge gate hung in a test from another ticket and hit the 1 h timeout. `reopen_after_merge_failure` sent the ticket back with "After merging develop: Acceptance gate timed out (…)" and counted nothing. The implementer changed nothing, the attempt gate was reused for the unchanged tree, a new Opus security review passed, and the merge gate hung again. That happened 8 times between 19:00 and 02:38 (about 9 h of compute, 8 reviews, 8 notifications) and stopped only because a network outage escalated the ticket.
- **Gate output does not name the failing test.** On a timeout orch keeps no output at all. On a failure it keeps the last 1500–2500 characters, which often show test source instead of pytest's `FAILED` lines. A flaky pass logs only `gate flaky — failed, passed on rerun (<command>)`. The names reached the flaky-tests backlog ticket (`m0v`) only as raw output tails, so finding the two flaky REQ-66 tests on 2026-10-14 took a manual search.
- **Statistics:** 6 of the 16 tickets of `4ie` and `79i` that were not first time right were sent back after merging develop (`docs/run-statistics.md`, snapshot 2026-10-14).

## What Changes

- **A conflicting base merge is left for the agent.** When merging the base into a clean ticket branch conflicts at the start of an attempt, orch leaves the merge in progress (conflict markers, `MERGE_HEAD`) instead of aborting, and the prompt tells the agent to resolve it first. The agent fixes the files and stages them. orch concludes the merge with its usual commit.
- **orch checks the result.** After the run, unmerged paths or conflict markers in the changed files fail the attempt with an explicit finding, before any gate or review. After orch's commit, the branch must contain the current base. If the base moved meanwhile, orch merges it again (now clean). A conflict at that point is a send-back.
- **Reviews and merges only see current code.** Before a review run and before the merge gate, orch makes sure the branch contains the current base, as above.
- **Send-backs are counted.** Every send-back to the implementer (a base conflict, a failed or timed-out merge gate) counts per ticket. At `[general] max_sendbacks` (new, default 3) the ticket gets `needs-human` with the last finding instead of another send-back.
- **A run that changes nothing after a send-back is a failed attempt.** If the implementer's run leaves the same tree that was sent back, and the base has not moved, orch counts a failed attempt "no change after send-back" without gate reuse and without a new review.
- **Gate output names tests.**
  - On a timeout, orch keeps the tail of the output produced so far.
  - On a failure or flaky pass, it extracts up to 10 test ids from pytest's summary lines (`FAILED <id>`, `ERROR <id>`).
  - These appear in the findings, in the ticket history, in the `gate flaky` log line and in the flaky-tests backlog entry.
  - Send-back findings name the merge gate's command, so the implementer reproduces with it and not only with the `TEST:` line.
- **Prompts:** `worker.md` and `tester.md` say that a base merge in progress is resolved first, and that the merge must not be committed by the agent.

## Capabilities

### New Capabilities

- `base-sync`: how orch keeps a ticket branch on the current base. Covers leaving a conflicting merge for the agent, verifying it after the run, and requiring the current base before review and merge.

### Modified Capabilities

- `escalation`: send-backs are limited per ticket (`max_sendbacks`); an unchanged run after a send-back counts as a failed attempt.
- `acceptance-gate`: gate failures and timeouts name failing tests and keep an output tail; flaky passes are recorded with test names.
- `environment-failures`: "Merge conflicts and real gate failures send the ticket back as before" becomes "…, counted against `max_sendbacks`".

## Impact

- **Code:**
  - `src/beads_orch/gitops.py`: `sync_with_base`, a base check before review and merge, `do_merge`, `reopen_after_merge_failure`, `_gate_once`/`_execute_gate` (output on timeout, test ids), `_record_flaky`.
  - `src/beads_orch/kinds.py`: `process_work` (post-run check, unchanged-tree detection), `process_review` (base check).
  - `src/beads_orch/util.py`: `sh` attaches the output read so far to a `TimeoutExpired`.
  - `src/beads_orch/state.py`: per-ticket `sendbacks` and the sent-back tree.
  - `src/beads_orch/beads.py`: the flaky note with test ids.
- **Config:** new optional `[general] max_sendbacks` (default 3), documented in `docs/extending.md` and the template. Existing workspaces get the default.
- **Prompts:** `worker.md`, `tester.md`. First lines and spec headings are unchanged.
- **Docs:** `docs/architecture.md` (a ticket's life, failure handling) and ADR-0018. It amends ADR-0013 (gate reuse is not used for an unchanged tree after a send-back) and ADR-0006 (a new bound next to attempts, review rounds and replans).
- **Behaviour change (BREAKING for nothing in `orch.toml` or result files):** a ticket that used to loop now reaches `needs-human` after 3 send-backs, or after its attempts run out.
- **Out of scope:** ticket notes in the prompt (human instructions belong in the description or come as findings, and the docs say so); one integration branch per change (`beads-orch-6ld`); merging outside the main checkout (`beads-orch-27o`).
