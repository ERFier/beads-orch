# ADR-0180: An attempt pass never stands in for a full merge gate

Status: Accepted · Date: 2026-11-13
Amends: ADR-0175 D2, D3; ADR-0028 D3; ADR-0013 D2, D6
Supersedes: none

Builds on [ADR-0174](0174-adr-threshold.md) (ADR threshold) and
[ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) without changing them. Classes
4 (a project invariant: what guards the base branch) and 5 (narrowing accepted decisions) of
ADR-0174 Decision 1 apply. Ticket `beads-orch-bdpnz.33`, from security finding 1 (Medium) of the
review `beads-orch-bdpnz.18` on the change `gate-selection`.

## Context

[ADR-0013](0013-gate-stages-reuse-and-rerun.md) lets a gate be skipped when the ticket's last green
gate passed on the same tree with the same fingerprint (shell, setup, command); its Decision 6 lets
the merge gate reuse a pass of the attempt gate. [ADR-0028](0028-gate-scope-and-test-debt.md)
Decision 3 adds the scope to the fingerprint for `integration` only and keeps `full` and `attempt`
equal, so that an attempt pass of the repo's full command still saves the full merge gate.
[ADR-0175](0175-gate-selection.md) Decision 2 does the same for `standalone` and keeps "records of
`full` and `attempt` valid"; it rejected storing the scope in the record.

That equality rested on attempt gates running the same tests as a full gate of the same command.
ADR-0175 removes that premise: Decision 5 gives every attempt gate the changed-paths file, and
Decision 8 lets this repo's selector narrow scope `attempt`. Any workspace's command may read the
scope and the changed-paths file, so orch cannot know whether a command narrows. An attempt pass of a
narrowing command on tree T is then reused as the full merge gate of the same ticket into the base on
tree T (base unmoved, same command). The full gate of the base invariant (ADR-0028, as narrowed by
ADR-0175) is met on paper only. Worse, the merge counts that reused pass as a full gate on the base
tip and resets the base-gate count of ADR-0175 Decision 3, so up to N unverified standalone merges are
forgotten. The same reset follows a full-scope merge gate whose command a gate rule
([ADR-0061](0061-path-gates.md)) chose by changed paths, for example a docs-only change merge in this
repo.

Journal of this repo, 2026-10-28 to 2026-11-13: of 491 full merge gates, 1,421 integration merge
gates and 2,350 attempt gates, 0 merge gates and 12 attempt gates had the outcome `reused`; the 12
reused an earlier attempt pass. Attempt gates running `attempt_test_command` (unit and integration
tiers, not yet `--orch-affected`): 248 runs, median 238 s before 2026-11-06 and 331 s after, about
19 h of gate time; all other attempt gates (ticket gate commands) have a median of 3–4 s. A full
merge gate here never reuses an attempt pass, because `attempt_test_command` differs from
`test_command`.

## Decision

1. **An attempt pass is reused only by an attempt gate (amends ADR-0175 D2, ADR-0028 D3, ADR-0013 D2
   and D6).** The reuse fingerprint of scope `attempt` carries its own suffix, as `integration` and
   `standalone` do. Only the fingerprint of scope `full` keeps today's value. A full merge gate, the
   change merge, the release and the base gate reuse only a record that a full-scope gate wrote. The
   suffix is unconditional: it does not depend on the content of the changed-paths file, because a
   command may narrow by the scope alone. The reuse check itself and the record stay as they are;
   ADR-0013 Decision 6 now reads "the merge gate may be skipped when a record written by a merge gate
   of the same scope matches the merge tree and fingerprint". A merge gate that is skipped after a
   refused merge (the case ADR-0013 was written for) still reuses its own full record.
2. **Only an unnarrowed full gate resets the base-gate count (amends ADR-0175 D3).** A merge gate
   resets the count only when it passed with scope `full` and ran, or reused a record of, the repo's
   full command, not a command a gate rule chose. A gate with outcome `reused` meets this only when the
   reused record was itself such a gate; by Decision 1 a full-scope gate can reuse only a full-scope
   record, and a rule-chosen command is chosen again on the same tree, so the condition is the same
   for a run and a reuse. Any other pass (attempt, integration, standalone, rule-chosen) leaves the
   count and the recorded merges unchanged. The base gate itself and the release keep resetting it as
   ADR-0175 Decision 3 says, since both always run the full command.
3. **The selector is unchanged.** This repo's selector keeps narrowing `attempt`, `integration` and
   `standalone` (ADR-0175 D8); the attempt speed-up stays available.

## Rejected alternatives

- **(a) Store the scope, and whether the changed-paths file was `*`, in the gate-pass record.** It
  reverses ADR-0175's rejected alternative and gives the record a second reuse rule beside the
  fingerprint. Since ADR-0175 Decision 5 an attempt file is `*` only when the diff fails, so the extra
  reuse it keeps is almost nil, and it trusts that `*` means "unnarrowed", which a command narrowing by
  scope alone breaks.
- **(b) The suffix only when the attempt got a non-`*` changed-paths file.** Same gain as Decision 1
  with a condition on file content in the fingerprint and the same `*` premise as (a).
- **(c) Stop narrowing scope `attempt` in this repo's selector (amends ADR-0175 D8).** Keeps reuse, but
  only for this repo: another workspace's command can still narrow by scope, so the base invariant
  would rest on a convention of each command. It also gives up the expected attempt speed-up on the
  248 runs (about 19 h) above, to keep a reuse that happened 0 times.
- **(d) Keep reuse and accept the risk in R-130.** Its likelihood is low here (0 reuses), but the
  impact is a base branch that passed only a narrowed gate plus a reset base-gate count, i.e. the
  control of R-215 switched off silently; the fix costs little.
- **Reset the count only after a gate that ran (never after `reused`).** A refused merge re-approved
  on the same tree would no longer reset after a full gate it really passed.

## Consequences and risks

- **Invariant restored:** every merge into the base branch passed a full-scope gate, or a standalone
  gate behind the base gate, and the base-gate count reflects only unnarrowed full gates.
- **Cost, full merge gates:** in workspaces whose attempt command equals the merge command and whose
  base did not move between attempt and merge, the full merge gate now runs where it was skipped: one
  extra full gate per such ticket. In this repo the expected effect is none (0 such reuses in the
  journal window). The change merge of `gate-selection` measures it (ADR-0029) from the `reused`
  journal lines of full merge gates before and after.
- **Cost, attempt gates:** no change in what they run. Attempt-to-attempt reuse keeps working; every
  attempt record written before the upgrade no longer matches once (12 reuses in 16 days here).
- **Cost, base gate:** a docs-only change merge no longer resets the count, so the base gate may run
  sooner than before; this is the intended effect.
- **Transition:** attempt records written before the upgrade still carry the full fingerprint. Shipping
  this in the same change as ADR-0175 Decision 5 means no such record was narrowed by a changed-paths
  file; a command that already narrowed by scope alone before the upgrade keeps the old gap only for
  tickets in flight at the upgrade. Accepted.
- **Security:** the security architect amends REQ-169 (d) (the fingerprint equals today's value for
  `full` only; an attempt record is never reused by another scope) and REQ-749 (the reset condition),
  and updates R-130 (an attempt pass reused as a full gate is a listed cause, controlled by
  Decision 1). REQ-175 (e) is unchanged: the selector never narrows `full`, and now no narrowed pass
  can be reused as `full`.
- **Compatibility:** no configuration key, result field, event or journal field changes. The record
  in the ticket state keeps its shape.

## Implementation notes (2026-11-13)

The plan at this date; not maintained.

- `services/gate.py` `fingerprint`: append the scope for `("attempt", "integration", "standalone")`;
  docstring: "the scope name is appended for every scope except `full`, so only a full pass is
  reused by a full gate". `reusable` unchanged.
- `app/gate.py` `run_gate`: no change to the fingerprint call (it already passes `scope`, which is
  `attempt` for attempt gates). Add a keyword-only `facts: dict[str, bool] | None = None`; on every
  passing return (run or `reused`) of a merge gate set `facts["full"] = plan.scope == "full" and not
  plan.by_rules` (a pass by `gate_rerun` counts: the first run covered the full command); on a
  failure leave it unset. `gate_of` passes it through
  `**kwargs`. `TicketGate.run` passes a fresh dict and returns it in the outcome.
- `ports/gate_runner.py` `GateOutcome`: add `full: bool = False` ("the pass covers the repo's full
  command, unnarrowed"); other runners keep the default.
- `app/merge.py` `_TestedGate.run`: record the tested commit only when `out.passed and out.full`
  (instead of `request.scope == "full"`); `merge_ticket` and `merge_change` keep calling
  `_reset_base_gate` with it. `app/basegate.py` unchanged.
- `tests/affected.py`: unchanged (`NARROWING_SCOPES` stays).
- Tests: `tests/unit/test_gate_service.py` (fingerprint of `attempt` differs from `full`, `full`
  equals the ADR-0013 formula, `integration` and `standalone` unchanged); `tests/unit/test_req_gate_reuse.py`
  (an attempt pass, then a merge gate with scope `full` on the same tree and command: the gate runs,
  journal outcome not `reused`; a second attempt on the same tree: `reused`);
  `tests/integration/test_gate_scope.py` (REQ-169 (d) case of an attempt record);
  `tests/integration/test_basegate_release.py` (a full merge gate chosen by a `base` gate rule and a
  standalone pass leave the count; a full merge gate of `test_command`, run or reused from a full
  record, resets it).
- Docs: `docs/extending.md` "Gate scopes" (reuse only within a scope, `full` reused by `full`),
  `docs/guide/how/gate-selection.md` (what resets the count), a `changed` changelog fragment of the
  implementing ticket (an attempt pass no longer skips the merge gate).
