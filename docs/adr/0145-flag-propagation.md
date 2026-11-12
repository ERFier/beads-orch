# ADR-0145: Priority, the expedite mark and the release flag are carried from a parent to its units by one policy, one subscriber and one per-pass worker

Status: Accepted · Date: 2026-11-07 · Candidate `beads-orch-ajoz` (coverage: partial) · Ticket `beads-orch-k8jiq.3` · Spec `openspec/changes/flag-propagation` · Capabilities `flag-propagation` (REQ-667 to REQ-672) and `release-pipeline` (REQ-514 modified) · Implements step A3 of [ADR-0119](0119-target-architecture.md) (Decision 2, domain events and subscribers) · Amends [ADR-0103](0103-release-pipeline.md) Decision 6 (the flag is set by `orch release after` or carried by orch), [ADR-0111](0111-expedite-ranking.md) (the change ticket's mark is carried by the worker) and [ADR-0129](0129-event-reactions.md) Decision 1 (subscriber list) · Builds on [ADR-0122](0122-events-outbox.md) (A1, the outbox and `UnitCreated`/`ChangePlanned`), [ADR-0129](0129-event-reactions.md) Decision 2 (durable requests, per-pass worker), [ADR-0133](0133-merge-service.md) (event versions), [ADR-0138](0138-admission-manager.md) (`change_merge_priority`) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0166](0166-debt-framework.md) (D1): test-debt candidate gets priority 1 unless the propagated priority is higher.

## Context

This is step A3 of the architecture rework the user approved on 2026-11-05 (~08:20 UTC, [ADR-0119](0119-target-architecture.md)). `docs/architecture-target.md` lists A3 (`beads-orch-ajoz`): priority, the expedite mark and the release flag are carried from a parent to the units created for it, by one policy. Migration rule 1 asks the step to remove the old paths it replaces. A3 is the last step of the pinned order (migration rule 4).

**A candidate's release flag is lost** (user decision 2026-11-05 ~00:35 UTC, `beads-orch-t9sf`, closed as covered by `beads-orch-ajoz`). `orch release after <candidate>` sets `release_after_merge` on an open candidate, but the flag is read only from the row of a merged ticket (`app/reactions.release_trigger`, `state.flagged`). The change ticket the pipeline creates for the batch carries no flag, and `close-candidates` closes the candidate. The user wanted "release after `rfya`" and had to wait for `rfya`'s epic to exist before setting the flag.

**Code facts** (develop `97275079`, 2026-11-07, `grep`):

- **Priority literals.** The change ticket is created with the literal `2` in `pipeline._create_proposal` and `specs._change_ticket`, the propose ticket with `2`, the plan ticket with `1` (`specs.plan_change`), whatever the candidates' priorities are. The planner creates the planned tickets with `-p 2` (`prompts/planner.md`). The bug batch epic takes the best member priority in `candidates._apply_bug_batch`.
- **Change merge priority** (`beads-orch-hfyu`). `gitops.merge_priority` (over `services.admission.change_merge_priority`: the epic's priority or the best of the change's tickets, 0 when an expedite mark covers the change) is called at 4 sites in 2 modules: the archive ticket in `specs.sync_specs` (twice), and the test-debt ticket and the resolution ticket in `gitops`. `gitops.raise_priority` raises an open archive ticket on every pass. The test-debt and resolution tickets are never raised: the rule already drifted.
- **Expedite.** `pipeline._carry_expedite` writes the mark of the change ticket inline in the `propose` step (`beads-orch-xcpp`, [ADR-0111](0111-expedite-ranking.md) Context): one ticket mark right before the first mark of a candidate of the batch, at most once, logged as `expedite: <candidate> -> change <ticket>`. The tree rule of "Expedited tickets go first" then covers the propose, plan and planned tickets below the change ticket. `admission.batch_marked` covers a bug batch through a mark on a member.
- **Release flag.** Read only from the merged row by `app/reactions.release_trigger` (`state.flagged`, exact `"true"`). Nothing carries it.
- **Events.** `UnitCreated` (with `parent`) and `ChangePlanned` are defined in `core/events.py` (A1, [ADR-0122](0122-events-outbox.md)) but published nowhere.

**No saving is claimed.** The change adds one outbox entry per created unit and per planning, and one `carries` request each. The Workflow follow-up of `openspec/changes/flag-propagation/tasks.md` checks the count of `bd` calls per pass.

**Coverage.** `beads-orch-ajoz` is covered partially: listing pending release flags, including those on candidates, in `orch release` or `orch status` (asked in the covered `beads-orch-t9sf`) stays for a later candidate.

Goals: one policy decides what a created unit inherits from its parent; one subscriber and one worker apply it; the creation sites take their first priority from the policy; `_carry_expedite`, `merge_priority` and `raise_priority` are removed; the candidate's release flag reaches the change ticket and a member's flag reaches the bug batch epic.

Non-goals (out of scope):

- Listing pending release flags in `orch release` or `orch status` (Coverage).
- The admission priority of a waiting unit (REQ-572) and `services.admission.change_merge_priority`: admission reads priorities, it carries none. The policy reuses `change_merge_priority`.
- Mini changes: a replanned ticket keeps its own flag, priority and mark, and it is the merging unit (`beads-orch-t9sf`).
- Work packages, defect fixes, mitigation plans and threat tickets: they take their parent ticket's priority by `i.get("priority", 2)` in `kinds`, without change, release flag or expedite semantics; moving them needs its own candidate.
- Lowering a priority: the policy never lowers one, also when the source is lowered later.
- New event types or fields.

## Decision

### Decision 1: One pure policy in `services/propagation.py`

`carry(role, parent, sources, marks) -> Carry` holds the whole table. `Carry` has `priority` (int or None), `mode` (`set` for the first priority at creation, `raise` afterwards), `standing` (re-applied each pass while the child is open), `expedite` (the source id whose mark the new mark goes before, or None) and `release` (the first flagged source id, or None). The inputs are plain values (priorities, flags, marks) gathered by the caller; the module imports only `core` and `services.admission.change_merge_priority`.

| Role of the created unit | Parent, sources | Priority | Standing | Expedite | Release flag |
|---|---|---|---|---|---|
| change ticket of a batch | proposal, open candidates | best usable candidate priority, 2 when none | no | before the first candidate mark | first flagged candidate |
| propose ticket, plan ticket | change ticket | better of today's literal (2, 1) and the change ticket's | no | tree rule (no mark) | no |
| planned ticket (`ChangePlanned`) | change ticket | raised to the change ticket's | no | tree rule | no |
| archive, test-debt, resolution ticket | change | change merge priority (`beads-orch-hfyu`) | yes | tree rule | no |
| bug batch epic | bug batch, members | best usable member priority, 2 when none | no | `batch_marked` (no mark) | first flagged member |

A priority that is not an int 0 to 4 is ignored, as in `change_merge_priority`. `raise` never lowers.

Rejected: **keeping each rule at its creation site and only moving the writes.** The candidate asks for one policy; the `beads-orch-hfyu` rule already drifted (the test-debt and resolution tickets are never raised).

### Decision 2: The creation site publishes; its first priority comes from the policy

Each site of the table calls `carry(...)` for the priority it passes to `ensure_ticket`/`create_child`, then publishes `UnitCreated` (unit: the created unit; `parent`: the parent unit; `data`: `ticket` = the Beads id, `role`, `sources` = comma-separated source ids or empty). `specs.record_plan` publishes `ChangePlanned` (unit `change:<db>:<name>`, `data`: `epic`, `tickets` = the newly recorded ids). Event versions follow [ADR-0122](0122-events-outbox.md) Decision 4 / [ADR-0133](0133-merge-service.md) as for every other event. A failed publish is logged and never fails the creation (REQ-667).

Rejected: **creating with a placeholder and letting the worker set the priority.** It costs one `bd update` per created unit and shows the placeholder for up to one pass.

### Decision 3: The subscriber records, the worker writes ([ADR-0129](0129-event-reactions.md) Decision 2)

The subscriber `flag-propagation` (on `UnitCreated` and `ChangePlanned`, registered after `follow-up`) writes one request per target ticket into the new top-level `state.json` section `carries` through `state._rewrite_state`: key `<db>:<ticket>`, record `{db, ticket, role, parent, sources, at}`. `carries` joins `_DICT_SECTIONS`, so the pass's later `save_state` adopts it.

`app/propagation.apply(s)` runs once per pass for every repo after the spec sync and before dispatch. For each request it reads the parent and source rows, calls `carry`, then:

- priority: `set_priority` when `raise` and the target's priority is worse, logging `<ticket>: priority <old> -> <new> (from <parent>)`;
- expedite: inserts the mark into `s["expedited"]` with today's rule and log line (`expedite: <candidate> -> change <ticket>`);
- release flag: `set_metadata(db, ticket, release_after_merge, "true")` with `read_back_metadata`, logging `<ticket>: release flag carried over from <id>`; a repo without issue metadata logs `flags: <ticket> not carried: no issue metadata` and drops that part.

A request is dropped when it is applied and not standing, or when its ticket is closed. A failure logs `flags: <ticket> not carried: <why>; retried next pass` and keeps the request (REQ-668).

Rejected: **writing in the subscriber.** At-most-once delivery would lose a carry on a `bd` failure, and the subscriber would write `expedited`, a list section that `save_state` does not merge per entry.

### Decision 4: Standing requests replace `raise_priority`

The archive, test-debt and resolution requests stay while their ticket is open, so a later rise of the change (epic priority, a ticket of the change, an expedite mark) reaches them at the next pass, as `raise_priority` does today for the archive ticket. Re-reading costs the same `bd show` calls that `merge_priority` and `raise_priority` make today for the archive ticket, plus the same for the other two when they exist.

Rejected: **a new event for a priority change.** A priority set with `bd update` or a mark set with `orch expedite` happens outside orch's units; the pass is the only place that sees it.

### Decision 5: The release flag is carried once, at creation

The flag is read from the sources when the request is applied, and copied once. Removing it from a candidate or member later does not remove it from the target; `orch release after --off <target>` does (`beads-orch-t9sf`). For an open `openspec-candidate`, `orch release after` prints `<id>: a release starts after the change that takes it merges` (REQ-514 modified); the stored value and the refusals are unchanged. The release trigger is still written only by the `release-trigger` subscriber from the merged row (REQ-599); the carried flag is on that row.

Rejected: **reading the candidates' flags at the change merge.** The candidates are closed by then (`close-candidates`), and the release trigger reads only the merged row (REQ-599).

### Decision 6: An AST guard for the old paths

`tests/unit/test_flag_propagation_boundary.py` finds no definition of `_carry_expedite`, `merge_priority` or `raise_priority`, no `set_metadata` with `RELEASE_AFTER_KEY` outside `cli.py` and `app/propagation.py`, no assignment to `s["expedited"]` outside `cli.py`, `loop._prune_expedited` and `app/propagation.py`, and no int literal as the priority argument of `ensure_ticket`/`create_child` at the sites of the table (REQ-672).

Rejected: **relying on review;** the archive priority literal came back before (`beads-orch-hfyu`).

### What this amends

- [ADR-0119](0119-target-architecture.md) Decision 2: this ADR implements step A3; `UnitCreated` and `ChangePlanned` get their first publishers and subscriber.
- [ADR-0103](0103-release-pipeline.md) Decision 6: the flag is set by `orch release after` or carried by orch (to a change ticket from an open candidate of its batch, to a bug batch epic from a member); `orch release after` on an open `openspec-candidate` names the change that takes it.
- [ADR-0111](0111-expedite-ranking.md): the change ticket's mark (`_carry_expedite`, `beads-orch-xcpp`) is carried by the worker `app/propagation.apply`, with the same rule and log line; `_carry_expedite` is removed.
- [ADR-0129](0129-event-reactions.md) Decision 1: the subscriber list gains row 6, `flag-propagation` on `UnitCreated` and `ChangePlanned`, registered after `follow-up`.

## Requirements

| Id | Requirement | Capability | Delta |
|----|-------------|------------|-------|
| REQ-667 | Units created for a parent publish events | flag-propagation | ADDED |
| REQ-668 | One subscriber records carries and each pass applies them | flag-propagation | ADDED |
| REQ-669 | Priority is carried from the parent | flag-propagation | ADDED |
| REQ-670 | The expedite mark is carried to the change ticket | flag-propagation | ADDED |
| REQ-671 | The release flag is carried to the change ticket and the bug batch epic | flag-propagation | ADDED |
| REQ-672 | No carry is written inline | flag-propagation | ADDED |
| REQ-514 | The release-after-merge flag (the output for an open candidate names the change that takes it) | release-pipeline | MODIFIED |

New contract surface:

- state: the top-level section `carries` (request key `<db>:<ticket>` → record `{db, ticket, role, parent, sources, at}`);
- subscriber: `flag-propagation`, registered after `follow-up`;
- events published: `UnitCreated` (data `ticket`, `role`, `sources`) and `ChangePlanned` (data `epic`, `tickets`);
- feature: `flag-propagation` (built in, on by default, no key);
- log lines: `<ticket>: priority <old> -> <new> (from <parent>)`, `<ticket>: release flag carried over from <id>`, `flags: <ticket> not carried: <why>; retried next pass`.

No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field, journal line type, notification event or dependency.

## Invariants

- **No push, branch moves only through `merge_into`:** untouched; the worker reads Beads and writes priorities, one metadata key (`release_after_merge`) and `state.json` (`expedited`, `carries`). No tag is created or moved.
- **A plugin hook never stops the loop:** the bus catches the subscriber ([ADR-0122](0122-events-outbox.md) Decision 5); the worker catches each request's failure.
- **Untrusted data:** ticket rows are read only for an int priority 0 to 4 and the exact string `"true"`; `data` holds ids that are checked with `id_ok` before any `bd` call. No ticket text becomes an argument.
- **No runtime dependency** ([ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md)): both new modules use the standard library only.
- **Layers** ([ADR-0119](0119-target-architecture.md) Decision 6): `services/propagation.py` imports only `core` and `services.admission`; `app/propagation.py` may import legacy modules (`state`, `beads`, `config`), as `app/reactions.py` does.

## Consequences and risks

- **More `bd` calls per pass** for standing requests of the test-debt and resolution tickets, which are raised for the first time. Mitigation: they exist only while a change waits for its merge; the Workflow follow-up counts the calls.
- **Visible priority change.** Change tickets now take their candidates' priority, and planned tickets of a P0 or P1 change are raised. This is what the candidate asks; the guide page `docs/guide/how/flag-propagation.md` and the `feature` fragment say it.
- **Expedite mark one pass later at most** when the request is written after the pass's worker ran. The tree rule and REQ-575 read the candidate's own mark meanwhile, so the batch is not delayed.
- **Sites moved by earlier steps.** The sites are named as on develop `97275079`; where B3 (`beads-orch-un4i`), F2 or F3 moved one before this change is implemented, the task follows the move.
- **Security:** no new subprocess, git operation, push or plugin-loading path. The new parsed input is orch's own `state.json` (`carries`) and the event `data`; a bad stored entry is skipped and logged ([ADR-0122](0122-events-outbox.md) Decision 8). The requirement-index lines are the security architect's ticket of this change; no risk id is added.

## Implementation guidance

Order (one ticket each, from `openspec/changes/flag-propagation/tasks.md`):

1. **Policy** — `src/beads_orch/services/propagation.py` (new):
   - `Role = Literal["change-ticket", "propose", "plan", "planned", "archive", "test-debt", "resolution", "bug-batch-epic"]`.
   - `@dataclass(frozen=True) class Carry: priority: int | None; mode: Literal["set", "raise"]; standing: bool; expedite: str | None; release: str | None`.
   - `@dataclass(frozen=True) class Source: id: str; priority: object; flagged: bool` and `@dataclass(frozen=True) class Parent: priority: object; ticket_priorities: tuple[object, ...] = (); expedited: bool = False`.
   - `def carry(role: Role, parent: Parent, sources: Sequence[Source], marks: Sequence[str]) -> Carry` with the table of Decision 1; it uses `services.admission.usable_priority` and `change_merge_priority`.
   - Test: `tests/unit/test_propagation.py` (one parametrized test over the table rows, unusable priorities, `raise` never lowering, a second candidate mark, no flagged source); `tests/unit/test_import_boundaries.py` passes.
2. **Events, subscriber, worker, priorities** — the sites publish and take `carry(...).priority`: `pipeline._create_proposal` (change and propose ticket), `specs._change_ticket`, `specs.plan_change`, `specs.sync_specs` (archive), `gitops` (test-debt, resolution), `candidates._apply_bug_batch` (epic); `specs.record_plan` publishes `ChangePlanned`. `src/beads_orch/app/propagation.py` (new): `def subscriber(event: Event) -> None` and `def apply(s: dict[str, Any]) -> None`; `app/events.py` registers `flag-propagation` after `follow-up`; `state.py` adds `carries` to `_DICT_SECTIONS`; `loop.py` calls `apply(s)` once per pass after the spec sync and before dispatch. Remove `gitops.merge_priority`, `gitops.raise_priority` and the `raise_priority` call; their tests move to the policy or the worker with each assertion. Tests: `tests/unit/test_flag_propagation.py`, `tests/integration/test_flag_propagation.py` (`test_req667_…`, `test_req668_…`, `test_req669_…`).
3. **Expedite** — the mark rule in `apply`; remove `pipeline._carry_expedite`; its tests in `tests/unit/test_pipeline_batch.py` move to the worker. Tests: `test_req670_…`; `tests/integration/test_req_expedite.py` passes unchanged.
4. **Release flag** — `set_metadata` with `read_back_metadata` in `apply`; `cli._release_after` prints the candidate line. Tests: `test_req671_…` (the "Release after the change merge" scenario through the `release-trigger` subscriber), `test_req514_…`; `tests/e2e/test_release_pipeline_flow.py` passes unchanged.
5. **Boundary** — `tests/unit/test_flag_propagation_boundary.py` (`test_req672_…`, Decision 6).
6. **Docs** — `docs/guide/how/flag-propagation.md` (new); the built-in feature `flag-propagation` (`keys=()`, `default_on=True`) registered in `app/propagation.py`, and `beads_orch.app.propagation` in `hooks.BUILTIN_FEATURE_MODULES` ([ADR-0095](0095-mechanism-guide.md) Decision 5); `docs/architecture.md` (module map rows, the `carries` state section, the `beads-orch-hfyu` paragraph points to the policy); `docs/architecture-target.md` (A3 done, link this ADR); `docs/extending.md` (the subscriber and its place in the order); fragment `changelog.d/+beads-orch-ajoz.feature.md`.

Error paths:

- A failed publish at a creation site logs the event that was not published; the ticket stays created and recorded.
- A request whose ids fail `id_ok`, or a malformed `carries` record, is dropped and logged.
- A `bd` failure while applying logs `flags: <ticket> not carried: <why>; retried next pass` and keeps the request; a closed target drops it.
- A repo without issue metadata logs `flags: <ticket> not carried: no issue metadata` and drops only the release part.
- A subscriber exception is caught by the bus ([ADR-0122](0122-events-outbox.md) Decision 5).

## Migration

No `orch.toml` change. An older `state.json` has no `carries`; at the first pass after the update the worker adds a standing request for each change record whose recorded archive or resolution ticket is open and has no request, so these tickets keep being raised. An open test-debt ticket filed before the update keeps its priority. Workspaces need no action.

Rollback: an older orch ignores `carries` and raises archive tickets again from `raise_priority`.
