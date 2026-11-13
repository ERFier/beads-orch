# ADR-0105: A replanned ticket's sub-tickets build on one integration branch (mini change)

Status: Accepted · Date: 2026-11-03 · Candidate `beads-orch-jrnu` · Spec `openspec/changes/replanned-mini-change` · Builds on [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (integration branches, `merge_into`), [ADR-0038](0038-integration-conflicts.md) (conflict hold), [ADR-0041](0041-change-ticket-tree.md) (ticket tree, replans in place) and [ADR-0097](0097-bug-batches.md) (bug batches as plan records without a change folder; `specs.is_bug_batch` becomes `specs.has_no_folder`) · Amended by [ADR-0117](0117-work-limits.md) (Decision 1: a mini change takes a change slot at once; the log line names the count)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0117](0117-work-limits.md) (D1): a mini change takes a change slot at once, also over max_changes; [ADR-0137](0137-merge-service-changes.md) (D3): merge kind mini-change; merge service after-effect finishes it; _finish_replan removed. Edited in place: 2026-11-09 (beads-orch-2813o): plans without an OpenSpec ref and 2+ tickets also open a mini change (against own non-goal); beads-orch-un39: ## Replanned scope section; replanner.md and reviewer.md changed (against D4 no prompt change).

## Amendment 2026-11-09 (`beads-orch-2813o`)

A plan without an OpenSpec ref (mitigation plans, `orch plan <request>`) that files 2 or more work tickets below an epic (or below the plan ticket itself) opens the same `replan/<head>` mini change through `kinds._open_plan_changes`, calling `gitops.open_replan_change` with the epic as head, and merges into the base once. A plan with one ticket keeps the direct path.

## Context

A replan (`kinds.process_replan`, ADR-0041 "Replans are in place") creates 2 to 5 sub-tickets `<ticket>.<n>`. When the replanned ticket belongs to no change, `gitops.change_of` finds no plan record for them. Each sub-ticket then starts from `develop` and merges into it with the full merge gate. The replanned ticket runs once more to integrate and check its acceptance criteria (`replanner.md` step 6) and merges into `develop` with another full gate.

Observations (proposal "Why", all of 2026-11-02). **These come from the candidate `beads-orch-jrnu` and were not measured again** for this ADR:

- `beads-orch-29is.4` merged at 19:48 after an 830 s merge gate, and `29is.5` came next. Full merge gates took 790 to 830 s on 10 cores (about 13 minutes).
- The same pattern ran for `9iu2.4`/`.5`/`.6`, `33af.1`/`.2` and `lu9q.1`/`.2`, and earlier for `m6ll.5`, `g0wf.4`/`.5`, `d13x.4`/`.5`, `r90z.5`/`.6` and `3cs4.4` to `.8`. `3cs4.4` to `.7` each lost one more full gate on a send-back.
- Merges into `develop` run one at a time. These units therefore queue change merges and expedited work behind them, and they keep the WIP hold on while they wait for approval (`beads-orch-7zwk`).
- User, 2026-11-02 at about 19:55: "the subtickets that get merged directly into develop" should not each pay a full merge gate.
- The repo already has what a mini change needs. `orch.toml` of beads-orch sets `integration_branches = true` and an `integration_test_command` that runs only the affected tests. Planned changes (ADR-0019) and bug batches (ADR-0097) already build on one integration branch and merge into the base branch once.

**No saving is claimed.** With this decision, a replan into 2 or more sub-tickets gives one full merge gate into `develop`, carried by the replanned ticket. Today it gives one per sub-ticket plus one for the replanned ticket. The sub-tickets pay the `integration_test_command` instead, and the integration branch can need a base sync. Whether this saves gate time is a hypothesis. The Workflow follow-up of `openspec/changes/replanned-mini-change/tasks.md` measures the first three mini changes against the direct path (full gates into `develop`, journal `gate_s`, integration gates per sub-ticket). Today's direct path stays wherever a mini change does not apply.

Code facts this decision fits (develop `d12da2d3`):

- `kinds._process_meta(..., "replan")` first keeps the branch tip (`gitops.keep_replanned`) and then runs the replanner. Next it removes the inherited `role:replan` from created sub-tickets and resets the ticket (`attempts`, `branch=None`). It then sets the ticket's integrating role, labels the sub-tickets with the ticket's `change:` label (`_label_replan`) and applies `depends_on` (`_replan_depends_on`).
- `loop.dispatch_order` skips a non-epic ticket with an open descendant ("held by open sub-tickets"), and `gitops.do_merge` refuses a merge while a descendant is open. So the replanned ticket runs again only once all its sub-tickets are closed. Its `commit_all(..., allow_empty=True)` always leaves a commit.
- `gitops.change_of(db, tid, s)` finds the open record with `integration: true` that either lists `tid` in `tickets` or has `epic == config.root_of(tid)`. `ticket_base` and `ticket_worktree` use the record's integration branch for members. `ensure_integration` creates the branch from the base branch once, and `sync_integration` merges the base into it first. A member merges into the integration branch with scope `integration` and no approval wait.
- `gitops.integration_branch(k)` returns `<fix prefix>/bugs-<name>` for `bug-batch/<name>` keys and `<feature prefix>/<folder name>` for all others. `gitops.branch_name(i)` builds a ticket branch from the `branch:` label, or else from `[general.branch_prefixes]` of the ticket's type.
- `specs.sync_specs` finishes every record whose tickets are all closed. `specs.is_bug_batch` makes the folder readers skip format `bugs`. `pipeline._start_condition` queues every newly done record, and `candidates.due` turns newly done records into an `on_change_merged` trigger.
- ADR-0041 places review and defect-fix tickets below their ticket. A replanned ticket's open descendants can therefore include review children as well as work sub-tickets.

This ADR takes the candidate `beads-orch-jrnu`.

Goals:
- one full merge gate into the base branch per replan into 2 or more sub-tickets, carried by the replanned ticket;
- the existing change-integration rules (ADR-0019, ADR-0038) for every ticket below it;
- today's direct path wherever the mini change does not apply.

Non-goals: rebasing sub-tickets that already started; a pipeline run (or `release` step) after a mini change; mini changes for tickets split by hand outside a replan; replans inside a planned change or a bug batch (their sub-tickets already belong to the change); any change to the WIP limit or the merge queue (`beads-orch-7zwk`).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/replanned-mini-change`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/replanned-mini-change). The ADDED requirements have the reserved ids REQ-521 to REQ-523, each with class `spec` in the Requirement index of the security requirements.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-521 | A replan into several sub-tickets opens a mini change | change-integration | ADDED |
| REQ-522 | A mini change's tickets build on its integration branch | change-integration | ADDED |
| REQ-523 | A mini change merges into the base branch once | change-integration | ADDED |

The new risk is R-204 (see "Consequences and risks"). The security-architecture ticket of this change indexes REQ-521 to REQ-523, adds R-204 to the risk register and writes the threat-model section `## replanned-mini-change surfaces (ADR-0105)`.

## Decision

### Decision 1: A `replan` plan record, opened after a completed replan (REQ-521)

*Amendment 2026-11-05:* amended by [ADR-0117](0117-work-limits.md) Decision 5: an open mini change takes a change slot at once, also over `max_changes`, and in a repo with a pipeline the log line reads `<tid>: sub-tickets build on <branch> (mini change, change slot <n> of <max>)`.

At the end of a completed replan (`status: done`, after `_replan_depends_on`), orch calls `gitops.open_replan_change(db, i, s)`. It opens a record only when all of these hold:

- `integration_branches(db)` is true;
- `change_of(db, tid, s, held=True)` is `None`, and no open record has `tid` as its epic, except an earlier `replan` record of `tid` itself;
- the ticket has at least 2 open descendants whose role is of kind `work` or `replan`. Review children, questions and other kinds do not count. Descendants created before this replan do count;
- none of those descendants has started, meaning none has a ticket state with a `branch`.

When they hold, orch writes `s["specs"]["<db>:replan/<tid>"]` (Decision 2 has the record format) and logs `<tid>: sub-tickets build on <branch> (mini change)`. When a condition fails, it writes nothing and logs `<tid>: sub-tickets merge into <base> one by one: <reason>`. The reason is one of `no integration branches`, `one sub-ticket` or `<id> already started`. A ticket that is in a change gives no log line, because nothing changes for it.

A second replan of the same ticket (`max_replans` > 1) finds the open record and adds the new descendants to `tickets`. The record is never duplicated. The check reads one `bd list` of the repo (`open_issues`) and the state. It runs no `bd show` per sub-ticket.

Rejected:
- **Opening the record before the replanner runs.** The number of sub-tickets is known only after the run.
- **Moving the sub-tickets below a new epic, as bug batches do.** The replanned ticket is already their parent and has the integrating run. A second epic would duplicate it.
- **A record for a single sub-ticket.** The candidate allows the direct path there, and a mini change of one ticket would add a branch without saving a gate.

### Decision 2: Record format, branch name and membership (REQ-522)

**Record format.** The plan-record key is `<db>:replan/<tid>`, and its value is:

```python
{
    "format": "replan",
    "epic": "<tid>",                 # the replanned ticket; not a member
    "tickets": {"<tid>.1": [], ...}, # open work/replan descendants read from `bd list`
    "integration": True,
    "branch_prefix": "<prefix>",     # what branch_name would use for <tid>
}
```

`branch_prefix` is the prefix `gitops.branch_name` would use for the replanned ticket: its `branch:` label, or else `[general.branch_prefixes]` of its type. `open_replan_change` stores it when it opens the record, so `gitops.integration_branch(k, rec)` needs no `bd show`. A second replan leaves `branch_prefix` unchanged.

**Branch name.** `gitops.integration_branch(k: str, rec: dict | None = None) -> str` returns `f"{rec['branch_prefix']}/replan-{tid}"` for a `replan/<tid>` key. The `replan-` part keeps the name apart from the ticket's own branch `<prefix>/<tid>-<slug>`. Other keys keep today's names, and today's callers may keep passing only `k`. `util.replan_of(key: str) -> str | None` returns `<tid>` for such a key and `None` for any other. `util.change_name_of` returns `replan-<tid>` for such a key.

**Membership.** Membership follows the existing spec wording: "a ticket belongs to a change when the change's plan record lists it or when it lies below the change's epic". `change_of` tests descent, `tid.startswith(epic + ".")`, instead of `root_of(tid) == epic`. Today every record's epic is a top-level id, so both tests give the same answer. For a `replan` record whose ticket is itself a dotted id they differ, and descent is the rule the spec states. Reviews, defect fixes and a later replan's sub-tickets below a member are members too, as in a planned change.

**The replanned ticket.** It is the record's epic, not a member, so its work run waits for its open sub-tickets as it does today. When it starts, `ticket_worktree` first calls `ensure_integration` and `sync_integration`, then creates the ticket's branch from the record's integration branch. While the record is blocked or in conflict, the ticket is held like a member. For everything else (base checks, review, `$BASE`, merge target) it uses the base branch, so its review and approval see the whole mini change against the base branch.

Rejected:
- **`<fix prefix>/replan-<tid>` for every ticket.** A replanned feature would get a `fix/` branch.
- **Reading the prefix with `bd show` when the branch name is needed.** That is a Beads call on every `change_of` path, and the name could change if a label changed after the record opened.
- **Making the replanned ticket a member.** Its merge would go into the integration branch and close it, and the mini change would need a second merge unit.

### Decision 3: The replanned ticket's merge is the mini change's only merge (REQ-523)

The replanned ticket merges into the base branch as an ordinary ticket. `change_of` does not find it, so `do_merge` uses scope `full`, the repo's approval rule and the unchanged review rules. Its branch contains the integration branch, so the one merge commit brings every sub-ticket's work and the replanned ticket's own commit into the base branch.

After that merge (`_after_merge` succeeded), orch deletes the integration branch with `git branch -D`, as after a change merge, and sets the record `done`. A record whose epic was closed without a merge (by hand, or by a close in `bd`) is set `done` at the next pass with the log line `<key>: <tid> closed without a merge; <branch> kept`. The branch is kept, so no merged work is lost.

`specs.sync_specs` skips format `replan`. The record is finished by the ticket's merge, never by `_change_merge`, and gets no archive ticket. Every reader that opens a change folder (`record_plan`, `delta`, `prompt_section`, `format_on_base`) skips it as it skips `bugs`: `specs.is_bug_batch` becomes `specs.has_no_folder(ref, rec=None) -> bool`, true for format `bugs` or `replan` or their key forms.

A done `replan` record is a ticket merge, not a change merge. `pipeline._start_condition` and `candidates.due` leave out keys of format `replan`, so no pipeline run, `release` step or `on_change_merged` ranking starts for it. None starts for today's direct sub-ticket merges either.

Rejected:
- **Letting `_change_merge` make the replanned ticket an epic merge unit, without its final run.** That drops step 6 of `replanner.md` (integrate and check the acceptance criteria) and needs a prompt change.
- **Starting the pipeline after a mini change, as after a bug batch.** That adds release and restart runs the direct path does not have, and the candidate asks only for fewer full gates.

*Amendment 2026-11-06:* amended by [ADR-0137](0137-merge-service-changes.md) Decision 4: the replanned ticket's merge into the base gets the merge kind `mini-change`, and the mini change is finished (record `done`, integration branch deleted with `git branch -D`) by the `mini-change` after-effect of the merge service, no longer after `_after_merge` by `gitops._finish_replan`, which is removed. No other ticket merge looks up a `replan` record.

### Decision 4: No new setting (prompts changed only by the beads-orch-un39 amendment)

The mini change uses the existing per-repo `integration_branches` and `integration_test_command`. No `orch.toml` key, `Feature` registration or hook event is added. The first line of `replanner.md` is unchanged, and step 6 already describes the replanned ticket's final run, which now also carries the mini change. The original decision made no prompt change; the amendment below later changes the body of `replanner.md` and `reviewer.md` for the bounded `## Replanned scope` section.

Rejected: **a new opt-in key `replan_integration`.** Repos that set `integration_branches = true` chose integration branches for their multi-ticket work. A second switch for the same rule adds a config path to test, and no user asked for it.

### Amendment (beads-orch-un39): the replanned scope reaches the integrating run and its review

The integrating run's prompt and its review got only the replanned ticket's own description, so a refinement the split chose on purpose (a narrowed scope, a guard) read as a gap and the review sent it back. When the ticket's state has `replans`, `agents.ticket_context_parts(..., replanned=True)` adds a `## Replanned scope` section: id, title and `Goal:` line (at most 300 characters) of at most 8 closed direct work or replan sub-tickets, as data. `reviewer.md` tells the reviewer to judge against it and not reopen the sub-tickets' decisions; `replanner.md` tells the replanner to put each narrowing into the carrying sub-ticket's goal. Rejected: the replanner rewriting the parent's description, because orch must not trust agent edits to the ticket text for scope.

## Invariants

- **No push.** Unchanged. In a repo with `[repos.<db>.review_requests]`, orch pushes the replanned ticket's branch when it waits for approval, as for any ticket (ADR-0090). The integration branch is never pushed. No tag is created or moved.
- **Branch moves only through `merge_into`.** `ensure_integration` creates the integration branch from the base branch. After that it moves only by members' merges and base syncs, as a change's branch does. The base branch moves only by the replanned ticket's merge through `merge_into`, after the full merge gate and the approval rules. `git merge` runs only in checkouts orch owns (ADR-0019).
- **Hooks never stop the loop.** Unchanged; no event is added.
- **Untrusted text.** The record holds only ids that orch read from `bd list` below the replanned ticket, plus `branch_prefix`, which comes from the ticket's `branch:` label or the configured `[general.branch_prefixes]`, as for every ticket branch today. No other ticket or agent text becomes a branch name: the name is built from the ticket id and the configured prefix and checked with `git check-ref-format` by `ensure_integration`.
- **No runtime dependency** (ADR-0004).

## Consequences and risks

- **New (contract changes):**
  - the plan-record format `replan` with the key `<db>:replan/<ticket>` and the record field `branch_prefix`;
  - the integration branch name `<prefix>/replan-<ticket>`.

  No new `orch.toml` key, CLI command, hook event, result-file field or dependency. The amendment (beads-orch-un39) changes the bodies of `replanner.md` and `reviewer.md` (first lines unchanged) for the bounded `## Replanned scope` section. The change's fragment is `changed` (task 4.2).
- **Not breaking.** A repo without `integration_branches` behaves as today. State without `replan` records reads as today.
- **Migration: none.** No affected workspace needs to act. A ticket replanned before the upgrade whose sub-tickets already started keeps the direct path (Decision 1). A ticket replanned before the upgrade whose sub-tickets have not started gets no record either, because a record opens only at the end of a replan run, so it keeps the direct path too.
- **R-204: a long-lived mini change conflicts with the base branch.** Sub-tickets that used to merge into `develop` one by one now wait on one branch, and other merges can conflict with it. Mitigation: the existing base sync before each worktree and merge, and the conflict hold with `needs-human` or a resolution ticket (ADR-0038) on the replanned ticket.
- **The saving may not appear.** `integration_test_command` runs for each sub-ticket, and a base sync can force more work. The Workflow follow-up measures the first three mini changes against the direct path.
- **A larger review for the replanned ticket.** Its review and approval see the whole mini change against the base branch. That is intended: one approval for one merge.
- **A replanned ticket closed by hand keeps its branch.** The branch stays until a human deletes it, and the log line names it.

## Implementation guidance

The tasks of `openspec/changes/replanned-mini-change/tasks.md` cut the work. No new module. `docs/architecture.md` gets `open_replan_change`, `replan_of` and `has_no_folder` in the module map (task 4.2).

| Area | Module and functions | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; `docs/security/threat-model.md`, `security-requirements.md`, `risk-register.md` (R-204) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Opening | `gitops.open_replan_change(db: str, i: dict, s: dict) -> str \| None` (the record key or `None`); call in `kinds._process_meta` after `_replan_depends_on`; `util.replan_of(key: str) -> str \| None`; `util.change_name_of` | 1, 2 | `tests/unit/test_replan_mini_change.py` (`test_req521_…`) |
| Branch, membership, start | `gitops.integration_branch(k: str, rec: dict \| None = None) -> str`; `change_of` by descent; `ticket_worktree` for the replanned ticket | 2 | `tests/unit/test_change_of.py`, `tests/unit/test_replan_mini_change.py`, `tests/integration/test_req_change_integration_names.py` (`test_req522_…`) |
| Finish | `gitops` after `_after_merge`: `git branch -D`, `done`; closed-without-merge pass; `specs.has_no_folder(ref, rec=None) -> bool` replaces `is_bug_batch`; `sync_specs` skip; `pipeline._start_condition`, `candidates.due` skip | 3 | `tests/unit/test_specs.py`, `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_candidates_due.py`, `tests/integration/test_change_merge.py` (`test_req523_…`) |
| Flow | one loop test from a replan into two sub-tickets to one merge commit into the base branch | 1–3 | `tests/e2e/test_replan_mini_change.py` |

Error paths:
- When a condition of Decision 1 fails, orch writes no record and logs the reason. The replan itself still counts as done.
- When `ensure_integration` refuses the branch name (`git check-ref-format`) or cannot create the branch, the record is held as a change's record is today, and the replanned ticket and its members wait. Nothing falls back to the base branch silently.
- When `git branch -D` fails after the merge, orch logs it and still sets the record `done`, because the merge has already happened.
- A record whose `branch_prefix` is missing (hand-edited state) uses `[general.branch_prefixes]` of `fix`, the prefix of the e2e flow, and logs the fallback.

The tickets for Decisions 2 and 3 change git operations (branch creation, start point, deletion) and are `security-sensitive`.
