# ADR-0041: One ticket tree per change and per ticket

Status: Accepted · Date: 2026-10-25 · Builds on ADR-0012 (plan integrity: dotted-id hierarchy, open-sub-ticket hold, `created` acceptance), ADR-0026 (change pipeline: `propose`/`plan` steps, pipeline entry), ADR-0033 (shared merge-gate failure, replan `depends_on`), ADR-0038 (integration conflicts close the open review before its ticket), ADR-0039 (`parent` read only for metrics grouping) · Amends ADR-0026 (`propose` creates the change ticket first and the proposal goes below it; `plan` plans below the change ticket)

## Context

This change takes the candidate `beads-orch-r2dn` ("Make each change and each ticket one ticket tree: change steps under the change ticket, reviews and replans under their ticket"), both of its points: the change tree and the ticket tree (`openspec/changes/change-ticket-tree/proposal.md`). It adds no claim of saving time, process starts or tests.

**The problem, with examples:**

- **The tickets of one change do not form one tree.** Change `docs-only-gate` (2026-10-22) is spread over separate tickets:
  - candidate `beads-orch-cjnm` (label `batch:docs-only-gate`, no parent);
  - ranking `beads-orch-jcy4` (linked only through that label);
  - proposal `beads-orch-mxs7` (no parent, no link to the candidate, the plan or the epic);
  - plan `beads-orch-ib22` (no parent, only a `related` link to the epic);
  - the planner's own epic `beads-orch-9fth` with children `.1`–`.12`.

  Only the epic's description text names the candidate. Starting from the candidate or the proposal, the work can be found only by someone who knows the change name. orch infers the change record's epic as the most common root of the recorded tickets (`specs.record_plan`) and links each created epic to the plan ticket as `related` (`specs.label_change`).
- **A ticket's reviews are not below the ticket.** `kinds.process_work` creates each review ticket with `parent = root_of(tid)`: the root epic of the reviewed ticket, or no parent for a top-level ticket. The link to the reviewed ticket exists only in the description (`Review of <id> on branch …`) and in orch's state (`s["reviews"]`). Example: `beads-orch-grhq` has two reviews, `beads-orch-tnpv` (round 1, changes requested) and `beads-orch-0vpe` (round 2); in Beads neither has a parent or a link to `grhq`. Of the **891** review tickets in this repo's database on 2026-10-25, **76** are top-level; the other 815 sit under a root epic, and none sits under the ticket it reviews. The tester's defect-fix ticket is placed the same way.
- **Children inherit their parent's labels.** `bd create --parent` in bd 1.3.1 copies the parent's labels unless `--no-inherit-labels` is given. The reviews `beads-orch-9fth.6`–`.11` and the question `9fth.9` carry `change:docs-only-gate`, which they got from the epic, not from orch. Under a work ticket a review would also inherit that ticket's `role:` label; `beads.role_of` reads the first role label, so the review could be dispatched as work.

**The code today** (develop at 8791a3a):

- **Hierarchy in orch is the dotted id** (ADR-0012, ADR-0033): `config.root_of(tid)` is the part before the first dot; `beads.open_descendants(tid, issues)` is every open issue whose id starts with `tid + "."`; `beads.related(a, b)` is "equal, or one is a dotted ancestor of the other". The `parent` field is read only for `orch metrics` grouping (ADR-0039). Beads assigns the dotted id when a ticket is created with `--parent`. `bd update --parent` re-parents a ticket but keeps its id, so orch's checks do not see it.
- **Holds by open children:** `loop.dispatchable` does not dispatch a non-epic ticket with an open descendant (log `held by open sub-tickets`); `gitops.do_merge` does not merge it (`Open sub-tickets: …`, kind `children`); `specs.sync_specs` waits while the record's epic has an open descendant other than its archive ticket (`_late_children`); `bd close` refuses a parent with open children, in bd 1.3.1 and in the fake `bd` alike.
- **Create sites for a change and for a ticket:**
  - pipeline `propose`: `pipeline._create_proposal` creates `Propose <batch>` with no parent;
  - `plan`: `specs.plan_change` creates `Plan: …` with no parent; a delta `Replan: …` goes under the record's epic when that epic is open;
  - the planner agent creates its own epic when `$EPIC` is empty (`planner.md` "Where tickets go"; `$EPIC = root_of(plan ticket)`);
  - after the plan, `label_change` labels the accepted ids and links each created epic `related` to the plan ticket, and `record_plan` sets `rec["epic"]` to the most common `root_of` of the recorded tickets;
  - `sync_specs` creates the archive ticket under `rec["epic"]`;
  - `process_work` creates the review under `root_of(tid)`, and the tester's `Fix defect found by <tid>` under `root_of(tid)` plus `bd dep add <tid> <fix>`;
  - `_plan_mitigations` creates `Plan security measures from <tid>` under `root_of(tid)` with `bd dep add <pid> <tid>`, so it waits for the reviewed ticket;
  - questions (`cmd_ask`) go under `root_of(blocks)` and block the asking ticket.
- **Label inheritance:** bd 1.3.1 as above. The fake `bd` (Python and Go) copies nothing and ignores unknown flags.
- **Replans are in place.** A replan creates no new ticket; it changes the ticket's role, and the replanner creates sub-tickets `<tid>.<n>` (`replanner.md`: `--parent $TICKET`). Those already form a tree below the ticket. `_label_replan` gives them the change label, and the open-sub-ticket hold makes the ticket wait for them.
- **Depth.** The deepest id in this repo's database on 2026-10-25 has two dots (`beads-orch-782.23.4`, 2054 tickets). This change can create a review at depth 3 below the change ticket: change → ticket → replan sub-ticket → review. Whether bd 1.3.1 limits the depth was not checked: running a real `bd` against a scratch database needs the human's consent (AGENTS.md must-do 6). Decision 3 therefore handles any refused parent.

This ADR records Decisions 1–8 of `openspec/changes/change-ticket-tree/design.md`, their rejected alternatives, the invariants and the risks.

### Requirement numbers

The next free number in `docs/` was REQ-243 (highest: REQ-242, ADR-0040). In spec order of `specs/ticket-tree/spec.md`:

| REQ | Requirement | Decisions |
|---|---|---|
| **REQ-243** | The pipeline opens one change ticket per batch | 1 |
| **REQ-244** | A plan of a spec folder runs below an open change ticket | 2 |
| **REQ-245** | A change's plan stays below its change ticket | 4 |
| **REQ-246** | Reviews and defect fixes are children of their ticket | 5 |
| **REQ-247** | A refused parent falls back to today's placement | 3 |
| **REQ-248** | Children that orch creates carry only orch's labels | 3, 5 |
| **REQ-249** | Closed children never hold their ticket | 7 |
| **REQ-250** | Earlier changes keep their shape | 2, 8 |
| ADR-0026 "Proposing the next batch" (modified) | `propose` creates the change ticket and the proposal below it; `plan` plans below it | 1, 2 |

None of these numbers was taken on develop at 8791a3a (only `openspec/changes/change-ticket-tree/tasks.md` reserves them). The tests use the names `test_req<n>_…`.

**Contract changes:**

- Two optional state fields (Decision 1): `change_ticket` in the pipeline entry, copied into `e["proposal"]` and into each `proposed` entry; and `change_ticket` in a folder's record in `s["specs"]`. Older versions ignore both.
- The planner contract: `planner.md` "Where tickets go" changes its first bullet, and a plan of a folder with a change ticket is sent back when it creates tickets outside the change ticket, counting an attempt (Decision 4). The first line of `planner.md` is unchanged.
- No new `orch.toml` key, result-file field, journal field, hook event, kind, label, prompt placeholder, CLI command or dependency. `tests/fakes/` is unchanged.
- Not BREAKING for `orch.toml` or result files. Fragments: `changelog.d/+change-ticket-tree.added.md` (the ticket tree) and `changelog.d/+change-ticket-tree.changed.md` (the planner contract, the placement of reviews and fixes, `--no-inherit-labels`).

## Decision

### 1. The pipeline creates one change ticket per batch, before the proposal (REQ-243)

In `_create_proposal`, after the batch's target, candidates and proposal text are known and before the proposal ticket is created, orch creates the change ticket once per run:

- `bd create "Change <batch>" -t epic -p 2 -l change:<batch>`, with no parent;
- the description names the pipeline run, the folder and the candidate ids as text. It contains no line starting with `Spec:` or `TEST:`, so `spec_ref` and `test_cmd` never read it;
- the id goes to the new pipeline entry field `change_ticket` before anything else is created, so a resume after a failed proposal create reuses it;
- then `bd dep add <candidate> <change ticket> --type related` for each kept candidate. A refused link is logged as `pipeline <db>: link <candidate> → <change ticket> failed` and does not fail the step.

The proposal ticket is then created below the change ticket (Decision 3). `e["proposal"]` gets `change_ticket`, `_note_proposed` copies it into the `proposed` entry, and a new run resets `change_ticket` together with `batch` and `proposal`. A failing change-ticket create is a step failure (`change ticket not created: <type>`), which holds the run like a failing proposal create.

The state loader keeps `change_ticket` (in the entry, in `proposal` and in each `proposed` entry) only as a string that fullmatches `gitops._ID_OK` and does not start with `-` (the existing `_id_or_none`), and otherwise loads it as `None`. A `None` at the plan step means `plan_change` creates the change ticket itself (Decision 2).

*Rejected:*

- (a) Creating the change ticket when the ranking is stored. Batches change between rankings, and most batches are never proposed.
- (b) Using the proposal ticket as the root. It is closed when it merges, before the plan, and `bd` refuses to close a parent with open children.
- (c) Using a candidate as the root. A batch can have several candidates, `close-candidates` closes them, and a candidate is not created by orch.

### 2. A plan of a folder always has an open change ticket; free-text plans are unchanged (REQ-244, REQ-250)

`plan_change(s, db, folder, intro="", change_ticket=None)` decides the change ticket:

- **First plan** (no record with a `commit`), or a folder whose record's epic is closed (a finished folder planned again): use the given `change_ticket` if `bd show` reports it open. Otherwise create a new one as in Decision 1, without a run or candidates, titled `Change <folder name>` and labelled `change:<folder name>` (the folder's last path component). Store it as `change_ticket` and `epic` in the folder's record, and create the `Plan:`/`Replan:` ticket below it.
- **Record with an open epic:** as today, the `Replan:` ticket goes below `rec["epic"]`. A record from an earlier version, which has no `change_ticket`, keeps its inferred epic and gets no change ticket (Decision 8).

`_plan` passes `e["change_ticket"]`. A `PlanError` (folder not on base, already an open plan, unchanged folder) is raised before any ticket is created, so a refused plan creates no change ticket.

`orch plan "<text>"` (no folder) stays as it is: a top-level `Plan:` ticket, and the planner creates its own epic. `orch plan --change/--spec` for a folder without an open change ticket creates one and plans below it.

*Rejected:* making the free-text plan ticket the parent of what it plans, as the candidate suggests. The plan ticket closes with `Planned: …` when its run succeeds, and `bd close` refuses a parent with open children. Making it an epic instead would stop it from being dispatched: `bd ready` in the fake leaves out epics, and the loop treats epics as change roots.

### 3. Every orch-created child gets only orch's labels, and a refused parent falls back (REQ-247, REQ-248)

`beads.bd_create(..., inherit_labels=True)` adds `--no-inherit-labels` when it is `False`. A new helper `beads.create_child(...) -> (id, below)`:

1. runs `bd_create(..., parent, inherit_labels=False)`;
2. if that raises the `bd` failure (`RuntimeError`, `OSError`, `subprocess.SubprocessError`), it logs one line `<parent>: child "<title, cut>" not created below <parent>: <error, one line, cut>`. It then creates the ticket as today, with `fallback_parent` (or no parent) and `inherit_labels=True`, which is today's call unchanged. Last, it runs `dep_add(db, new, parent, "related")`, logging a refusal;
3. returns `(id, below)`, where `below` is whether step 1 succeeded.

A failure of the fallback create raises, as today's create does.

Callers in this change:

| Ticket | `parent` | `fallback_parent` | Labels |
|---|---|---|---|
| proposal | change ticket | none | `role:<propose_role>`, `branch:docs` (unchanged) |
| `Plan:`/`Replan:` of a folder with a change ticket | change ticket | none | `role:<plan role>`, `spec`, `spec:<fmt>`[, `spec-delta`]; `label_change` adds the change label afterwards, as today |
| review | the reviewed ticket | `root_of(tid)` | `role:<review role>`, `review`, plus the reviewed ticket's `change:` label when it has one (today inherited from the root epic) |
| defect fix | the tester ticket | `root_of(tid)` | `role:impl-complex`, plus the tester ticket's `change:` label when it has one |

The archive ticket keeps its `bd_create` call and gets `inherit_labels=False`, because its labels are already explicit. The change ticket has no parent.

*Rejected:*

- (a) Relying on inheritance. A review below `x.3` would inherit `role:impl-simple`, `security-sensitive` and `branch:docs`, and `role_of` might read the work role. Later, a ticket that holds `needs-human` or `ready-to-merge` would hand those labels to new children.
- (b) Passing `--no-inherit-labels` on every orch create. That would change today's labels of question and decision tickets, which are out of scope (Decision 6).

### 4. The planner plans below the change ticket; plans outside the tree are sent back (REQ-245)

The plan ticket `C.n` gives the planner `$EPIC = root_of(C.n) = C`. `planner.md` "Where tickets go" (line 14 today: "If the ticket belongs to a work package, create every ticket with `--parent $EPIC`. If `$EPIC` is empty, first create an epic (`-t epic`) and use it as the parent.") changes its first bullet to:

```text
- Create every ticket with `--parent $EPIC`; for a spec folder, orch sends back a plan with tickets outside `$EPIC`. If `$EPIC` is empty, first create an epic (`-t epic`) and use it as the parent.
```

The first line of `planner.md` is unchanged, so the fake agent still recognises the role. The fake planner already uses `tid.split(".")[0]` as its parent for a dotted plan ticket, so `tests/fakes/` stays unchanged.

After a plan of a folder whose record has `change_ticket` `C`, `specs.outside_tree(acc, C)` lists the accepted created ids that are neither `C` nor start with `C + "."`. The id is the one Beads assigned (`_rejection` checks that `bd show` resolves to it). A non-empty list is a gap: `Gap` gets an `outside` field, and `_spec_gap` adds:

```text
These tickets are not below the change ticket <C>: <ids>. Create every ticket with --parent <C>, and close the ones outside with bd close.
```

This sends the plan back and counts an attempt, as a coverage gap does, and `max_attempts` ends in `needs-human` as for every gap. A closed ticket is no longer accepted (`_rejection`), so after the planner closes its outside tickets, the next attempt passes. `record_plan` sets `rec["epic"] = rec["change_ticket"]` for such a record and never infers the epic. `label_change` still links created epics (sub-epics below `C`) `related` to the plan ticket (REQ-38/40 unchanged).

*Rejected:*

- (a) Re-parenting outside tickets with `bd update --parent`. The id stays, and every hierarchy rule of orch reads the id.
- (b) Accepting outside tickets with a `related` link, as the candidate's open point suggests as a fallback. A planner's own top-level epic would then never be closed (`_finish` closes only `rec["epic"]`), and `_late_children` would miss tickets added under it. The `related` link stays for what it covers today: records without a change ticket, and free-text plans.

### 5. Reviews and defect fixes are children of their ticket (REQ-246, REQ-248)

In `process_work`:

- the review is created by `create_child(..., parent=tid, fallback_parent=root_of(tid))`. Its title and its description `Review of <tid> on branch …` stay. `s["reviews"]` stays the source of truth for which ticket a review belongs to, because a fallback review is not below it;
- the defect fix is created the same way. Only when it was created below `tid` (`below` true) does orch skip `dep_add(db, tid, fix)`: bd 1.3.1 refuses a `blocks` edge from a parent to its descendant (ADR-0012 Context), and the open-sub-ticket hold already keeps `tid` from dispatch until the fix is closed. In the fallback (`below` false), orch adds the dependency as today.

Round numbering is not stored in the id. The review rounds of `x.3` become `x.3.1`, `x.3.2`, … in creation order, mixed with any replan sub-tickets (`x.3.3`). Titles are unchanged.

*Rejected:*

- (a) Only a `related` link from the review to the ticket. No tree, and `bd show <ticket>` would list reviews among unrelated links.
- (b) Moving the security-measure plan ticket below the ticket. It waits for the ticket (`dep_add(pid, tid)`), and the ticket cannot close while that open child exists, so neither would finish.

### 6. Questions and other tickets keep their place

These tickets keep today's creates (and today's label inheritance):

- **Questions** (`cmd_ask`). A question blocks its ticket (`dep_add(blocks, q)`). As a child, that edge would run from the parent to its descendant, which bd 1.3.1 refuses (ADR-0012 Context) or which never resolves.
- **Security-measure plan tickets** (`_plan_mitigations`). The ticket waits for its reviewed ticket; as its child it would form the same cycle (Decision 5 (b)).
- **Decision tickets.** A decision documents a general answer and belongs to the change, not to the asking ticket.
- **Pipeline hold tickets and `human:` tasks.** They exist outside any change, and below the change ticket they would hold `_late_children` and so the change's completion.
- **The ranking ticket.** One ranking covers many batches.

A shared merge-gate failure links an existing ticket of the change (ADR-0033), and `orch backlog --from <id>` adds a `discovered-from` link. Both already connect to the tree, so neither changes.

### 7. What a child under a ticket changes, place by place (REQ-249)

Closed review and fix children never hold the dispatch, merge or close of their ticket; open ones hold like any open sub-ticket (ADR-0012 unchanged). A replan's sub-tickets and a ticket's earlier review children are listed below the ticket alike.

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

### 8. No migration (REQ-250)

- A record without `change_ticket` keeps its inferred epic, its `related` links and no tree check, even when it is planned again with an open epic.
- A pipeline entry without `change_ticket` (a run in progress at the upgrade) gets its change ticket from `plan_change` at the plan step. Its proposal stays top-level.
- Reviews and fixes already created stay where they are, and new ones of an in-flight ticket go below it.
- Open tickets are never re-parented or relabelled.

*Rejected:* re-parenting in-flight changes. Ids do not change, so orch would still treat them by their old roots.

### Non-goals

- Moving question, measure-plan, decision, hold, human-task or ranking tickets into the tree (Decision 6).
- Re-parenting or migrating existing tickets.
- Showing the tree in `orch status` or `orch pipeline`.

## Invariants touched

- **No push, `merge_into` only, hooks never stop the loop:** not touched. No new hook event.
- **Agent output is untrusted:**
  - The tree check reads the accepted created ids, which are already cleaned by `clean_ids` and resolved by `bd show`, and compares them as strings. No id from agent output becomes an argument other than the existing `bd show` of a cleaned id.
  - The change ticket's id comes from `bd create`'s output; loaded from state it passes `_ID_OK` and does not start with `-`, else it is `None`.
  - Candidate ids pass `_ID_OK` (`change_candidates`) before they reach `bd dep add`.
  - Candidate text never reaches the change ticket's arguments except as description text.
- **Holds:** the ADR-0012 open-sub-ticket rule is unchanged. More tickets now have children, and Decision 7 lists why each hold stays correct.
- **No `shell=True`:** the new `--no-inherit-labels` and `--parent` arguments go into the existing argument list of `bd`.
- **Compatibility:** two optional state fields, and `planner.md` changed (contract: this ADR plus a `changed` fragment). `orch.toml`, result files and the journal are unchanged. Not BREAKING.

## Consequences and risks

- **An abandoned run leaves an open change ticket.** If a run is skipped past `propose`/`plan`, or its proposal never merges, the change ticket stays open with no open child. It is an epic without a role, so it is never dispatched. The human closes it, and the Workflow follow-up checks for such tickets after the release.
- **Depth.** A review below a replan sub-ticket of a planned ticket is at depth 3. If Beads refuses it, the fallback keeps today's placement plus a `related` link and logs it (Decision 3).
- **Stricter plan acceptance.** A planner that ignores `$EPIC` now loses an attempt. The prompt names the rule, and the finding says what to do. A planner that already complies is unaffected.
- **A human closing a reviewed ticket by hand** while its review is open is refused by `bd`. Today the close would succeed. The review must be closed first.
- **The fakes do not inherit labels or refuse depth.** Unit tests pin the `--no-inherit-labels` argument, and `FAKE_BD_FAIL` matching `--parent <id>` simulates a refused parent.
- **Security.** The threat-model rows (plan acceptance by tree, the ADR-0012 hold surface) are written by the dependent security ticket.

## Implementation guidance

Work packages map to `openspec/changes/change-ticket-tree/tasks.md`. Behaviour of the loop is proved end to end in `tests/e2e/test_flow.py` and the pipeline e2e tests with the fakes; `tests/fakes/` is unchanged.

- **Creating children** (REQ-247, REQ-248, task 2.1; `security-sensitive`: runs `bd`):
  - `beads.bd_create(db, title, desc, lbls, prio=2, parent=None, itype="task", inherit_labels: bool = True) -> str`; appends `--no-inherit-labels` when `inherit_labels` is false.
  - `beads.create_child(db: str, title: str, desc: str, lbls: list[str], prio: int, parent: str, itype: str, fallback_parent: str | None) -> tuple[str, bool]` as in Decision 3. Error path: catches `RuntimeError`, `OSError`, `subprocess.SubprocessError` of the first create only; the fallback create's exception propagates.
  - Proved by a unit test of the argument list (`bd` monkeypatched) and integration tests with the fake `bd` and `FAKE_BD_FAIL` on `--parent <id>`.
- **Change ticket in the pipeline** (REQ-243, modified "Proposing the next batch"; `security-sensitive`):
  - `pipeline._create_proposal`: create the change ticket, store `e["change_ticket"]`, link the kept candidates `related`, create the proposal by `create_child(..., parent=e["change_ticket"], fallback_parent=None)`; `e["proposal"]["change_ticket"]`; `_note_proposed` copies it; a new run resets it.
  - State loader: `change_ticket` via `_id_or_none` in the entry, `_proposal_of` and `_proposed_of`.
  - Error path: a failing change-ticket create returns the step failure `change ticket not created: <type>`.
  - Proved by integration tests per REQ-243 scenario and the extended pipeline propose-and-plan e2e test.
- **Plans below the change ticket** (REQ-244, REQ-245, REQ-250; `security-sensitive`: parses agent output):
  - `specs.plan_change(s: dict, db: str, folder: str, intro: str = "", change_ticket: str | None = None) -> str`; `pipeline._plan` passes `e["change_ticket"]`.
  - `specs.outside_tree(acc: dict[str, dict], change_ticket: str) -> list[str]` (sorted); `Gap.outside: list[str]`, counted in `Gap.__bool__`; `kinds._spec_gap` adds the finding of Decision 4; `record_plan` uses `rec["change_ticket"]` as the epic when set.
  - Prompt: `src/beads_orch/prompts/planner.md` first bullet of "Where tickets go" as in Decision 4; first line unchanged.
  - Proved by unit tests of `outside_tree` and integration tests of `plan_change` with the fake `bd`.
- **Reviews and fixes** (REQ-246, REQ-248, REQ-249; `security-sensitive`):
  - `kinds.process_work`: review and defect fix by `create_child(..., parent=tid, fallback_parent=root_of(tid))`; review labels add the reviewed ticket's `change:` label, fix labels the tester ticket's; skip `dep_add(db, tid, fix)` when `below` is true.
  - The archive ticket in `specs.sync_specs` passes `inherit_labels=False`.
  - Proved by integration tests with the fake `bd` and the extended e2e work flow with two review rounds.
- **Docs:** `docs/architecture.md` (ticket tree, the state fields), `docs/extending.md` if it names the planner's parent rule, the threat model (security ticket), and the fragments `+change-ticket-tree.added.md` and `+change-ticket-tree.changed.md`.

## Migration

Nothing to migrate (Decision 8). Older orch versions ignore the two state fields. Records, pipeline entries and tickets from earlier versions keep their shape; no ticket is re-parented or relabelled. Rollback: an older orch treats change tickets as plain epics and records with `change_ticket` by their recorded `epic`.
