# Design

## Context

The decisions rely on these facts (`src/beads_orch/kinds.py`, `gitops.py`, `specs.py`, `prompts/security-review.md`; ADR-0019, ADR-0041, ADR-0044):

- **Filing today.** `kinds.process_review` calls `_file_new_threats(db, rid, tid, impl, res)` after every review result with status `approved` or `changes_requested`. For each `new_threats` entry it calls `bd_create(target, "Update threat model: <text[:50]>", <description>, [f"role:{trole}", "branch:docs"], impl priority, itype="chore")`. The target is `C.system` with `system-security-arch` when the entry has `"system": true` and the system repo is system-level, else the review's database with `security-arch`. No parent, so `bd_create` inherits no labels.
- **Change membership.** `gitops.change_of(db, tid, s, held)` returns the open integration record `(key, rec)` whose plan lists `tid` or whose `rec["epic"]` is `root_of(tid)`. Records with `done` are skipped, `blocked` ones unless `held`. `ticket_base` and `ticket_worktree` use it, so a ticket below the epic starts from and merges into the integration branch.
- **Precedents.** The archive ticket (`specs.sync_specs`) is created with the epic as parent, `change_label(...)`, `branch:docs` and `inherit_labels=False`. The resolution ticket (`gitops._create_resolution`) takes the epic as parent and the epic's `change:` label. Review tickets get `_change_labels(impl)`.
- **Finishing a change.** `specs.sync_specs` waits while the epic has an open descendant other than the archive ticket (`_late_children`), and `_change_merge` sets `rec["change_merge"]` to `"pending"` before the epic merge. A threat ticket below the epic therefore holds the change merge until it is closed.
- **The review prompt.** `security-review.md` step 4 defines `new_threats`. The threat-modelling spec pins its first line, run rules, result JSON example and completeness rule.

Goals:
- A threat about a change's code is written on the change's integration branch and reaches the base branch with the change merge.
- A threat about code already on the base branch is still written on the base branch.

Non-goals: `new_mitigations`, existing threat tickets, changes without integration branches, conflicts between two changes in `docs/security/` (proposal, Out of scope).

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. `orch-agent ids` reserved REQ-428 and REQ-429 (class `spec`) and ADR-0084. No new risk id is needed (Risks).

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-428 | A new threat from a change's security review is filed in the change | change-integration | ADDED |
| REQ-429 | The security review marks pre-existing threats | threat-modelling | ADDED |

## Decisions

### Decision 1: Membership comes from orch's change record

`_file_new_threats` takes the state `s` as an optional keyword argument. When `s` is given, the entry is not routed to the system repo and `gitops.change_of(db, tid, s, held=True)` returns a record that has an `epic` and no `change_merge` yet, the threat ticket is a member of that change. A held (blocked or in conflict) change is included: the ticket waits with the change's other tickets, which is where it has to land anyway.

Rejected: route by the reviewed ticket's `change:` label alone, as the candidate suggests. Labels are agent-writable (threat model, flow F9) and a label without an integration record does not change the base; the record is orch's own state and is the rule every other ticket of the change already follows.

### Decision 2: Below the epic, with the epic's change label, no inherited labels

A member threat ticket is created with `parent` the record's epic, the labels `role:security-arch`, `branch:docs` and the epic's `change:` label when it passes `change_value_ok`, and `inherit_labels=False`. Title, description, priority and type stay as today. The log line adds ` (change <name>)`, `<name>` being the last path component of the record's folder.

Rejected: only add the `change:` label without a parent. `change_of` recognises members by the plan list or the epic, not by labels, so the ticket would still start from the base branch. Rejected: inherit the epic's labels. The epic may carry labels such as `security-sensitive` or approval labels that would change the threat ticket's review and approval; the archive ticket avoids that the same way.

### Decision 3: The change merge waits for its threat tickets

No new rule: `_late_children` already holds the change merge while a ticket below the epic is open. The threat ticket is a docs ticket of one agent run plus its review, and the change cannot reach the base branch without the threat-model update it caused.

Rejected: exempt threat tickets from the wait (like the archive ticket). They would then be left on a deleted integration branch after the change merge.

### Decision 4: `pre_existing` keeps a threat on the base branch

A `new_threats` entry that is an object with `"pre_existing": true` (the JSON value `true`, nothing else) is filed as today, without parent and change label. `security-review.md` step 4 says: set `"pre_existing": true` when the threat is in code or a flow the change does not add or change. The result JSON example stays unchanged, so the threat-modelling requirement "Security reviews do not chain" is not modified.

Rejected: let the security architect move the ticket later. The architect runs on the branch it was given; a move after creation needs a new orch command. Rejected: decide by the diff's paths. A threat can name a flow that the diff does not touch textually.

### Decision 5: Everything else stays

System-wide threats in a multi-repo workspace go to `C.system` with `role:system-security-arch` (REQ-58 (b)); in single-repo mode they go to the review's repo as today and follow Decisions 1–4 there (REQ-58 (a)). `new_mitigations` stay top-level. orch still reads no rating.

## Invariants

- **No push, no tag, branches move only through `merge_into`:** untouched. The threat ticket is merged into the integration branch like every other member, and the integration branch reaches the base branch through the existing change merge and its approval rules.
- **Hooks never stop the loop:** no hook event is added.
- **Agent output is data:** `pre_existing` is compared with `True`; the epic and the change name come from `s["specs"]` and the epic's labels, never from the result file. The threat text stays in the description only.

## Risks

- **A reviewer marks a change's threat as pre-existing, or leaves it unmarked.** Either way the ticket lands where all threat tickets land today, or in the change. That is no target orch did not use before, so no new trust-boundary crossing and no risk id; the SR7 row of the threat model gets a lettered note.
- **More threats per change hold its merge longer.** The reviews do not chain (threat-modelling), and a threat ticket is one docs ticket with its review. The Workflow follow-up measures the wait.
- **Two changes still both edit `docs/security/`.** Their conflicts stay possible and are resolved at the second change's base sync; this change only stops the updates that reach the base branch while their own change runs.

## Migration

None. Open threat tickets keep their base. `orch.toml` and `state.json` are unchanged; an older orch ignores `pre_existing`.
