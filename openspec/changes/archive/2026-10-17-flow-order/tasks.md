# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0021-dispatch-order-wip-limit-and-expedite.md` with design Decisions 1–7 and the rejected alternatives (sorting before filtering, a `stage:` label, raising priorities in Beads). Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0020 and names the per-repo ordering as a non-goal.

## 2. Config and state

- [ ] 2.1 Add `[general] wip_limit` (non-negative integer, default 2, bool rejected) to config loading and validation, the `orch init` templates and `docs/extending.md` (Decision 7).
  - Verify with tests in `tests/unit`: absent → 2; `0` accepted; `-1`, `1.5`, `"2"`, `true` rejected with a message naming `wip_limit`; and in `tests/e2e` that `orch run` with an invalid value exits 2 before any `bd` write.
- [ ] 2.2 Add the optional `expedited` list to state loading and saving; an older `state.json` without it loads unchanged (Decision 4).
  - Verify: a unit test loads a state file without the key, and one with two marks keeps their order after a save.

## 3. Dispatch order

- [ ] 3.1 Add the stage function and the ordering function `order(...)` (Decisions 1 and 2) as pure code over rows and state.
  - Verify with tests in `tests/unit` for each scenario of the spec "Dispatch by stage, then priority": review before older new work, rework before new work, in-flight tree before a new tree, priority inside a stage, `bd ready` order kept for ties.
- [ ] 3.2 Make `next_ticket` collect the dispatchable rows of a database and return the first of `order(...)`, keeping every existing filter and its log-once behaviour.
  - Verify: the existing loop tests in `tests/e2e/test_flow.py` pass unchanged, and a new e2e test with one ready new ticket and one ready review ticket of equal priority shows the review dispatched first.
- [ ] 3.3 Add the WIP limit (Decision 3): drop stage-4 rows while more than `wip_limit` tickets carry `awaiting-review` or `ready-to-merge`; log once per change of the waiting set.
  - Verify: unit tests for held / not held / `wip_limit = 0` / expedited row not held; an e2e test where three tickets in `awaiting-review` keep a new ticket waiting for one `orch run --once` pass, with exactly one log line over two passes.

## 4. Expedite

- [ ] 4.1 Add `orch expedite <ticket>|--change <name>` and `orch unexpedite <ticket>|--change <name>` (Decision 4). Validate the ticket with `bd show` and the change name with the existing change-name rules (no path separators, an existing folder under the repo's OpenSpec changes); write state under the state lock; never write to Beads.
  - Verify with tests in `tests/integration` (fake `bd`): an unknown ticket or change exits non-zero and stores nothing; a name with `/` or `..` is rejected; marking twice keeps one entry; `unexpedite` removes it; the fake `bd` log shows no write.
- [ ] 4.2 Rank expedited rows first in `order(...)`, including tickets created after the mark (descendants by parent, members of the change record), and remove marks whose root is closed or whose change is done at the start of a pass.
  - Verify: unit tests for each scenario of the spec "Expedited ticket trees" (P3 of an expedited change before an unrelated P0, later tickets of the change, blocked expedited ticket does not block others, two roots in marking order, mark removed when the root closes).

## 5. Status

- [ ] 5.1 Extend `orch status` with tickets in review (with their review ticket), ready to merge, waiting for an answer (question and answerer) and waiting for a repo; leave empty sections out (Decision 5).
  - Verify: integration tests on a prepared state and fake `bd` for each scenario of "Tickets in review and waiting are listed".
- [ ] 5.2 Add the stage counts with the age of the oldest ticket, the WIP line and the expedited roots, using the same stage and WIP functions as the loop.
  - Verify: an integration test for the scenario "Pipeline summary" and one for "One expedited change". Ages are checked against a fixed clock, never against wall time.
- [ ] 5.3 Record the merged ticket in the running marker while a review's step merges its parent, clear it after the merge, and show it in `orch status` (Decision 6).
  - Verify: a unit test of the marker update and clear; an integration test where `orch status` on a state with `"step": "merge"` shows `<review> merging <ticket>`; an older marker without the fields reads without error.

## 6. Docs and prompts

- [ ] 6.1 Describe the dispatch order, the WIP limit and expedite in `docs/architecture.md` (the step where a ticket is picked), `orch expedite`/`unexpedite` and the new `orch status` sections in the README, and add `changelog.d/+flow-order.changed.md` (new order, WIP limit with how to switch it off) and `changelog.d/+flow-order.added.md` (expedite, status sections).
  - Verify: `towncrier build --draft --version 0.0.0` lists both fragments; the README command list matches `orch --help`.

## 7. Integration

- [ ] 7.1 Run the merge gate command and `openspec validate flow-order --strict`.
  - Verify: both pass on the integration branch.

## Workflow follow-up

- After archive, close `beads-orch-xrd`, `beads-orch-7th` and `beads-orch-l9x`, and remove the status part from `beads-orch-b9z` (its gate-start log line stays open).
- In the next statistics snapshot, compare the time tickets wait in `awaiting-review` and the number of merge-conflict send-backs with the snapshots before this change.
