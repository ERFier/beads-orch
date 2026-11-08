# Design

## Context

A1 (ADR-0122) defined six event types; `UnitCreated` (with `parent`) and `ChangePlanned` are published nowhere yet. A2 (ADR-0129) set the pattern for reactions that need `bd`: the subscriber writes a durable request into a `state.json` section, and a per-pass worker does the `bd` work and retries a failure (ADR-0129 Decision 2, the `follow_ups` section).

Today's carries, each in its own place:

- **Priority.** Literals at creation: change ticket 2 (`pipeline._create_proposal`, `specs._change_ticket`), propose ticket 2, plan ticket 1. The change merge priority of `beads-orch-hfyu` (`gitops.merge_priority` over `services.admission.change_merge_priority`: the epic's priority or the best of the change's tickets, 0 when an expedite mark covers the change) for the archive, test-debt and resolution tickets, and `gitops.raise_priority` for an open archive ticket on every pass. The bug batch epic takes the best member priority in `candidates._apply_bug_batch`.
- **Expedite.** `pipeline._carry_expedite` inserts a ticket mark for the new change ticket right before the first mark of a candidate of its batch, at most once, and logs `expedite: <candidate> -> change <ticket>`. The tree rule of "Expedited tickets go first" then covers the propose, plan and planned tickets below the change ticket. `admission.batch_marked` covers a bug batch through a mark on a member.
- **Release flag.** Read only from the merged row by `app/reactions.release_trigger` (`state.flagged`, exact `"true"`). Nothing carries it.

## Goals / Non-Goals

**Goals:** one policy decides what a created unit inherits from its parent; one subscriber and one worker apply it; the creation sites take their first priority from the policy; `_carry_expedite`, `merge_priority` and `raise_priority` are removed; the candidate's release flag reaches the change ticket and a member's flag reaches the bug batch epic.

**Non-Goals:** listing pending flags; admission priorities; mini changes; the `kinds` children (work packages, defect fixes, mitigation plans, threat tickets); lowering a priority; new event types or fields.

## Decisions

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

Rejected: keeping each rule at its creation site and only moving the writes. The candidate asks for one policy; the `beads-orch-hfyu` rule already drifted (the test-debt and resolution tickets are never raised).

### Decision 2: The creation site publishes; its first priority comes from the policy

Each site of the table calls `carry(...)` for the priority it passes to `ensure_ticket`/`create_child`, then publishes `UnitCreated` (unit: the created unit; `parent`: the parent unit; `data`: `ticket` = the Beads id, `role`, `sources` = comma-separated source ids or empty). `specs.record_plan` publishes `ChangePlanned` (unit `change:<db>:<name>`, `data`: `epic`, `tickets` = the newly recorded ids). Event versions follow ADR-0122 Decision 4 / ADR-0133 as for every other event. A failed publish is logged and never fails the creation.

Rejected: creating with a placeholder and letting the worker set the priority. It costs one `bd update` per created unit and shows the placeholder for up to one pass.

### Decision 3: The subscriber records, the worker writes (ADR-0129 Decision 2)

The subscriber `flag-propagation` (on `UnitCreated` and `ChangePlanned`, registered after `follow-up`) writes one request per target ticket into `carries` through `state._rewrite_state`: key `<db>:<ticket>`, record `{db, ticket, role, parent, sources, at}`. `carries` joins `_DICT_SECTIONS`, so the pass's later `save_state` adopts it.

`app/propagation.apply(s)` runs once per pass for every repo after the spec sync and before dispatch. For each request it reads the parent and source rows, calls `carry`, then:

- priority: `set_priority` when `raise` and the target's priority is worse, logging `<ticket>: priority <old> -> <new> (from <parent>)`;
- expedite: inserts the mark into `s["expedited"]` with today's rule and log line;
- release flag: `set_metadata(db, ticket, release_after_merge, "true")` with `read_back_metadata`, logging `<ticket>: release flag carried over from <id>`; a repo without issue metadata logs `flags: <ticket> not carried: no issue metadata` and drops that part.

A request is dropped when it is applied and not standing, or when its ticket is closed. A failure logs `flags: <ticket> not carried: <why>; retried next pass` and keeps the request.

Rejected: writing in the subscriber. At-most-once delivery would lose a carry on a `bd` failure, and the subscriber would write `expedited`, a list section that `save_state` does not merge per entry.

### Decision 4: Standing requests replace `raise_priority`

The archive, test-debt and resolution requests stay while their ticket is open, so a later rise of the change (epic priority, a ticket of the change, an expedite mark) reaches them at the next pass, as `raise_priority` does today for the archive ticket. Re-reading costs the same `bd show` calls that `merge_priority` and `raise_priority` make today for the archive ticket, plus the same for the other two when they exist.

Rejected: a new event for a priority change. A priority set with `bd update` or a mark set with `orch expedite` happens outside orch's units; the pass is the only place that sees it.

### Decision 5: The release flag is carried once, at creation

The flag is read from the sources when the request is applied, and copied once. Removing it from a candidate or member later does not remove it from the target; `orch release after --off <target>` does (`beads-orch-t9sf`). For an open `openspec-candidate`, `orch release after` prints `<id>: a release starts after the change that takes it merges`; the stored value and the refusals are unchanged.

Rejected: reading the candidates' flags at the change merge. The candidates are closed by then (`close-candidates`), and the release trigger reads only the merged row (REQ-599).

### Decision 6: An AST guard for the old paths

`tests/unit/test_flag_propagation_boundary.py` finds no definition of `_carry_expedite`, `merge_priority` or `raise_priority`, no `set_metadata` with `RELEASE_AFTER_KEY` outside `cli.py` and `app/propagation.py`, no assignment to `s["expedited"]` outside `cli.py`, `loop._prune_expedited` and `app/propagation.py`, and no int literal as the priority argument of `ensure_ticket`/`create_child` at the sites of the table.

Rejected: relying on review; the archive priority literal came back before (`beads-orch-hfyu`).

## Invariants

- **No push, branch moves only through `merge_into`:** untouched; the worker reads Beads and writes priorities, one metadata key and `state.json`.
- **A plugin hook never stops the loop:** the bus catches the subscriber (ADR-0122 Decision 5); the worker catches each request's failure.
- **Untrusted data:** ticket rows are read only for an int priority 0 to 4 and the exact string `"true"`; `data` holds ids that are checked with `id_ok` before any `bd` call.

## Risks / Trade-offs

- **More `bd` calls per pass** for standing requests of the test-debt and resolution tickets, which are raised for the first time. Mitigation: they exist only while a change waits for its merge; the Workflow follow-up counts the calls.
- **Visible priority change.** Change tickets now take their candidates' priority, and planned tickets of a P0 or P1 change are raised. This is what the candidate asks; the guide page and the fragment say it.
- **Expedite mark one pass later at most** when the request is written after the pass's worker ran. The tree rule and REQ-575 read the candidate's own mark meanwhile, so the batch is not delayed.

## Migration Plan

No `orch.toml` change. An older `state.json` has no `carries`; at the first pass after the update the worker adds a standing request for each change record whose recorded archive or resolution ticket is open and has no request, so these tickets keep being raised. An open test-debt ticket filed before the update keeps its priority. Rollback: an older orch ignores `carries` and raises archive tickets again from `raise_priority`.
