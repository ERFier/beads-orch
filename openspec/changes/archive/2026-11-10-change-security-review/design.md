# Design

## Context

Candidate `beads-orch-1j7c2` moves the security review from every `security-sensitive` ticket to the end of the change. It leaves five questions to the proposal: whether standalone security-sensitive units still get a review, whether any ticket keeps the per-ticket swap, where the review sits without integration branches, how findings become tickets, and what the review's input is. The user's comment of 2026-11-08 adds that the prompt, the role notes and the fake agent change together.

What orch has today:
- **Per-ticket swap.** `kinds.process_work` replaces `review_role` by `general.security_review_role` for a `security-sensitive` ticket; `kinds.process_review` accepts that role in its Beads fallback. `doctor` checks the role.
- **Integration branches** (ADR-0019, `change-integration`). A Change or BugBatch with an integration branch merges its tickets into `feature/<change>` without approval. The epic is the one merge unit into the base. A MiniChange (`replan/<ticket>`) merges through its replanned ticket.
- **Change level of the flow engine** (ADR-0161, `flow-engine` REQ-687/688). `specs.sync_specs` reports `tickets-done` and `archived`. The engine picks `tickets>archive`, `tickets>change-merge`, `tickets>done`, `archive>change-merge` or `archive>done` by the flags `openspec` and `integration`, and `app/changeflow` runs the edge's effect before the save. An open descendant of the epic other than the archive ticket keeps the change at `tickets` (`waiting_for`).
- **Precedents.** `_plan_mitigations` files a planning ticket from a security result. `_file_new_threats` files threat tickets below the epic (REQ-428). The architecture review (ADR-0164) puts agent output into a ticket only as an escaped JSON block. `ensure_ticket` creates a ticket once per orch-key.

## Goals / Non-Goals

Goals: one security review per change with an integration branch, before the change merge, on the whole change diff, with findings fixed inside the change and a bounded number of rounds.

Non-goals: review levels per operator, a change review without integration branches or for mini changes, re-reviews after base syncs, cross-family selection against the change's runs (see the proposal's "Out of scope").

## Decisions

### Decision 1: The review is due for every Change or BugBatch with an integration branch
A change gets the review when both of these hold:
- its record is a Change or BugBatch with an integration branch;
- `general.security_review_role` is not empty.

No Beads label decides whether the review is due. The due rule reads no label of the epic, of the record's tickets or of the epic's children (REQ-131 (e)).

Why no label: any agent with `bd` can remove `security-sensitive` from the epic and every member before the last ticket closes, and since Decision 2 gives members their normal `review_role`, the change would then merge with no security review (R-212, `beads-orch-gu8ff.17`). The human chose option C on `beads-orch-gu8ff.18`: review every change with an integration branch. A rule that reads no label cannot be skipped by removing one, so no latch is needed. Outside such a change (standalone tickets, mini changes, repos without integration branches) `security-sensitive` keeps the per-ticket swap of ADR-0027.

*Rejected:* a label-based due rule. One agent with `bd` removes the label and skips the review (R-212). *Rejected:* a label-based due rule with a latch (option A of `beads-orch-gu8ff.18`). A label never set, or removed before orch's first read, still skips the review. *Rejected:* a review for mini changes. The replanned ticket's own review already sees the whole mini change (`$BASE...HEAD` of a branch that started from the mini change's integration branch), so the per-ticket swap covers it.

### Decision 2: The per-ticket swap stops only where the change review replaces it
For a ticket of a change for which Decision 1 holds, apart from the epic, `process_work` uses the role's `review_role` whatever the ticket's labels. The `process_review` fallback check expects the same role. All other tickets keep the swap: standalone tickets, tickets of mini changes, and every ticket in a repo without integration branches. orch decides by the ticket's change membership, which comes from orch's change record, not from a label an agent can add.

*Rejected:* dropping the swap everywhere. A repo without integration branches would then never see a security review, because its tickets reach the base branch one by one. *Rejected:* keeping the swap for a narrow set of labels inside changes. Two security reviews of the same code would cost twice, which is what the candidate removes.

### Decision 3: A new change-level node `security-review` before the archive
The change level gains the node `security-review` (task, orch, effect owner `specs.sync_specs`) and these edges:
- `tickets>security-review:done` — tickets complete, security review due (flags `integration` and `security-review`);
- `security-review>archive:approved` — review approved, OpenSpec change (flag `openspec`);
- `security-review>change-merge:approved` — review approved, no archive;
- `security-review>security-review:changes requested` — a new round after the fixes (bound `review-rounds`).

The edges `tickets>archive:done` and `tickets>change-merge:done` get the guard "no security review due". `sync_specs` sets the flag `security-review` from Decision 1, reports `security-approved` once the review approved and nothing below the epic is open, and `security-round` once the findings of a `changes_requested` round are closed. The node is in `ENTRIES` reach, so the engine gets rules for its edges and the effect table test covers them.

The review sits before the archive. The archive moves `openspec/changes/<name>/` away, so before it the reviewer can read the proposal, the design and the delta specs where the planner wrote them. Fix tickets then also land before the change is archived, as every other ticket of the change.

*Rejected:* after the archive, right before the change merge. The change folder would be gone from its place, and a fix ticket after the archive would edit living specs. *Rejected:* a review of the epic as a ticket-level review unit. The epic has no work record, no branch of its own and no implementer to send back to; the change level is where the change's node lives.

### Decision 4: One review ticket per round, recognised by the change record
On `tickets>security-review` and on each new round, the effect files with `ensure_ticket` (orch-key `security-review:<db>:<change key>:<round>`):
- title `Security review of change <name> (round <n>)`;
- parent the epic; labels `role:<security_review_role>` and the epic's `change:` label; no inherited labels; priority as the archive ticket's (change merge priority);
- description: the change folder (`Spec: <path>`), the integration branch and the base branch, the change's ticket ids with their titles, and the sorted REQ-/SREQ- ids found in those tickets' descriptions and in the change folder's files, capped at 200 tickets and 200 ids with the omitted counts named.

It stores the round in the record field `security_review`: `round`, `ticket`, `plan` (the planning ticket of a `changes_requested` round, or null), `status` (`open`, `approved`, `changes_requested`, `held`). `process_review` takes a review ticket as the change review only when a record's `security_review.ticket` names it; a label or a `review_of` link never makes a change review. `sync_specs` does not count the current review ticket as a late child.

The review runs in a detached worktree at the integration branch's head, with `$BASE` the base branch, `$BRANCH` the integration branch and `$CHANGE` the change folder. orch merges nothing from it, and any change the agent makes there is discarded with the worktree. The run is a review unit of the review level, so its attempts bound and its `needs-human` hold work as for every review.

*Rejected:* orch pasting the change diff or the threat model into the ticket. That breaks the prompt budget for large changes (low agent context goal); the agent reads both itself in its worktree. *Rejected:* recognising the change review by a label. Agents can add labels with `bd`.

### Decision 5: A separate bundled prompt with a new first line
`prompts/change-security-review.md` starts with `You are the **change security reviewer** for change $CHANGE in repo `$REPO`.` It keeps the scope and rating section, the run rules and the result JSON example of `security-review.md`, and says:
- review `git diff $BASE...$BRANCH` against the change folder, the sections of `$SECURITY_DIR/` that name the change or its ids, and the ids listed in the ticket;
- check 1 covers every REQ/SREQ the change and its tickets name and every requirement the threat model assigns to the change;
- trust boundaries, the role notes, `new_threats` with `pre_existing`, defects and mitigated risks as in `security-review.md`;
- every finding names the file and the flow, so a planner can turn it into a ticket.

orch renders it for the change review whatever the role's `prompt`. `security-review.md` keeps its first line and stays the per-ticket prompt. The fake agent recognises `**change security reviewer**`; the existing check for `**security reviewer**` does not match it.

*Rejected:* one prompt with a placeholder subject. The per-ticket and the change review differ in the diff, the input and check 1; one text with conditions would grow both runs' prompts.

### Decision 6: Findings go to the planner, inside the change
An approved review sets `status` `approved`. New threats are filed by `_file_new_threats` as today; the change review counts as a review of a change member for REQ-428, so a threat without `pre_existing` lands below the epic. The change goes on once nothing below the epic is open.

A `changes_requested` review below the bound files one planning ticket with `ensure_ticket` (orch-key `security-fixes:<db>:<change key>:<round>`): title `Plan fixes for the security findings of change <name> (round <n>)`, parent the epic, labels `role:plan` (`role:system-plan` at system level) and the epic's `change:` label. Its description holds the `findings` and the requirements marked not satisfied as one escaped JSON block, at most 30 findings, each field cut to 500 characters, with the omitted count. The planner creates the fix tickets below the epic with roles and `test_commands`, which orch checks as for every plan. When nothing below the epic is open, `sync_specs` reports `security-round` and the next round is filed.

*Rejected:* new result fields `role` and `test` per finding. They would add result-file fields and need a fallback role key, while the planner already assigns roles and test commands through checked paths. *Rejected:* one fix ticket per finding filed by orch. orch cannot choose a role or a gate command from untrusted text.

### Decision 7: Rounds use `general.max_review_rounds`
The change counts rounds with `changes_requested`. When that count reaches `general.max_review_rounds` (default 2), orch files no planning ticket, sets `status` `held`, and puts `needs-human` on the epic with `security review: <n> rounds with changes requested, see <review ticket>`. When a human removes the label and nothing below the epic is open, orch files a new round with the count starting again at 0.

*Rejected:* a new key for change review rounds. The candidate asks for "like other reviews", and the existing bound is what operators know.

### Decision 8: Compatible records and a loop that never stops
A record without `security_review` reads as "no review yet". Records already at `archive`, `change-merge` or `done` when the new orch starts are not reviewed: only `tickets>security-review` files a review. Every effect and the result handling catch and log their errors; a failed effect keeps the node, as REQ-688 says, and the next pass reports again.

## Invariants

- **No push, no tag:** unchanged. The review merges nothing.
- **Branch moves only through `merge_into`:** unchanged. The change merge still runs from `change-merge`; the review only delays it.
- **Hooks never stop the loop:** no hook event is added. The new effects follow the change-level rule (an error keeps the node).
- **Agent output is untrusted:** the findings reach a ticket only inside an escaped JSON block, cut and counted. orch sets every label, parent, role and orch-key; the planner's `test_commands` go through the existing checks. The change name, epic and branch come from orch's change record, never from the result file.

## Risks / Trade-offs

- **A late review finds more at once.** Findings that a per-ticket review caught early now come at the change's end, which can mean a larger fix round. The planner splits it, and the bound holds it for a human after two rounds.
- **Every change with an integration branch pays one review.** Docs-only and tooling changes also get an Opus run, which they did not get before. Accepted: it closes R-212; the follow-up measures the cost. A workspace that wants no security review sets `general.security_review_role = ""`.
- **One Opus run sees a large diff.** The prompt gives ids and paths, not content, and the agent reads selectively; the follow-up measures the runs.
- **A mid-upgrade change** at `tickets` whose tickets already had per-ticket security reviews gets one more change review. Accepted: it happens once per in-flight change.

## Migration

No `orch.toml` change. The meaning of `general.security_review_role` widens to the change review in repos with integration branches (ADR-0165, `changed` fragment). A workspace that wants no security review sets it to `""`, as today.
