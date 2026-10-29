# Proposal

## Why

- **A notification has no type.** `notify.notify(text, title)` takes free text only. Its 15 callers in `cli.py`, `kinds.py`, `gitops.py`, `loop.py` and `pipeline.py` (counted on 2026-10-29) send questions, human tasks, "Ticket needs you", "Ready to merge", "Merge blocked", "Merge blocked (env)", "Approval void", "Provider paused", the pipeline's unconfirmed close and the start of a release gate. Nothing can be filtered, prioritised or routed by kind.
- **One channel at a time.** ntfy is built in (`[notify] ntfy_url`, a secret reference since ADR-0035). A plugin `notify` hook *replaces* ntfy, so a second channel means losing the first.
- **orch is silent about what it finished.** On 2026-10-27 the last orch notification was at 10:59 UTC (a hold at `command:install`). The releases 0.34.1 (15:32) and 0.34.2 (18:31) sent nothing. Run started or finished, step done, release done, change merged, new ranking, next batch chosen and "restarted into a new version" reach the user only through the supervisor script, which parses orch's console log and posts to the same ntfy topic.
- **Ticket notifications lack readable names.** "Ticket needs you" sends `<id> (<db>): <why>` without the ticket title; pipeline messages name the database but not the change.
- **Office hours exist, notifications ignore them.** Since office-hours (0.31.0, ADR-0045) the machine-local `machine.toml` has windows and profiles, and `schedule.current()` gives the active profile. A "Merge blocked" at 02:00 still pushes like one at 10:00.
- **No saving is claimed.** The change removes the console parsing of the supervisor script for orch's own events; it claims no time or process saving.

This change takes the candidate `beads-orch-qdz1`.

Candidates: beads-orch-qdz1

## What Changes

- **Typed events.** Every notification is one event of a fixed catalogue, in one of two groups:
  - `action` (orch needs the human; today's notifications): `question`, `human-task`, `needs-human`, `ready-to-merge`, `merge-blocked`, `merge-blocked-env`, `approval-void`, `provider-paused`, `pipeline-close-check`, and `message` for plugin calls of the old `notify.notify`;
  - `info` (new; orch reports what happened): `pipeline-started`, `pipeline-finished`, `pipeline-step`, `release-started`, `released`, `restarted`, `change-merged`, `ranking`, `batch-chosen`, `provider-resumed`, `gate-flaky`.
- **Readable names.** A ticket event names the ticket title next to its id, a pipeline event the change name, a `batch-chosen` event the batch name and its candidates' titles, a `released` event the version. All of it is untrusted text: cleaned, one line per field, length-limited.
- **Per-event settings in `orch.toml`.** `[notify.events.<event or group>]` with `enabled`, `priority` (`min`, `low`, `default`, `high`, `urgent`), `channels` and `repeat_minutes`. Settings resolve from built-in defaults, then the group table, then the event table. Config load refuses an unknown event name, key or value.
- **Per-window settings in `machine.toml`.** `[profiles.<name>.notify.<event or group>]` takes the same keys and overrides `orch.toml` while that profile is active (for example silence `merge-blocked` off hours).
- **Several channels.** A channel is a function registered with `hooks.channel(name)` that receives a `notify.Notification`. `ntfy` and `hook` (the existing `notify` hook event) are built in; plugins add more through `[plugins]`. `[notify] channels` lists the channels used by default; a failing channel is logged and never stops the loop or the other channels.
- **Noise control.** `repeat_minutes` drops a repeat of the same event for the same subject within that many minutes (default 0: off).
- **ntfy priority.** The ntfy channel sends the `Priority` header for any priority other than `default`.
- **Defaults keep today's behaviour for `action` events** (on, priority `default`, channel `ntfy` or, when a `notify` hook is registered and `[notify] channels` is unset, `hook`). `info` events are on at priority `low`, except `pipeline-step` (off).
- **`orch doctor`:** the `notifications` feature also counts `[notify] channels` as configured, and warns about a channel name no module registered.

New `orch.toml` keys: `[notify] channels`, `[notify.events.<name>]` with `enabled`, `priority`, `channels`, `repeat_minutes`. New `machine.toml` table: `[profiles.<name>.notify.<name>]` with the same four keys. New plugin API: `hooks.channel`, `hooks.CHANNELS`, `notify.Notification`, `notify.event`. No new state field, result-file field, journal field, hook event, kind, label, CLI command or option, module of `beads_orch` or dependency. Not BREAKING: without the new keys every `action` notification is sent as before (same text plus readable names, same channel); the new `info` notifications are low priority and can be turned off with `[notify.events.info] enabled = false`.

Out of scope:
- Slack and Teams channels (incoming webhooks) and an entry-point group `beads_orch.notifiers` for channel discovery; `[plugins]` stays the only way to load a channel (backlog `beads-orch-hig5`).
- Delayed sending ("only if still blocked after N minutes") and "resolved" follow-up notifications. They need a queue of pending notifications in the state (backlog `beads-orch-i2vz`).
- A separate `pipeline-held` event. A hold already creates a `human-task` ticket "Pipeline of `<db>` held at `<step>`", which is notified as `human-task`.
- Changing the `notify` hook event's arguments or the `orch notify` command.

## Capabilities

### New Capabilities

- `notifications`: typed events, their settings in `orch.toml` and `machine.toml`, channels, repeat suppression, the ntfy priority and the informational events (REQ-342..REQ-352).

### Modified Capabilities

- `office-hours`: the settings file check covers the `notify` table of a profile.
- `secrets`: `[notify] events` is the one `[notify]` key other than `ntfy_url` and `ntfy_token` whose value may be a table.
- `workspace-doctor`: the built-in feature `notifications` also counts `[notify] channels` and checks channel names.

## Impact

- **Code:**
  - `config.py`: the catalogue `NOTIFY_EVENTS` (name → group), `NOTIFY_PRIORITIES`, the shared check `check_notify_table` and the load check of `[notify] channels` and `[notify.events]`.
  - `secrets.py`: `check_tables` lets `[notify] events` hold tables.
  - `schedule.py`: `Profile.notify`, checked with `config.check_notify_table` (a new direct import of `config`, which `flow` already imports).
  - `hooks.py`: `CHANNELS` and the decorator `channel(name, *, builtin=False)`.
  - `notify.py`: `Notification`, `event(...)`, settings resolution, channel fan-out, repeat suppression, the built-in channels `ntfy` (with `Priority`) and `hook`; `notify(text, title)` stays as the event `message`; the `notifications` feature.
  - Callers: `cli.py`, `kinds.py`, `gitops.py`, `loop.py`, `pipeline.py`, `candidates.py` send typed events; new `info` events in `pipeline.py` (run, step, release, restart, batch), `gitops.py` (change merge, flaky gate), `kinds.py` (ranking) and `loop.py` (provider resumed).
  - Both `orch.toml` templates: a commented `[notify.events.info]` example.
- **Tests:** offline, `tests/unit` (catalogue, config and schedule checks, resolution, fan-out, repeats, ntfy request, text of each event) and `tests/integration` (events of a pipeline run and a change merge with the fake `bd` and a recording plugin channel). No e2e test. `tests/fakes/` unchanged. No existing test is weakened; tests that assert a notification's exact text are extended for the readable names.
- **Docs:** ADR-0067, `docs/decisions.md`, `docs/extending.md` (notifications, channels, the office-hours profile table), `docs/architecture.md` (module rows and import direction), `docs/security/threat-model.md`, `README.md` (`[notify]`), `changelog.d/+notification-routing.added.md`.
- **Invariants:** no push, no tag, no merge, no branch move. "A plugin hook can never stop the loop" extends to channels: every channel call is caught and logged. Ticket text stays data: it never becomes a command, an argument other than the message body, an HTTP header other than the cleaned `Title`, or a channel name.
