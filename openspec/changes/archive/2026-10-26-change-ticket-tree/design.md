# Design

## Context

- **Hierarchy in orch is the dotted id** (ADR-0012, ADR-0033):
  - `config.root_of(tid)` is the part before the first dot;
  - `beads.open_descendants(tid, issues)` is every open issue whose id starts with `tid + "."`;
  - `beads.related(a, b)` is "equal, or one is a dotted ancestor of the other".

  The `parent` field is read only for `orch metrics` grouping (ADR-0039). Beads assigns the dotted id when a ticket is created with `--parent`. `bd update --parent` re-parents a ticket but keeps its id, so orch's checks do not see it.
- **What "has open children" means today:**
  - `loop.dispatchable` does not dispatch a non-epic ticket that has an open descendant (log `held by open sub-tickets`);
  - `gitops.do_merge` does not merge it (`Open sub-tickets: …`, kind `children`);
  - `specs.sync_specs` waits while the record's epic has an open descendant other than its archive ticket (`_late_children`);
  - `bd close` refuses a parent with open children, in bd 1.3.1 and in the fake `bd` alike.
- **Where orch creates tickets for a change and for a ticket:**
  - pipeline `propose`: `_create_proposal` creates `Propose <batch>` with no parent;
  - `plan`: `plan_change` creates `Plan: …` with no parent; a delta `Replan: …` goes under the record's epic when that epic is open;
  - the planner agent creates its own epic when `$EPIC` is empty (`planner.md` "Where tickets go"; `$EPIC = root_of(plan ticket)`);
  - after the plan, `label_change` labels the accepted ids and links each created epic `related` to the plan ticket, and `record_plan` sets `rec["epic"]` to the most common `root_of` of the recorded tickets;
  - `sync_specs` creates the archive ticket under `rec["epic"]`;
  - `process_work` creates the review under `root_of(tid)`, and the tester's `Fix defect found by <tid>` under `root_of(tid)` plus `bd dep add <tid> <fix>`;
  - `_plan_mitigations` creates `Plan security measures from <tid>` under `root_of(tid)`, with `bd dep add <pid> <tid>`, so that ticket waits for the reviewed ticket;
  - questions (`cmd_ask`) go under `root_of(blocks)` and block the asking ticket.
- **Label inheritance.** bd 1.3.1 `create --parent` copies the parent's labels unless `--no-inherit-labels` is given. The live reviews `9fth.6`–`.11` carry the inherited `change:docs-only-gate`. The fake `bd` (Python and Go) copies nothing and ignores unknown flags.
- **Replans are in place.** A replan does not create a new ticket. It changes the ticket's role, and the replanner creates sub-tickets `<tid>.<n>` (`replanner.md`: `--parent $TICKET`). Those already form a tree below the ticket. `_label_replan` gives them the change label, and the open-sub-ticket hold makes the ticket wait for them.
- **Depth.** The deepest id in this repo's database on 2026-10-25 has two dots (`beads-orch-782.23.4`, 2054 tickets). This change can create a review at depth 3 below the change ticket: change → ticket → replan sub-ticket → review. Whether bd 1.3.1 limits the depth was not checked. Running a real `bd` against a scratch database needs the human's consent (AGENTS.md must-do 6). Decision 5 therefore handles any refused parent.

## Goals / Non-Goals

**Goals:**
- From the change ticket, `bd show` and the dotted ids reach the proposal, the plan, every planned ticket, their reviews and the archive ticket. The candidates appear as `related` links.
- From any ticket, its reviews and its defect fix are its children.
- No orch-created child gets labels that orch did not name.
- Dispatch, merge, close and change completion behave as today for every ticket whose children are all closed.
- In-flight changes and records from earlier versions keep working unchanged.

**Non-Goals:**
- Moving question, measure-plan, decision, hold, human-task or ranking tickets into the tree (proposal, Out of scope).
- Re-parenting or migrating existing tickets.
- Showing the tree in `orch status`.

## Decisions

### 1. The pipeline creates one change ticket per batch, before the proposal

In `_create_proposal`, after the batch's target, candidates and proposal text are known and before the proposal ticket is created, orch creates the change ticket once per run:
- `bd create "Change <batch>" -t epic -p 2 -l change:<batch>`, with no parent;
- the description names the pipeline run, the folder and the candidate ids as text. It contains no line starting with `Spec:` or `TEST:`, so `spec_ref` and `test_cmd` never read it;
- the id goes to the new pipeline entry field `change_ticket` before anything else is created, so a resume after a failed proposal create reuses it;
- then `bd dep add <candidate> <change ticket> --type related` for each kept candidate. A refused link is logged as `pipeline <db>: link <candidate> → <change ticket> failed` and does not fail the step.

The proposal ticket is then created below the change ticket (Decision 3). `e["proposal"]` gets `change_ticket`, `_note_proposed` copies it into the `proposed` entry, and a new run resets `change_ticket` with `batch` and `proposal`. A failing change-ticket create is a step failure (`change ticket not created: <type>`), which holds the run like a failing proposal create.

The state loader keeps `change_ticket` only as a string that passes `gitops._ID_OK` and does not start with `-`, and otherwise loads it as `None`. A `None` at the plan step means `plan_change` creates the change ticket itself (Decision 2).

*Rejected:*
- (a) Creating the change ticket when the ranking is stored. Batches change between rankings, and most batches are never proposed.
- (b) Using the proposal ticket as the root. It is closed when it merges, before the plan, and `bd` refuses to close a parent with open children.
- (c) Using a candidate as the root. A batch can have several candidates, `close-candidates` closes them, and a candidate is not created by orch.

### 2. A plan of a folder always has an open change ticket; free-text plans are unchanged

`plan_change(s, db, folder, intro, change_ticket=None)` decides the change ticket:
- **First plan** (no record with a `commit`), or a folder whose record's epic is closed (a finished folder planned again): use the given `change_ticket` if `bd show` reports it open. Otherwise create a new one as in Decision 1, without a run or candidates, with the folder's last path component as the name. Store it as `entry["change_ticket"]` and `entry["epic"]` in the folder's record, and create the `Plan:`/`Replan:` ticket below it.
- **Record with an open epic**: as today, the `Replan:` ticket goes below `rec["epic"]`. A record from an earlier version, which has no `change_ticket`, keeps its inferred epic and gets no change ticket (Decision 8).

`_plan` passes `e["change_ticket"]`. A `PlanError` (folder not on base, already an open plan, unchanged folder) is raised before any ticket is created, so no change ticket is created for a refused plan.

`orch plan "<text>"` (no folder) stays as it is: a top-level `Plan:` ticket, and the planner creates its own epic.

*Rejected:* making the free-text plan ticket the parent of what it plans, as the candidate suggests. The plan ticket closes with `Planned: …` when its run succeeds, and `bd close` refuses a parent with open children. Making it an epic instead would stop it from being dispatched: `bd ready` in the fake leaves out epics, and the loop treats epics as change roots.

### 3. Every orch-created child gets only orch's labels, and a refused parent falls back

`beads.bd_create(..., inherit_labels=True)` adds `--no-inherit-labels` when it is `False`. A new helper `beads.create_child(db, title, desc, lbls, prio, parent, itype, fallback_parent)`:
1. runs `bd_create(..., parent, inherit_labels=False)`;
2. if that raises the `bd` failure (`RuntimeError`, `OSError`, `subprocess.SubprocessError`), it logs `<parent>: child "<title, cut>" not created below <parent>: <error, one line, cut>`. It then creates the ticket as today, with `fallback_parent` (or no parent) and `inherit_labels=True`, which is today's call unchanged. Last, it runs `dep_add(db, new, parent, "related")`, logging a refusal;
3. returns `(id, below)`, where `below` is whether step 1 succeeded.

A failure of the fallback create raises, as today's create does.

Callers in this change: the proposal and plan tickets (parent: the change ticket, fallback: none), the review and the defect fix (parent: the ticket, fallback: `root_of(tid)`). The archive ticket keeps its call and gets `inherit_labels=False`, because its labels are already explicit. The change ticket has no parent.

Labels: the proposal keeps `role:<propose_role>, branch:docs`. The plan ticket keeps `role:<plan role>, spec, spec:<fmt>[, spec-delta]`, and `label_change` adds the change label afterwards, as today. A review gets `role:<review role>, review` plus the reviewed ticket's `change:` label when it has one, which it inherits today from the root epic. The defect fix gets `role:impl-complex` plus the tester ticket's `change:` label when it has one.

*Rejected:*
- (a) Relying on inheritance. A review below `x.3` would inherit `role:impl-simple`, `security-sensitive` and `branch:docs`, and `role_of` might read the work role. Later, a ticket that holds `needs-human` or `ready-to-merge` would hand those labels to new children.
- (b) Passing `--no-inherit-labels` on every orch create. That would change today's labels of question and decision tickets, which are out of scope.

### 4. The planner plans below the change ticket; plans outside the tree are sent back

The plan ticket `C.n` gives the planner `$EPIC = root_of(C.n) = C`. `planner.md` "Where tickets go" changes its first bullet to:

```text
- Create every ticket with `--parent $EPIC`; for a spec folder, orch sends back a plan with tickets outside `$EPIC`. If `$EPIC` is empty, first create an epic (`-t epic`) and use it as the parent.
```

The first line of `planner.md` is unchanged. The fake planner already uses `tid.split(".")[0]` as its parent for a dotted plan ticket.

After a plan of a folder whose record has `change_ticket` `C`, `specs.outside_tree(acc, C)` lists the accepted created ids that are neither `C` nor start with `C + "."`. The id is the one Beads assigned (`_rejection` checks that `bd show` resolves to it). A non-empty list is a gap: `Gap` gets an `outside` field, and `_spec_gap` adds:

```text
These tickets are not below the change ticket <C>: <ids>. Create every ticket with --parent <C>, and close the ones outside with bd close.
```

This sends the plan back and counts an attempt, and `max_attempts` ends in `needs-human` as for every gap. A closed ticket is no longer accepted (`_rejection`), so after the planner closes its outside tickets, the next attempt passes. `record_plan` sets `rec["epic"] = rec["change_ticket"]` for such a record and skips the most-common-root inference. `label_change` still links created epics (sub-epics below `C`) `related` to the plan ticket (REQ-38/40 unchanged).

*Rejected:*
- (a) Re-parenting outside tickets with `bd update --parent`. The id stays, and every hierarchy rule of orch reads the id.
- (b) Accepting outside tickets with a `related` link, as the candidate's open point suggests as a fallback. A planner's own top-level epic would then never be closed (`_finish` closes only `rec["epic"]`), and `_late_children` would miss tickets added under it. The `related` link stays for what it covers today: records without a change ticket, and free-text plans.

### 5. Reviews and defect fixes are children of their ticket

In `process_work`:
- the review is created by `create_child(..., parent=tid, fallback_parent=root_of(tid))`, and its description stays `Review of <tid> on branch …`. `s["reviews"]` stays the source of truth for which ticket a review belongs to, because a fallback review is not below it;
- the defect fix is created the same way. Only when it was created below `tid` (`below` false means the fallback) does orch skip `dep_add(db, tid, fix)`. bd 1.3.1 refuses a `blocks` edge from a parent to its descendant (ADR-0012 Context), and the open-sub-ticket hold already keeps `tid` from dispatch until the fix is closed. In the fallback, orch adds the dependency as today.

Round numbering is not stored in the id. The review rounds of `x.3` become `x.3.1`, `x.3.2`, … in creation order, mixed with any replan sub-tickets (`x.3.3`). Titles are unchanged.

*Rejected:*
- (a) Only a `related` link from the review to the ticket. No tree, and `bd show <ticket>` would list reviews among unrelated links.
- (b) Moving the security-measure plan ticket below the ticket. It waits for the ticket (`dep_add(pid, tid)`), and the ticket cannot close while that open child exists, so neither would finish.

### 6. Questions and other tickets keep their place

A question blocks its ticket (`dep_add(blocks, q)`). As a child, that edge would run from the parent to its descendant, which bd 1.3.1 refuses (ADR-0012 Context). A decision ticket documents a general answer and belongs to the change, not to the asking ticket. Pipeline hold tickets and `human:` tasks exist outside any change, and below the change ticket they would hold `_late_children`. The ranking covers many batches. All of them keep today's creates.

### 7. What a child under a ticket changes, place by place

| Place | Reads | With review and fix children |
|---|---|---|
| `loop.dispatchable` | open descendants of a non-epic | an open review exists only while the ticket has `awaiting-review` (already held); an open fix holds the tester ticket, as the `blocks` edge did |
| `gitops.do_merge` | open descendants | the review is closed (`Approved`) before `_merge_with_marker`; `orch approve` needs `ready-to-merge`, which only an approved review gives |
| `bd close <ticket>` | open children | the merge close follows a closed review; a review superseded by a base conflict is closed first; `integration-conflicts` closes the open review before its ticket (ADR-0038); a human closing a ticket with an open review must close the review first, and the log line names it |
| `specs._late_children` | open descendants of the epic | reviews were already below the root epic, so no change |
| `config.root_of` | first id part | `root_of(review)` is the ticket's root as today; for a top-level ticket it is now that ticket, so `orch metrics` and `flow.trees` group its reviews with it |
| `gitops.change_of` | `root_of(tid) == rec["epic"]` | the change ticket is the epic, so every ticket below it belongs to the change, as below a planner epic today; the proposal is merged and closed before the record exists |
| `beads.is_epic` | issue type | reviews and fixes are tasks and bugs |
| `specs.accepted_issues`, `_label_replan`, `_replan_depends_on` | created ids, descendants | reviews are never in `created`; a replan's `depends_on` already rejects descendants |
| `agents._change_tickets_section`, shared-failure candidates | `related(tid, x)` | the reviews of a ticket count as its relatives and are left out, which is right |
| `bd ready` | — | in bd 1.3.1 an open parent does not hide its children (ADR-0012 Context) |
| dispatch order (`flow.trees`, ADR-0021) | `root:<root_of>` | a review of a top-level ticket now shares that ticket's tree; reviews of a change already share the change's tree |

### 8. No migration

- A record without `change_ticket` keeps its inferred epic, its `related` links and no tree check, even when it is planned again with an open epic.
- A pipeline entry without `change_ticket` (a run in progress at the upgrade) gets its change ticket from `plan_change` at the plan step. Its proposal stays top-level.
- Reviews and fixes already created stay where they are, and new ones of an in-flight ticket go below it.
- Open tickets are never re-parented or relabelled.

*Rejected:* re-parenting in-flight changes. Ids do not change, so orch would still treat them by their old roots.

## Invariants touched

- **No push, `merge_into` only, hooks never stop the loop:** not touched. No new hook event.
- **Agent output is untrusted:**
  - The tree check reads the accepted created ids, which are already cleaned by `clean_ids` and resolved by `bd show`, and compares them as strings. No id from agent output becomes an argument, other than the existing `bd show` of a cleaned id.
  - The change ticket's id comes from `bd create`'s output.
  - Candidate ids pass `_ID_OK` (`change_candidates`) before they reach `bd dep add`.
  - Candidate text never reaches the change ticket's arguments except as description text.
- **Holds:** the ADR-0012 open-sub-ticket rule is unchanged. More tickets now have children, and Decision 7 lists why each hold stays correct.
- **Compatibility:** two optional state fields, and `planner.md` changed (contract: ADR plus `changed` fragment). `orch.toml`, result files and the journal are unchanged. Not BREAKING.

## Risks / Trade-offs

- **An abandoned run leaves an open change ticket.** If a run is skipped past `propose`/`plan`, or its proposal never merges, the change ticket stays open with no open child. It is an epic without a role, so it is never dispatched. The human closes it, and the Workflow follow-up checks for such tickets after the release.
- **Depth.** A review below a replan sub-ticket of a planned ticket is at depth 3. If Beads refuses it, the fallback keeps today's placement plus a `related` link, and logs it (Decision 3).
- **Stricter plan acceptance.** A planner that ignores `$EPIC` now loses an attempt. The prompt names the rule, and the finding says what to do. A planner that already complies is unaffected.
- **A human closing a reviewed ticket by hand** while its review is open is refused by `bd`. Today the close would succeed. The review must be closed first.
- **The fakes do not inherit labels or refuse depth.** Unit tests pin the `--no-inherit-labels` argument, and `FAKE_BD_FAIL` on `--parent <id>` simulates a refused parent.
