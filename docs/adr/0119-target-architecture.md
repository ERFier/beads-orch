# ADR-0119: Target architecture: units with state machines, domain events, one merge service, ports and adapters

Status: Accepted · Date: 2026-11-05 · Ticket `beads-orch-7eqh` (groundwork, by hand) · Builds on [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency), [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (merges outside the checkout) and [ADR-0080](0080-flow-show.md) (the flow as data)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0122](0122-events-outbox.md) (D2): provisional event version from the outbox until unit records exist; [ADR-0133](0133-merge-service.md) (D2, D3): epilogue order close, transition, emit; ticket events take saved record version; [ADR-0168](0168-legacy-dissolution.md) (D6, D8): platform layer added, legacy layer emptied by moves; rejected 'move modules first' reversed.

## Context

The user approved a rework of orch's architecture on 2026-11-05 (~08:20 UTC). Facts behind it:

- **Size.** `src/beads_orch` has 40 modules. On 2026-11-01, `cli.py` had 4158 lines, `gitops.py` 3615, `pipeline.py` 2633 and `kinds.py` 1939. Every change runs the whole suite. The full merge gate went from a 460 s median (10-29) to 738 s (11-01) (`beads-orch-2ao6`).
- **Repeated sequences.** Each merge kind repeats parts of the same sequence: sync, gate, approve, merge, close. The release trigger was missing on the change-merge path (`beads-orch-lrgb`). Archive tickets got a hard-coded priority that held back change merges (`beads-orch-hfyu`).
- **Scattered limits.** Work limits are checked in several modules. Bug batches, mini changes and single bugs took no change slot (`beads-orch-rbf5`). Merges that waited for no human still counted against WIP (`beads-orch-axhm`).
- **Status views.** The views classify Beads rows independently, so a planned change without a branch was missing from `orch status` (`beads-orch-5bu2`).
- **Untyped state.** The state is untyped dict sections of `state.json`, read and written by key from many modules.

Tests monkeypatch module attributes. A rewrite or a big module move would break them all at once.

## Decision

### Decision 1: Units with state machines

Everything orch drives is a **unit** of a known kind (`core.units.UnitKind`). It has a reference (`UnitRef`) and a versioned record (`UnitRecord`: state, version, data, schema). A unit changes state only by a transition of its kind's state machine. `flowdef` describes these state machines today. A flow engine will run them (candidates F1–F3).

> **Note (2026-11-06):** [ADR-0139](0139-flow-engine-shadow.md) implements this decision in shadow mode for the Ticket and Review units (step F1): a pure flow engine computes every ticket-level transition from `flowdef.TICKET` beside the code, decides nothing, and reports differences as `flow-drift` journal lines and in `orch flow drift`. F2 (`beads-orch-r28a`) lets the engine drive and removes the shadow.

> **Note (2026-11-07):** F2 is decided in [ADR-0144](0144-flow-engine-tickets.md): the engine drives every Ticket and Review transition. The record stores its node, and the engine picks the edge and changes the counters. Each edge's effect runs before the save, a refused transition holds the unit, and review units run their own `review` level. The shadow is removed. F3 (`beads-orch-j1ot`) adds the change and pipeline levels.

> **Note (2026-11-09):** F3 is done, decided in [ADR-0161](0161-flow-engine-changes.md): the engine drives every Change, BugBatch, MiniChange and Archive transition from the node stored in the record, and archive units run their own `archive` level. The pipeline level stays a description; pipeline runs keep their run states. With F3 every step of the pinned order is done.

### Decision 2: Domain events with an outbox

**Amendment (2026-11-05, `beads-orch-2c40`):** [ADR-0122](0122-events-outbox.md) Decision 4 sets a provisional version rule until unit records exist (C1, `beads-orch-td2a`): an event's version is one more than the highest stored version of that unit in the outbox, or 1; events of one publish call for one unit share it.

**Amendment (2026-11-06, `beads-orch-s7a3`):** [ADR-0129](0129-event-reactions.md) implements this decision for the release trigger, the merge and run notifications, the pipeline journal lines and the Workflow follow-up, which become subscribers in `app/reactions.py`; the notifications without a domain event stay inline until their step.

> **Note (2026-11-07):** [ADR-0145](0145-flag-propagation.md) implements this decision for step A3 (`beads-orch-ajoz`): units created for a parent publish `UnitCreated` and `ChangePlanned`, and the subscriber `flag-propagation` with a per-pass worker carries priority, the expedite mark and the release flag by one policy.

Every transition that others react to emits a typed **domain event** (`core.events`). Events are written to a persisted outbox and delivered to subscribers at most once each. The idempotency key is `<name>@<unit>#<version>`. The release trigger, notifications, journal lines and plugin hooks become subscribers, and their inline call sites are removed. As with plugin hooks today, a subscriber can never stop the loop.

### Decision 3: One merge service

**Amendment (2026-11-06, `beads-orch-s624l.3`):** [ADR-0133](0133-merge-service.md) implements this decision for the ticket merges into the base and into a change branch (B1) and changes the epilogue order to close, transition, emit, so that nothing is published for a ticket whose close failed.

`services.merge.MergeService.merge(unit, MergeSpec)` runs the one fixed sequence: sync, gate scope, gate, approval, `merge_into` (compare-and-swap), emit `UnitMerged`, transition, close. A `MergeSpec` per merge kind describes source, target, gate scope, approval policy, conflict handling and after-effects. Every merge kind emits exactly one `UnitMerged`.

### Decision 4: Ports and adapters

Each part of the outside world gets a `typing.Protocol` in `ports/`: the tracker, the VCS, agent runs, gate runs, notifications, review hosts and spec formats. Adapters in `adapters/` implement them. The test fakes implement the same Protocols, and contract tests run against both.

*Note (2026-11-05):* [ADR-0125](0125-ports-tracker-vcs.md) implements this decision for the Tracker and Vcs ports.

*Note (2026-11-09):* [ADR-0163](0163-gitops-gate-split.md) implements this decision for the gate and the `GateRunner` port: the gate leaves `gitops` for `services/gate.py`, `adapters/gate.py` and `app/gate.py`, and `app.gate.TicketGate` replaces `adapters.gate.GitGateRunner`.

### Decision 5: Typed unit store, one admission manager, one read model

Repositories in `store/` read and write the unit records and the outbox over today's storage (`state.json` and the Beads orch record). One admission manager decides whether a unit may start. One read model per pass feeds every status view.

> **Note (2026-11-05):** [ADR-0124](0124-unit-records-tickets.md) implements this decision for the Ticket and Review units (typed, versioned records behind `store/tickets.py`).
>
> **Note (2026-11-06):** [ADR-0131](0131-unit-records-changes.md) implements this decision for the Change, MiniChange, BugBatch, Archive and Resolution units (typed, versioned records behind `store/changes.py`).
>
> **Note (2026-11-06):** [ADR-0135](0135-unit-records-runs.md) implements this decision for the PipelineRun, ReleaseRun, Ranking and Proposal units (typed, versioned records behind `store/runs.py` and `store/ranking.py`).

> **Note (2026-11-06):** [ADR-0132](0132-read-model.md) implements the read-model part of this decision for `orch status`, `pending` and `queue` (step E1). `orch graph` and `orch flow show` (E2, `beads-orch-elp4`) stay open.
>
> **Note (2026-11-07):** [ADR-0143](0143-read-model-graph.md) implements the read-model part of this decision for `orch graph` (step E2, `beads-orch-elp4`), whose instance layer is the one `orch flow show` leaves empty. E2 is done.

### Decision 6: Layers with an import check in the gate

The packages `core`, `ports`, `services`, `store`, `adapters` and `app` are layers with fixed import rules. All other modules form the `legacy` layer, which may import anything. `tests/unit/test_import_boundaries.py` checks every import against the layer map in [docs/architecture-target.md](../architecture-target.md) and compares its rules with that table. `core`, `ports` and `services` use the standard library only.

### Decision 7: The agent channel is a contract

Questions and work packages are units (`UnitKind.QUESTION`, `UnitKind.WORK_PACKAGE`). `orch-agent` (`ask`, `backlog`, `ids`, `result`) is the inbound adapter of the agent channel. Agents talk to orch and to each other only through it and the result file. Some roles have only `ask` and `backlog`. Question routing becomes one service with today's rules: the asker names the answerer, a question for the human is triaged to an answer role first (ADR-0037), which answers or escalates, a literal repeat is answered from the earlier answer, and a ticket that piles up human questions is routed to a replan. The commands, their stdin JSON and the result file stay compatible through the migration, and everything an agent sends stays untrusted data.

> **Note (2026-11-06):** [ADR-0136](0136-unit-records-questions.md) implements this decision (step Q1) for the Question and WorkPackage units: typed records behind `store/questions.py` and `store/work_packages.py`, and one routing service `services/questions.py` with today's rules.

### Decision 8: Migration by strangler, one candidate per change

The move happens in 17 candidates (A1–F3 and Q1). Each candidate fits one change and keeps feature parity. Each builds the new path beside the old one, switches the callers, and removes the old path in the same change. Existing modules move only together with their callers. A parity matrix of strict xfails (`tests/unit/test_architecture_parity.py`) holds the promises that are not kept yet: "every merge kind emits UnitMerged" and "every unit kind counts in admission".

## Rejected alternatives

- **A rewrite next to the old code.** It would leave two orchs running for weeks, with no parity check while they differ.
- **Moving modules into packages first.** It breaks every test that monkeypatches a module attribute and gives no behavioural gain.
- **A third-party framework** (DI container, state-machine or event library). ADR-0004 forbids runtime dependencies, and the standard library (`Protocol`, dataclasses, `StrEnum`) is enough.
- **An import linter tool (for example import-linter).** It would add a dev dependency for a check that takes about 80 lines of `ast`.

## Consequences and risks

- The groundwork adds only files and moves no module. The gate runs three new unit-test files (`test_import_boundaries.py`, `test_architecture_parity.py`, `test_core_vocabulary.py`).
- The port stubs are guesses. The candidate that first uses a port completes it and may change its methods. Nothing outside these packages imports them yet.
- Until F2/F3, two descriptions of the flow exist: `flowdef` and the code. The drift check (ADR-0080) stays in place until then.
- The migration is long, 17 changes. Between steps the code mixes old and new paths. Rule 1 (each step removes the old path it replaces) limits that mix to one concern at a time.

## Migration

No configuration, result-file or state change. Workspaces need no action.
