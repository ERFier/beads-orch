# Proposal

## Why

- **The candidate.** `beads-orch-1j7c2` (user input 2026-11-08) asks for one security review per change, at the change's end before the change merge into the base branch, against the change's threat model and security requirements.
- **What orch does today.** `kinds.process_work` swaps a ticket's `review_role` for `general.security_review_role` when the ticket carries `security-sensitive` (ADR-0027). The architect notes (`docs/agents/architect.md`) ask for that label on every ticket that runs subprocesses, changes git operations, parses agent output, touches the gate or changes plugin loading, which in orch is most of the core.
- **Observed cost.** Since 2026-11-01: 288 security-review runs (one per ticket, Opus, $169, about 17 % of all agent cost, about $125 more than normal reviews of the same tickets would have cost), against 42 `security-arch` runs (one per change). These numbers are from the candidate; this change claims no saving as a requirement. The Workflow follow-up measures the runs and cost after the release.
- **The intent (user, 2026-11-08).** The normal review checks a ticket's work. The security reviewer checks that the change meets its security boundaries and requirements, so it belongs once at the end of the change, where it sees the whole change, not one ticket's slice of it.
- **What exists to build on.** Integration branches (ADR-0019): a change's tickets merge into `feature/<change>`, and the epic is the one merge unit into the base. The change level of the flow engine (ADR-0161) has the nodes `tickets`, `archive` and `change-merge`. `_plan_mitigations` already turns a security result into a planning ticket. New threats of a change's review are already filed below its epic (REQ-428, `change-integration`).

Candidates: beads-orch-1j7c2

Coverage: beads-orch-1j7c2 full

## What Changes

- **When a change gets the review (REQ-704).** Every Change or BugBatch record with an integration branch gets one change security review when its tickets are done, if `general.security_review_role` is not empty. No Beads label decides it: an agent with `bd` could remove the label and skip the review (R-212, REQ-131 (e), human answer `beads-orch-gu8ff.18` option C). Mini changes, standalone tickets and repos without integration branches keep today's behaviour.
- **Ticket reviews (REQ-705).** A ticket of such a change gets its role's normal `review_role`. `security-sensitive` no longer swaps its reviewer. Everywhere else, the swap stays as today.
- **The review ticket (REQ-706).** orch files `Security review of change <name> (round <n>)` below the epic with `role:<security_review_role>` and the epic's `change:` label. It runs read-only in a worktree at the integration branch's head. orch recognises it by the change record, never by a label. Its description lists the change's tickets and the REQ/SREQ ids they and the change folder name.
- **A change-level prompt (REQ-707).** `change-security-review.md` with a new first line: the subject is the change (`$BASE...$BRANCH`), the input is the change folder, the threat model and the listed ids. The result fields stay those of `security-review.md`.
- **Approval (REQ-708).** An approved review moves the change on to its archive or its change merge, once nothing below the epic is open. New threats are filed in the change as today.
- **Findings (REQ-709).** A review with `changes_requested` files one planning ticket below the epic. Its description holds the findings as an escaped JSON block. The planner creates the fix tickets with role and test command, below the epic. When nothing below the epic is open, the next round is filed.
- **Bounded rounds (REQ-710).** After `general.max_review_rounds` rounds with `changes_requested`, the epic gets `needs-human`. Removing it starts a fresh round.
- **Compatibility and safety (REQ-711).** A record without the new field reads as "no review yet". Changes already at `archive` or `change-merge` are not reviewed again. Every step catches and logs its errors and never stops the loop.
- **Flow.** The change level gains the node `security-review` between `tickets` and `archive`/`change-merge` (modified `flow-engine` REQ-688, `change-integration` "A finished change is merged once" and the new-threat requirement).
- **Docs.** ADR-0165, the guide page `docs/guide/how/threat-modelling.md` and the feature `threat-modelling` (the new prompt), `docs/agents/security-reviewer.md`, `docs/agents/architect.md`, the planner prompt, the configuration reference and template comments for `security_review_role`, `docs/architecture.md`, and a `changed` fragment.

New:
- state: the change record field `security_review` (current round, its ticket, its planning ticket, the last status);
- change-level node `security-review` and its edges;
- bundled prompt: `change-security-review.md`;
- prompt placeholder: `$CHANGE` (the change folder) for that prompt.

Changed meaning, no new key: `general.security_review_role` names the reviewer of the change security review in repos with integration branches, and still the per-ticket reviewer elsewhere. An empty value turns both off, as it turns off the per-ticket review today.

No new `orch.toml` key, result-file field, CLI command, hook event, Beads label or dependency.

Out of scope:
- Per-operator review levels (`beads-orch-njiqa`), which this candidate blocks.
- Splitting the security documents (`beads-orch-0wzw`).
- A change security review for mini changes (`replan/<ticket>`). Their final ticket's review already covers the whole mini change, and the per-ticket swap stays for them.
- A change security review in repos without integration branches. There is no single diff before the base branch, so the per-ticket review stays.
- Re-reviewing after a base sync merges the base branch into the integration branch. The review's diff is `$BASE...$BRANCH`, so base commits are not the change's own work.
- Cross-family selection against the change's implementation runs. The change review uses its role's tool order as a review without a reviewed run.

## Capabilities

### New Capabilities

- `change-security-review`:
  - A change with an integration branch gets one change security review (REQ-704).
  - Tickets of such a change get their normal review (REQ-705).
  - orch files the change security review ticket (REQ-706).
  - The change security review has its own bundled prompt (REQ-707).
  - An approved change security review lets the change go on (REQ-708).
  - Findings become planned tickets inside the change (REQ-709).
  - Change security review rounds are bounded (REQ-710).
  - The change security review is compatible and never stops the loop (REQ-711).

### Modified Capabilities

- `flow-engine`: "The engine makes every change-level transition" (REQ-688) names the security review filing among the effects.
- `change-integration`: "A finished change is merged once" waits for an approved change security review where one is due; "A new threat from a change's security review is filed in the change" covers the change security review.

## Impact

- **Code:**
  - `flowdef.py`: the node `security-review`, its edges and the flag `security-review`.
  - `specs.py` (`sync_specs`) and `app/changeflow.py`: the due check, the effects that file a round, move on after approval and hold at the bound.
  - `kinds.py`: no per-ticket swap for tickets of a reviewed change (`process_work`, the `process_review` fallback check); the change review path of `process_review` (read-only worktree, result handling, planning ticket).
  - `services/` (new pure helper module for the due rule, the description texts and the id extraction), `store`/state for the record field.
  - `prompts/change-security-review.md` (new), `prompts/planner.md`; `tests/fakes/agent` recognises the new first line.
  - `doctor.py`: the security reviewer role check also covers the change review.
- **Tests:** unit tests for the pure helper, the flow definition and the prompt; integration tests for filing, approval, findings and the bound with the fake `bd` and fake agent; one e2e test of a change with an integration branch through to the change merge.
- **Invariants:** no push, no tag. The review merges nothing; the base branch still moves only by the change merge through `merge_into`. Agent output becomes ticket text only inside an escaped JSON block, and only orch sets labels, parents and the role of the tickets it files. The loop never stops on an error of these steps.
