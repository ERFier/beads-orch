# Approvals

Finished work is merged only after approval. This page follows a ticket from review to merge.

1. **Review passes.** The review ticket closes with a verdict; see [A ticket's life](ticket-life.md).
2. **The merge waits.** Per repo, `require_approval` is `true` (every merge waits), `false` (merge after review) or `"policy"`. With `"policy"` rules and a risk score decide per merge; risky merges wait, and the score shows in `orch status`, `orch pending` and the notification. See [Merge approval](../extending.md#merge-approval-reposdb-require_approval-reposdbapproval) and [Rules and the risk score](../extending.md#rules-and-the-risk-score). The mechanism is in [Merge approval](how/merge-approval.md).
3. **You approve.** `orch pending` lists every ready-to-merge unit with a marker that says whether it needs you (see [Merge approval](how/merge-approval.md#what-you-see)), `orch approve <id>` records approval for the current branch tip, and `orch run` merges at its next pass. A commit after approval voids it. See [Use](../../README.md#use).
4. **Orch merges.** The merge gate runs, then the merge. See [Merging without a working copy](../architecture.md#merging-without-a-working-copy).

How decisions are recorded and shown is in [Decisions, re-decision and where they show](../extending.md#decisions-re-decision-and-where-they-show). The reasoning is in [ADR-0024](../adr/0024-approval-policy-and-risk-score.md). Changes with an integration branch are approved as a whole; see [Changes](changes.md).
