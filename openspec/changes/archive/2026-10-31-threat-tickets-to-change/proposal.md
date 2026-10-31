# Proposal

## Why

- **Threat tickets of a change land on `develop`.** `kinds._file_new_threats` files every `new_threats` entry of a security review as an "Update threat model" ticket with only `role:security-arch` (or `role:system-security-arch`) and `branch:docs`. It has no parent and no `change:` label, so `gitops.change_of` finds no change for it. It is based on `develop` and merged into `develop`, even when the reviewed ticket belongs to a change that runs on an integration branch (ADR-0019). The threat usually concerns the change's own new code.
- **Observed base conflicts.** `docs/security/threat-model.md` and `docs/security/security-requirements.md` conflicted four times between 2026-10-30 and 2026-10-31 00:16 when `develop` was merged into an integration branch:
  - gate-backends (`beads-orch-9xoo.23`);
  - gate-command-field (`beads-orch-os2m.22`);
  - state-in-beads itself (`beads-orch-yk3w.19`);
  - gate-command-field again (`beads-orch-os2m.23`), 6 minutes after `beads-orch-mdcb` was merged into `develop` (00:10) and right after `os2m.22` had resolved the previous conflict.
- **Two of them came from a change's own reviews.** The threat tickets `beads-orch-23g7` and `beads-orch-mdcb` came out of state-in-beads' security reviews (`beads-orch-yk3w.8.3`). Their threat-model updates reached `develop` while state-in-beads and gate-command-field were still running and both edited the same files.
- **Each conflict costs a resolution.** With `integration_conflict_role` set, each one is a merge-resolve agent run plus its gates, and the change is held until it is merged (change-integration, "The integration branch follows the base branch"). The candidate estimates 15–25 minutes per conflict; this is not measured here. The Workflow follow-up counts the conflicts after the release.
- **No saving is claimed.** The change moves work, it does not remove it: a change merge now also waits for the threat tickets filed by its own reviews (design Decision 3).

This change files a threat ticket from the security review of a change's ticket inside that change: below the change's epic, with the change's label, so it is built on and merged into the integration branch and reaches `develop` with the change merge. A threat the reviewer marks as pre-existing (in code the change did not add or change), a system-wide threat filed in the system repo, and a threat from the review of a ticket outside any change go to the base branch as today.

Candidates: beads-orch-qxxo

## What Changes

- **Routing.** When the reviewed ticket belongs to an integration change (`gitops.change_of`, held changes included), `_file_new_threats` creates the "Update threat model" ticket in the reviewed ticket's database with `parent` the change's epic, the epic's `change:` label, `role:security-arch` and `branch:docs`, and does not inherit the epic's other labels. orch then treats it as a member of the change: it starts from and is merged into the integration branch.
- **Pre-existing threats.** A `new_threats` entry may carry `"pre_existing": true`. orch reads it only as the JSON value `true`; any other value counts as absent. Such a threat is filed as today, on the base branch. `security-review.md` tells the reviewer when to set it.
- **Unchanged:** a threat with `"system": true` in a multi-repo workspace goes to the system repo with `role:system-security-arch`; a threat from the review of a ticket that belongs to no integration change, or in a repo without `integration_branches`, gets no parent and no `change:` label. The ticket title, description, role, priority and type stay as they are. orch still reads no rating.
- **Log.** The log line names the target: `<review>: new threat → <db>/<id> (change <name>)` for a change member, today's line otherwise.
- **Docs:** the new ADR, `docs/architecture.md` (result-file field `new_threats[].pre_existing`), `docs/reference/result-file.md` if it lists `new_threats`, `docs/security/threat-model.md` (SR7 and the trust table row of the result fields), `docs/security/dfd.md` (F69/F70), `docs/security/security-requirements.md` (index lines), the bundled `security-review.md`; an `added` and a `changed` fragment.

New result-file field: `new_threats[].pre_existing` (optional boolean; older orch versions ignore it). No new `orch.toml` key, state field, step name, journal field, hook event, kind, label, CLI command or option, or dependency.

The change is not breaking: `orch.toml`, `state.json` and every existing result-file field keep their meaning. Workspaces with integration branches see threat tickets of a change below its epic instead of at the top level (`changed` fragment).

Out of scope:
- The architect's `new_mitigations` ("Plan security measures" tickets, `_plan_mitigations`). They plan new work and stay at the top level.
- Threat tickets filed before this change, including open ones; they keep their base.
- Changes without integration branches: their tickets merge into the base branch anyway.
- Moving a threat ticket into or out of a change after it was filed; a human can still relabel or reparent it.
- Avoiding conflicts in `docs/security/` between two changes that both edit it; that is the job of the integration branch sync and its resolver.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `change-integration`: a new threat from the security review of a change's ticket is filed in that change (REQ-428, added).
- `threat-modelling`: the security review marks threats in code the change did not add or change as pre-existing (REQ-429, added).

## Impact

- **Code:** `kinds.py`: `_file_new_threats` gets the state `s` (optional, so its existing callers in tests keep working) and uses `gitops.change_of` and the epic's `change:` label; `process_review` passes `s`. `prompts/security-review.md`: step 4 names `pre_existing`; its first line, run rules, result JSON example and completeness rule stay unchanged.
- **Tests:** offline. `tests/integration/test_req_single_repo_followups.py` gains the change cases with the fake `bd` and a planned change record; `tests/unit/test_prompts.py` checks the new prompt text. The existing REQ-58 tests pass unchanged.
- **Invariants:** no push, tag or branch move is added; merges still go only through `merge_into`. Hooks never stopping the loop is untouched. Agent output stays data: `pre_existing` is compared with `True`, the change and epic come from orch's state, never from the result file.
