# Proposal

## Why

orch starts new work while finished work waits. `next_ticket` takes the first row of `bd ready`, which Beads sorts by priority and then by age. A review ticket inherits its implementation ticket's priority but is created later, so it sits behind every older open ticket of that priority. The same holds for a ticket sent back by a review or a merge.

- **Observed on 2026-10-09:** when the weekly limit hit at 03:00, nine implementation tickets of the loop-safeguards epic were waiting in `awaiting-review`, some for two hours, while orch kept starting new implementation tickets. 782.43 and 782.12 were then sent back for merge conflicts after their reviews. The longer finished work waits, the more merges land in between, and the more rework follows.
- **Integration branches (ADR-0019) raise the stakes:** a change merges into the base only when every member is merged into its branch. A change converges only when its reviews, rework and merges run before new work.
- **Business priority has no lever:** to run one change first, the user raised a ticket to P0 and deferred nine other tickets by hand (2026-10-07). Tickets the planner creates later get the planner's priorities and fall behind again.
- **The pipeline is invisible:** `orch status` shows neither the tickets in review nor those waiting for an answer or a repo. On 2026-10-07 a ticket in `awaiting-review` looked stuck. On 2026-10-16 the console's last line named a finished review while orch was running the merge gate of its parent.

This change takes the candidates `beads-orch-xrd` (flow-first scheduling), `beads-orch-7th` (expedite) and `beads-orch-l9x` (status visibility).

## What Changes

- **Dispatch by stage, then priority:** among the ready tickets orch can run, it picks by stage first:
  1. reviews (kind `review`);
  2. rework: a work ticket that has already run (an attempt, a review round or a send-back is recorded);
  3. other tickets of an in-flight change or epic: one with at least one ticket that has run and is not yet merged;
  4. everything else (new work, plans, questions, archives).

  Within a stage, the order stays priority, then age, as today. Merging ready-to-merge tickets keeps happening before any dispatch, as today.
- **WIP limit:** while more than `wip_limit` tickets wait for review or merge (`awaiting-review` or `ready-to-merge`), orch starts no ticket of stage 4. It logs the hold once. The new optional `[general] wip_limit` key defaults to 2; `0` switches the limit off.
- **Expedite:** `orch expedite <ticket>` and `orch expedite --change <name>` mark a root; `orch unexpedite` removes it. A ready ticket below an expedited root (its descendants via parent, or the tickets recorded for the change's plan, including ones created later) goes before every other ticket, whatever its stage or priority. Several roots: the one expedited first goes first. The marks live in orch state, and no priority in Beads changes. Expedite only reorders: other work still runs when nothing expedited is ready.
- **`orch status` shows the pipeline:**
  - each ticket in review with its review ticket (`6rs.1 → review 6rs.12`), each ticket waiting for an answer with its question, each ticket in `awaiting-repo`;
  - counts per stage with the age of the oldest ticket in it;
  - the expedited roots;
  - while orch runs a merge gate, the step names the ticket being merged.

## Capabilities

### New Capabilities

- `dispatch-order`: the order in which orch picks ready tickets: stages, the WIP limit and expedited roots.
- `status-report`: what `orch status` shows about the pipeline: tickets in review and waiting, stage counts and ages, expedited roots and the current step.

### Modified Capabilities

None. The existing requirements (holds, open sub-tickets, provider pauses, change holds) stay; the new order applies to the tickets they leave dispatchable.

## Impact

- **Code:** `loop.next_ticket` (stage, WIP and expedite ordering on the ready rows it already reads once per pass), new CLI subcommands `expedite` and `unexpedite` in `cli.py`, `cmd_status`, and the `running` marker (an optional field for the merged ticket).
- **Config:** new optional key `[general] wip_limit` (default 2). Existing `orch.toml` files keep working; the template and `docs/extending.md` describe the key.
- **State:** new optional `expedited` list in `state.json`; older state files load unchanged.
- **Docs:** `docs/architecture.md` (dispatch order), README (`orch expedite`, `orch status`), an ADR for the stage order and expedite.
- **Out of scope:** parallel dispatch (`beads-orch-dxl`), ETA estimates (`beads-orch-esx`), a graph view (`beads-orch-fep`), and the gate-start log line of `beads-orch-b9z` (only the status part of b9z is covered here).
