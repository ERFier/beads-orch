# Design

## Context

The decisions rely on these code facts (`src/beads_orch/notify.py`, `hooks.py`, `config.py`, `schedule.py`, the callers; ADR-0004, ADR-0035, ADR-0045, ADR-0065):

- **`notify.notify(text, title)`.** When any `notify` hook is registered it calls `emit("notify", text=text, title=title)` and stops. Otherwise it resolves `[notify] ntfy_url` (and `ntfy_token`) as secret references, checks the scheme and the token, and POSTs `text` with the headers `Title` and `Tags: robot`. Without a URL, or when resolving fails, it logs `NOTIFY <title>:` and the indented text. A failed request is logged, never raised.
- **The callers (15, counted on 2026-10-29):**

  | Today's title | Where | Event of this change |
  |---|---|---|
  | New question for you | `kinds.py` (2), `cli.py` `cmd_ask` | `question` |
  | `<n> open question(s)` | `cli.py` `cmd_notify` | `question` |
  | Task for you | `loop.notify_human_tasks` | `human-task` |
  | Ticket needs you | `gitops.needs_human` | `needs-human` |
  | Ready to merge | `gitops.py` (3) | `ready-to-merge` |
  | Merge blocked | `gitops.reopen_after_merge_failure` | `merge-blocked` |
  | Merge blocked (env) | `gitops.hold_after_env_fault` | `merge-blocked-env` |
  | Approval void | `loop.py` | `approval-void` |
  | Provider paused | `kinds.py` | `provider-paused` |
  | orch pipeline (unconfirmed close) | `pipeline._close_needs_confirm` | `pipeline-close-check` |
  | orch pipeline (release gate started) | `pipeline._release_commit` | `release-started` |

- **Hook events.** `hooks.EVENTS` already has `merged`, `gate_flaky`, `provider_paused`, `provider_resumed` and `needs_human`; `hooks.emit` catches every hook exception and serialises hooks with one lock.
- **Pipeline log points.** `pipeline._begin` logs `run <run> started`, `_advance` logs `run <run> finished`, `_step_once` logs `<step> done`, `_release` ends `done` with `released v<version>`, `_restart_self` returns `done` with `already running the new process` in the restarted process, `next_batch` chooses the batch for `propose`. A hold creates a `needs-human`, `human-task` ticket "Pipeline of `<db>` held at `<step>`", which `notify_human_tasks` notifies.
- **Ranking.** `kinds.process_rank` stores a ranking and logs `rank done, <b> batches, <p> proposals`.
- **Change merge.** `gitops` emits `merged` for the epic when a change merges into its base (`emit("merged", db=db, ticket=epic_issue, branch=name)`).
- **Machine settings.** `schedule.load` reads `[profiles.<name>]` with a closed key list and raises `ScheduleError(path, key, problem)`. `schedule.current()` is the pass's `Active` in `orch run` and `Active()` (no profile) in any other command. `schedule` imports only the standard library, `flow` and `util`; `flow` imports `config`.
- **Features.** `notify.py` registers the feature `notifications` (`[notify] ntfy_url` or a `notify` hook, ADR-0065).

Goals:
- Every notification has a type that settings can match.
- Several channels at once, extensible by plugins without code in orch.
- Settings per event and per office-hours profile.
- orch itself reports finished work, so the supervisor needs no console parsing for it.

Non-goals:
- Slack, Teams or other bundled channels beyond `ntfy` and `hook`.
- Channel discovery through entry points.
- Delayed or "resolved" notifications.
- A change of the `notify` hook event or of `orch notify`.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the reserved ids REQ-342..REQ-352 (reserved with `orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index. The ADR number ADR-0067 is reserved. The MODIFIED requirements of `office-hours` and `workspace-doctor` keep their ids.

| ID | Requirement | Capability |
|---|---|---|
| REQ-342 | Every notification is a typed event | notifications |
| REQ-343 | Notification text names its subject and stays data | notifications |
| REQ-344 | Event settings in orch.toml are checked at load | notifications |
| REQ-345 | Event settings resolve in layers | notifications |
| REQ-346 | A profile overrides event settings while it is active | notifications |
| REQ-347 | Channels are registered and several are used at once | notifications |
| REQ-348 | A failing channel never stops the loop | notifications |
| REQ-349 | The built-in channels keep today's behaviour | notifications |
| REQ-350 | The ntfy channel sends the priority | notifications |
| REQ-351 | Repeats within repeat_minutes are dropped | notifications |
| REQ-352 | orch reports finished work as info events | notifications |

## Decisions

### Decision 1: A fixed catalogue of events in two groups

`config.NOTIFY_EVENTS` maps each event name to its group and its fixed title:

- `action` (orch needs the human): `question`, `human-task`, `needs-human`, `ready-to-merge`, `merge-blocked`, `merge-blocked-env`, `approval-void`, `provider-paused`, `pipeline-close-check`, `message`.
- `info` (orch reports): `pipeline-started`, `pipeline-finished`, `pipeline-step`, `release-started`, `released`, `restarted`, `change-merged`, `ranking`, `batch-chosen`, `provider-resumed`, `gate-flaky`.

The group names `action` and `info` are reserved and never event names. Each built-in caller sends exactly one event of the table in Context; `notify.notify(text, title)` stays for plugins and sends `message` with the caller's title.

The catalogue lives in `config.py` because both checks need it: config load (`orch.toml`) and `schedule.load` (`machine.toml`). `schedule` imports `config` directly; that adds no new direction, since `flow`, which `schedule` already imports, imports `config`.

*Rejected:*
- **Plugin-defined events.** A typo in a setting could then never be refused at load, because plugins load after the config. Plugins send `message` or a later change adds events.
- **One event per today's title** (for example `ready-to-merge-change`). The three "Ready to merge" calls are one thing for the human.
- **A `pipeline-held` event.** The hold ticket is a `human-task` and is already notified; a second push per hold is noise.
- **The catalogue in `notify.py`.** `schedule` and `config` cannot import it (`notify` imports `config` and `hooks`).
- **A new module for the catalogue.** One constant and one check function do not justify a module and another import edge.

### Decision 2: The text names its subject; the title is fixed

`notify.event(name, text, *, db=None, subject=None, title=None)` builds a `Notification(event, group, priority, title, text, db, subject)`:

- `title` is the catalogue title (for example `Ticket needs you`, `Released`), except for `message`, where it is the caller's title as today.
- `text` names the subject readably: a ticket event `<id> <title> (<db>)`, a change event `change <name> (<db>)`, `released` the version and the change name, `batch-chosen` the batch name and the titles of its candidates, `ranking` the number of batches and the name of the first.
- Every untrusted field (ticket and candidate titles, batch and change names, `why` texts) goes through `approval.clean` and `flow.one_line` with a limit (titles 80, names 100 characters); the whole text is cut at 2000 characters with `CUT_NOTE`. Free text keeps its current cut (for example `why[:300]`).
- `subject` is a stable key for repeat suppression (Decision 6): the ticket key `<db>:<id>`, the provider, or `<db>` for pipeline events.

`gitops.needs_human` gets the optional parameter `title`. Callers that hold the issue row pass it; otherwise `needs_human` reads it once with `issue(db, tid)` (a failed read leaves the title out). `needs-human` happens a few times a day, so the extra `bd show` is not measured.

*Rejected:*
- **The ticket title in the ntfy `Title` header.** A header is a place where control characters and length matter; the fixed title keeps untrusted text in the body.
- **Markup (Markdown) in the text.** Plain text is safe for every channel; a channel that renders markup escapes it itself (`docs/extending.md` says so).

### Decision 3: Settings in layers, profile last

The effective settings of an event are resolved per call from:

1. built-in defaults: `action` → `enabled = true`, `priority = "default"`; `info` → `enabled = true`, `priority = "low"`, except `pipeline-step` → `enabled = false`; `channels` → `[notify] channels`, or when unset `["hook"]` if a `notify` hook is registered, else `["ntfy"]`; `repeat_minutes = 0`;
2. `orch.toml` `[notify.events.<group>]`, then `[notify.events.<event>]`;
3. the active profile's `[profiles.<p>.notify.<group>]`, then `[profiles.<p>.notify.<event>]` of `machine.toml`.

A later layer replaces each key it sets and keeps the others. Outside `orch run` no profile is active (`schedule.current()` is `Active()`), so `orch ask` and `orch notify` use layers 1 and 2.

An event whose effective `enabled` is false is not sent; one log line `notify: <event> off (<where>)` names the layer that turned it off (`orch.toml` or `profile <p>`) and the subject, never the text.

*Rejected:*
- **Only a mute list per profile.** The candidate asks for priority and channels per window too; the same four keys in both files are easier to learn than two schemas.
- **Per-window settings in `orch.toml`.** ADR-0045 keeps everything machine-local in `machine.toml`; the candidate's notes ask for that.
- **Holding muted events until the window ends.** That needs a queue in the state (see Out of scope). A muted event is logged.
- **`info` events off by default.** The user asked orch to report finished work itself (candidate notes, 2026-10-27); low priority keeps them quiet on ntfy.

### Decision 4: One checker for both files

`config.check_notify_table(table, where) -> list[str]` checks a table of event tables: each name an event or a group of `NOTIFY_EVENTS`; keys only `enabled` (bool), `priority` (one of `min`, `low`, `default`, `high`, `urgent`), `channels` (a list of distinct names matching `[a-z][a-z0-9-]{0,39}`) and `repeat_minutes` (an integer 0..10080). Each problem names the full key, for example `notify.events.merge-blokced: unknown event`.

- Config load checks `[notify] channels` (the same list rule) and `[notify.events]` with it and raises `ConfigError` with the first problem. Other `[notify]` keys stay unchecked as today, so a workspace with a stray key still loads.
- `secrets.check_tables` refuses a table as the value of any `[notify]` key other than `ntfy_url` and `ntfy_token` (ADR-0035). `events` becomes the one exception: its tables are event settings, never secret references, and `secrets` never reads them.
- `schedule.load` adds `notify` to the known profile keys and raises `ScheduleError(path, "profiles.<p>.notify.<name>…", problem)`.

Channel names are not checked against registered channels at load, because plugins load after the config. A channel name that no module registered is logged once per process at send (`notify: unknown channel <name>`) and reported by `orch doctor` (Decision 8).

*Rejected:*
- **Warn and ignore an unknown event name.** A typo would silently keep a muted event loud.
- **Refusing unknown `[notify]` keys.** It could stop an existing workspace from loading; this change does not need it.

### Decision 5: Channels are registered functions; several per event

`hooks.CHANNELS: dict[str, Callable[[Notification], None]]` and the decorator `hooks.channel(name, *, builtin=False)`, in the style of `hooks.step_kind`: a name matching `[a-z][a-z0-9-]{0,39}`; the built-in names `ntfy` and `hook` are reserved for `notify.py`; a second plugin registration of a name replaces the first with a log line.

`notify.event` sends the notification to each channel of the effective `channels`, in order:

- each call is wrapped: an exception is logged as `notify: channel <name> failed: <Type>` and the next channel still runs;
- when no channel sent it (the list is empty, every channel is unknown, failed or reported "not sent"), the console line `NOTIFY <title>:` with the indented text is written, as today without a URL;
- a channel returns `True` when it sent, `False` when it did not (for example `ntfy` without a URL), so the console fallback stays exact.

The built-in channels:

- `ntfy`: today's code path (secret resolution, scheme and token checks, `Title`, `Tags: robot`, optional `Authorization`), plus `Priority` (Decision 7).
- `hook`: `emit("notify", text=..., title=...)` with the unchanged arguments; `True` when at least one `notify` hook is registered.

*Rejected:*
- **A `Strategy`-style class with several methods.** A channel does one thing; a function is the smallest plugin API, like ticket kinds.
- **An entry-point group.** `[plugins]` already loads plugin code (ADR-0004 allows `importlib.metadata`, but a second discovery path is beyond this change).
- **Sending all channels in threads.** Today one ntfy POST blocks for at most 10 s; channels are sequential, so a slow channel is as slow as ntfy today. A plugin channel that needs more does its own work off the loop.

### Decision 6: Repeat suppression in the process

`notify` keeps an in-memory map `(event, subject) -> last sent time`. With `repeat_minutes = n > 0`, a notification of the same event and subject within `n` minutes after the last sent one is dropped with the log line `notify: <event> repeat for <subject> dropped`. A notification without `subject` is never dropped. The map is lost at a restart, so at most one repeat follows a restart.

*Rejected:*
- **A state field.** It would add a `state.json` field for a convenience; one repeat after a restart is acceptable.
- **Comparing the text.** Texts differ in details (a `why` tail) for the same situation; the subject is the stable part.

### Decision 7: ntfy priority by name

The priority names map to ntfy's 1..5 (`min` 1, `low` 2, `default` 3, `high` 4, `urgent` 5). The `ntfy` channel sends `Priority: <n>` only when the priority is not `default`, so an `action` notification without settings sends the same request as today. `Notification.priority` is the integer, so plugin channels can map it.

*Rejected:* **always sending `Priority`.** It changes every request for no effect.

### Decision 8: The `notifications` feature counts channels

The feature `notifications` keeps its name and `since` and gets the keys `notify.ntfy_url` and `notify.channels`. `configured` is true for either key or a registered `notify` hook. Its `check` returns one problem per channel name of `[notify] channels` or of a `[notify.events.*] channels` list that `hooks.CHANNELS` does not hold after the plugins loaded: `channel <name> is not registered`. `machine.toml` channel names are not checked by the feature (`orch doctor` checks the settings file separately).

### Decision 9: Where the info events come from

| Event | Sent by | Text names |
|---|---|---|
| `pipeline-started` | `pipeline._begin` | run, change name or "started by orch pipeline start" |
| `pipeline-finished` | `pipeline._advance` when the run is done | run, change name |
| `pipeline-step` | `pipeline._step_once` on `done` | step, change name, the step's message |
| `release-started` | `pipeline._release_commit` (today's notification) | version, change name |
| `released` | `pipeline._release` on `done` | version, tag, change name |
| `restarted` | `pipeline._restart_self` in the restarted process | the running version (`beads_orch.__version__`) |
| `change-merged` | `gitops` where the change epic merges into its base | change name, epic id and title |
| `ranking` | `kinds.process_rank` after the ranking is stored | ticket, batch count, first batch name |
| `batch-chosen` | `pipeline` when `propose` takes a batch from `next_batch` | batch name, candidate ids and titles |
| `provider-resumed` | `loop.py` where `provider_resumed` is emitted | provider |
| `gate-flaky` | `gitops` where `gate_flaky` is emitted | ticket id and title, test count |

Each is sent once where the matching log line is written today; a notification never changes the state of a run. `pipeline.py` and `kinds.py` already import `notify`; `candidates.py` does not and stays so (the ranking event is sent by `kinds`).

*Rejected:*
- **Sending info events from hook handlers** (a built-in `on("merged")`). It mixes the plugin API with built-in behaviour and would miss the pipeline events, which have no hook event.

### Invariants

- **No push, no tag, no merge, no branch move**: untouched; notifications change no repository.
- **Hooks never stop the loop**: extended to channels (Decision 5). `notify.event` itself never raises; the existing `try` blocks around `notify` in `pipeline.py` and `kinds.py` stay.
- **Untrusted text**: ticket, candidate, batch and change text is cleaned, one-line and cut (Decision 2) and only ever becomes the message body. The `Title` header is a fixed catalogue string (or a plugin's own title for `message`). Channel names come only from `orch.toml` and `machine.toml`, never from ticket text.
- **Secrets**: channel settings carry no secret; the ntfy URL and token stay secret references (ADR-0035). A plugin channel reads its own secrets through `secrets.resolve`.

## Risks / Trade-offs

- **More pushes for every ntfy workspace.** `info` events are on by default. Mitigation: priority `low`, `pipeline-step` off, one switch `[notify.events.info] enabled = false`; the changelog fragment says so.
- **A slow plugin channel delays the loop.** Mitigation: documented; channels run in order and ntfy keeps its 10 s timeout.
- **A typo in a channel name** sends nothing on that channel. Mitigation: the console fallback, the once-per-process log line and the doctor warning.
- **Readable names expose ticket titles to the notification service.** They already go to `bd` and the console; ntfy already receives "Task for you" titles. The threat model row says so.

## Migration Plan

None. Existing `[notify] ntfy_url`, `ntfy_token` and `notify` hooks work unchanged. To keep today's silence about finished work, set `[notify.events.info] enabled = false`. Rollback: an older orch ignores `[notify] channels`, but refuses `[notify.events]` in `orch.toml` (a table under `[notify]`, ADR-0035) and a `machine.toml` profile with a `notify` table (unknown key); remove both before a rollback. For the same reason this repo's own `orch.toml` gets `[notify.events]` only after the release that ships them (Workflow follow-up).

## Open Questions

None.
