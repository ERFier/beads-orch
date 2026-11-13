# ADR-0165: One security review per change, before the archive and the change merge

Status: Accepted · Date: 2026-11-09 · Candidate `beads-orch-1j7c2` (coverage: full) · Ticket `beads-orch-gu8ff.3` · Spec `openspec/changes/change-security-review` · Capability `change-security-review` (ADDED REQ-704 to REQ-711); MODIFIED `flow-engine` (REQ-688) and `change-integration` ("A finished change is merged once", "A new threat from a change's security review is filed in the change") · Amends [ADR-0027](0027-role-catalog-and-cross-family-review.md) (the per-ticket swap of `review_role` for `security-sensitive` tickets) · Builds on [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (integration branches), [ADR-0084](0084-threat-tickets-to-change.md) (threat tickets in the change) and [ADR-0161](0161-flow-engine-changes.md) (change level of the flow engine)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Edited in place: 2026-11-09 (beads-orch-gu8ff.18): D1 due rule reads no label; every integration-branch change.

## Context

Candidate `beads-orch-1j7c2` (user input 2026-11-08) asks for one security review per change, at the change's end before the change merge into the base branch, against the change's threat model and security requirements. The user's intent (2026-11-08): the normal review checks a ticket's work; the security reviewer checks that the change meets its security boundaries and requirements, so it belongs once at the end of the change, where it sees the whole change, not one ticket's slice of it. The prompt, the role notes and the fake agent change together.

What orch does today:

- **Per-ticket swap** (ADR-0027). `kinds.process_work` replaces a ticket's `review_role` by `general.security_review_role` when the ticket carries `security-sensitive`; `kinds.process_review` accepts that role in its Beads fallback check; `doctor` checks the role. The architect notes (`docs/agents/architect.md`) ask for that label on every ticket that runs subprocesses, changes git operations, parses agent output, touches the gate or changes plugin loading, which in orch is most of the core.
- **Integration branches** (ADR-0019, `change-integration`). A Change or BugBatch with an integration branch merges its tickets into `feature/<change>` without approval. The epic is the one merge unit into the base. A MiniChange (`replan/<ticket>`) merges through its replanned ticket.
- **Change level of the flow engine** (ADR-0161, `flow-engine` REQ-687/688). `specs.sync_specs` reports `tickets-done` and `archived`; the engine picks `tickets>archive`, `tickets>change-merge`, `tickets>done`, `archive>change-merge` or `archive>done` by the flags `openspec` and `integration`; `app/changeflow` runs the edge's effect before the save. An open descendant of the epic other than the archive ticket keeps the change at `tickets` (`waiting_for`).
- **Precedents.** `_plan_mitigations` turns a security result into a planning ticket. `_file_new_threats` files threat tickets below the epic (ADR-0084, REQ-428). The architecture review (ADR-0164) puts agent output into a ticket only as an escaped JSON block. `ensure_ticket` creates a ticket once per orch-key.

Facts behind this decision (proposal "Why", from the candidate):

- Since 2026-11-01: **288 security-review runs** (one per ticket, Opus), **$169**, about **17 %** of all agent cost and about **$125** more than normal reviews of the same tickets would have cost.
- In the same period: **42 `security-arch` runs** (one per change).

**No saving is claimed.** These numbers are the candidate's baseline, not a requirement. The Workflow follow-up of the change measures the security-review runs and their cost per change two weeks after the release.

Goals: one security review per change with an integration branch, before the change merge, on the whole change diff, with findings fixed inside the change and a bounded number of rounds.

Non-goals (proposal "Out of scope"):
- per-operator review levels (`beads-orch-njiqa`, which this candidate blocks);
- splitting the security documents (`beads-orch-0wzw`);
- a change security review for mini changes: their final ticket's review already covers the whole mini change, and the per-ticket swap stays for them;
- a change security review in repos without integration branches: there is no single diff before the base branch, so the per-ticket review stays;
- re-reviewing after a base sync merges the base branch into the integration branch: the review's diff is `$BASE...$BRANCH`, so base commits are not the change's own work;
- cross-family selection against the change's implementation runs: the change review uses its role's tool order as a review without a reviewed run.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): the capability `change-security-review` in `openspec/changes/change-security-review` (plain text while the change is unarchived). The index lines in the security requirements and the threat-model assessment are the security architect's part of this change.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-704 | A change with an integration branch gets one change security review | change-security-review | ADDED |
| REQ-705 | Tickets of a reviewed change get their normal review | change-security-review | ADDED |
| REQ-706 | orch files the change security review ticket | change-security-review | ADDED |
| REQ-707 | The change security review has its own bundled prompt | change-security-review | ADDED |
| REQ-708 | An approved change security review lets the change go on | change-security-review | ADDED |
| REQ-709 | Findings become planned tickets inside the change | change-security-review | ADDED |
| REQ-710 | Change security review rounds are bounded | change-security-review | ADDED |
| REQ-711 | The change security review is compatible and never stops the loop | change-security-review | ADDED |
| REQ-688 | The engine makes every change-level transition (names the security review filing among the effects) | flow-engine | MODIFIED |
| – | A finished change is merged once (waits for an approved change security review where one is due) | change-integration | MODIFIED |
| – | A new threat from a change's security review is filed in the change (covers the change security review) | change-integration | MODIFIED |

## Decision

### Decision 1: The review is due for every Change or BugBatch with an integration branch

A change gets the review when both of these hold:
- its record is a Change or BugBatch with an integration branch;
- `general.security_review_role` is not empty.

No Beads label decides whether the review is due. The due rule reads no label of the epic, of the record's tickets or of the epic's children. A change with no `security-sensitive` ticket at all gets the review too.

Why no label (replanned 2026-11-09 on this unmerged change branch): an earlier text of this decision also asked for `security-sensitive` on the epic or a member. Any agent with `bd` in the change's database can remove that label, from every member and the epic, before the last ticket closes. Since Decision 2 gives members their normal `review_role`, the change would then merge with no security review at all (R-212, found by `beads-orch-gu8ff.17`). The human chose option C on `beads-orch-gu8ff.18`: review every change with an integration branch. REQ-131 (e) makes that binding. A rule that reads no label cannot be skipped by removing one, so no latch is needed.

What `security-sensitive` still does: outside a change with an integration branch (standalone tickets, mini changes, repos without integration branches) it keeps the per-ticket swap of ADR-0027 (Decision 2). Inside such a change it tells the planner and the reviewers where security matters, but it changes neither who reviews a ticket nor whether the change review runs.

Rejected:
- **Label-based due rule** (the earlier text of this decision). One agent with `bd` removes the label and skips the review of the whole change (R-212).
- **Label-based due rule with a latch** (option A of `beads-orch-gu8ff.18`). A label never set, or removed before orch's first read, still skips the review.
- **A review for mini changes.** The replanned ticket's own review already sees the whole mini change (`$BASE...HEAD` of a branch that started from the mini change's integration branch), so the per-ticket swap covers it.

### Decision 2: The per-ticket swap stops only where the change review replaces it

For a ticket of a change for which Decision 1 holds, apart from the epic, `process_work` uses the role's `review_role` whatever the ticket's labels. The `process_review` fallback check expects the same role. All other tickets keep the swap of ADR-0027: standalone tickets, tickets of mini changes, and every ticket in a repo without integration branches. orch decides by the ticket's change membership, which comes from orch's change record, not from a label an agent can add.

Rejected:
- **Dropping the swap everywhere.** A repo without integration branches would then never see a security review, because its tickets reach the base branch one by one.
- **Keeping the swap for a narrow set of labels inside changes.** Two security reviews of the same code would cost twice, which is what the candidate removes.

### Decision 3: A new change-level node `security-review` before the archive

The change level gains the node `security-review` (task, orch, effect owner `specs.sync_specs`) and these edges:

| Edge | Meaning | Flags / bound |
|---|---|---|
| `tickets>security-review:done` | tickets complete, security review due (Decision 1, no label read) | flags `integration` and `security-review` |
| `security-review>archive:approved` | review approved, OpenSpec change | flag `openspec` |
| `security-review>change-merge:approved` | review approved, no archive | – |
| `security-review>security-review:changes requested` | a new round after the fixes | bound `review-rounds` |

The edges `tickets>archive:done` and `tickets>change-merge:done` get the guard "no security review due". `sync_specs` sets the flag `security-review` from Decision 1, reports `security-approved` once the review approved and nothing below the epic is open, and `security-round` once the findings of a `changes_requested` round are closed. The node is in `ENTRIES` reach (ADR-0161 Decision 2), so the engine gets rules for its edges and the effect table test covers them.

The review sits before the archive. The archive moves `openspec/changes/<name>/` away, so before it the reviewer can read the proposal, the design and the delta specs where the planner wrote them. Fix tickets then also land before the change is archived, as every other ticket of the change.

Rejected:
- **After the archive, right before the change merge.** The change folder would be gone from its place, and a fix ticket after the archive would edit living specs.
- **A review of the epic as a ticket-level review unit.** The epic has no work record, no branch of its own and no implementer to send back to; the change level is where the change's node lives.

### Decision 4: One review ticket per round, recognised by the change record

On `tickets>security-review` and on each new round, the effect files with `ensure_ticket` (orch-key `security-review:<db>:<change key>:<round>`):
- title `Security review of change <name> (round <n>)`;
- parent the epic; labels `role:<security_review_role>` and the epic's `change:` label; no inherited labels; priority as the archive ticket's (change merge priority);
- description: the change folder (`Spec: <path>`), the integration branch and the base branch, the change's ticket ids with their titles, and the sorted REQ-/SREQ- ids found in those tickets' descriptions and in the change folder's files, capped at 200 tickets and 200 ids with the omitted counts named.

It stores the round in the change record field `security_review`:

| Key | Type | Meaning |
|---|---|---|
| `round` | int | current round, from 1 |
| `ticket` | str | the review ticket of the current round |
| `plan` | str or null | the planning ticket of a `changes_requested` round, else null |
| `status` | str | `open`, `approved`, `changes_requested` or `held` |
| `rejected` | int | count of `changes_requested` rounds since the last reset (Decision 7) |

`process_review` takes a review ticket as the change review only when a record's `security_review.ticket` names it; a label or a `review_of` link never makes a change review. `sync_specs` does not count the current review ticket as a late child.

The review runs in a detached worktree at the integration branch's head, with `$BASE` the base branch, `$BRANCH` the integration branch and `$CHANGE` the change folder. orch merges nothing from it, and any change the agent makes there is discarded with the worktree. The run is a review unit of the review level, so its attempts bound and its `needs-human` hold work as for every review.

Rejected:
- **orch pasting the change diff or the threat model into the ticket.** That breaks the prompt budget for large changes (low agent context goal); the agent reads both itself in its worktree.
- **Recognising the change review by a label.** Agents can add labels with `bd`.

### Decision 5: A separate bundled prompt with a new first line

`prompts/change-security-review.md` starts with ``You are the **change security reviewer** for change $CHANGE in repo `$REPO`.`` It keeps the scope and rating section, the run rules and the result JSON example of `security-review.md`, and says:
- review `git diff $BASE...$BRANCH` against the change folder, the sections of `$SECURITY_DIR/` that name the change or its ids, and the ids listed in the ticket;
- check 1 covers every REQ/SREQ the change and its tickets name and every requirement the threat model assigns to the change;
- trust boundaries, the role notes, `new_threats` with `pre_existing`, defects and mitigated risks as in `security-review.md`;
- every finding names the file and the flow, so a planner can turn it into a ticket.

orch renders it for the change review whatever the role's `prompt`. `security-review.md` keeps its first line and stays the per-ticket prompt. The new placeholder `$CHANGE` (the change folder) is filled for this prompt only. The fake agent recognises `**change security reviewer**`; the existing check for `**security reviewer**` does not match it.

Rejected:
- **One prompt with a placeholder subject.** The per-ticket and the change review differ in the diff, the input and check 1; one text with conditions would grow both runs' prompts.

### Decision 6: Findings go to the planner, inside the change

An approved review sets `status` `approved`. New threats are filed by `_file_new_threats` as today; the change review counts as a review of a change member for REQ-428 (ADR-0084), so a threat without `pre_existing` lands below the epic. The change goes on once nothing below the epic is open.

A `changes_requested` review below the bound files one planning ticket with `ensure_ticket` (orch-key `security-fixes:<db>:<change key>:<round>`):
- title `Plan fixes for the security findings of change <name> (round <n>)`;
- parent the epic, labels `role:plan` (`role:system-plan` at system level) and the epic's `change:` label;
- description: the `findings` and the requirements marked not satisfied as one escaped JSON block, at most 30 findings, each field cut to 500 characters, with the omitted count.

The planner creates the fix tickets below the epic with roles and `test_commands`, which orch checks as for every plan. When nothing below the epic is open, `sync_specs` reports `security-round` and the next round is filed.

Rejected:
- **New result fields `role` and `test` per finding.** They would add result-file fields and need a fallback role key, while the planner already assigns roles and test commands through checked paths.
- **One fix ticket per finding filed by orch.** orch cannot choose a role or a gate command from untrusted text.

### Decision 7: Rounds use `general.max_review_rounds`

The change counts rounds with `changes_requested` (`security_review.rejected`). When that count reaches `general.max_review_rounds` (default 2), orch files no planning ticket, sets `status` `held`, and puts `needs-human` on the epic with `security review: <n> rounds with changes requested, see <review ticket>`. When a human removes the label and nothing below the epic is open, orch files a new round with the count starting again at 0.

Rejected:
- **A new key for change review rounds.** The candidate asks for "like other reviews", and the existing bound is what operators know.

### Decision 8: Compatible records and a loop that never stops

A record without `security_review` reads as "no review yet". Records already at `archive`, `change-merge` or `done` when the new orch starts are not reviewed: only `tickets>security-review` files a review. Every effect and the result handling catch and log their errors; a failed effect keeps the node, as REQ-688 says, and the next pass reports again.

### The changed meaning of `general.security_review_role`

No new key. `general.security_review_role` now names:
- the reviewer of the change security review in repos with integration branches (Decisions 1 and 4);
- still the per-ticket reviewer elsewhere (standalone tickets, mini changes, repos without integration branches; Decision 2).

An empty value (`""`) turns both off, as it turns off the per-ticket review today.

### What this amends

- [ADR-0027](0027-role-catalog-and-cross-family-review.md): the per-ticket swap of `review_role` for `security-sensitive` tickets no longer applies to tickets of a change for which Decision 1 holds (Decision 2). Cross-family on `security_review_role` keeps applying to every review that runs under it. ADR-0027 carries a note.
- [ADR-0161](0161-flow-engine-changes.md) Decision 3: the change level gains the node `security-review` and four edges; `tickets>archive:done` and `tickets>change-merge:done` get a guard. No other change-level edge changes.

## Invariants

- **No push, no tag:** unchanged. The review merges nothing.
- **Branch moves only through `merge_into`:** unchanged. The change merge still runs from `change-merge`; the review only delays it.
- **Hooks never stop the loop:** no hook event is added. The new effects follow the change-level rule (an error keeps the node).
- **Agent output is untrusted:** the findings reach a ticket only inside an escaped JSON block, cut and counted. orch sets every label, parent, role and orch-key; the planner's `test_commands` go through the existing checks. The change name, epic and branch come from orch's change record, never from the result file.

## Consequences and risks

- **A late review finds more at once.** Findings that a per-ticket review caught early now come at the change's end, which can mean a larger fix round. The planner splits it, and the bound holds it for a human after two rounds.
- **Every change with an integration branch pays one review.** Docs-only and tooling changes also get an Opus run (at least one round), which they did not get before. Accepted: it closes R-212, and the cost is one run per change instead of one per security-sensitive ticket. The Workflow follow-up measures it. A workspace that wants no security review sets `general.security_review_role = ""`.
- **A change without any `security-sensitive` ticket now gets a security review.** Before, it had none (the swap needed the label).
- **One Opus run sees a large diff.** The prompt gives ids and paths, not content, and the agent reads selectively; the follow-up measures the runs.
- **A mid-upgrade change** at `tickets` whose tickets already had per-ticket security reviews gets one more change review. Accepted: it happens once per in-flight change.
- **Security.** No new subprocess kind, push, tag, input or plugin-loading path. The review worktree is detached and discarded; nothing from it is merged. Recognition by the change record (not by a label or `review_of`) keeps an agent from turning a ticket into a change review. The due rule reads no label, so an agent cannot skip the review by removing `security-sensitive` (R-212, REQ-131 (e)). Findings are untrusted text and reach the planning ticket only escaped, cut and counted. The threat-model assessment and the requirement-index lines are the security architect's part of this change.

## Migration plan

- **Workspaces:** no `orch.toml` change. The meaning of `general.security_review_role` widens to the change review in repos with integration branches, for every change there whatever its labels (one `changed` fragment). A workspace that wants no security review sets it to `""`, as today.
- **state.json:** change records gain `security_review` when a review is filed. A record without it reads as "no review yet" (Decision 8). An older orch keeps it as an unknown key.
- **In-flight changes:** at `tickets` they get one change review when their tickets are done; at `archive`, `change-merge` or `done` they get none.
- **Visible:** the node `security-review` in `orch flow show` and `orch graph`; the review and planning tickets below the epic; ticket reviews of reviewed changes under their normal `review_role`.

**Rollback:** an older orch ignores `security_review`, reads a `node` it does not know as malformed and derives it (ADR-0161 Decision 1), so a change at `security-review` goes on from `tickets` without the review, and swaps per ticket again.

## Implementation guidance

Tickets follow `openspec/changes/change-security-review/tasks.md` (tasks 2.1 to 4.1). Modules and signatures:

- `services/changesecurity.py` (new; standard library and `core` only, no process, no file; one row in the module map of `docs/architecture.md`):
  - `due(kind: str, has_branch: bool, role: str) -> bool`: Decision 1 (`kind` in Change or BugBatch, `has_branch`, `role != ""`); it takes no labels, and `specs._security_due` reads none from Beads (REQ-131 (e));
  - `review_title(name: str, round: int) -> str` and `review_description(folder: str, branch: str, base: str, tickets: Sequence[tuple[str, str]], ids: Sequence[str]) -> str`, with the 200 caps and the omitted counts;
  - `ids(texts: Iterable[str]) -> list[str]`: the sorted, unique REQ-/SREQ- ids;
  - `plan_title(name: str, round: int) -> str` and `plan_description(findings: Sequence[Mapping[str, object]], unsatisfied: Sequence[str]) -> str`: one escaped JSON block, at most 30 findings, each field cut to 500 characters, the omitted count;
  - `review_key(db: str, key: str, round: int) -> str` (`security-review:<db>:<key>:<round>`) and `plan_key(db: str, key: str, round: int) -> str` (`security-fixes:<db>:<key>:<round>`).
- `core/units.py` / `store/changes.py`: `security_review: SecurityReview | None = None` on the Change and BugBatch records, with `SecurityReview(round: int, ticket: str, plan: str | None, status: Literal["open", "approved", "changes_requested", "held"], rejected: int)`; read and written as the map of Decision 4; absent reads as `None`; a malformed value reads as `None` and logs once per key (ADR-0131 Decision 6).
- `flowdef.py`: the node and the four edges of Decision 3, the flag `security-review`, the guard on `tickets>archive:done` and `tickets>change-merge:done`. `services/flowengine.py`: rules for the four edges.
- `specs.sync_specs`: compute the flag with `changesecurity.due` from the change record only (no `bd` label read); skip the current review ticket as a late child; report `security-approved` and `security-round`; file a new round after a human removed `needs-human` at the bound.
- `app/changeflow.py` effects registered by `specs.py`: file round 1 and later rounds (`ensure_ticket`, then store `security_review`); move on after approval; hold at the bound (`needs-human` on the epic with the text of Decision 7). Each catches and logs its errors and keeps the node.
- `kinds.process_review`: the change review path (recognised only by `security_review.ticket`; detached worktree at the integration branch's head; `change-security-review.md` with `$CHANGE`, `$BASE`, `$BRANCH`; worktree discarded; on `approved` close the ticket and call `_file_new_threats` as for a change member; on `changes_requested` file the planning ticket or hold at the bound).
- `kinds.process_work` and the `process_review` fallback check: no swap for a ticket of a change for which `due` holds, from orch's change record. `doctor.py`: the security review role check also names the change review.
- `prompts/change-security-review.md` (new), registered with the feature `threat-modelling`; `prompts/planner.md`; `tests/fakes/agent` recognises `**change security reviewer**` before `**security reviewer**` and rejects while the round is at most `FAKE_CHANGE_SECURITY_REJECT`.
- Error paths: an effect that raises leaves the record unsaved at its old node and is logged (REQ-711); a malformed or missing result is a failed review attempt as for every review; a `bd` failure while filing leaves no `security_review` entry, and the next pass files again (`ensure_ticket` keeps it once).
- Tests:
  - `tests/unit/test_change_security_review.py` (REQ-704 due rule: no label, label removed, empty role, mini change; REQ-706 ids and caps, REQ-709 hostile finding text);
  - `tests/unit/test_flowdef.py`, `tests/unit/test_flowengine.py`, `tests/unit/test_changeflow.py` (the new edges, REQ-688);
  - `tests/unit/test_prompts.py` (REQ-707);
  - `tests/integration/test_change_security_review.py` (REQ-704 to REQ-711 with the fake `bd` and fake agent) and `tests/integration/test_fake_agent.py`;
  - `tests/e2e/test_change_security_review_flow.py`: one change with an integration branch through two rounds to the change merge; one of its tickets carries `security-sensitive` and still gets its normal `review_role` (REQ-705). The no-label and label-removed cases are `test_req131_e_…` tests (REQ-131 (e)).
- Mark the implementation tickets `security-sensitive`: they parse agent output, file tickets from it and run a review agent in a worktree.
- Docs in the same change: `docs/guide/how/threat-modelling.md`, `docs/guide/how/review.md`, `docs/guide/how/integration-branches.md`, `docs/agents/security-reviewer.md`, `docs/agents/architect.md`, `docs/reference/configuration.md`, `docs/reference/prompts.md`, `docs/reference/labels.md`, the template comments for `security_review_role`, `docs/architecture.md`, the security index, and the `changed` fragment.
