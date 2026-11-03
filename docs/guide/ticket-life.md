# A ticket's life

A plan becomes tickets, each ticket gets an agent run in its own worktree, orch runs the gates, a review ticket follows and the merge waits for approval. The rule is that orch's own code decides pass or fail, commits and merges; agents write code and verdicts.

1. **Plan.** `orch plan` creates the tickets with a `role:` label each. See [Use](../../README.md#use) and [Ticket tree](../architecture.md#ticket-tree).
2. **Implement.** The loop picks the next ready ticket and starts the agent of its role in a worktree on its own branch. The agent writes one result file. See [Flow](../architecture.md#flow), [Agent contract](../architecture.md#agent-contract) and the [label reference](../reference/labels.md).
3. **Gates.** After the run orch runs the attempt gate, and before a merge the merge gate. See [Gates](../../README.md#gates) and [Attempt gate and merge gate](../architecture.md#attempt-gate-and-merge-gate).
4. **Review.** A passing ticket gets a review ticket, and a failed review sends the work back within the bounds in [Send-backs and the four bounds](../architecture.md#send-backs-and-the-four-bounds). See [Roles](../../README.md#roles).
5. **Merge.** After approval orch merges without touching your checkout. See [Approvals](approvals.md), [Merging without a working copy](../architecture.md#merging-without-a-working-copy) and [ADR-0019](../adr/0019-integration-branches-and-merges-outside-the-checkout.md).

**After a replan.** When a ticket fails too often, the replan role splits it into sub-tickets and the ticket waits for them. In a repo with `integration_branches`, two or more sub-tickets of a ticket outside a change build on one integration branch `<prefix>/replan-<ticket>` (record `<db>:replan/<ticket>`). The replanned ticket then runs once more and merges into the base branch once, with one full merge gate and one approval. The direct path stays, with one merge per sub-ticket, when the repo has no integration branches (`no integration branches`), the replan made one sub-ticket (`one sub-ticket`) or a sub-ticket already started (`<id> already started`). If you close the replanned ticket by hand, its integration branch is kept. No pipeline run follows a mini change. See [A replanned ticket's mini change](changes.md#a-replanned-tickets-mini-change) and [ADR-0105](../adr/0105-replanned-mini-change.md).

Several tickets can run at once; see [The scheduler and the worker pool](../architecture.md#the-scheduler-and-the-worker-pool) and [ADR-0046](../adr/0046-parallel-dispatch.md). When something fails, see [Failure classification](../architecture.md#failure-classification).

The ticket's path as a graph is generated from orch's own flow definition: see [The flow as data](../architecture.md#the-flow-as-data), and [the flow graph reference](../reference/flow-graph.md) for the `orch flow show` document.
