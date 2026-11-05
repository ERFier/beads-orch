# Proposal

## Why

- **Step A1 of the approved rework.** The user approved the architecture rework on 2026-11-05 (~08:20 UTC, ADR-0119). ADR-0119 Decision 2 says that every transition others react to emits a typed domain event, written to a persisted outbox and delivered to each subscriber at most once. The groundwork (`beads-orch-7eqh`) added only the types in `src/beads_orch/core/events.py`. Nothing writes, stores or delivers them yet (`beads-orch-2c40`).
- **Code facts (develop, 0.54.0).** Plugin hooks are called inline: `gitops._after_merge` calls `hooks.emit("merged", ...)` after a ticket merge and after a change merge (also from the crash recovery `finish_merged`), and `kinds` calls `hooks.emit("closed_unchanged", ...)` when a work ticket closes with no change. A crash between the close and the call loses the hook call. No record says which hook ran.
- **The same sequence is repeated per merge kind.** The release trigger was missing on the change-merge path (`beads-orch-lrgb`, named in ADR-0119). Reactions written inline at each call site drift apart. A subscriber that reacts to one `UnitMerged` cannot drift. This change builds the outbox and moves plugin hooks onto it. The release trigger, notifications and journal follow in A2 (`beads-orch-s7a3`).

**No saving is claimed.** The change adds one write to `state.json` per published event and per delivery. It does not claim to save time or process starts. Merges and no-change closes are a few per hour, and each write is one small atomic replace (decision 2026-11-03, `beads-orch-2lov`). The Workflow follow-up measures the size of the `outbox` section.

Candidates: beads-orch-2c40

Coverage: beads-orch-2c40 full

## What Changes

- **Events are stored in an outbox before delivery (REQ-581).** `core/events.py` gets a JSON form of every event. A publish writes the event into the new `state.json` section `outbox`, keyed by its idempotency key `<name>@<unit>#<version>`, before any subscriber runs. A publish of a key that is already stored does nothing.
- **At most once per subscriber, also across a restart (REQ-582).** An entry names the subscribers registered at publish time. Before a subscriber is called, its name is written to the entry's `delivered` list. The dispatcher delivers entries that are still pending when it starts. A delivered subscriber is never called again for that entry.
- **A subscriber never stops the loop (REQ-583).** The new subscriber registry catches every exception of a subscriber and logs it. An outbox that cannot be written is logged, and the event is still delivered in memory, as hooks are called today.
- **Plugin hooks become the first subscriber (REQ-584).** The subscriber `plugin-hooks` turns `UnitMerged` into the hook `merged` and a `UnitClosed` with outcome `unchanged` into `closed_unchanged`. It uses the same keyword arguments, in the same order relative to the close, the log line and the notification. `hooks.emit` stays the function that calls the hook functions and catches their errors. The direct `emit("merged", ...)` and `emit("closed_unchanged", ...)` calls are removed.
- **Today's call sites emit the events (REQ-585).** `gitops._after_merge` publishes `UnitMerged` and `UnitClosed` for a ticket merge and for a change merge, and `ChangeArchived` when the merged ticket is the archive ticket of its change. `kinds` publishes `UnitClosed` (outcome `unchanged`) for a no-change close.
- **The outbox stays small (REQ-586).** A fully delivered entry drops its Beads row at once. It is removed 7 days after its event. An entry with an unknown event name or a bad field is skipped and logged, never delivered and never fatal.
- **Layers (ADR-0119 Decision 6).** The port `ports/outbox.py` (`Outbox`), the service `services/events.py` (`SubscriberRegistry`, `EventBus`), the store `store/outbox.py` (`StateOutbox`, over `state.json`) and the composition `app/events.py`. Legacy modules publish only through `app.events.publish`.
- **Docs.** ADR-0122 (amends ADR-0119 Decision 2 with the provisional version rule of design Decision 4), `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md` (hooks), the guide page `docs/guide/how/prompts-and-plugins.md`, the security index and a `changed` fragment.

New:
- state: the top-level section `outbox` of `state.json`, a map from idempotency key to `{"event": {...}, "subscribers": [...], "delivered": [...]}`;
- core: the event fields `row` (all events), `outcome` and `target` (`UnitClosed`), and `Event.to_record()`/`event_from_record()`;
- log lines: `events: <subscriber> failed on <key>: <error>`, `events: outbox not written (<error>); delivering <key> in memory`, `events: delivering <n> pending events` and `events: skipped stored entry <key>: <why>`.

No new `orch.toml` key, CLI command, hook event, Beads label, result-file field or dependency. The hook names, their keyword arguments and the "hooks never stop the loop" guarantee are unchanged.

Out of scope:
- Moving the release trigger, notifications and the run journal onto the outbox. That is A2 (`beads-orch-s7a3`).
- The other hook events (`ticket_done`, `answered`, `needs_human`, `delegated`, `notify`, `gate_flaky`, `provider_paused`, `provider_resumed`). They have no domain event in `core/events.py`; they keep their direct `hooks.emit` call until the candidate that types their unit moves them (design Decision 6).
- `UnitMerged` from the merge kinds that emit no `merged` hook today (mini change, bug batch, resolution, release merges). The parity matrix keeps that promise as a strict xfail for the merge service (B1, B2, B3).
- Unit records and their versions (C1 `beads-orch-td2a`). Until then the event version comes from the outbox (design Decision 4).
- `UnitCreated`, `UnitTransitioned` and `ChangePlanned`: no call site publishes them in this change.

## Capabilities

### New Capabilities

- `domain-events`:
  - Domain events are stored in an outbox before delivery (REQ-581).
  - Each subscriber gets each event at most once, also across a restart (REQ-582).
  - A subscriber never stops the loop (REQ-583).
  - Plugin hooks are a subscriber of the outbox (REQ-584).
  - Merges, no-change closes and archives emit domain events (REQ-585).
  - The outbox keeps only recent and pending entries (REQ-586).

### Modified Capabilities

None. No current spec describes plugin hooks or their delivery.

## Impact

- **Code:**
  - `core/events.py`: the `row` field, `UnitClosed.outcome` and `UnitClosed.target`, `to_record` and `event_from_record`.
  - `ports/outbox.py` (new): the `Outbox` Protocol.
  - `services/events.py` (new, standard library only): `SubscriberRegistry` and `EventBus` (`publish`, `drain`).
  - `store/outbox.py` (new): `StateOutbox`, which reads and writes only the `outbox` section of `state.json` under the state lock.
  - `state.py`: `outbox` joins `_DICT_SECTIONS`, so `save_state` merges it per entry.
  - `app/events.py` (new): builds the bus, registers `plugin-hooks`, and offers `publish` and `drain`.
  - `hooks.py`: the subscriber `plugin_hooks(event)`.
  - `gitops.py`, `kinds.py`: publish instead of the two direct hook calls. `loop.py`: `drain` at dispatcher start after `load_plugins`.
- **Tests:**
  - `tests/unit`: the JSON round trip, the bus with an in-memory outbox (at most once, restart, failing subscriber, failing outbox, re-entrant publish), `StateOutbox` on a temporary `state.json` (merge with `save_state`, pruning, bad entries), the plugin-hook mapping, and an AST guard against direct `emit("merged"` and `emit("closed_unchanged"` calls.
  - `tests/integration`: the existing `merged` and `closed_unchanged` hook tests (`tests/unit/test_extending.py`, `tests/integration/test_req_empty_branch.py`, `tests/integration/test_change_merge.py`) pass unchanged; one new test shows the `outbox` entries a ticket merge leaves in `state.json`.
  - No e2e test: the restart case needs no loop, and the unit tier shows it with a reloaded store.
- **Invariants:** no push, tag or branch move is added. Merges still go only through `merge_into`. "A plugin hook never stops the loop" is kept and widened to every subscriber (design Decision 5). Agent output is still untrusted. The Beads row in an entry is data handed to plugins as today, never code or arguments.
