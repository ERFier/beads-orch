# Changes and spec folders

A change is a group of tickets that belongs together, for example an OpenSpec change or a Spec Kit feature folder.

1. **Plan from a folder.** `orch plan --repo <repo> --change <name>` plans an OpenSpec change and `--spec <folder>` a Spec Kit feature folder. See [Use](../../README.md#use), [OpenSpec and Spec Kit](../specs.md) and [ADR-0002](../adr/0002-spec-kit-feature-folders-as-planning-input.md) and [ADR-0003](../adr/0003-openspec-changes-and-delta-plans.md).
2. **Tickets share a change.** The tickets carry a change label under one epic; see [ADR-0012](../adr/0012-change-label-and-ticket-hierarchy.md), [ADR-0041](../adr/0041-change-ticket-tree.md) and [Ticket tree](../architecture.md#ticket-tree).
3. **Integration branch.** With `integration_branches` a change's tickets merge into a branch of their own, and the change merges into the base branch once at the end. See [Integration branches](../extending.md#integration-branches-reposdb-integration_branches), [Integration branches and the change merge](../architecture.md#integration-branches-and-the-change-merge) and [ADR-0019](../adr/0019-integration-branches-and-merges-outside-the-checkout.md). The mechanism is in [Integration branches](how/integration-branches.md).
4. **Conflicts.** A conflict with the base branch can go to an agent; see [ADR-0038](../adr/0038-integration-conflicts.md).
5. **Revise and archive.** A changed folder gives a delta plan. After the implementation tickets merge, orch creates and merges the archive ticket of an OpenSpec change; with integration branches this happens on the integration branch, before approval and before the final change merge into the base branch. See [Revising a folder](../specs.md#revising-a-folder-delta-plans) and [Archiving OpenSpec changes](../specs.md#archiving-openspec-changes).

## A bug batch

An applied `bugs:<name>` key of the [candidate ranking](candidates.md#bug-batches-triage-and-overlaps) runs as a change of its own (needs `integration_branches`, [ADR-0097](../adr/0097-bug-batches.md)):

1. **Branch and epic.** The integration branch is `<fix prefix>/bugs-<name>` (`fix/bugs-<name>` by default). The bugs become children of an epic `Bug batch <name>` and keep their ids, role, gate command and attempts.
2. **Members.** Each bug builds on the integration branch and merges into it with `integration_test_command`.
3. **One merge.** When every member is closed, the epic merges into the base branch once, with the full merge gate and the repo's approval rule. There is no archive ticket and no spec folder.
4. **Pipeline.** The merge counts as a change merge named `bugs-<name>`, so release and the other steps run. Steps without work (`close-candidates`, `follow-up`) log that and pass. A bug batch takes no `max_changes` slot.

## A replanned ticket's mini change

A replan of a ticket outside a change and a bug batch can also build on one integration branch (needs `integration_branches`, [ADR-0105](../adr/0105-replanned-mini-change.md)). Unlike a planned change, it has no spec folder and no epic of its own, and unlike a bug batch it takes no archive step and no pipeline run.

1. **Record and branch.** When a replan ends with two or more open sub-tickets, none of them started, orch records `<db>:replan/<ticket>` and the sub-tickets build on `<prefix>/replan-<ticket>` (`feature/replan-<ticket>` for a feature).
2. **Members.** Each sub-ticket merges into the integration branch with `integration_test_command`.
3. **One merge.** The replanned ticket is not a member. When its sub-tickets are closed it runs once more and merges into the base branch once, with the full merge gate and the repo's approval rule. Orch then deletes the integration branch. If you close the ticket by hand, the record is finished and the branch stays.
4. **Direct path.** Otherwise each sub-ticket merges into the base branch one by one, and the log says why: `no integration branches`, `one sub-ticket` or `<id> already started`.
5. **No pipeline.** A mini change starts no release or other pipeline step.
6. **Plans without an OpenSpec ref.** A plan that is not an OpenSpec change (a mitigation plan, `orch plan <request>`) and files two or more work tickets below an epic runs the same way as mini change `replan/<epic>` and merges into the base branch once. A plan with a single ticket still merges directly.

## Planned tickets and in-flight changes

When a plan run creates a ticket, orch compares the paths in its `Files:` section with the `Files:` paths of the open tickets of every other in-flight change. A path matches when it is equal to, below or above another (`src/beads_orch/` matches `src/beads_orch/gitops.py`). On an overlap the new ticket depends on that open ticket, not on the change's epic; a ticket already merged into its change's branch no longer blocks. Registry files (`docs/adr/index.md`, `size-budget.toml`, `changelog.d/`, `tests/unit/cli_help_snapshot.json`, `docs/reference/`, `src/beads_orch/platform/hooks.py`) create no dependency unless a `Files:` line marks them as moved, split, deleted or rewritten. Tickets of the change itself, epics and tickets without `Files:` are skipped. Orch logs each dependency: `<ticket>: waits for in-flight change <epic> (ticket <member> shares <path>)`.
