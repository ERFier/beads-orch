# ADR-0084: Threat tickets of a change are filed in the change

Status: Accepted · Date: 2026-10-31 · Candidate `beads-orch-qxxo` · Spec `openspec/changes/threat-tickets-to-change` · Builds on [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (integration branches), [ADR-0041](0041-change-ticket-tree.md) (change ticket tree) and [ADR-0044](0044-threat-model-scope.md) (threat-model scope; Decision 5 puts functional rules into OpenSpec specs)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0165](0165-change-security-review.md) (D1): change security review counts as a member review; threats land below the epic.

## Context

- **Threat tickets of a change land on `develop`.** `kinds._file_new_threats` files every `new_threats` entry of a security review as an "Update threat model" ticket with only `role:security-arch` (or `role:system-security-arch`) and `branch:docs`. It has no parent and no `change:` label, so `gitops.change_of` finds no change for it. It is based on `develop` and merged into `develop`, even when the reviewed ticket belongs to a change that runs on an integration branch (ADR-0019). The threat usually concerns the change's own new code.
- **Observed base conflicts.** `docs/security/threat-model.md` and `docs/security/security-requirements.md` conflicted four times between 2026-10-30 and 2026-10-31 00:16 when `develop` was merged into an integration branch:
  - gate-backends (`beads-orch-9xoo.23`);
  - gate-command-field (`beads-orch-os2m.22`);
  - state-in-beads itself (`beads-orch-yk3w.19`);
  - gate-command-field again (`beads-orch-os2m.23`), 6 minutes after `beads-orch-mdcb` was merged into `develop` (00:10) and right after `os2m.22` had resolved the previous conflict.
- **Two of them came from a change's own reviews.** The threat tickets `beads-orch-23g7` and `beads-orch-mdcb` came out of state-in-beads' security reviews (`beads-orch-yk3w.8.3`). Their threat-model updates reached `develop` while state-in-beads and gate-command-field were still running and both edited the same files.
- **Each conflict costs a resolution.** With `integration_conflict_role` set, each one is a merge-resolve agent run plus its gates, and the change is held until it is merged (change-integration, "The integration branch follows the base branch"). The candidate estimates 15–25 minutes per conflict; this is not measured here.
- **No saving is claimed.** The change moves work, it does not remove it: a change merge now also waits for the threat tickets filed by its own reviews (Decision 3). The Workflow follow-up counts the conflicts in `docs/security/` and the added wait after the release.
- **Code facts the decisions rely on** (`src/beads_orch/kinds.py`, `gitops.py`, `specs.py`, `prompts/security-review.md`):
  - *Filing today.* `kinds.process_review` calls `_file_new_threats(db, rid, tid, impl, res)` after every review result with status `approved` or `changes_requested`. For each `new_threats` entry it calls `bd_create(target, "Update threat model: <text[:50]>", <description>, [f"role:{trole}", "branch:docs"], impl priority, itype="chore")`. The target is `C.system` with `system-security-arch` when the entry has `"system": true` and the system repo is system-level, else the review's database with `security-arch`. No parent, so `bd_create` inherits no labels.
  - *Change membership.* `gitops.change_of(db, tid, s, held)` returns the open integration record `(key, rec)` whose plan lists `tid` or whose `rec["epic"]` is `root_of(tid)`. Records with `done` are skipped, `blocked` ones unless `held`. `ticket_base` and `ticket_worktree` use it, so a ticket below the epic starts from and merges into the integration branch.
  - *Precedents.* The archive ticket (`specs.sync_specs`) is created with the epic as parent, `change_label(...)`, `branch:docs` and `inherit_labels=False`. The resolution ticket (`gitops._create_resolution`) takes the epic as parent and the epic's `change:` label. Review tickets get `_change_labels(impl)`.
  - *Finishing a change.* `specs.sync_specs` waits while the epic has an open descendant other than the archive ticket (`_late_children`), and `_change_merge` sets `rec["change_merge"]` to `"pending"` before the epic merge. A threat ticket below the epic therefore holds the change merge until it is closed.
  - *The review prompt.* `security-review.md` step 4 defines `new_threats`. The threat-modelling spec pins its first line, run rules, result JSON example and completeness rule.

This ADR takes the candidate `beads-orch-qxxo`.

Goals: a threat about a change's code is written on the change's integration branch and reaches the base branch with the change merge; a threat about code already on the base branch is still written on the base branch. Non-goals: the architect's `new_mitigations`, threat tickets filed before this change, changes without integration branches, conflicts between two changes that both edit `docs/security/` (Out of scope).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirements have the reserved ids REQ-428 and REQ-429 (class `spec`). Their Requirement index lines live in `docs/security/security-requirements.md`; this ADR lists them in a plain table. No new risk id is needed (see Risks).

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-428 | A new threat from a change's security review is filed in the change | change-integration | ADDED |
| REQ-429 | The security review marks pre-existing threats | threat-modelling | ADDED |

## Decision

### Decision 1: Membership comes from orch's change record

`_file_new_threats` takes the state `s` as an optional keyword argument (`s: dict | None = None`, so its existing callers in tests keep working); `process_review` passes it. When `s` is given, the entry is not routed to the system repo and `gitops.change_of(db, tid, s, held=True)` returns a record that has an `epic` and no `change_merge` yet, the threat ticket is a member of that change. A held (blocked or in conflict) change is included: the ticket waits with the change's other tickets, which is where it has to land anyway. A change whose merge has started (`change_merge` set) is not a target; the threat is filed as today.

Rejected:

- **Route by the reviewed ticket's `change:` label alone**, as the candidate suggests. Labels are agent-writable (threat model, flow F9) and a label without an integration record does not change the base; the record is orch's own state and is the rule every other ticket of the change already follows.

### Decision 2: Below the epic, with the epic's change label, no inherited labels (REQ-428)

A member threat ticket is created with `parent` the record's epic, the labels `role:security-arch`, `branch:docs` and the epic's `change:` label when it passes `change_value_ok`, and `inherit_labels=False`. Title, description, priority and type stay as today. The log line names the target: `<review>: new threat → <db>/<id> (change <name>)`, `<name>` being the last path component of the record's folder; a non-member keeps today's line.

Rejected:

- **Only add the `change:` label, without a parent.** `change_of` recognises members by the plan list or the epic, not by labels, so the ticket would still start from the base branch.
- **Inherit the epic's labels.** The epic may carry labels such as `security-sensitive` or approval labels that would change the threat ticket's review and approval; the archive ticket avoids that the same way.

### Decision 3: The change merge waits for its threat tickets

No new rule: `_late_children` already holds the change merge while a ticket below the epic is open. The threat ticket is a docs ticket of one agent run plus its review, and the change cannot reach the base branch without the threat-model update it caused.

Rejected:

- **Exempt threat tickets from the wait** (like the archive ticket). They would then be left on a deleted integration branch after the change merge.

### Decision 4: `pre_existing` keeps a threat on the base branch (REQ-429)

A `new_threats` entry that is an object with `"pre_existing": true` (the JSON value `true`, compared with `is True`; any other value, such as `"yes"` or `1`, counts as absent) is filed as today, without parent and change label. `security-review.md` step 4 says: set `"pre_existing": true` when the threat is in code or a flow the change does not add or change; orch files such a threat on the base branch and every other one with the change. The prompt's first line, run rules, result JSON example and completeness rule stay unchanged, so the threat-modelling requirement "Security reviews do not chain" is not modified.

Rejected:

- **Let the security architect move the ticket later.** The architect runs on the branch it was given; a move after creation needs a new orch command.
- **Decide by the diff's paths.** A threat can name a flow that the diff does not touch textually.

### Decision 5: Everything else stays

System-wide threats in a multi-repo workspace go to `C.system` with `role:system-security-arch`, no parent and no `change:` label (REQ-58 (b)); in single-repo mode they go to the review's repo as today and follow Decisions 1–4 there (REQ-58 (a)). A threat from the review of a ticket that belongs to no integration change, or in a repo without `integration_branches`, gets no parent and no `change:` label. `new_mitigations` ("Plan security measures" tickets, `_plan_mitigations`) stay top-level. orch still reads no rating.

### Invariants

- **No push, no tag, branches move only through `merge_into`:** untouched. The threat ticket is merged into the integration branch like every other member, and the integration branch reaches the base branch through the existing change merge and its approval rules.
- **Hooks never stop the loop:** no hook event is added.
- **Agent output is data:** `pre_existing` is compared with `True`; the epic and the change name come from `s["specs"]` and the epic's labels, never from the result file. The threat text stays in the description only.

## Implementation guidance

The tasks of `openspec/changes/threat-tickets-to-change/tasks.md` cut this into tickets; each names its tests.

- `src/beads_orch/kinds.py`: `_file_new_threats(db, rid, tid, impl, res, *, s: dict | None = None) -> None`. Per entry: system routing first (unchanged); then, when `s` is given, the entry's `pre_existing` is not `True` and `gitops.change_of(db, tid, s, held=True)` returns `(key, rec)` with `rec.get("epic")` and no `rec.get("change_merge")`, create the ticket with `parent=rec["epic"]`, labels `["role:security-arch", "branch:docs"]` plus the epic's `change:` label if it passes `change_value_ok`, and `inherit_labels=False`; else create it as today. `process_review` passes `s=s`. A failing `bd` call is logged and never stops the loop, as today.
- `src/beads_orch/prompts/security-review.md`: step 4 names `"pre_existing": true`, when to set it and where orch files the threat with and without it. First line, run rules, result JSON example and completeness rule unchanged; the fake agent keeps recognising the role.
- Tests, offline: `tests/integration/test_req_single_repo_followups.py` gains the REQ-428 scenarios (change member, pre-existing, a value other than `true`, ticket outside a change, change merge waits) with the fake `bd` and a planned change record; the multi-repo system scenario where the existing REQ-58 tests live; `tests/unit/test_prompts.py` checks the REQ-429 prompt text. The existing REQ-58 tests pass unchanged. No test is weakened.
- Docs: `docs/architecture.md` (result-file field `new_threats[].pre_existing`), `docs/reference/result-file.md` if it lists `new_threats`, `docs/security/threat-model.md` (SR7 lettered note and the trust-table row of the result fields), `docs/security/dfd.md` (F69/F70), `docs/security/security-requirements.md` (index lines for REQ-428 and REQ-429); fragments `added` (the field) and `changed` (threat tickets of a change below its epic).

## Consequences

- **Contract change for workspaces:** the optional result-file field `new_threats[].pre_existing` (boolean) of the security review. No new `orch.toml` key, state field, step name, journal field, hook event, kind, label, CLI command or option, or dependency.
- **Not breaking:** `orch.toml`, `state.json` and every existing result-file field keep their meaning; `new_threats[].pre_existing` is optional and older orch versions ignore it. **Changed behaviour** (`changed` fragment): in workspaces with integration branches, threat tickets from a change's security reviews appear below its epic instead of at the top level and merge with the change.
- **Customised prompts:** workspaces with their own `security-review.md` should take over the `pre_existing` wording; without it every threat of a change's review is filed in the change.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | A reviewer marks a change's threat as pre-existing, or leaves a pre-existing one unmarked. | Either way the ticket lands where all threat tickets land today, or in the change. That is no target orch did not use before, so no new trust-boundary crossing and no risk id; the SR7 row of the threat model gets a lettered note. |
  | More threats per change hold its merge longer. | The reviews do not chain (threat-modelling), and a threat ticket is one docs ticket with its review. The Workflow follow-up measures the wait. |
  | Two changes still both edit `docs/security/`. | Their conflicts stay possible and are resolved at the second change's base sync; this change only stops the updates that reach the base branch while their own change runs. |

- **Migration:** none; the affected workspaces have no steps to take. Open threat tickets keep their base. `orch.toml` and `state.json` are unchanged; an older orch ignores `pre_existing`. **Rollback:** an older orch files every threat at the top level again; threat tickets already below an epic stay members of their change.
- **Out of scope:** the architect's `new_mitigations`; threat tickets filed before this change, including open ones; changes without integration branches; moving a threat ticket into or out of a change after it was filed (a human can still relabel or reparent it); avoiding conflicts in `docs/security/` between two changes that both edit it (the job of the integration branch sync and its resolver).
