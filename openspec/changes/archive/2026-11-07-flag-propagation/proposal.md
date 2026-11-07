# Proposal

## Why

- **Step A3 of the approved rework.** The user approved the architecture rework on 2026-11-05 (~08:20 UTC, ADR-0119). `docs/architecture-target.md` lists A3 (`beads-orch-ajoz`): priority, the expedite mark and the release flag are carried from a parent to the units created for it, by one policy. Migration rule 1 asks the step to remove the old paths it replaces.
- **A candidate's release flag is lost (user decision 2026-11-05 ~00:35 UTC, `beads-orch-t9sf`, closed as covered by this candidate).** `orch release after <candidate>` sets `release_after_merge` on an open candidate, but the flag is read only from the row of a merged ticket (`app/reactions.release_trigger`, `state.flagged`). The change ticket the pipeline creates for the batch carries no flag, and `close-candidates` closes the candidate. The user wanted "release after `rfya`" and had to wait for `rfya`'s epic to exist before setting the flag.
- **Code facts (develop `97275079`, 2026-11-07, `grep`).**
  - Priority: the change ticket is created with the literal `2` in `pipeline._create_proposal` and `specs._change_ticket`, the propose ticket with `2`, the plan ticket with `1` (`specs.plan_change`), whatever the candidates' priorities are. The planner creates the planned tickets with `-p 2` (`prompts/planner.md`).
  - Priority of the tickets that hold up a change merge (`beads-orch-hfyu`): `gitops.merge_priority` is called at 4 sites in 2 modules (the archive ticket in `specs.sync_specs`, twice; the test-debt ticket and the resolution ticket in `gitops`), and `gitops.raise_priority` raises an open archive ticket on every pass. The test-debt and resolution tickets are never raised.
  - Expedite: `pipeline._carry_expedite` writes the mark of the change ticket inline in the `propose` step (`beads-orch-xcpp`, ADR-0111).
  - `UnitCreated` and `ChangePlanned` are defined in `core/events.py` (A1, ADR-0122) but published nowhere.

**No saving is claimed.** The change adds one outbox entry per created unit and per planning, and one `carries` request each. The Workflow follow-up checks the count of `bd` calls per pass.

Candidates: beads-orch-ajoz

Coverage: beads-orch-ajoz partial: listing pending release flags, including those on candidates, in `orch release` or `orch status` (asked in the covered `beads-orch-t9sf`) stays for a later candidate

## What Changes

- **Units created for a parent publish events (REQ-667).** The change ticket of a batch, the propose and plan tickets, the archive, test-debt and resolution tickets of a change and the bug batch epic publish `UnitCreated` with their parent and the source ids. `specs.record_plan` publishes `ChangePlanned` with the newly recorded tickets of a change.
- **One subscriber, one worker (REQ-668).** The subscriber `flag-propagation` records a carry request in the new `state.json` section `carries`. Each pass applies the requests through one policy (`services/propagation.py`) and retries a failure at the next pass.
- **Priority (REQ-669).** The change ticket gets the best priority of its batch's open candidates (2 when none is usable). Propose, plan and planned tickets are raised to the change ticket's priority, never lowered. The archive, test-debt and resolution tickets keep the change merge priority of `beads-orch-hfyu`, now also raised on every pass while open (today only the archive ticket). The creation sites take their first priority from the policy; no literal priority stays at these sites.
- **Expedite (REQ-670).** The change ticket gets a mark right before the first expedited candidate's mark, as `_carry_expedite` does today, now from the worker.
- **Release flag (REQ-671).** The change ticket gets `release_after_merge = "true"` when an open candidate of its batch carries the flag, and the bug batch epic when one of its members carries it, with the log line `<ticket>: release flag carried over from <id>`. Removing the flag from the source later leaves the target's flag.
- **`orch release after` on a candidate (REQ-514 modified).** For an open `openspec-candidate` the output says that the flag goes to the change that takes it.
- **No inline carry (REQ-672).** `pipeline._carry_expedite`, `gitops.merge_priority` and `gitops.raise_priority` are removed. An AST test finds no priority, expedite-mark or release-flag write for a created unit outside the worker.
- **Docs.** ADR-0145, the guide page `docs/guide/how/flag-propagation.md`, the built-in feature `flag-propagation`, `docs/architecture.md`, `docs/architecture-target.md` (A3 done), `docs/extending.md` and a `feature` fragment.

New:
- state: the top-level section `carries` (request key → record);
- subscriber: `flag-propagation`, registered after `follow-up`;
- events published: `UnitCreated` (data `ticket`, `role`, `sources`) and `ChangePlanned` (data `epic`, `tickets`);
- feature: `flag-propagation` (built in, on by default, no key);
- log lines: `<ticket>: priority <old> -> <new> (from <parent>)`, `<ticket>: release flag carried over from <id>`, `flags: <ticket> not carried: <why>; retried next pass`.

No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field, journal line type, notification event or dependency.

Out of scope:
- Listing pending release flags in `orch release` or `orch status` (Coverage).
- The admission priority of a waiting unit (REQ-572) and `services.admission.change_merge_priority`: admission reads priorities, it carries none. The policy reuses `change_merge_priority`.
- Mini changes: a replanned ticket keeps its own flag, priority and mark, and it is the merging unit (`beads-orch-t9sf`).
- Work packages, defect fixes, mitigation plans and threat tickets: they take their parent ticket's priority by `i.get("priority", 2)` in `kinds`, without change, release flag or expedite semantics; moving them needs its own candidate.
- Lowering a priority: the policy never lowers one, also when the source is lowered later.

## Capabilities

### New Capabilities

- `flag-propagation`:
  - Units created for a parent publish `UnitCreated` and `ChangePlanned` (REQ-667).
  - One subscriber records carries and each pass applies them (REQ-668).
  - Priority is carried from the parent (REQ-669).
  - The expedite mark is carried to the change ticket (REQ-670).
  - The release flag is carried to the change ticket and the bug batch epic (REQ-671).
  - No carry is written inline (REQ-672).

### Modified Capabilities

- `release-pipeline`: REQ-514 "The release-after-merge flag" (the output for an open candidate names the change that takes it).

## Impact

- **Code:**
  - `services/propagation.py` (new): the pure policy.
  - `app/propagation.py` (new): the subscriber, the per-pass worker, the feature registration; `hooks.BUILTIN_FEATURE_MODULES` gets `beads_orch.app.propagation`.
  - `app/events.py`: registers `flag-propagation` last.
  - `state.py`: `carries` joins `_DICT_SECTIONS`.
  - `loop.py`: calls the worker once per pass.
  - `pipeline.py`: `_create_proposal` publishes and takes its priorities from the policy; `_carry_expedite` is removed.
  - `specs.py`: `_change_ticket`, `plan_change`, `sync_specs` and `record_plan` publish and take the policy's priority; the `raise_priority` call is removed.
  - `gitops.py`: the test-debt and resolution tickets publish and take the policy's priority; `merge_priority` and `raise_priority` are removed.
  - `candidates.py`: `_apply_bug_batch` publishes `UnitCreated` for the epic and takes its priority from the policy.
  - `cli.py`: `_release_after` output for a candidate.
- **Order.** A3 is the last step of migration rule 4. The sites are named as on develop `97275079`; where B3 (`beads-orch-un4i`), F2 or F3 moved one before this change is planned, the task follows the move.
- **Tests:** unit tests for the policy and the subscriber; integration tests for each creation site, the worker and the CLI; the AST guard. The tests of `beads-orch-hfyu`, `beads-orch-xcpp` and the release flag keep their assertions.
- **Invariants:** no push, no branch move, no tag. The worker writes only Beads priorities, the metadata `release_after_merge` and the `expedited` and `carries` state. A subscriber never stops the loop.
