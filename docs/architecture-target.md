# Target architecture

This page describes where orch's code is going and the rules for getting there. The decision is [ADR-0119](adr/0119-target-architecture.md). [Architecture](architecture.md) describes the code as it is today. Each architecture candidate (label `area:architecture`) moves one part from there to here and refers to this page.

## Why

orch grew one feature at a time. As a result, the same concern lives in several places:

- **Merges.** There are seven merge paths: ticket into base, ticket into change branch, change merge, mini change, bug batch, resolution, and the release merges. Each one repeats parts of the sync, gate, approve, merge and close sequence. Release triggers, notifications and journal lines are called inline from some of these paths and not from others (bug `beads-orch-lrgb`).
- **Work limits.** Limits are checked in `loop`, `flow`, `pipeline` and `pool`. Bug batches, mini changes and single bugs took no change slot (candidate `beads-orch-rbf5`).
- **State.** The state lives in untyped dict sections of `state.json`, read and written by key from many modules.
- **Status views.** `orch status`, `pending`, `queue`, `graph` and `flow show` each classify Beads rows themselves, so they can disagree (bug `beads-orch-5bu2`).

## Vocabulary

| Term | Meaning |
|---|---|
| **Unit** | One piece of work with its own life: `UnitKind` in `core/units.py`: ticket, review, question, work package, change, mini change, bug batch, archive, resolution, pipeline run, release run, ranking, proposal. A question is a unit like any other: it has a record and a state (asked, answered, applied) and is never lost in a log or a file. |
| **Unit reference** | `UnitRef(kind, db, key)`, written `<kind>:<db>:<key>`. The key is the Beads id for ticket-backed units, otherwise the change folder or run id. |
| **Unit record** | `UnitRecord`: the unit's persisted state-machine state, a version that grows by one with every write (optimistic concurrency) and kind-specific data. |
| **State machine** | The states and transitions of a unit kind. `flowdef` describes them today. The flow engine runs them (F1–F3). |
| **Domain event** | `Event` in `core/events.py`. It records that something happened to a unit: `UnitCreated`, `UnitTransitioned`, `UnitMerged`, `UnitClosed`, `ChangePlanned`, `ChangeArchived`. Its idempotency key is `<name>@<unit>#<version>`. |
| **Outbox** | The persisted list of events not yet delivered. Each subscriber gets each event at most once, also across a restart (A1). |
| **Subscriber** | Reacts to events: release trigger, notifications, journal, plugin hooks. It never decides whether the event happened, and a failing subscriber never stops the loop. |
| **Port** | A `typing.Protocol` for something outside orch's logic: `Tracker`, `Vcs`, `AgentRunner`, `GateRunner`, `Notifier`, `ReviewHost`, `SpecFormat` (`ports/`). |
| **Adapter** | Implements a port: Beads, git, agent tools, gate backends, channels, code hosts (`adapters/`). The test fakes implement the same ports, and contract tests run against both. |
| **Service** | A use case that drives units through ports: `MergeService` with a `MergeSpec` per merge kind, the admission manager, the read model and the flow engine (`services/`). |
| **Repository** | Reads and writes the unit records and the outbox over today's storage (`store/`). |
| **Read model** | One projection per pass of unit state, waiting reason, approval need and change membership. Every status view renders from it (E1, E2). |
| **Admission** | The one place that decides whether a unit may start: change slots, WIP, gate cores, provider pauses, schedule holds, expedite, drain (D1). |
| **Agent channel** | The only orch tooling an agent gets: `orch-agent ask`, `backlog`, `ids` and `result`. Some roles have only `ask` and `backlog`. A question an agent asks goes to the answerer it names; a question for the human is triaged to an answer role first, so only some reach the operator. The answer comes back as data. Agents talk to orch and to each other only through this channel and the result file. |

## Components

Layers say what a module may import by kind. Components say which modules change and are tested together (ADR-0175 Decision 6). Every module of `src/beads_orch` belongs to exactly one component. The map is in `tests/components.py`; the table below shows the same map, and `tests/unit/test_component_boundaries.py` fails when they differ, naming the module (REQ-745). A name ending in `.` is a package prefix and covers the package and everything below it. `beads_orch/__init__.py` belongs to `core`, `beads_orch.__main__` to `ops`.

<!-- component-map -->
| Component | Modules | Contract modules |
|---|---|---|
| `core` | `beads_orch`, `beads_orch.core.`, `beads_orch.adapters`, `beads_orch.app`, `beads_orch.platform`, `beads_orch.ports`, `beads_orch.services` | `beads_orch`, `beads_orch.core.`, `beads_orch.adapters`, `beads_orch.app`, `beads_orch.platform`, `beads_orch.ports`, `beads_orch.services` |
| `foundation` | `beads_orch.platform.agent_env`, `beads_orch.platform.config`, `beads_orch.platform.confkeys`, `beads_orch.platform.estimates`, `beads_orch.platform.feature_registry`, `beads_orch.platform.hooks`, `beads_orch.platform.instance`, `beads_orch.platform.layers`, `beads_orch.platform.schedule`, `beads_orch.platform.secrets`, `beads_orch.platform.statelock`, `beads_orch.platform.util` | `beads_orch.platform.agent_env`, `beads_orch.platform.config`, `beads_orch.platform.confkeys`, `beads_orch.platform.estimates`, `beads_orch.platform.feature_registry`, `beads_orch.platform.hooks`, `beads_orch.platform.instance`, `beads_orch.platform.layers`, `beads_orch.platform.schedule`, `beads_orch.platform.secrets`, `beads_orch.platform.statelock`, `beads_orch.platform.util` |
| `tracker` | `beads_orch.adapters.beads.`, `beads_orch.store.`, `beads_orch.ports.tracker`, `beads_orch.ports.units`, `beads_orch.ports.outbox`, `beads_orch.ports.questions`, `beads_orch.app.shared`, `beads_orch.app.approval`, `beads_orch.app.decisions`, `beads_orch.app.state_text`, `beads_orch.app.ticketflow`, `beads_orch.app.questions`, `beads_orch.services.questions`, `beads_orch.services.events` | `beads_orch.ports.tracker`, `beads_orch.ports.units`, `beads_orch.ports.outbox`, `beads_orch.ports.questions`, `beads_orch.adapters.beads`, `beads_orch.adapters.beads.bd`, `beads_orch.app.approval`, `beads_orch.app.decisions`, `beads_orch.app.questions`, `beads_orch.app.shared`, `beads_orch.app.state_text`, `beads_orch.app.ticketflow`, `beads_orch.services.events`, `beads_orch.services.questions`, `beads_orch.store`, `beads_orch.store._fields`, `beads_orch.store.changes`, `beads_orch.store.decisions`, `beads_orch.store.merges`, `beads_orch.store.outbox`, `beads_orch.store.questions`, `beads_orch.store.ranking`, `beads_orch.store.runs`, `beads_orch.store.shared`, `beads_orch.store.state`, `beads_orch.store.tickets`, `beads_orch.store.work_packages` |
| `git` | `beads_orch.adapters.git.`, `beads_orch.ports.vcs`, `beads_orch.ports.merge`, `beads_orch.services.merge`, `beads_orch.app.gitops`, `beads_orch.app.merge` | `beads_orch.ports.vcs`, `beads_orch.ports.merge`, `beads_orch.adapters.git`, `beads_orch.adapters.git.ops`, `beads_orch.app.gitops`, `beads_orch.app.merge` |
| `gate` | `beads_orch.ports.gate_runner`, `beads_orch.services.gate`, `beads_orch.adapters.gate`, `beads_orch.adapters.gatebackends`, `beads_orch.adapters.gatephases`, `beads_orch.adapters.containers`, `beads_orch.app.gate` | `beads_orch.ports.gate_runner`, `beads_orch.adapters.containers`, `beads_orch.adapters.gate`, `beads_orch.adapters.gatebackends`, `beads_orch.app.gate`, `beads_orch.services.gate` |
| `telemetry` | `beads_orch.platform.journal`, `beads_orch.platform.progress`, `beads_orch.ports.notifier`, `beads_orch.adapters.notify`, `beads_orch.services.admission`, `beads_orch.app.admission`, `beads_orch.app.pool`, `beads_orch.app.budget` | `beads_orch.ports.notifier`, `beads_orch.adapters.notify`, `beads_orch.app.admission`, `beads_orch.app.budget`, `beads_orch.app.pool`, `beads_orch.platform.journal`, `beads_orch.platform.progress`, `beads_orch.services.admission` |
| `runner` | `beads_orch.ports.agent_runner`, `beads_orch.adapters.agents`, `beads_orch.adapters.strategies`, `beads_orch.adapters.skills`, `beads_orch.app.agents` | `beads_orch.ports.agent_runner`, `beads_orch.adapters.agents`, `beads_orch.adapters.skills`, `beads_orch.adapters.strategies`, `beads_orch.app.agents` |
| `change` | `beads_orch.app.pipeline.`, `beads_orch.app.candidates`, `beads_orch.app.specs`, `beads_orch.app.archive`, `beads_orch.app.changeflow`, `beads_orch.app.archreview`, `beads_orch.app.debt`, `beads_orch.app.sizedebt`, `beads_orch.app.basegate`, `beads_orch.app.flakydebt`, `beads_orch.app.pathdebt`, `beads_orch.app.boundarydebt`, `beads_orch.app.propagation`, `beads_orch.app.reviewreq`, `beads_orch.adapters.openspec`, `beads_orch.adapters.speckit`, `beads_orch.adapters.specs`, `beads_orch.adapters.reviewreq`, `beads_orch.ports.spec_format`, `beads_orch.ports.review_host`, `beads_orch.services.changesecurity`, `beads_orch.services.debt`, `beads_orch.services.sizebudget`, `beads_orch.services.archreview`, `beads_orch.services.propagation`, `beads_orch.services.boundaries`, `beads_orch.services.singlepaths` | `beads_orch.ports.spec_format`, `beads_orch.ports.review_host`, `beads_orch.adapters.openspec`, `beads_orch.adapters.reviewreq`, `beads_orch.adapters.speckit`, `beads_orch.adapters.specs`, `beads_orch.app.archive`, `beads_orch.app.archreview`, `beads_orch.app.basegate`, `beads_orch.app.candidates`, `beads_orch.app.changeflow`, `beads_orch.app.debt`, `beads_orch.app.pipeline`, `beads_orch.app.pipeline.release`, `beads_orch.app.pipeline.run`, `beads_orch.app.propagation`, `beads_orch.app.reviewreq`, `beads_orch.app.specs`, `beads_orch.services.archreview`, `beads_orch.services.boundaries`, `beads_orch.services.changesecurity`, `beads_orch.services.propagation`, `beads_orch.services.singlepaths`, `beads_orch.services.sizebudget` |
| `dispatch` | `beads_orch.app.loop.`, `beads_orch.app.kinds.`, `beads_orch.app.preflight`, `beads_orch.app.dispatch`, `beads_orch.app.events`, `beads_orch.app.reactions`, `beads_orch.app.readmodel`, `beads_orch.services.flowengine`, `beads_orch.services.flowview`, `beads_orch.services.readmodel` | `beads_orch.app.dispatch`, `beads_orch.app.events`, `beads_orch.app.kinds`, `beads_orch.app.kinds.common`, `beads_orch.app.kinds.plan`, `beads_orch.app.loop.common`, `beads_orch.app.loop.order`, `beads_orch.app.loop.recovery`, `beads_orch.app.loop.run`, `beads_orch.app.readmodel`, `beads_orch.services.flowengine`, `beads_orch.services.flowview`, `beads_orch.services.readmodel` |
| `ops` | `beads_orch.app.cli.`, `beads_orch.app.doctor`, `beads_orch.app.graph`, `beads_orch.app.flowdef`, `beads_orch.__main__` | `beads_orch.app.doctor`, `beads_orch.app.flowdef` |

The rules in words:

- Every module of `core` and `ports` is a contract module (REQ-745).
- A module may import a module of another component only when that module is a contract module of its own component. Imports inside functions and under `TYPE_CHECKING` count. The test reads every module with `ast` and does not import it; a violation names both modules (REQ-746).
- A module is a contract module because another component imports it; `tests/components.py` gives each such module a one-line reason. Widening a contract needs a reason line there, and a module moves between components only to keep a contract smaller.
- `app/basegate.py` is not listed yet; the ticket that adds it places it in `gate` or `change` without widening a contract.

## Layers

Each module belongs to one layer. A module in one of the packages below belongs to that package's layer. The only others are `beads_orch/__init__.py` (**package**, the version) and `__main__.py` (**entry**); phase 2 (ADR-0168) emptied the legacy layer, and `tests/unit/test_layer_membership.py` fails for any other module outside the layers (REQ-722). `tests/unit/test_import_boundaries.py` enforces the table and runs in every gate. It checks every import, including imports inside functions and under `TYPE_CHECKING`. The test compares its rules with this table, so change both together.

<!-- layer-map -->
| Layer | Package | May import |
|---|---|---|
| `core` | `beads_orch.core` | `core` |
| `ports` | `beads_orch.ports` | `core`, `ports` |
| `services` | `beads_orch.services` | `core`, `ports`, `services` |
| `platform` | `beads_orch.platform` | `core`, `ports`, `platform` |
| `store` | `beads_orch.store` | `core`, `ports`, `platform`, `store` |
| `adapters` | `beads_orch.adapters` | `core`, `ports`, `platform`, `adapters` |
| `app` | `beads_orch.app` | `core`, `ports`, `services`, `platform`, `store`, `adapters`, `app`, `package` |
| `package` | `beads_orch` (`__init__.py`: `__version__`) | nothing |
| `entry` | `beads_orch.__main__`; nothing imports it | `core`, `ports`, `services`, `platform`, `store`, `adapters`, `app` |

The rules in words:

- `core`, `ports` and `services` import only the standard library and the layers listed for them. They start no process and touch no file, `bd` or git themselves.
- Services reach the outside world only through ports passed to them. A service never imports an adapter or a store.
- `platform` holds shared infrastructure that the outer layers use: process and file helpers, logging, configuration loading and the key catalog, secrets, the schedule, the run journal and progress, the plugin registry, and the agent environment (ADR-0168 Decision 2). It may import only `core`, `ports` and itself; `core`, `ports` and `services` may not import it, so values from it reach services as arguments or through ports.
- `app` is the composition root. It builds services with their adapters and stores. Only the entry (`__main__.py`, the `orch` script) imports it.
- Legacy modules may import anything, so today's code keeps working while it is moved. When a module moves into a layer, the check starts enforcing that layer's rules for it.

New code goes into the new packages. Existing modules stay where they are until a candidate moves them: tests monkeypatch module attributes, so a module that moves without its callers breaks them.

## The agent channel

Questions and answers are one of orch's oldest features. They exist so that a question never ends up in scrolling output or a semi-structured Markdown file: each one is a tracked unit with a state. The same mechanism is how agents communicate. An agent asks and names an answerer, orch routes the question (triage, repeats, replan routing) to an answer role or to the operator, and the answer is applied to the asking unit. Together with `backlog` (out-of-scope findings), it is the restricted interface every agent role can use.

In the target architecture:

- **Question and WorkPackage are units** (`UnitKind.QUESTION`, `UnitKind.WORK_PACKAGE`) with records and state machines like every other unit.
- **`orch-agent` is the inbound adapter of the agent channel.** Its commands, their JSON input on stdin and the result file are one contract. A migration step keeps them unchanged unless its own ADR says otherwise (migration rule 6).
- **Question routing is one service** (`services/questions.py`, ADR-0136) over the Tracker port, with today's rules unchanged. The asker names the answerer (`--answerer`: an answer role, `system`, or `human`). A question for the human is first triaged to an answer role (ADR-0037), which answers or escalates, so only some questions reach the operator. A literal repeat is answered from the earlier answer. A ticket that piles up human questions is routed to a replan (`kinds.route_questions`). Today these rules live in `cli.cmd_ask`, `kinds` and `state`.
- **Everything an agent sends is untrusted data.** That stays true when the channel moves: the adapter validates the input, and no answer or backlog text becomes code or arguments.

## Migration rules

1. **Strangler.** Each step builds the new path beside the old one, switches the callers, and **removes the old path in the same change**. A step never leaves two live implementations of the same behaviour.
2. **Feature parity per step.** A step changes no behaviour a user can see unless its candidate says so. The tests of the old path keep passing, or they move to the new path unchanged in what they check.
3. **One candidate = one change.** Each candidate was sized to fit one change. Do not batch it with other candidates, and do not split it.
4. **Order.** The candidates depend on each other through `blocks` dependencies and are pinned in this order: A1, C1, P1, A2, C2, E1, B1, B2, C3, Q1, D1, F1, B3, E2, F2, F3, A3.
5. **The parity matrix.** `tests/unit/test_architecture_parity.py` holds the promises as strict xfails. The candidate that keeps a promise replaces the probe with a real check and removes the marker.
6. **Compatibility.** `orch.toml`, the result file, the `orch-agent` commands (the agent channel) and the stored state stay compatible. A unit record carries `schema`, and a store migrates older records when it reads them. A breaking change still needs its own ADR and a `changed`/`removed` fragment.
7. **Non-negotiables stay.** No required runtime dependency, agent output is untrusted, no `shell=True`, the dispatcher never pushes (ADR-0090 aside), a plugin hook never stops the loop, and tests stay offline.
8. **Provisional version rule for units without records.** The rule applies only to units that have no record yet (changes, runs); a ticket event carries the saved record version (ADR-0133). For those units, an event's version is one more than the highest stored version of its unit among the outbox entries, or 1 when none is stored; the events of one publish call for one unit share it. C1 replaces it with the record version ([ADR-0122](adr/0122-events-outbox.md) Decision 4, which amends ADR-0119 Decision 2).

## Candidates

| Step | Candidate | Moves |
|---|---|---|
| A1 (done) | `beads-orch-2c40` events-outbox | typed events, persisted outbox, subscriber registry; plugin hooks `merged` and `closed_unchanged` are delivered by a subscriber ([ADR-0122](adr/0122-events-outbox.md)) |
| C1 (done) | `beads-orch-td2a` unit-records-tickets | Ticket and Review records behind a repository ([ADR-0124](adr/0124-unit-records-tickets.md)) |
| P1 (done) | `beads-orch-1yw7` ports-tracker-vcs | Beads and git adapters; fakes implement the same ports; contract tests; the single branch mover moves into `adapters/git.py` ([ADR-0125](adr/0125-ports-tracker-vcs.md)) |
| A2 (partly done: 19 inline `notify_event` calls remain, listed on the candidate) | `beads-orch-s7a3` event-reactions | release trigger, merge and run notifications, pipeline journal lines and the Workflow follow-up as subscribers ([ADR-0129](adr/0129-event-reactions.md)) |
| C2 (done) | `beads-orch-xnby` unit-records-changes | Change, MiniChange, BugBatch, Archive and Resolution records ([ADR-0131](adr/0131-unit-records-changes.md)) |
| E1 (done) | `beads-orch-gdpg` read-model | one projection for `orch status`, `pending` and `queue` ([ADR-0132](adr/0132-read-model.md)) |
| B1 (done) | `beads-orch-ycti` merge-service | `MergeService` and `MergeSpec`; the ticket merges move onto it ([ADR-0133](adr/0133-merge-service.md)) |
| B2 (done) | `beads-orch-ox4y` merge-service-changes | change merge, bug batch merge and mini change through the merge service ([ADR-0137](adr/0137-merge-service-changes.md)) |
| C3 (done) | `beads-orch-yb73` unit-records-runs | pipeline runs, release runs, rankings and proposals as records ([ADR-0135](adr/0135-unit-records-runs.md)) |
| Q1 (done) | `beads-orch-491p` unit-records-questions | Question and WorkPackage records; one question-routing service; the agent channel unchanged ([ADR-0136](adr/0136-unit-records-questions.md)) |
| D1 (done) | `beads-orch-uyhw` admission-manager | all work limits in one place, plus a drain mode ([ADR-0138](adr/0138-admission-manager.md)) |
| F1 (done) | `beads-orch-26ha` flow-engine-shadow | the flowdef state machines run beside the ticket flow and report drift ([ADR-0139](adr/0139-flow-engine-shadow.md)) |
| B3 (done) | `beads-orch-un4i` merge-service-rest | release merges, merge-back, resolutions, one generic recovery ([ADR-0140](adr/0140-merge-service-rest.md)) |
| E2 (done) | `beads-orch-elp4` read-model-graph | `orch graph` from the read model ([ADR-0143](adr/0143-read-model-graph.md)) |
| F2 (done) | `beads-orch-r28a` flow-engine-tickets | the engine drives Ticket and Review ([ADR-0144](adr/0144-flow-engine-tickets.md)) |
| F3 (done) | `beads-orch-j1ot` flow-engine-changes | the engine drives the change-level units ([ADR-0161](adr/0161-flow-engine-changes.md)) |
| A3 (change merged; candidate not yet checked and closed) | `beads-orch-ajoz` flag-propagation | priority, expedite and release flag carried from parent to units ([ADR-0145](adr/0145-flag-propagation.md)) |

`beads-orch-6p7e` moved the gate into the layers: `services/gate.py`, `adapters/gate.py` and `app/gate.py` ([ADR-0163](adr/0163-gitops-gate-split.md)).

## Phase 2

Phase 1 built the layers beside the old code; the legacy layer kept its size. [ADR-0168](adr/0168-legacy-dissolution.md) emptied it (OpenSpec change `legacy-dissolution`, done 2026-11-12): a `platform` layer for shared infrastructure, a target for every legacy module, moves by codemod in bottom-up steps, old import paths that vanish in the step that moves them, and a legacy ratchet in the gate.

How a step moves a module:

1. `python scripts/move_module.py config platform.config` moves the file with `git mv` and rewrites imports, string patch targets and doc references in `src/`, `tests/`, `scripts/` and `docs/`. `--dry-run` lists the files it would change. It prints a warning for each import it cannot rewrite safely; check those by hand.
2. `ruff check --fix . && ruff format .`, then fix the tests that still patch a name where it is no longer looked up.
3. While phase 2 ran, `tests/unit/legacy_ratchet.txt` recorded each legacy module and its lines and could only shrink. It was removed with the last move; `tests/unit/test_layer_membership.py` keeps the layer empty.
