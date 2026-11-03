# Proposal

## Why

- **Each sub-ticket of a replanned standalone ticket pays a full merge gate.** A replan (`kinds.process_replan`, ADR-0041 "Replans are in place") creates 2–5 sub-tickets `<ticket>.<n>`. When the replanned ticket belongs to no change, `gitops.change_of` finds no plan record for them, so each sub-ticket starts from and merges into `develop` with the full merge gate. The replanned ticket itself then runs once more to integrate and check its acceptance criteria (`replanner.md` step 6) and merges into `develop` with a further full gate.
- **Observed on 2026-11-02** (reported by the candidate `beads-orch-jrnu`, not measured again for this proposal): `beads-orch-29is.4` merged at 19:48 after an 830 s merge gate, with `29is.5` next; full merge gates took 790–830 s on 10 cores (about 13 minutes). The same pattern ran for `9iu2.4`/`.5`/`.6`, `33af.1`/`.2`, `lu9q.1`/`.2`, and earlier `m6ll.5`, `g0wf.4`/`.5`, `d13x.4`/`.5`, `r90z.5`/`.6` and `3cs4.4`–`.8`; `3cs4.4`–`.7` each lost one more full gate on a send-back.
- **They also hold other work.** Merges into `develop` run one at a time, so these units queue change merges and expedited work behind them, and while they wait for approval they keep the WIP hold on (`beads-orch-7zwk`).
- **User, 2026-11-02 about 19:55:** "the subtickets that get merged directly into develop" should not each pay a full merge gate.
- **The repo already has what a mini change needs.** `orch.toml` of beads-orch sets `integration_branches = true` and an `integration_test_command` that runs only the affected tests. Planned changes (ADR-0019) and bug batches (ADR-0097) already build on one integration branch and merge into the base branch once.
- **The saving is a hypothesis.** With this change a replan with 2 or more sub-tickets gives one full merge gate into `develop` (the replanned ticket's) instead of one per sub-ticket plus one for the replanned ticket. The sub-tickets pay the `integration_test_command` instead, and the integration branch can need a base sync. This proposal claims no gate time and no gate count. The Workflow follow-up measures it; every requirement keeps today's direct path wherever a mini change does not apply.

Candidates: beads-orch-jrnu

This change takes the candidate `beads-orch-jrnu`.

## What Changes

- **A replan opens a mini change (REQ-521).** After a completed replan of a ticket that belongs to no change, in a repo with `integration_branches = true`, orch records a plan record `<db>:replan/<ticket>` of the new format `replan` when the ticket has 2 or more open work sub-tickets and none of them has started. Sub-tickets that existed before the replan count too. The replanned ticket is the record's epic. In every other case (one sub-ticket, no integration branches, a sub-ticket already started, the ticket already in a change) the sub-tickets keep the direct path, and orch logs why.
- **The sub-tickets build on one integration branch (REQ-522).** The branch is `<prefix>/replan-<ticket>`, where the prefix is the one of the replanned ticket's own branch. Every ticket below the replanned ticket is a member: it starts from and merges into that branch under the existing change-integration rules (base sync, `integration_test_command`, no approval wait, conflict hold). Once its sub-tickets are closed, the replanned ticket's own final run starts from the integration branch.
- **The replanned ticket merges the mini change once (REQ-523).** The replanned ticket's merge is the only merge into the base branch: full merge gate and the repo's approval rule, as for any ticket. After it, orch deletes the integration branch and marks the record done. A done `replan` record is a ticket merge, not a change merge: it starts no pipeline run and no `on_change_merged` ranking. If the replanned ticket is closed without a merge, orch marks the record done and keeps the branch.
- **Docs.** ADR-0105; `docs/guide/ticket-life.md`, `docs/guide/changes.md`, `docs/architecture.md`; the security docs (REQ-521 to REQ-523, R-204); a `changed` fragment.

New: the plan-record format `replan` with the key `<db>:replan/<ticket>`; the integration branch name `<prefix>/replan-<ticket>`. No new `orch.toml` key, CLI command, hook event, result-file field or dependency. The bundled prompts are unchanged: `replanner.md` step 6 (the original integrates and checks the acceptance criteria) holds as it is.

Not breaking: a repo without `integration_branches` behaves as today. A ticket replanned before the upgrade whose sub-tickets already started keeps the direct path. State without `replan` records reads as today.

Out of scope:
- Replans inside a planned change or a bug batch. Their sub-tickets already belong to the change.
- Rebasing sub-tickets that already started on the base branch onto an integration branch.
- Starting the change pipeline (and its `release` step) after a mini change; the merge stays a ticket merge as today.
- Changing the WIP limit or the merge queue (`beads-orch-7zwk`).
- Mini changes for tickets split by hand outside a replan.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `change-integration`: new requirements "A replan into several sub-tickets opens a mini change" (REQ-521), "A mini change's tickets build on its integration branch" (REQ-522) and "A mini change merges into the base branch once" (REQ-523).

## Impact

- **Code:**
  - `kinds.py`: `process_replan` (`_process_meta`, replan branch) opens the record after a completed replan.
  - `gitops.py`: the branch name of a `replan` record; membership by descent in `change_of`; the replanned ticket's worktree starts from its integration branch; after its merge, branch deletion and `done`.
  - `specs.py`: `sync_specs` and every reader that opens a change folder skip format `replan`, as they skip `bugs`.
  - `pipeline.py`, `candidates.py`: a done `replan` record does not start a pipeline run or an `on_change_merged` ranking.
  - `util.py`: the record-key helper for `replan/<ticket>`.
- **Tests:**
  - `tests/unit`: record opening and every direct-path case, the branch name, membership, the skips in `sync_specs`, pipeline start and ranking trigger.
  - `tests/integration`: the integration branch in a temporary git repo; the replanned ticket's worktree start and the branch deletion after its merge.
  - `tests/e2e`: one test from a replan into two sub-tickets to one merge commit into the base branch.
- **Invariants:** no push, tag or new kind of branch move. The integration branch is created from the base branch and moves only through `merge_into`, as a change's does; the base branch moves only by the replanned ticket's merge through `merge_into`, after the full merge gate and the approval rules. Hooks never stopping the loop is untouched. Ticket and agent text stay data: the record holds only ids that orch read from Beads below the replanned ticket.
