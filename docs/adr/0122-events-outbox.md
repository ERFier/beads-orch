# ADR-0122: Domain events go through a persisted outbox in `state.json`, delivered at most once per subscriber; plugin hooks are the first subscriber

Status: Accepted · Date: 2026-11-05 · Candidate `beads-orch-2c40` · Spec `openspec/changes/events-outbox` (capability `domain-events`, REQ-581 to REQ-586) · Amends [ADR-0119](0119-target-architecture.md) Decision 2 (provisional version rule until unit records exist, Decision 4 below) · Builds on [ADR-0119](0119-target-architecture.md) (step A1 of the target architecture), [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency) and [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (merges only through `merge_into`)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0129](0129-event-reactions.md) (D6, D7): more reactions become subscribers; event fields data, change, target/commit, finished; [ADR-0133](0133-merge-service.md) (D4): ticket events carry the saved record version; outbox rule only for version 0.

## Context

This is step A1 of the architecture rework. The user approved the rework on 2026-11-05 (~08:20 UTC, ADR-0119). ADR-0119 Decision 2 says that every transition others react to emits a typed domain event, which is written to a persisted outbox and delivered to each subscriber at most once. The groundwork (`beads-orch-7eqh`) added only the types in `src/beads_orch/core/events.py`: `Event` (`unit`, `version`, `at`, idempotency key `<name>@<unit>#<version>`), six subclasses and `EVENT_TYPES`. Nothing writes, stores or delivers them yet (`beads-orch-2c40`).

Code facts (develop, 0.54.0):

- **Plugin hooks are called inline.** `gitops._after_merge` calls `hooks.emit("merged", ...)` after a ticket merge and after a change merge, also from the crash recovery `finish_merged`. `kinds` calls `hooks.emit("closed_unchanged", ...)` when a work ticket closes with no change. A crash between the close and the call loses the hook call, and no record says which hook ran. `hooks.emit` catches and logs each hook's exception under a re-entrant lock.
- **The same sequence is repeated per merge kind.** The release trigger was missing on the change-merge path (`beads-orch-lrgb`, named in ADR-0119). Reactions written inline at each call site drift apart; a subscriber that reacts to one `UnitMerged` cannot.
- **State.** The state lives in `state.json`. `save_state` merges per entry for the sections in `state._DICT_SECTIONS`, and `state.reserve_ids` writes to disk under the state lock outside the pass's in-memory state.

Two of the ten hook events report what a domain event reports: `merged` and `closed_unchanged`. This decision builds the outbox and moves those two onto it. The release trigger, notifications and the run journal follow in A2 (`beads-orch-s7a3`).

**No saving is claimed.** The change adds one `state.json` write per published event and one per delivery (two to four small atomic writes per merge). It does not claim to save time or process starts. Merges and no-change closes are a few per hour, and each write is one small atomic replace with an fsync (decision 2026-11-03, `beads-orch-2lov`). The Workflow follow-up measures the size of the `outbox` section and counts the entries.

## Decision

### Decision 1: Layers and modules

- `ports/outbox.py` defines the Protocol `Outbox`: `add(entry) -> bool` (False when the key is already stored), `pending() -> list[Entry]`, `mark(key, subscriber)` and `prune(now)`.
- `services/events.py` holds `SubscriberRegistry` (subscriber name → callable and the event names it takes) and `EventBus(outbox, registry, log, now)` with `publish(*events)` and `drain()`. Standard library only; logger and clock are injected.
- `store/outbox.py` holds `StateOutbox`, which implements the port over `state.json`.
- `app/events.py` builds one bus per process, registers `plugin-hooks` and offers `publish` and `drain`. Legacy modules publish only through `app.events.publish`.

Rejected: putting the bus into `hooks.py`. `hooks` is legacy and imports `config`. The A2 subscribers and the merge service (B1) need the bus from the `services` layer, which may not import legacy modules (ADR-0119 Decision 6).

### Decision 2: The outbox lives in `state.json`, written under the state lock

`StateOutbox` reads and writes only the top-level section `outbox` through `state._rewrite_state` (read the disk document, change the section, atomic replace), like `reserve_ids`. The section is a map from idempotency key to `{"event": {...}, "subscribers": [...], "delivered": [...]}`. `outbox` joins `_DICT_SECTIONS`, so a later `save_state` of the pass's in-memory state adopts the disk entries, which the pass never changes. Each mark is durable before its subscriber runs, without a full state save in the middle of a merge.

Rejected:

- A separate file `<data>/outbox.json`. The candidate puts the outbox behind the store interface over `state.json` "for now", and a second file needs its own lock and rollback story.
- Writing the entries into the pass's state `s`. They would become durable only at the next `save_state`, so a crash before it would deliver a hook a second time after the restart.

### Decision 3: At most once: mark, then call

`publish` stores each event with the names of the subscribers registered for its name, then calls `drain`. `drain` goes through the pending entries in publish order. For each subscriber not yet in `delivered`, it writes the mark first and calls the subscriber after. A crash between the mark and the call loses that delivery, and it is never repeated. `loop` calls `drain` once at dispatcher start, after `load_plugins`, and logs `events: delivering <n> pending events` when there are any. A subscriber registered after the publish never gets the event.

Rejected:

- At-least-once (call, then mark). A plugin hook can trigger CI or send a message, and the candidate asks for at most once.
- Delivering old events to a subscriber added later. An upgrade that adds a subscriber (A2) would then replay the history.

### Decision 4: The version, until unit records exist (provisional amendment of ADR-0119 Decision 2)

**Amendment (2026-11-06, `beads-orch-s624l.3`):** [ADR-0133](0133-merge-service.md) Decision 5 gives ticket events the version their transition's state save stored; this outbox rule stays only for units without records (changes, runs), and the bus keeps a version above 0 that the caller sets.

The idempotency key needs the unit record version, and records come with C1 (`beads-orch-td2a`). Until then, `publish` gives each unit's events one version: **one more than the highest stored version of that unit among the outbox entries, or 1 when none is stored. Events of one publish call for one unit share it**, so `UnitMerged` and `UnitClosed` of one merge carry the same version. C1 replaces this rule with the record version and removes it in the same change.

This amends ADR-0119 Decision 2, which says the key is built from the unit's version; the amendment note at the top of that decision links here.

Rejected:

- A fixed version 1 for one-shot events. A reopened ticket that merges again would be dropped as a duplicate.
- A separate version counter per unit in `state.json`. It would grow with every unit and is dropped by C1 anyway.

### Decision 5: A subscriber never stops the loop

`drain` catches `Exception` from each subscriber, logs `events: <subscriber> failed on <key>: <error>`, keeps the mark and goes on with the next subscriber. A store error in `add` or `mark` (`OSError`, or the `RuntimeError` of an unreadable `state.json`) is logged as `events: outbox not written (<error>); delivering <key> in memory`; the bus then calls the subscribers from memory, still once each, so a hook runs as it does today. `publish` and `drain` hold one re-entrant lock, so a subscriber that publishes does not deadlock and parallel jobs publish one at a time. This widens the AGENTS.md guarantee "a plugin hook can never stop the loop" from `hooks.emit` to every subscriber.

Rejected: retrying a failing subscriber. It breaks "at most once" and could call a plugin again and again.

### Decision 6: Plugin hooks as a subscriber, only for the events with a domain event

**Amendment (2026-11-06, `beads-orch-s7a3`):** [ADR-0129](0129-event-reactions.md) moves the `change-merged`, `pipeline-started`, `pipeline-step`, `pipeline-finished` and `released` notifications, the pipeline journal lines, the release trigger and the Workflow follow-up onto subscribers registered after `plugin-hooks`, and adds the event fields `data`, `UnitMerged.change`, `ChangeArchived.target`/`commit` and the `UnitClosed` outcome `finished` to those of Decision 7.

`hooks.plugin_hooks(event)` maps `UnitMerged` to `emit("merged", db=unit.db, ticket=row, branch=source)` and a `UnitClosed` with `outcome == "unchanged"` to `emit("closed_unchanged", db=unit.db, ticket=row, target=target)`. Every other event is ignored. `hooks.emit` keeps the hook calls, its error log `hook <fn> for <event> failed: <error>` and its lock. The direct calls of `merged` and `closed_unchanged` are removed, and an AST test keeps them out.

The other eight hook events keep their direct `hooks.emit` calls: `notify` belongs to A2; `answered`, `needs_human` and `delegated` report question and work-package changes (Q1); `ticket_done` is a transition (F2); `gate_flaky` and the provider pauses are not unit transitions. Each moves with the candidate that gives it a domain event.

Rejected: new event types for all ten hook events now. That is the work of later candidates and goes beyond the candidate, which names `UnitMerged`, `UnitClosed` and `ChangeArchived`.

### Decision 7: The event carries the Beads row the hook needs

The hooks pass the Beads row (`ticket`) that the call site has, and a subscriber that runs after a restart cannot ask the call site. `Event` gets the optional field `row` (a read-only mapping, default empty), stored in the entry. `UnitClosed` gets `outcome` (`merged` or `unchanged`) and `target`. `UnitMerged.commit` is the target's tip after the merge. `Event.to_record()` and `event_from_record()` give the JSON form. A fully delivered entry drops its row (Decision 8).

Rejected: reading the row again with `bd show` at delivery. That costs one `bd` start per hook and hands plugins a different row shape than today.

### Decision 8: Pruning and bad entries

At each `drain`, an entry whose subscribers are all marked loses its `row`; it is removed when its `at` is more than 7 days old. Entries are written and read as plain JSON. A stored entry with an unknown event name, a bad unit reference or a bad field is skipped, logged once per drain as `events: skipped stored entry <key>: <why>`, never delivered, and pruned like a delivered one. An older orch without `outbox` in `_DICT_SECTIONS` keeps the section as an unknown top-level key.

Rejected:

- Removing entries as soon as they are delivered. The key would protect nothing once records give real versions (C1).
- Keeping entries forever, because `state.json` is rewritten on every save.

### Decision 9: The call sites

- `gitops._after_merge`, after the close and the log line and before the notification, where `merged` was emitted: `UnitMerged` and `UnitClosed(outcome="merged", reason=close_reason, target=target)`. The unit is `ticket:<db>:<tid>`, or `change:<db>:<change name>` for a change merge (the `change_key` of a change epic). Add `ChangeArchived(change:<db>:<name>)` when the ticket is the `archive_ticket` of its change record.
- `kinds`, where `closed_unchanged` was emitted: `UnitClosed(outcome="unchanged", reason=<the close reason>, target=<base>)` for `ticket:<db>:<tid>`.

Rejected: publishing `ChangeArchived` in `archive.py` after the archive commit. The commit is not on the target yet, and a held or sent-back archive runs again.

### Requirements

The capability `domain-events` holds REQ-581 (stored before delivery), REQ-582 (at most once, also across a restart), REQ-583 (a subscriber never stops the loop), REQ-584 (plugin hooks are a subscriber), REQ-585 (merges, no-change closes and archives emit events) and REQ-586 (the outbox keeps only recent and pending entries). Their index lines in the security requirements are a follow-up of the security architect.

## Invariants

- **No push, branch moves only through `merge_into`:** untouched. The bus moves no branch, and a subscriber cannot change whether a merge happened.
- **A plugin hook never stops the loop:** kept. `hooks.emit` still catches each hook; the bus catches each subscriber and each store error (Decision 5).
- **Agent output is untrusted:** the Beads row is handed to plugins as data, as today. The outbox never runs anything named in an entry: a stored event name only selects a known type from `EVENT_TYPES`.
- **Compatibility:** `orch.toml`, the result file, the hook names and their keyword arguments are unchanged. `state.json` gains one optional section. An older orch keeps it untouched; a newer orch reads a state without it as an empty outbox.

## Consequences and risks

- **`state.json` grows.** Rows are dropped once delivered, entries after 7 days. The Workflow follow-up measures the section.
- **Extra writes during a merge.** Two to four small atomic writes per merge. No saving or cost is claimed; the follow-up counts the entries.
- **The provisional version (Decision 4) gives no deduplication across a repeated call site.** The same as today, where a repeated call site calls the hook again. C1 brings record versions.
- **Import cycles** (`gitops` → `app.events` → `store.outbox` → `state`). `gitops` and `kinds` import `app.events` inside the function if a cycle shows. `tests/unit/test_import_boundaries.py` checks the layers.
- **Security.** No new subprocess, git operation, push or plugin-loading path. The new parsed input is the `outbox` section of orch's own `state.json`; a bad entry is skipped and logged (Decision 8), and an event name only selects a type from `EVENT_TYPES`.

## Migration plan

No `orch.toml` change and no action for workspaces. The first `publish` creates the `outbox` section. Rollback: an older orch ignores the section and calls hooks inline again; pending entries are then never delivered, which matches today's behaviour after a crash. Plugin authors see the same hook names, arguments and order relative to the close, the log line and the notification.

## Implementation guidance

- `core/events.py`: the field `row: Mapping[str, Any]` (default empty, read-only) on `Event`; `UnitClosed.outcome: Literal["merged", "unchanged"]` and `UnitClosed.target: str`; `Event.to_record() -> dict[str, Any]` and `event_from_record(record: Mapping[str, Any]) -> Event`, which raises `ValueError` for an unknown name, unit reference or field.
- `ports/outbox.py`: `Entry` (key, event record, `subscribers: tuple[str, ...]`, `delivered: tuple[str, ...]`) and the Protocol `Outbox` of Decision 1.
- `services/events.py`: `SubscriberRegistry.register(name: str, fn: Callable[[Event], None], events: Iterable[str])`; `EventBus.publish(*events: Event) -> None` and `EventBus.drain() -> None` under one `threading.RLock`; the version rule of Decision 4 and the error paths of Decision 5.
- `store/outbox.py`: `StateOutbox(path)` over `state._rewrite_state`; pruning and bad entries per Decision 8.
- `state.py`: `outbox` in `_DICT_SECTIONS`.
- `app/events.py`: the process bus, the `plugin-hooks` registration, `publish` and `drain`.
- `hooks.py`: `plugin_hooks(event)` per Decision 6. `gitops.py`, `kinds.py`: publish per Decision 9 and drop the two direct calls. `loop.py`: `drain` after `load_plugins`.
- Docs in the same changes: `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md` (hooks), `docs/guide/how/prompts-and-plugins.md`, the security index lines for REQ-581 to REQ-586 and a `changed` fragment.
- Tests: unit tests for the JSON round trip, the bus with an in-memory outbox (at most once, restart, failing subscriber, failing outbox, re-entrant publish), `StateOutbox` on a temporary `state.json` (merge with `save_state`, pruning, bad entries), the plugin-hook mapping and an AST guard against direct `emit("merged"` and `emit("closed_unchanged"` calls; the existing hook tests (`tests/unit/test_extending.py`, `tests/integration/test_req_empty_branch.py`, `tests/integration/test_change_merge.py`) pass unchanged; one integration test shows the `outbox` entries a ticket merge leaves in `state.json`.
