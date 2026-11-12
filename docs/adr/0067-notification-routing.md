# ADR-0067: Notifications are typed events routed to several channels

Status: Accepted · Date: 2026-10-29 · Candidate `beads-orch-qdz1` · Spec `openspec/changes/notification-routing` · Amends ADR-0035 (`[notify] events` may hold tables), ADR-0045 (a profile's `notify` table in `machine.toml`) and ADR-0065 (the `notifications` feature counts `[notify] channels` and checks channel names) · Builds on ADR-0004 (standard library only), ADR-0044 Decision 5 (functional rules go to OpenSpec specs)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0129](0129-event-reactions.md) (D9): merge and run info events sent by domain-event subscribers, not inline.

## Context

- **A notification has no type.** `notify.notify(text, title)` takes free text only. Its 15 callers in `cli.py`, `kinds.py`, `gitops.py`, `loop.py` and `pipeline.py` (counted on 2026-10-29) send questions, human tasks, "Ticket needs you", "Ready to merge", "Merge blocked", "Merge blocked (env)", "Approval void", "Provider paused", the pipeline's unconfirmed close and the start of a release gate. Nothing can be filtered, prioritised or routed by kind.
- **One channel at a time.** ntfy is built in (`[notify] ntfy_url`, a secret reference since ADR-0035). A plugin `notify` hook *replaces* ntfy, so a second channel means losing the first.
- **orch is silent about what it finished.** On 2026-10-27 the last orch notification was at 10:59 UTC (a hold at `command:install`). The releases 0.34.1 (15:32) and 0.34.2 (18:31) sent nothing. Run started or finished, step done, release done, change merged, new ranking, next batch chosen and "restarted into a new version" reach the user only through the supervisor script, which parses orch's console log and posts to the same ntfy topic.
- **Ticket notifications lack readable names.** "Ticket needs you" sends `<id> (<db>): <why>` without the ticket title; pipeline messages name the database but not the change.
- **Office hours exist, notifications ignore them.** Since office-hours (0.31.0, ADR-0045) the machine-local `machine.toml` has windows and profiles, and `schedule.current()` gives the active profile. A "Merge blocked" at 02:00 still pushes like one at 10:00.
- **No saving is claimed.** The change removes the console parsing of the supervisor script for orch's own events; it claims no time or process saving.

This ADR takes the candidate `beads-orch-qdz1`.

Code facts the decisions rely on (`src/beads_orch/notify.py`, `hooks.py`, `config.py`, `schedule.py`, the callers; ADR-0004, ADR-0035, ADR-0045, ADR-0065; 2026-10-29):

- **`notify.notify(text, title)`.** When any `notify` hook is registered it calls `emit("notify", text=text, title=title)` and stops. Otherwise it resolves `[notify] ntfy_url` (and `ntfy_token`) as secret references, checks the scheme and the token, and POSTs `text` with the headers `Title` and `Tags: robot`. Without a URL, or when resolving fails, it logs `NOTIFY <title>:` and the indented text. A failed request is logged, never raised.
- **The callers (15):**

  | Today's title | Where | Event of this ADR |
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

Goals: every notification has a type that settings can match; several channels at once, extensible by plugins without code in orch; settings per event and per office-hours profile; orch itself reports finished work, so the supervisor needs no console parsing for it.

Non-goals: Slack, Teams or other bundled channels beyond `ntfy` and `hook` (backlog `beads-orch-hig5`); channel discovery through entry points; delayed or "resolved" notifications (backlog `beads-orch-i2vz`); a separate `pipeline-held` event; a change of the `notify` hook event's arguments or of the `orch notify` command.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The ADDED requirements have the reserved ids REQ-342 to REQ-352, class `spec` in the Requirement index of `docs/security/threat-model.md`; tests are named `test_req342_…` to `test_req352_…`. ADR-0067 was reserved the same way. The MODIFIED requirements of `office-hours`, `secrets` and `workspace-doctor` keep their ids. No new `R-` id.

| ID | Class | Requirement | Capability |
|---|---|---|---|
| REQ-342 | `spec` | Every notification is a typed event | `notifications` |
| REQ-343 | `spec` | Notification text names its subject and stays data | `notifications` |
| REQ-344 | `spec` | Event settings in orch.toml are checked at load | `notifications` |
| REQ-345 | `spec` | Event settings resolve in layers | `notifications` |
| REQ-346 | `spec` | A profile overrides event settings while it is active | `notifications` |
| REQ-347 | `spec` | Channels are registered and several are used at once | `notifications` |
| REQ-348 | `spec` | A failing channel never stops the loop | `notifications` |
| REQ-349 | `spec` | The built-in channels keep today's behaviour | `notifications` |
| REQ-350 | `spec` | The ntfy channel sends the priority | `notifications` |
| REQ-351 | `spec` | Repeats within repeat_minutes are dropped | `notifications` |
| REQ-352 | `spec` | orch reports finished work as info events | `notifications` |

## Decision

### 1. A fixed catalogue of events in two groups (REQ-342)

`config.NOTIFY_EVENTS` maps each event name to its group and its fixed title. `config.NOTIFY_GROUPS = ("action", "info")`; the group names are reserved and never event names.

| Event | Group | Fixed title |
|---|---|---|
| `question` | `action` | `New question for you` |
| `human-task` | `action` | `Task for you` |
| `needs-human` | `action` | `Ticket needs you` |
| `ready-to-merge` | `action` | `Ready to merge` |
| `merge-blocked` | `action` | `Merge blocked` |
| `merge-blocked-env` | `action` | `Merge blocked (env)` |
| `approval-void` | `action` | `Approval void` |
| `provider-paused` | `action` | `Provider paused` |
| `pipeline-close-check` | `action` | `Close needs confirmation` |
| `message` | `action` | the caller's title (default `orch`) |
| `pipeline-started` | `info` | `Pipeline started` |
| `pipeline-finished` | `info` | `Pipeline finished` |
| `pipeline-step` | `info` | `Pipeline step done` |
| `release-started` | `info` | `Release gate started` |
| `released` | `info` | `Released` |
| `restarted` | `info` | `orch restarted` |
| `change-merged` | `info` | `Change merged` |
| `ranking` | `info` | `New ranking` |
| `batch-chosen` | `info` | `Batch chosen` |
| `provider-resumed` | `info` | `Provider resumed` |
| `gate-flaky` | `info` | `Flaky gate` |

Each built-in caller sends exactly one event of the caller table in Context. The `action` titles are today's titles. Two callers change their title: `orch notify` (`cmd_notify`) sends `question` with the fixed title and starts its text with `<n> open question(s)`; the two pipeline callers get the fixed titles above instead of `orch pipeline`. `notify.notify(text, title)` stays for plugins and sends `message` with the caller's title.

The catalogue lives in `config.py` because both checks need it: config load (`orch.toml`) and `schedule.load` (`machine.toml`). `schedule` imports `config` directly; that adds no new direction, since `flow`, which `schedule` already imports, imports `config`.

Rejected:

- **Plugin-defined events.** A typo in a setting could then never be refused at load, because plugins load after the config. Plugins send `message`, or a later change adds events.
- **One event per today's title** (for example `ready-to-merge-change`). The three "Ready to merge" calls are one thing for the human.
- **A `pipeline-held` event.** The hold ticket is a `human-task` and is already notified; a second push per hold is noise.
- **The catalogue in `notify.py`.** `schedule` and `config` cannot import it (`notify` imports `config` and `hooks`).
- **A new module for the catalogue.** One constant and one check function do not justify a module and another import edge.

### 2. The text names its subject; the title is fixed (REQ-343)

`notify.event(name, text, *, db=None, subject=None, title=None)` builds a `Notification(event, group, priority, title, text, db, subject)`:

- `title` is the catalogue title, except for `message`, where it is the caller's title as today.
- `text` names the subject readably: a ticket event `<id> <title> (<db>)`, a change event `change <name> (<db>)`, `released` the version and the change name, `batch-chosen` the batch name and the titles of its candidates, `ranking` the number of batches and the name of the first.
- Every untrusted field (ticket and candidate titles, batch and change names, `why` texts) goes through `approval.clean` and `flow.one_line` with a limit (titles 80, names 100 characters); the whole text is cut at 2000 characters with `CUT_NOTE`. Free text keeps its current cut (for example `why[:300]`).
- `subject` is a stable key for repeat suppression (Decision 6): the ticket key `<db>:<id>`, the provider, or `<db>` for pipeline events.

`gitops.needs_human` gets the optional parameter `title`. Callers that hold the issue row pass it; otherwise `needs_human` reads it once with `issue(db, tid)` (a failed read leaves the title out). `needs-human` happens a few times a day, so the extra `bd show` is not measured.

Rejected:

- **The ticket title in the ntfy `Title` header.** A header is a place where control characters and length matter; the fixed title keeps untrusted text in the body.
- **Markup (Markdown) in the text.** Plain text is safe for every channel; a channel that renders markup escapes it itself (`docs/extending.md` says so).

### 3. Settings in layers, profile last (REQ-345, REQ-346)

The effective settings of an event are resolved per call from:

1. built-in defaults: `action` → `enabled = true`, `priority = "default"`; `info` → `enabled = true`, `priority = "low"`, except `pipeline-step` → `enabled = false`; `channels` → `[notify] channels`, or when unset `["hook"]` if a `notify` hook is registered, else `["ntfy"]`; `repeat_minutes = 0`;
2. `orch.toml` `[notify.events.<group>]`, then `[notify.events.<event>]`;
3. the active profile's `[profiles.<p>.notify.<group>]`, then `[profiles.<p>.notify.<event>]` of `machine.toml`.

A later layer replaces each key it sets and keeps the others. Outside `orch run` no profile is active (`schedule.current()` is `Active()`), so `orch ask` and `orch notify` use layers 1 and 2.

An event whose effective `enabled` is false is not sent; one log line `notify: <event> off (<where>)` names the layer that turned it off (`orch.toml` or `profile <p>`) and the subject, never the text.

Rejected:

- **Only a mute list per profile.** The candidate asks for priority and channels per window too; the same four keys in both files are easier to learn than two schemas.
- **Per-window settings in `orch.toml`.** ADR-0045 keeps everything machine-local in `machine.toml`; the candidate's notes ask for that.
- **Holding muted events until the window ends.** That needs a queue in the state (out of scope, `beads-orch-i2vz`). A muted event is logged.
- **`info` events off by default.** The user asked orch to report finished work itself (candidate notes, 2026-10-27); low priority keeps them quiet on ntfy.

### 4. One checker for both files (REQ-344, REQ-346)

`config.check_notify_table(table, where) -> list[str]` checks a table of event tables:

- each name is an event or a group of `NOTIFY_EVENTS`;
- keys only `enabled` (bool), `priority` (one of `min`, `low`, `default`, `high`, `urgent`), `channels` (a list of distinct names matching `[a-z][a-z0-9-]{0,39}`) and `repeat_minutes` (an integer 0..10080);
- each problem names the full key, for example `notify.events.merge-blokced: unknown event`.

Where it runs:

- Config load checks `[notify] channels` (the same list rule) and `[notify.events]` with it and raises `ConfigError` with the first problem. Other `[notify]` keys stay unchecked as today, so a workspace with a stray key still loads.
- `secrets.check_tables` refuses a table as the value of any `[notify]` key other than `ntfy_url` and `ntfy_token` (ADR-0035). `events` becomes the one exception: its tables are event settings, never secret references, and `secrets` never reads them. **This amends ADR-0035.**
- `schedule.load` adds `notify` to the known profile keys and raises `ScheduleError(path, "profiles.<p>.notify.<name>…", problem)`. **This amends ADR-0045:** a profile has a `notify` table besides its resource settings.

Channel names are not checked against registered channels at load, because plugins load after the config. A channel name that no module registered is logged once per process at send (`notify: unknown channel <name>`) and reported by `orch doctor` (Decision 8).

Rejected:

- **Warn and ignore an unknown event name.** A typo would silently keep a muted event loud.
- **Refusing unknown `[notify]` keys.** It could stop an existing workspace from loading; this change does not need it.

### 5. Channels are registered functions; several per event (REQ-347, REQ-348, REQ-349)

`hooks.CHANNELS: dict[str, Callable[[Notification], bool]]` and the decorator `hooks.channel(name, *, builtin=False)`, in the style of `hooks.step_kind`:

- a name matching `[a-z][a-z0-9-]{0,39}`, else `ValueError`;
- the built-in names `ntfy` and `hook` are reserved for `notify.py` (`builtin=True`); a plugin registering either raises `ValueError`;
- a second plugin registration of a name replaces the first with a log line.

`notify.event` sends the notification to each channel of the effective `channels`, in order:

- each call is wrapped: an exception is logged as `notify: channel <name> failed: <Type>` and the next channel still runs;
- a channel returns `True` when it sent and `False` when it did not (for example `ntfy` without a URL); any other return value counts as not sent;
- when no channel sent it (the list is empty, every channel is unknown, failed or reported "not sent"), the console line `NOTIFY <title>:` with the indented text is written, as today without a URL.

The built-in channels:

- `ntfy`: today's code path (secret resolution, scheme and token checks, `Title`, `Tags: robot`, optional `Authorization`), plus `Priority` (Decision 7). It returns `False` where today's code logs instead of sending.
- `hook`: `emit("notify", text=..., title=...)` with the unchanged arguments; `True` when at least one `notify` hook is registered.

Rejected:

- **A `Strategy`-style class with several methods.** A channel does one thing; a function is the smallest plugin API, like ticket kinds.
- **An entry-point group.** `[plugins]` already loads plugin code (ADR-0004 allows `importlib.metadata`, but a second discovery path is beyond this change; backlog `beads-orch-hig5`).
- **Sending all channels in threads.** Today one ntfy POST blocks for at most 10 s; channels are sequential, so a slow channel is as slow as ntfy today. A plugin channel that needs more does its own work off the loop.

### 6. Repeat suppression in the process (REQ-351)

`notify` keeps an in-memory map `(event, subject) -> last sent time`. With `repeat_minutes = n > 0`, a notification of the same event and subject within `n` minutes after the last sent one is dropped with the log line `notify: <event> repeat for <subject> dropped`. A notification without `subject` is never dropped. The map is lost at a restart, so at most one repeat follows a restart. The clock is injectable for tests.

Rejected:

- **A state field.** It would add a `state.json` field for a convenience; one repeat after a restart is acceptable.
- **Comparing the text.** Texts differ in details (a `why` tail) for the same situation; the subject is the stable part.

### 7. ntfy priority by name (REQ-350)

The priority names map to ntfy's 1..5 (`min` 1, `low` 2, `default` 3, `high` 4, `urgent` 5; `config.NOTIFY_PRIORITIES`). The `ntfy` channel sends `Priority: <n>` only when the priority is not `default`, so an `action` notification without settings sends the same request as today. `Notification.priority` is the integer, so plugin channels can map it.

Rejected: **always sending `Priority`.** It changes every request for no effect.

### 8. The `notifications` feature counts channels

The feature `notifications` (ADR-0065 Decision 5) keeps its name and `since` and gets the keys `notify.ntfy_url` and `notify.channels`. `configured` is true for either key or a registered `notify` hook. Its `check` returns one problem per channel name of `[notify] channels` or of a `[notify.events.*] channels` list that `hooks.CHANNELS` does not hold after the plugins loaded: `channel <name> is not registered`. `machine.toml` channel names are not checked by the feature (`orch doctor` checks the settings file separately). **This amends ADR-0065** (the `notifications` row of Decision 5).

### 9. Where the info events come from (REQ-352)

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

Rejected:

- **Sending info events from hook handlers** (a built-in `on("merged")`). It mixes the plugin API with built-in behaviour and would miss the pipeline events, which have no hook event.

### Compatibility

- **Contract surface.** New `orch.toml` keys: `[notify] channels` and `[notify.events.<name>]` with `enabled`, `priority`, `channels` and `repeat_minutes`. New `machine.toml` table: `[profiles.<name>.notify.<name>]` with the same four keys. New plugin API: `hooks.channel`, `hooks.CHANNELS`, `notify.Notification` and `notify.event`. Nothing else: no `state.json` field, result-file field, journal field, hook event, kind, label, CLI command or option, module of `beads_orch` or dependency. `tests/fakes/` is unchanged. One `added` fragment (written by the docs task).
- **Prompts.** No bundled prompt changes.
- **Not BREAKING.** Without the new keys every `action` notification is sent as before (same text plus readable names, same channel; `orch notify` and the two pipeline notifications get their fixed catalogue titles). The new `info` notifications are low priority and can be turned off with `[notify.events.info] enabled = false`. The `notify` hook event keeps its arguments and, without `[notify] channels`, still replaces ntfy.

## Invariants

- **No push, no tag, no merge, no branch move.** Untouched; notifications change no repository.
- **Hooks never stop the loop.** Extended to channels (Decision 5): every channel call is caught and logged. `notify.event` itself never raises; the existing `try` blocks around `notify` in `pipeline.py` and `kinds.py` stay.
- **Untrusted text.** Ticket, candidate, batch and change text is cleaned, one-line and cut (Decision 2) and only ever becomes the message body. It never becomes a command, an argument other than the message body, an HTTP header or a channel name. The `Title` header is a fixed catalogue string (or a plugin's own title for `message`). Channel names come only from `orch.toml` and `machine.toml`, never from ticket text.
- **Secrets.** Channel settings carry no secret; the ntfy URL and token stay secret references (ADR-0035). A plugin channel reads its own secrets through `secrets.resolve`.
- **No runtime dependency.** Standard library only (ADR-0004).

## Consequences and risks

| Risk | Treatment |
|---|---|
| **More pushes for every ntfy workspace.** `info` events are on by default. | Priority `low`, `pipeline-step` off, one switch `[notify.events.info] enabled = false`; the changelog fragment says so. |
| **A slow plugin channel delays the loop.** | Documented in `docs/extending.md`; channels run in order and ntfy keeps its 10 s timeout. |
| **A typo in a channel name** sends nothing on that channel. | The console fallback, the once-per-process log line and the `orch doctor` warning (Decision 8). |
| **Readable names expose ticket titles to the notification service.** | They already go to `bd` and the console; ntfy already receives "Task for you" titles. The threat-model row says so. |
| **Rollback to an older orch.** It refuses `[notify.events]` and a profile's `notify` table. | The rollback note under Migration; this repo adds `[notify.events]` only after the release. |

Positive consequences: notifications can be filtered, prioritised and routed per event and per office-hours window; a plugin channel adds a second channel without losing ntfy; orch reports runs, releases, change merges, rankings and restarts itself, so the supervisor script can drop its console parsing for them; ticket notifications name the ticket title.

Security (the threat-model assessment is a separate part of task 1.1, owned by the security architect): ticket, candidate, batch and change text flows into notifications to an external service (tampering, information disclosure), mitigated by the cleaning, the one-line rule, the per-field and total cuts, the fixed `Title` header and plain text only (Decision 2). A plugin channel is plugin code with the dispatcher's rights, as every plugin; a raising channel is caught (denial of service, Decision 5). No new trust-boundary crossing beyond the existing ntfy one; this ADR takes no new `R-` id. This ADR names REQ-342..REQ-352; it does not implement them.

## Implementation guidance

The tickets are the tasks of `openspec/changes/notification-routing/tasks.md`; each names its files and its `TEST:` command.

| Task | Decisions | Files | Proving tests |
|---|---|---|---|
| 1.1 | all | this ADR, `docs/adr/0035-secrets.md`, `docs/adr/0045-office-hours.md`, `docs/adr/0065-config-coverage.md`, `docs/decisions.md`, `docs/security/threat-model.md` | `tests/unit/test_req_index.py` and the doc checks |
| 2.1 | 1, 4 | `src/beads_orch/config.py`, `src/beads_orch/secrets.py`, `tests/unit/test_config_notify.py` (new), `tests/unit/test_secrets.py` | `test_req342_catalogue`, `test_req344_checks`, `test_req344_other_keys_unchecked`, the extended malformed-reference cases |
| 2.2 | 3, 4 | `src/beads_orch/schedule.py`, `tests/unit/test_schedule.py` | the scenarios "Notification settings in a profile" and "Unknown event in a profile" |
| 3.1 | 2, 3, 5, 6 | `src/beads_orch/hooks.py`, `src/beads_orch/notify.py`, `tests/unit/test_notify.py`, `tests/unit/test_notify_routing.py` (new) | `test_req342_plugin_message`, `test_req345_layers`, `test_req346_profile`, `test_req347_channels`, `test_req348_raising_channel`, `test_req349_builtin_channels`, `test_req351_repeats` |
| 3.2 | 7, 8 | `src/beads_orch/notify.py`, `tests/unit/test_notify.py`, `tests/unit/test_doctor_config_coverage.py` | `test_req350_priority`, the scenarios "Channels count" and "Unregistered channel" |
| 4.1 | 1, 2 | `src/beads_orch/cli.py`, `kinds.py`, `loop.py`, `gitops.py`, `pipeline.py`, `tests/unit/test_notify_text.py` (new) | `test_req342_events_of_callers`, `test_req343_text`, `test_req342_no_untyped_callers` |
| 4.2 | 9 | `src/beads_orch/pipeline.py`, `gitops.py`, `kinds.py`, `loop.py`, `tests/integration/test_notify_events.py` (new), `tests/integration/test_pipeline_release.py` | `test_req352_pipeline_run`, `test_req352_change_merged`, `test_req352_batch_chosen` |
| 5.1 | all | `docs/extending.md`, `docs/architecture.md`, `README.md`, both `orch.toml` templates, `changelog.d/+notification-routing.added.md` | existing doc and template tests, `tests/integration/test_extending.py`, towncrier draft |
| 6.1 | all | fixes only | full gate, `openspec validate notification-routing --strict` |

```python
# config.py
NOTIFY_GROUPS = ("action", "info")
NOTIFY_EVENTS: dict[str, tuple[str, str]] = {}  # event -> (group, fixed title), Decision 1
NOTIFY_PRIORITIES = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5}
CHANNEL_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")


def check_notify_table(table: object, where: str) -> list[str]: ...  # Decision 4


# hooks.py
CHANNELS: dict[str, Callable[[Notification], bool]] = {}


def channel(name: str, *, builtin: bool = False) -> Callable[[F], F]: ...  # ValueError


# notify.py
@dataclass(frozen=True)
class Notification:
    event: str
    group: str  # "action" or "info"
    priority: int  # 1..5
    title: str
    text: str
    db: str | None
    subject: str | None


def settings(name: str) -> tuple[bool, int, list[str], int, str]: ...  # Decision 3
def event(
    name: str,
    text: str,
    *,
    db: str | None = None,
    subject: str | None = None,
    title: str | None = None,
) -> None: ...  # never raises
def notify(text: str, title: str = "orch") -> None: ...  # sends "message"
```

- `hooks.py` refers to `Notification` only in a type annotation under `TYPE_CHECKING`, so it keeps importing only `config` and `util`.
- Error paths: a malformed or reserved channel name raises `ValueError` at registration (a plugin's then surfaces as plugin loading failed); a bad `[notify]` setting raises `ConfigError` at load, a bad profile setting `ScheduleError`; an unknown event name passed to `event` is logged and sent as `message`; a raising or non-`bool` channel is logged and counts as not sent; `event` never raises.
- Mark tasks 3.1 (calls plugin channels, HTTP request headers) and 4.1 (ticket text into notifications) `security-sensitive`.
- No e2e test; `tests/fakes/` does not change; no existing test is weakened, and a test that asserts a notification's exact text is extended for the readable names, never loosened.

## Migration

- None. Existing `[notify] ntfy_url`, `ntfy_token` and `notify` hooks work unchanged. To keep today's silence about finished work, set `[notify.events.info] enabled = false`.
- Rollback: an older orch ignores `[notify] channels`, but refuses `[notify.events]` in `orch.toml` (a table under `[notify]`, ADR-0035) and a `machine.toml` profile with a `notify` table (unknown key); remove both before a rollback.

For this repo (`tasks.md` "Workflow follow-up"): close candidate `beads-orch-qdz1` with the change; for the rollback reason above, this repo's own `orch.toml` gets `[notify.events]` only after the release that ships them and a restart of `orch run`. Then check that the next release sends one `released` notification at priority low and that a `needs-human` notification names its ticket title, and the human removes the supervisor script's console parsing for the events orch now sends itself.
