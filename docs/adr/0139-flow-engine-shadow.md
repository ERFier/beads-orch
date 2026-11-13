# ADR-0139: A pure flow engine runs the ticket-level state machine of `flowdef` in shadow mode beside the real ticket and review flow

Status: Accepted · Date: 2026-11-06 · Candidate `beads-orch-26ha` · Spec `openspec/changes/flow-engine-shadow` (capability `flow-engine`, ADDED REQ-648 to REQ-652; capability `flow-show`, MODIFIED REQ-399) · Implements [ADR-0119](0119-target-architecture.md) Decision 1 (step F1) in shadow mode for the Ticket and Review units · Amends [ADR-0080](0080-flow-show.md) Decision 1 (the definition is read at run time by the shadow, which decides nothing) · Builds on [ADR-0124](0124-unit-records-tickets.md) (ticket and review records) and [ADR-0133](0133-merge-service.md) (the merge service finishes ticket merges)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0144](0144-flow-engine-tickets.md) (D3, D4, D5, D6, D8): engine drives transitions, shadow removed; D1, D2, D7 survive; [ADR-0148](0148-flow-shadow-drift.md) (D5): pre-gate failure and retry read as flow steps; [ADR-0152](0152-flow-shadow-followup.md) (D5): approval in another process and retry after escalation read as flow steps; [ADR-0161](0161-flow-engine-changes.md): Migration plan: pipeline level stays a description.

## Context

This is step F1 of the architecture rework. The user approved the rework on 2026-11-05 (~08:20 UTC, ADR-0119). ADR-0119 Decision 1 says a unit changes state only by a transition of its kind's state machine, that `flowdef` describes these machines today and that a flow engine will run them (F1–F3). Steps A1, C1, P1, A2, C2, E1, B1, B2 and C3 are done (`docs/architecture-target.md`, 2026-11-06).

The layer rules of `docs/architecture-target.md` apply: `core`, `ports` and `services` use the standard library only and import no legacy module; a service starts no process and touches no file; `app` is the composition root.

Facts behind this decision (proposal "Why", develop, 2026-11-06):

- **The definition.** `flowdef.TICKET` holds 13 nodes and 24 edges with 4 bounds (`max_attempts`, `max_review_rounds`, `max_replans`, `max_sendbacks`; defaults 2, 2, 1, 3, through `flowdef.BOUNDS`). An edge has `frm`, `to`, `label`, a text `condition`, `guards`, `moves` and an optional `bound` id. REQ-399 says no code that runs the flow reads it. `flowdef` imports `hooks` and `config`, so it is a legacy module.
- **The code's transitions.** The code makes these transitions by labels (`awaiting-review`, `ready-to-merge`, `needs-human`), Beads status and record counters, spread over `kinds.py`, `gitops.py` and `loop.py`. 44 top-level functions of these three modules name one of those labels or the counters `attempts`, `review_rounds`, `sendbacks` or `replans` (19 in `kinds.py`, 16 in `gitops.py`, 9 in `loop.py`; AST scan of 2026-11-06). No single place moves a ticket: the work path runs through `loop.next_ticket`/`pick_ticket`, `gitops.ticket_worktree`, `kinds._process_work`, `kinds._fail`, `kinds.escalate` and `gitops.finish_closed_replans`; the review path through `kinds._process_review` and `loop._recover_review`; approval and merge through `gitops.hold_for_approval`, `gitops.merge_or_hold`, `cli.cmd_approve`, `gitops.send_back` and `app.merge.finish_ticket` (ADR-0133).
- **Only a static check.** `flowdef.drift()` (REQ-400) checks only that code references resolve and that bound keys and defaults match. Nothing checks that the code takes the edges the definition names. ADR-0119 "Consequences" keeps the static check until F2/F3.
- **No state in the records.** `TicketRecord` and `ReviewRecord` (ADR-0124) hold `attempts`, `review_rounds`, `sendbacks` and `replans`, but no state-machine state; `to_unit()` returns the state `recorded`. `ReviewRecord.review_of` names the reviewed ticket.
- **Events.** Only pipeline runs publish `UnitTransitioned` (REQ-600). Ticket merges publish `UnitMerged` and `UnitClosed` through the merge service.
- **The journal.** `journal.append` writes one JSON line under the state lock and never raises; `journal.read` skips lines whose `type` is not in `_TYPES`. `[general] journal = false` turns it off.
- **`orch flow show`** (`cli.cmd_flow_show`) reads `orch.toml` only and is registered with the feature `flow-graph` (commands `flow`, `graph`) in `graph.py`.

F2 (`beads-orch-r28a`) will let the engine drive Ticket and Review. Before it may, the definition and the code have to agree on real work. A shadow run on real transitions shows where they differ, without risk to the flow.

**No saving is claimed.** The shadow adds no process start, `bd` call or git call: it computes from values the calling code already holds. The Workflow follow-up checks this in the `bd-calls` lines.

**Coverage of the candidate.** `beads-orch-26ha`: full.

Goals: the ticket-level state machine of `flowdef` runs as code, beside the real flow, on every real ticket and review transition; every difference is visible as a rate-limited log line, a journal line and in `orch flow drift`; feature parity: the flow does exactly what it does today, also when the engine is wrong or raises.

Non-goals: the engine driving any transition and removing the ticket flow code (F2, `beads-orch-r28a`); the change and pipeline levels and the change-level units (F3, `beads-orch-j1ot`); storing a state-machine state in `TicketRecord` or `ReviewRecord`, or publishing `UnitTransitioned` for tickets (F2); `orch graph` and `orch flow show` from the read model (E2, `beads-orch-elp4`); changing `flowdef.TICKET` or the code to fix a drift the shadow finds (each finding becomes its own ticket); a notification or hook event for a drift; a setting to turn the shadow off.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/flow-engine-shadow`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/flow-engine-shadow). The ids are the reserved ones of the new capability `flow-engine`. Their index lines in the security requirements are the security architect's part of this change.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-648 | The flow engine computes ticket-level transitions from the definition | flow-engine | ADDED |
| REQ-649 | Every ticket and review transition is shadowed | flow-engine | ADDED |
| REQ-650 | Review units are shadowed at the review node | flow-engine | ADDED |
| REQ-651 | Shadow differences are logged and journaled | flow-engine | ADDED |
| REQ-652 | orch flow drift reports the shadow differences | flow-engine | ADDED |
| REQ-399 | Today's flow is defined as data at three levels (while the flow runs, only the shadow flow engine reads it, and it decides nothing) | flow-show | MODIFIED |

## Decision

### Decision 1: A pure engine fed with the definition as data

`core/flow.py` holds the types: `FlowMachine` (level name, edges as `(frm, to, label, bound)` and the bound values), `Observation` (unit, `before`, `outcome`, `after`, counters, flags), `Expectation` (the expected edge, or the reason none fits), `Drift` (unit, `kind`, `before`, `outcome`, `actual`, `expected`) and `DriftKind`. `services/flowengine.py` holds `FlowEngine(machine)` with `expect(observation) -> Expectation`. Neither imports `flowdef`: the service layer may not import a legacy module (ADR-0119 Decision 6). `app/flowshadow.py` builds the machine once per `orch run` start from `flowdef.TICKET`, `flowdef.BOUNDS` and the configured bound values, the same values `orch flow show` prints.

Rejected:

- **The engine reads `flowdef` directly.** It breaks the layer rule, and moving `flowdef` into `core` would move a module with its callers and tests, which is not this step.
- **The engine as a method of `flowdef`.** That puts runtime logic into the descriptive module that REQ-399 keeps free of it, and F2 would have to move it again.

### Decision 2: One rule per edge, keyed by the edge id

The engine's rule table maps each ticket-level edge id (`<from>><to>:<label>`, the id of the orch-flow document) to one outcome and one condition. The outcome names what happened, never where to go. The condition is a pure function of the counters, the bounds and the flags `review-role` (a review role applies), `human-needed` (the approval rules ask for a human), `integration` (the ticket merges into an integration branch) and `env-failure` (the gate failure was an environment fault). The engine takes the edges out of `before` whose outcome matches and whose condition holds: exactly one gives the expected node; none or more than one give `no-rule`.

| Edge | Outcome | Condition |
|---|---|---|
| `start>dispatch:ready` | `selected` | always |
| `dispatch>implement:dispatched` | `dispatched` | always |
| `implement>post-run-checks:done` | `agent-done` | always |
| `post-run-checks>attempt-gate:checked` | `checks-passed` | always |
| `post-run-checks>implement:base conflict` | `base-conflict` | `sendbacks < max_sendbacks` |
| `attempt-gate>implement:red` | `gate-red` | not `env-failure` and `attempts < max_attempts` |
| `attempt-gate>replan:attempts used up` | `gate-red` | not `env-failure`, attempts used up, `replans < max_replans` |
| `attempt-gate>needs-human:replans used up or env failure` | `gate-red` | `env-failure`, or attempts and replans used up |
| `attempt-gate>review:green` | `gate-green` | `review-role` |
| `attempt-gate>approval:no review_role` | `gate-green` | not `review-role` |
| `replan>closed:sub-tickets carry the work` | `replan-done` | always |
| `review>implement:changes_requested` | `changes-requested` | `review_rounds < max_review_rounds` |
| `review>implement:base conflict` | `base-conflict` | `sendbacks < max_sendbacks` |
| `review>needs-human:rounds used up` | `changes-requested` | `review_rounds >= max_review_rounds` |
| `review>approval:approved` | `approved` | always |
| `approval>merge:no human needed` | `approval-decided` | not `human-needed` |
| `approval>human-approval:human needed` | `approval-decided` | `human-needed` |
| `human-approval>merge:orch approve` | `human-approved` | always |
| `merge>implement:send-back` | `merge-failed` | `sendbacks < max_sendbacks` |
| `merge>needs-human:send-backs used up` | `merge-failed` | `sendbacks >= max_sendbacks` |
| `merge>merged:into base` | `merged` | not `integration` |
| `merge>merged:into integration branch` | `merged` | `integration` |
| `needs-human>dispatch:label removed` | `selected` | always |
| `needs-human>closed:closed` | `closed` | always |

The counters are the record's values before the code's own increment of this transition; each observation site passes them so. A unit test checks that the rule table and `flowdef.TICKET` have the same edge ids, so a new or renamed edge fails the gate until it gets a rule.

Rejected:

- **Using the edge label as the outcome.** Labels such as `attempts used up` already state the decision, so the engine would only echo the code.
- **Adding an `outcome` field to `flowdef.Edge`.** It changes the orch-flow JSON document that `orch flow show --format json` prints and orch-ui reads; this step keeps that output unchanged (migration rule 2).

### Decision 3: Observation sites call `observe` after the code acted

*Amendment 2026-11-07:* superseded by [ADR-0144](0144-flow-engine-tickets.md) Decisions 2, 3 and 8. The observation calls and `OBSERVED` are removed. Each site reports an outcome to `app.ticketflow.fire`, and the engine makes the transition.

`app.flowshadow.observe(db, unit, before, outcome, after, *, record, flags)` is called once per transition, after the code has made it (label set, status changed, record saved). It returns `None`. Its body runs inside one `try` that catches `Exception`, logs `flow shadow: <ExceptionType>` once per type and process, and returns. So a wrong rule, a missing value or a bug in the shadow cannot change what the code does next (REQ-649).

`app.flowshadow.OBSERVED` maps every ticket-level edge id to its observation site (a code reference such as `kinds._process_work`) or to `None` with the reason `human` for an edge a human makes outside orch (`needs-human>closed:closed`). A unit test checks that `OBSERVED` and `flowdef.TICKET` have the same edge ids and that every code reference resolves, as `flowdef.drift()` does for node references.

| Site | Edges observed |
|---|---|
| `loop.pick_ticket` (or the place in `loop` that starts the chosen ticket) | `start>dispatch`, `needs-human>dispatch` |
| `gitops.ticket_worktree` caller in the dispatch | `dispatch>implement` |
| `kinds._process_work` | `implement>post-run-checks`, `post-run-checks>attempt-gate`, `attempt-gate>implement`, `attempt-gate>review`, `attempt-gate>approval` |
| `kinds._fail`, `kinds.escalate` | `attempt-gate>replan`, `attempt-gate>needs-human`, `review>needs-human` |
| `gitops.finish_closed_replans` | `replan>closed` |
| `kinds._process_review` | `review>implement:changes_requested`, `review>approval` |
| `gitops.send_back` | the three `base conflict`/`send-back` edges and `merge>needs-human` |
| `gitops.hold_for_approval`, `gitops.merge_or_hold` | `approval>merge`, `approval>human-approval` |
| `cli.cmd_approve` | `human-approval>merge` |
| `app.merge.finish_ticket` | the two `merge>merged` edges |

The ticket that adds a call may name a nearby function of the same module instead, when that is where the code's action completes; it updates `OBSERVED` to match.

Rejected:

- **Inferring transitions by classifying each ticket every pass** (as `graph.step_of` does from labels and status). It sees only the node, not the outcome, so the engine could not compute its own transition; it misses transitions that start and end within one pass; and it reads every open ticket every pass.
- **Publishing `UnitTransitioned` for tickets and shadowing in a subscriber.** The events of a ticket would then be published by the old path, and F2 would have to move them again. Subscribers also run after the outbox delivery, so a subscriber could not see the counters before the increment.
- **Calling the engine before the code decides and comparing afterwards.** It needs the call to wrap each decision, which changes the call sites more than one line after the action, and invites using the engine's answer.

### Decision 4: Review units on the review node

*Amendment 2026-11-07:* superseded by [ADR-0144](0144-flow-engine-tickets.md) Decision 6. Review units run their own level `review`, keyed `review:<db>:<rid>` by the review ticket, and fire the verdict for the reviewed ticket.

A review unit has no level of its own in `flowdef`. The shadow treats it as standing at the ticket-level node `review` for its whole life:

- **Created.** Where the code creates a review ticket (`kinds._process_work` after `create_child`, and `loop._recover_review` when it adopts one), it observes `start → review` with the outcome `review-requested` for the review unit (`review:<db>:<id>`). The shadow checks that the reviewed ticket's last seen node is `review`; otherwise it reports `out-of-step` for the review unit.
- **Verdict.** `kinds._process_review` observes the review unit's edge out of `review` (outcomes `approved` and `changes-requested`, with the reviewed ticket's counters), and the same edge for the reviewed ticket. The review unit is then forgotten.

Rejected:

- **A new `review` level in `flowdef`.** `orch flow show` would print four levels, which REQ-399 and REQ-401 ("three levels") rule out without a behaviour change this candidate does not ask for.
- **Shadowing only the ticket.** The candidate names Review units, and a review created for a ticket that is not at `review` (for example a duplicate after recovery) would stay unseen.

### Decision 5: Four drift kinds and an in-memory last-seen node

*Amendment 2026-11-07:* superseded by [ADR-0144](0144-flow-engine-tickets.md) Decisions 1 and 5. The record stores its node, and the only difference left is a refused transition (kind `no-rule`). The last-seen memory is removed.

For each observation the shadow reports:

- `no-edge`: the definition has no edge from `before` to `after`;
- `out-of-step`: the shadow saw the unit last at another node than `before`;
- `no-rule`: no rule, or more than one rule, fits `before` and the outcome;
- `other-target`: one rule fits and its edge leads to another node than `after`.

`no-edge` and `other-target` are exclusive in this sense: an observation with no edge to `after` reports `no-edge`, and also `other-target` only when a rule picks a node. The shadow then remembers `after` (the code's choice) for the unit, so one drift does not cause a drift at every later step. It forgets a unit that reaches an end node (`merged`, `closed`). An observation `start → dispatch` for a unit last seen at `needs-human` is the edge `needs-human>dispatch`: the human removed the label outside orch.

The memory lives in the process only. After a restart, the first observation of each unit has no last-seen node and cannot report `out-of-step`.

Rejected:

- **Storing the last node in `state.json` or in the ticket record.** It adds a state field this step does not need, and F2 adds the real state to the record.
- **Remembering the engine's node instead of the code's.** One drift would then repeat at every later transition of the unit.

*Amendment 2026-11-07:* Amended by [ADR-0148](0148-flow-shadow-drift.md) (a `gate-red` from `attempt-gate` after `implement` or `post-run-checks` is a failure before the gate, and a `start` after `implement` is a new dispatch); see the amendment at the end.

*Amendment 2026-11-08:* Amended by [ADR-0152](0152-flow-shadow-followup.md) (an observation from `merge` after `human-approval` follows an approval made in another process; a `start` after `attempt-gate` or `replan` is a new dispatch); see the amendment at the end.

### Decision 6: Journal every drift, rate-limit the log

*Amendment 2026-11-07:* superseded by [ADR-0144](0144-flow-engine-tickets.md) Decision 5. The engine journals each refused transition as a `flow-drift` line of kind `no-rule` and keeps the log limit of 20 signatures. Older lines of the other kinds are still reported.

Each drift is one journal line of the new type `flow-drift`, written by `journal.append_flow_drift`:

```json
{"type": "flow-drift", "at": "...", "repo": "...", "unit": "...", "level": "ticket",
 "kind": "other-target", "from": "attempt-gate", "outcome": "gate-red",
 "to": "needs-human", "expected": "implement"}
```

`expected` is a node id or `null`. All values except `repo` and `unit` are fixed names from the code; `repo` and `unit` are cut like the other journal ids. With `[general] journal = false` the shadow writes no line and only logs.

The log line is `flow drift: <kind> <unit> <from> --<outcome>--> <to> (flowdef: <expected or none>)`. It is written once per signature (`kind`, unit kind, `from`, `outcome`, `to`, `expected`) per dispatcher process. After 20 signatures, one line `flow drift: more signatures, see orch flow drift` is written once and no further drift lines.

Rejected:

- **A time window for the log** (once per signature per hour). It needs a clock in the rule and still repeats a systematic drift forever in a long run; the count-based limit is enough and testable without time.
- **Journaling only the first occurrence of a signature.** `orch flow drift` then could not count how often a drift happens or name the last unit.

### Decision 7: `orch flow drift` reads the journal only

`orch flow drift [--repo DB] [--format text|json]` reads the `flow-drift` journal lines, keeps those of the repo (all repos without `--repo`), and groups them by signature.

- **Text:** one line per signature, the most frequent first: count, kind, unit kind, `from --outcome--> to`, `flowdef: expected`, the last unit and the last time.
- **JSON:** `{"schema": "orch-flow-drift", "v": 1, "drifts": [...]}` with the same fields.
- **Exit codes:** with no line it prints `flow drift: no drift recorded` and exits 0; with lines it exits 1, so a script can check it; an unknown repo prints `flow drift: unknown repo '<db>'` to stderr and exits 2. With the journal off it says so and exits 0.
- **Read-only:** like `orch flow show`, it takes no lock, reads no state, starts no process and calls no `bd`; it escapes every printed value with `one_line`.

The feature `flow-shadow` (`default_on=True`, no keys, docs `docs/guide/how/flow-shadow.md, docs/reference/cli.md`) is registered in `app/flowshadow.py`; the top-level command `flow` stays registered by `flow-graph`. `beads_orch.app.flowshadow` joins `hooks.BUILTIN_FEATURE_MODULES` (ADR-0095 Decision 5, project decision of 2026-11-05).

Rejected:

- **Printing drift in `orch status`.** Drift concerns the definition, not the work in flight; status stays as it is.
- **Including `flowdef.drift()` in the report.** The static check runs in the test suite; mixing both kinds in one report hides which one changed.

### Decision 8: No old path is removed in this step

The shadow computes beside the code and decides nothing, so there are no two live implementations of one behaviour (migration rule 1). The code that makes the transitions is the old path that F2 (`beads-orch-r28a`) removes when the engine drives; F2 removes the shadow with it. `flowdef.drift()` stays (ADR-0119 "Consequences").

Rejected: **letting the engine own the bound checks now** (for example `attempts < max_attempts` in `kinds`). The engine would then decide, which is F2's step and needs F1's evidence first.

### What this amends

- [ADR-0119](0119-target-architecture.md) Decision 1: implemented in shadow mode for the Ticket and Review units (F1). The engine computes every ticket-level transition beside the code and decides nothing; F2 (`beads-orch-r28a`) lets it drive, F3 (`beads-orch-j1ot`) adds the change and pipeline levels. ADR-0119 carries a note.
- [ADR-0080](0080-flow-show.md) Decision 1 ("nothing in them reads `flowdef`"): while the flow runs, the definition is read by the shadow flow engine only (`app/flowshadow.py`), which decides nothing (MODIFIED REQ-399). `cli` and `graph` still read it for `orch flow show` and `orch graph`. ADR-0080 carries an amendment note.

## Invariants

- **No push, branch move or merge** is added; merges still go only through `adapters.git.GitVcs.merge_into`.
- **Hooks never stop the loop** is untouched: no hook event is added. The shadow keeps the same guarantee for itself (Decision 3).
- **Agent output is untrusted:** outcomes are fixed names chosen by the code from its own decisions, never text from a result file or a ticket. The shadow reads no ticket text and no agent output.
- **No new runtime dependency**; `core` and `services` stay standard library only and import no legacy module.
- **Compatibility:** no `orch.toml` key, state field or result-file field changes. Journal readers skip unknown types, so an older orch reading a journal with `flow-drift` lines ignores them.

## Consequences and risks

- **Noise from a wrong rule.** A rule the definition does not express well yields a drift at every ticket. The log limit (Decision 6) keeps the log readable; the journal grows by at most one line per transition (about ten per ticket).
- **A missed observation site** shows up as `out-of-step` at the next site, not as silence. The `OBSERVED` test makes a missing site for a whole edge fail the gate.
- **Call-site churn.** About 15 one-line calls go into legacy modules that F2 rewrites. Each is marked with a comment naming F2 (`beads-orch-r28a`).
- **Lost memory after a restart.** The first observation of each unit after a restart cannot report `out-of-step` (Decision 5). This hides at most one drift per unit and restart.
- **Two descriptions remain.** Until F2, `flowdef` and the code both describe the ticket flow; the shadow makes their difference visible but does not remove it.
- **Security.** No new subprocess, push, tag, input or plugin-loading path. `orch flow drift` reads the local journal only and escapes what it prints. The threat-model and requirement-index lines are the security architect's part of this change.

## Migration plan

Nothing to migrate. No `orch.toml` key, state field, hook event, notification event, Beads label, metadata key, result-file field or dependency is added; workspaces need no action. Old journals have no `flow-drift` lines, and `orch flow drift` reports none. The shadow keeps its last-seen nodes in memory only.

New: the CLI command `orch flow drift [--repo DB] [--format text|json]`, the journal line type `flow-drift` and the feature `flow-shadow`.

F2 (`beads-orch-r28a`) replaces the observation calls by engine-driven transitions, removes `app/flowshadow.py` and the old transition code, and moves the review shadow into the Review state machine.

*Amendment 2026-11-09:* F3 ([ADR-0161](0161-flow-engine-changes.md)) lets the engine drive the change and archive levels. The pipeline level stays a description; it is out of scope of F3, and pipeline runs keep their run states.

**Rollback:** an older orch ignores the `flow-drift` lines and has no `orch flow drift`.

## Implementation guidance

Tickets follow `openspec/changes/flow-engine-shadow/tasks.md`. Modules and signatures:

- `core/flow.py` (new, standard library only): frozen dataclasses `FlowMachine(level: str, edges: tuple[tuple[str, str, str, str | None], ...], bounds: Mapping[str, int])`, `Observation(unit: str, before: str, outcome: str, after: str, counters: Mapping[str, int], flags: frozenset[str])`, `Expectation(edge: str | None, to: str | None, reason: DriftKind | None)`, `Drift(unit: str, kind: DriftKind, before: str, outcome: str, actual: str, expected: str | None)`; `DriftKind(StrEnum)` with `NO_EDGE = "no-edge"`, `OTHER_TARGET = "other-target"`, `OUT_OF_STEP = "out-of-step"`, `NO_RULE = "no-rule"`.
- `services/flowengine.py` (new): the outcome names and the flags `review-role`, `human-needed`, `integration`, `env-failure`; `RULES: Mapping[str, tuple[str, Callable[[Observation, Mapping[str, int]], bool]]]` keyed by edge id (Decision 2); `FlowEngine(machine: FlowMachine)` with `expect(observation: Observation) -> Expectation`. No I/O, no import of `flowdef`.
- `app/flowshadow.py` (new): `machine() -> FlowMachine` (once per process, from `flowdef.TICKET`, `flowdef.BOUNDS` and the configured bounds); `observe(db: str, unit: str, before: str, outcome: str, after: str, *, record: object, flags: Iterable[str] = ()) -> None`; the last-seen memory, the review-unit check (Decision 4) and forgetting at `merged`/`closed`; the drift kinds, the rate-limited log (20 signatures, then the pointer line) and the journal line; `OBSERVED: Mapping[str, str | None]`; `report(lines: Iterable[Mapping[str, object]], repo: str | None) -> list[dict[str, object]]`; `reset() -> None` for tests; the feature registration `flow-shadow`.
- `journal.py`: `flow-drift` in `_TYPES`; `append_flow_drift(repo, unit, *, level, kind, frm, outcome, to, expected) -> None`, cutting `repo` and `unit` like other ids, never raising.
- `hooks.py`: `beads_orch.app.flowshadow` in `BUILTIN_FEATURE_MODULES`.
- Observation sites (Decision 3): `loop.py`, `kinds.py`, `gitops.py`, `cli.py` (`cmd_approve`), `app/merge.py` (`finish_ticket`), one `observe` call after the code's own action, with the counters before the increment, and a comment naming F2 (`beads-orch-r28a`).
- `cli.py`: subcommand `drift` of `flow` with `--repo` and `--format text|json`, `skip_plugins=True`, reading `journal.read()` only and printing `app.flowshadow.report(...)`.
- Error paths: any exception inside `observe` is caught, logged as `flow shadow: <ExceptionType>` once per type and process, and `observe` returns `None`; a journal write failure is swallowed by `journal.append` as today; `orch flow drift` exits 0 (no drift or journal off), 1 (drift) or 2 (unknown repo, message on stderr); a malformed `flow-drift` line is skipped by the reader.
- Tests: `tests/unit/test_flowengine.py` (REQ-648, one case per edge, rule table against `flowdef.TICKET`), `tests/unit/test_flowshadow.py` (REQ-649 "Every edge has a site", REQ-650 "Review for a ticket elsewhere", REQ-651), `tests/unit/test_journal.py`, `tests/integration/test_flowshadow_sites.py` (the sites, REQ-650 "Review request", REQ-649 "Shadow error changes nothing"), `tests/unit/test_flow_drift_cli.py` (REQ-652), `tests/e2e/test_flow_shadow.py` (REQ-649 "Clean flow"). `tests/e2e/test_flow.py`, `tests/unit/test_graph_cli.py` and the merge-service tests pass unchanged.
- Docs in the same change: `docs/architecture.md` (the three new modules, the shadow and `orch flow drift`), `docs/architecture-target.md` (F1 done), the new guide page `docs/guide/how/flow-shadow.md`, `docs/guide/how/flow-graph.md`, `docs/guide/how/run-journal.md`, `docs/reference/cli.md`, the security index and a `feature` fragment.

## Amendment (2026-11-07, beads-orch-t31rv): the id in the review unit key

Clarification of Decision 4, answered in `beads-orch-brk4x.14`. In the review unit key `review:<db>:<id>`, `<id>` is the id of the **reviewed ticket** (the parent of the review ticket that `create_child` makes in `kinds._process_work`, or the ticket `loop._recover_review` adopts a review for), not the id of the review ticket. All three sites use the same key `review:<db>:<tid>`: the creation in `kinds._process_work`, the adoption in `loop._recover_review` and the verdict in `kinds._process_review`, so the unit is forgotten after the verdict.

Reason: the check of Decision 4 ("the reviewed ticket's last seen node is `review`") finds the reviewed ticket only through the unit key (`app.flowshadow._observe_review` strips `review:` and `<db>:` and reads the last seen node of that ticket). A key with the review ticket's id would find no last seen node, and the REQ-650 check would pass without checking anything. `tests/unit/test_flowshadow.py` pins `review:db:T-1` with `T-1` as the reviewed ticket; `tests/integration/test_flowshadow_sites.py::test_req650_review_request` asserts the key `review:<db>:<tid>` after the ticket's `attempt-gate>review:green` observation and no drift, and one assertion that observing the review unit while the ticket's last seen node is not `review` reports `out-of-step`. The `r` in the REQ-650 scenario ("the review unit `review:<db>:r`") and `<rid>` in the ticket text are a wording slip, not a different design; the key is internal to the shadow and not a released contract.

This holds for the shadow of this ADR. The later change `openspec/changes/flow-engine-tickets` (F2), which gives the review ticket its own record and node, rekeys the review unit by the review ticket (`review:<db>:<rid>`) and replaces this check; that is its own decision.

## Amendment (2026-11-07, ADR-0148): pre-gate failure and retry

[ADR-0148](0148-flow-shadow-drift.md) (change `flow-shadow-drift`, candidate `beads-orch-hudns`, MODIFIED REQ-651) adds two reading rules to Decision 5, next to `start` after `needs-human`:

- **A failure before the gate.** For a ticket unit, an observation `attempt-gate` with outcome `gate-red` of a unit last seen at `implement` or `post-run-checks` reports no `out-of-step`. The engine still checks it with the unit's counters and flags, so a wrong decision (retry, replan or hold) is still reported as `other-target` or `no-rule`. It stands in for the F2 edges `implement>attempt-gate:failed` and `post-run-checks>attempt-gate:failed` (`flow-engine-tickets` design Decision 4), which are not added on develop.
- **A retry.** An observation `start → dispatch` of a unit last seen at `implement` is a new dispatch (commit `6835a081`, now specified and tested).

The rules compare fixed node ids and the fixed outcome `gate-red` chosen by the code, never result or ticket text. Every other decision of this ADR stays.

## Amendment (2026-11-08, ADR-0152): approval in another process and retry after an escalation

[ADR-0152](0152-flow-shadow-followup.md) (change `flow-shadow-followup`, candidate `beads-orch-xz66u`, MODIFIED REQ-651) adds two reading rules to Decision 5, next to `start` after `needs-human` and the rules of ADR-0148:

- **An approval in another process.** For a ticket unit, an observation from `merge` of a unit last seen at `human-approval` reports no `out-of-step`. It follows the step `human-approval>merge:orch approve`, which `orch approve` made and observed in its own process, where this shadow's per-process memory does not reach. The engine still checks it with the unit's counters and flags, so a wrong merge or send-back is still reported as `no-edge`, `no-rule` or `other-target`. It stands in for F2's merge queue, which fires `human-approved` itself when it finds the stored approval (`flow-engine-tickets`).
- **A retry after an escalation.** An observation `start → dispatch` of a unit last seen at `attempt-gate` or `replan` is a new dispatch, like one last seen at `implement` (commit `641623ab`, now specified and tested).

The rules compare fixed node ids chosen by the code, never result, ticket or approval text, and change no approval rule. Every other decision of this ADR stays.
