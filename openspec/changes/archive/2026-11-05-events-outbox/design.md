# Design

## Context

ADR-0119 Decision 2 makes domain events with a persisted outbox the way orch reacts to transitions. `core/events.py` holds the types: `Event` (`unit`, `version`, `at`, key `<name>@<unit>#<version>`) and six subclasses. Plugin hooks are called inline today by `hooks.emit`, which catches and logs each hook's exception under a re-entrant lock. Two of the ten hook events report what a domain event reports: `merged` (`gitops._after_merge`, ticket merge, change merge and their crash recovery `finish_merged`) and `closed_unchanged` (`kinds`, a work ticket closed with no change). The state lives in `state.json`. `save_state` merges per entry for the sections in `state._DICT_SECTIONS`, and `state.reserve_ids` shows the pattern of a write to disk under the state lock outside the pass's in-memory state.

## Goals / Non-Goals

**Goals:** a persisted outbox behind a port, a subscriber registry with the "never stops the loop" guarantee, plugin hooks as the first subscriber, and `UnitMerged`, `UnitClosed` and `ChangeArchived` from today's call sites, with feature parity for plugin authors.

**Non-Goals:** the release trigger, notifications and journal as subscribers (A2); the other eight hook events; `UnitMerged` for merge kinds without a `merged` hook today (B1–B3); unit records (C1).

## Decisions

### Decision 1: Layers and modules

`ports/outbox.py` defines the Protocol `Outbox`: `add(entry) -> bool` (False when the key is stored), `pending() -> list[Entry]`, `mark(key, subscriber)` and `prune(now)`. `services/events.py` holds `SubscriberRegistry` (name → callable and the event names it takes) and `EventBus(outbox, registry, log, now)` with `publish(*events)` and `drain()`. It uses the standard library only and gets its logger and clock injected. `store/outbox.py` implements the port over `state.json`. `app/events.py` builds one bus per process, registers `plugin-hooks` and offers `publish` and `drain` to legacy modules.

Rejected: putting the bus into `hooks.py`. `hooks` is legacy and imports `config`. The A2 subscribers and the merge service (B1) need the bus from the `services` layer, which may not import legacy modules.

### Decision 2: The outbox lives in `state.json`, written under the state lock

`StateOutbox` reads and writes only the section `outbox` through `state._rewrite_state` (read the disk document, change the section, atomic replace), like `reserve_ids`. `outbox` joins `_DICT_SECTIONS`. A later `save_state` of the pass's in-memory state then adopts the disk entries, because the pass never changes them. Each mark is durable before its subscriber runs, without a full state save in the middle of a merge.

Rejected: a separate file `<data>/outbox.json`. The candidate puts the outbox behind the store interface over `state.json` "for now", and a second file needs its own lock and rollback story. Also rejected: writing the entries into the pass's state `s`. They would become durable only at the next `save_state`, so a crash before it would deliver a hook a second time after the restart.

### Decision 3: At most once: mark, then call

`publish` stores each event with the names of the subscribers registered for its name, then calls `drain`. `drain` goes through the pending entries in publish order. For each subscriber not yet in `delivered`, it writes the mark first and calls the subscriber after. A crash between the mark and the call loses that delivery, and it is never repeated. `loop` calls `drain` once at dispatcher start, after `load_plugins`, and logs `events: delivering <n> pending events` when there are any. A subscriber registered after the publish never gets the event.

Rejected: at-least-once (call, then mark). A plugin hook can trigger CI or send a message, and the candidate asks for at most once. Also rejected: delivering old events to a subscriber added later. An upgrade that adds a subscriber (A2) would then replay the history.

### Decision 4: The version, until unit records exist

The key needs the unit record version, and records come with C1. Until then, `publish` gives each unit's events one version: one more than the highest version of that unit among the stored entries, or 1. Events published in one call for one unit share it, so `UnitMerged` and `UnitClosed` of one merge carry the same version. C1 replaces this rule with the record version. ADR-0122 records this as a provisional amendment of ADR-0119 Decision 2.

Rejected: a fixed version 1 for one-shot events. A reopened ticket that merges again would be dropped as a duplicate. Also rejected: a separate version counter per unit in `state.json`. It would grow with every unit and is dropped by C1 anyway.

### Decision 5: A subscriber never stops the loop

`drain` catches `Exception` from each subscriber, logs `events: <subscriber> failed on <key>: <error>` and keeps the mark. A store error in `add` or `mark` (`OSError`, `RuntimeError` of an unreadable `state.json`) is logged as `events: outbox not written (<error>); delivering <key> in memory`. The bus then calls the subscribers from memory, still once each, so a hook runs as it does today. `publish` and `drain` hold one re-entrant lock, so a subscriber that publishes does not deadlock and parallel jobs publish one at a time. This widens the hooks guarantee from `hooks.emit` to every subscriber.

Rejected: retrying a failing subscriber. It breaks "at most once" and could call a plugin again and again.

### Decision 6: Plugin hooks as a subscriber, only for the events with a domain event

`hooks.plugin_hooks(event)` maps `UnitMerged` to `emit("merged", db=unit.db, ticket=row, branch=source)` and a `UnitClosed` with `outcome == "unchanged"` to `emit("closed_unchanged", db=unit.db, ticket=row, target=target)`. Every other event is ignored. `hooks.emit` keeps the hook calls, its error log `hook <fn> for <event> failed: <error>` and its lock. The direct calls of `merged` and `closed_unchanged` are removed, and an AST test keeps them out.

The other eight hook events keep their direct `hooks.emit` calls. `notify` belongs to A2. `answered`, `needs_human` and `delegated` report question and work-package changes (Q1). `ticket_done` is a transition (F2). `gate_flaky` and the provider pauses are not unit transitions. Each moves with the candidate that gives it a domain event.

Rejected: new event types for all ten hook events now. That is the work of later candidates and goes beyond the candidate, which names `UnitMerged`, `UnitClosed` and `ChangeArchived`.

### Decision 7: The event carries the Beads row the hook needs

The hooks pass the Beads row (`ticket`) that the call site has. A subscriber that runs after a restart cannot ask the call site. `Event` gets the optional field `row` (a read-only mapping, default empty), stored in the entry. `UnitClosed` gets `outcome` (`merged` or `unchanged`) and `target`. `UnitMerged.commit` is the target's tip after the merge. A fully delivered entry drops its row (Decision 8).

Rejected: reading the row again with `bd show` at delivery. That costs one `bd` start per hook and hands plugins a different row shape than today (a `bd show` row instead of the row the call site had).

### Decision 8: Pruning and bad entries

At each `drain`, an entry whose subscribers are all marked loses its `row`. It is removed when its `at` is more than 7 days old. Entries are written and read as plain JSON. A stored entry with an unknown event name, a bad unit reference or a bad field is skipped, logged once per drain as `events: skipped stored entry <key>: <why>` and pruned like a delivered one. An older orch without `outbox` in `_DICT_SECTIONS` keeps the section as an unknown top-level key.

Rejected: removing entries as soon as they are delivered. The key would protect nothing once records give real versions (C1). Also rejected: keeping entries forever, because `state.json` is rewritten on every save.

### Decision 9: The call sites

- `gitops._after_merge`, after the close and the log line and before the notification, where `merged` was emitted: `UnitMerged` and `UnitClosed(outcome="merged", reason=close_reason, target=target)`. The unit is `ticket:<db>:<tid>`, or `change:<db>:<change name>` for a change merge (the `change_key` of a change epic). Add `ChangeArchived(change:<db>:<name>)` when the ticket is the `archive_ticket` of its change record.
- `kinds`, where `closed_unchanged` was emitted: `UnitClosed(outcome="unchanged", reason=<the close reason>, target=<base>)` for `ticket:<db>:<tid>`.

Rejected: publishing `ChangeArchived` in `archive.py` after the archive commit. The commit is not on the target yet, and a held or sent-back archive runs again.

## Invariants

- **No push, branch moves only through `merge_into`:** untouched. The bus moves no branch, and a subscriber cannot change whether a merge happened.
- **A plugin hook never stops the loop:** kept. `hooks.emit` still catches each hook. The bus catches each subscriber and each store error (Decision 5).
- **Agent output is untrusted:** the Beads row is handed to plugins as data, as today. The outbox never runs anything named in an entry: a stored event name only selects a known type from `EVENT_TYPES`.
- **Compatibility:** `orch.toml`, the result file, the hook names and their arguments are unchanged. `state.json` gains one optional section. An older orch keeps it untouched. A newer orch reads a state without it as an empty outbox.

## Risks / Trade-offs

- [`state.json` grows] → rows are dropped once delivered, entries after 7 days. The Workflow follow-up measures the section.
- [Extra writes during a merge] → two to four small atomic writes per merge. No saving or cost is claimed; the follow-up counts the entries.
- [The provisional version (Decision 4) gives no deduplication across a repeated call site] → the same as today, where a repeated call site calls the hook again. C1 brings record versions.
- [Import cycles: `gitops` → `app.events` → `store.outbox` → `state`] → `gitops` and `kinds` import `app.events` inside the function if a cycle shows. The import-boundary test checks the layers.

## Migration Plan

No `orch.toml` change and no action for workspaces. The first `publish` creates the `outbox` section. Rollback: an older orch ignores the section and calls hooks inline again. Pending entries are then never delivered, which matches today's behaviour after a crash.
