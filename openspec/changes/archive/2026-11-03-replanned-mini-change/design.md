# Design

## Context

Code facts this design fits (develop `d12da2d3`):

- `kinds._process_meta(..., "replan")` keeps the branch tip (`gitops.keep_replanned`), runs the replanner, removes the inherited `role:replan` from created sub-tickets, then resets the ticket (`attempts`, `branch=None`), sets its integrating role, labels the sub-tickets with the ticket's `change:` label (`_label_replan`) and applies `depends_on`. The replanner creates 2–5 sub-tickets `<ticket>.<n>` with `bd create --parent` (`replanner.md` step 4).
- `loop.dispatch_order` skips a non-epic ticket with an open descendant ("held by open sub-tickets"), and `gitops.do_merge` refuses a merge while one is open. So the replanned ticket runs again only after all its sub-tickets are closed, and that run "only integrates and checks the acceptance criteria" (`replanner.md` step 6). Its `commit_all(..., allow_empty=True)` always leaves a commit.
- `gitops.change_of(db, tid, s)` finds the open plan record with `integration: true` that lists `tid` in `tickets`, or whose `epic` equals `config.root_of(tid)` (the id before the first `.`). `ticket_base` and `ticket_worktree` use the record's integration branch for members; `ensure_integration` creates it from the base branch once; `sync_integration` merges the base into it first. A member merges into the integration branch with scope `integration` (the repo's `integration_test_command`) and no approval wait.
- `gitops.integration_branch(k)` returns `<fix prefix>/bugs-<name>` for `bug-batch/<name>` keys, else `<feature prefix>/<folder name>`. `gitops.branch_name(i)` builds a ticket branch from the `branch:` label or `[general.branch_prefixes]` of the ticket's type.
- `specs.sync_specs` finishes every record whose tickets are closed: OpenSpec through an archive ticket, everything else straight to `_change_merge`, which makes the epic the merge unit. `specs.is_bug_batch` makes the folder readers skip format `bugs`.
- `pipeline._start_condition` queues every newly done record of the repo, and `candidates.due` turns newly done records into an `on_change_merged` trigger.
- `ADR-0041` places review and defect-fix tickets below their ticket, so the open descendants of a replanned ticket can include review children, not only its work sub-tickets.

The candidate `beads-orch-jrnu` asks: when a ticket outside a change is replanned into 2 or more sub-tickets (or already has sub-tickets), the sub-tickets build on one integration branch, merge into it with `integration_test_command`, and the parent merges into the base branch once with the full merge gate and the approval rule; a single-sub-ticket replan may keep the direct path.

Goals:
- one full merge gate into the base branch per replan with 2 or more sub-tickets, carried by the replanned ticket;
- the existing change-integration rules (ADR-0019, ADR-0038) for everything below it;
- today's direct path wherever the mini change does not apply.

Non-goals: rebasing started sub-tickets; a pipeline run after a mini change; mini changes for tickets split by hand; any change to the WIP limit or merge queue.

## Decisions

### Decision 1: A `replan` plan record, opened after a completed replan (REQ-521)

At the end of a completed replan (`status: done`, after `_replan_depends_on`), orch calls `gitops.open_replan_change(db, i, s)`. It opens a record only when all hold:

- `integration_branches(db)` is true;
- `change_of(db, tid, s, held=True)` is `None` and no open record has `tid` as its epic other than an earlier `replan` record of `tid` itself;
- the ticket has at least 2 open descendants whose role is of kind `work` or `replan` (review children, questions and other kinds do not count; descendants created before this replan count);
- none of those descendants has started: no ticket state with a `branch`.

Then it writes `s["specs"]["<db>:replan/<tid>"] = {"format": "replan", "tickets": {<id>: [] …}, "epic": <tid>, "integration": True}` and logs `<tid>: sub-tickets build on <branch> (mini change)`. When a condition fails, it writes nothing and logs `<tid>: sub-tickets merge into <base> one by one: <reason>`, with the reasons `no integration branches`, `one sub-ticket` or `<id> already started`. A ticket in a change gives no log line, as nothing changes for it.

A second replan of the same ticket (`max_replans` > 1) finds its open record and adds the new descendants to `tickets`; the record is never duplicated. The check reads one `bd list` of the repo (`open_issues`) and the state; it runs no `bd show` per sub-ticket.

Rejected:
- **opening the record before the replanner runs.** The number of sub-tickets is known only after the run;
- **reparenting the sub-tickets below a new epic, as bug batches do.** The replanned ticket is already their parent and has the integrating run; a second epic would duplicate it;
- **one record per sub-ticket count of 1.** The candidate allows the direct path there, and a mini change of one ticket would add a branch and save no gate.

### Decision 2: Branch name and membership (REQ-522)

`gitops.integration_branch(k)` returns `<prefix>/replan-<tid>` for a `replan/<tid>` key. The prefix is the one `branch_name` would use for the replanned ticket (its `branch:` label, else `[general.branch_prefixes]` of its type). The `replan-` part keeps it apart from the ticket's own branch `<prefix>/<tid>-<slug>`. `util.replan_of(key)` returns `<tid>` for such a key, and `util.change_name_of` returns `replan-<tid>`.

Membership follows the existing spec wording "a ticket belongs to a change when the change's plan record lists it or when it lies below the change's epic": `change_of` tests `tid.startswith(epic + ".")` instead of `root_of(tid) == epic`. For today's records the epic is a top-level id, so both tests give the same answer; for a `replan` record whose ticket is itself a dotted id they differ, and descent is the rule the spec states. Reviews, defect fixes and a later replan's sub-tickets below a member are members too, as in a planned change.

The replanned ticket is the record's epic and not a member: its work run waits for its open sub-tickets as today. When it starts, `ticket_worktree` creates its branch from the record's integration branch, after `ensure_integration` and `sync_integration`, and holds it like a member while the record is blocked or in conflict. Everything else for it (base checks, review, `$BASE`, merge target) uses the base branch, so its review and approval see the whole mini change against the base branch.

Rejected:
- **`<fix prefix>/replan-<tid>` for every ticket.** A replanned feature would get a `fix/` branch;
- **making the replanned ticket a member.** Its merge would go into the integration branch and close it, and the mini change would need a second merge unit.

### Decision 3: The replanned ticket's merge is the mini change's only merge (REQ-523)

The replanned ticket merges as an ordinary ticket into the base branch: `change_of` does not find it, so `do_merge` uses scope `full`, the repo's approval rule and the review rules unchanged. Its branch contains the integration branch, so the one merge commit brings every sub-ticket's work and the replanned ticket's own commit into the base branch.

After that merge (`_after_merge` succeeded), orch deletes the integration branch with `git branch -D` as after a change merge, and sets the record `done`. A record whose epic is closed without a merge (by hand, or by a close in `bd`) is set `done` at the next pass with the log line `<key>: <tid> closed without a merge; <branch> kept`; the branch is kept, so no merged work is lost.

`specs.sync_specs` skips format `replan`: the record is finished by the ticket's merge, never by `_change_merge`, and gets no archive ticket. Every reader that opens a change folder (`record_plan`, `delta`, `prompt_section`, `format_on_base`) skips it, as it skips `bugs` (`specs.is_bug_batch` becomes `specs.has_no_folder`).

A done `replan` record is a ticket merge, not a change merge: `pipeline._start_condition` and `candidates.due` leave keys of format `replan` out, so no pipeline run, `release` step or `on_change_merged` ranking starts for it, as none starts for today's direct sub-ticket merges.

Rejected:
- **the replanned ticket as an epic merge unit through `_change_merge`, without its final run.** It drops step 6 of `replanner.md` (integrate and check the acceptance criteria) and needs a prompt change;
- **starting the pipeline after a mini change, as after a bug batch.** It adds release and restart runs that today's direct path does not have; the candidate asks only for fewer full gates.

### Decision 4: No new setting, no prompt change

The mini change uses the existing per-repo `integration_branches` and `integration_test_command`. No `orch.toml` key, no `Feature` registration and no new hook event are added. `replanner.md` is unchanged, its first line included: step 6 already describes the replanned ticket's final run, which now also carries the mini change.

Rejected: **a new opt-in key `replan_integration`.** The repos that set `integration_branches = true` chose integration branches for their multi-ticket work; a second switch for the same rule adds a config path to test without a user who asked for it.

## Invariants touched

- **No push.** Unchanged. A repo with `[repos.<db>.review_requests]` pushes the replanned ticket's branch when it waits for approval, as for any ticket (ADR-0090); the integration branch is never pushed.
- **Branch moves only through `merge_into`.** The integration branch is created from the base branch by `ensure_integration` and moves only by members' merges and base syncs, as a change's. The base branch moves only by the replanned ticket's merge, after the full merge gate and the approval rules. `git merge` runs only in checkouts orch owns (ADR-0019).
- **Hooks never stop the loop.** Unchanged; no event is added.
- **Untrusted text.** The record holds only ids that orch read from `bd list` below the replanned ticket. No ticket or agent text becomes a branch name: the name is built from the ticket id and the configured prefix and checked with `git check-ref-format` by `ensure_integration`.

## Risks / Trade-offs

- **R-204: a long-lived mini change conflicts with the base branch.** Sub-tickets that once merged into `develop` one by one now wait on one branch, so other merges can conflict with it. Mitigation: the existing base sync before each worktree and merge, and the conflict hold with `needs-human` or a resolution ticket (ADR-0038) on the replanned ticket.
- **The saving may not appear.** `integration_test_command` runs for each sub-ticket, and a base sync can force more work. The Workflow follow-up measures the first three mini changes against the direct path; the direct path stays the rule wherever the mini change does not apply.
- **A larger review for the replanned ticket.** Its review and approval see the whole mini change against the base branch. This is the intent: one approval for one merge.
- **A replanned ticket closed by hand keeps its branch.** The branch stays until a human deletes it; the log names it.

## Migration

None. A ticket replanned before the upgrade whose sub-tickets started keeps the direct path (Decision 1). A replanned ticket whose sub-tickets have not started gets no record, because the record opens only at the end of a replan run; it keeps the direct path too.
