# notifications Specification

## Purpose
TBD - created by archiving change notification-routing. Update Purpose after archive.

## Requirements

### Requirement: Every notification is a typed event
orch SHALL send every notification as one event of a fixed catalogue. Each event SHALL belong to the group `action` (orch needs the human: today's notifications) or `info` (orch reports finished work); `action` and `info` SHALL NOT be event names. Each built-in caller SHALL send exactly one event. A plugin call of `notify.notify(text, title)` SHALL send the `action` event `message`.

#### Scenario: Sent-back ticket
- **WHEN** a merge failure sends ticket `app-7` back to its implementer
- **THEN** orch sends one `merge-blocked` notification

#### Scenario: Groups of the catalogue
- **WHEN** the catalogue is read
- **THEN** `question`, `human-task`, `needs-human`, `ready-to-merge`, `merge-blocked`, `merge-blocked-env`, `approval-void`, `provider-paused`, `pipeline-close-check` and `message` are `action` events, and `pipeline-started`, `pipeline-finished`, `pipeline-step`, `release-started`, `released`, `restarted`, `change-merged`, `ranking`, `batch-chosen`, `provider-resumed`, `gate-flaky` and `flaky-debt` are `info` events

#### Scenario: Plugin uses the old function
- **WHEN** a plugin calls `notify.notify("disk full", "Backup")`
- **THEN** orch sends one `message` notification with the title `Backup` and the text `disk full`

### Requirement: Notification text names its subject and stays data
A ticket notification SHALL name the ticket's id, title and database; a pipeline notification the change name; `released` the version; `batch-chosen` the batch name and its candidates' titles. Each such field SHALL be cleaned, one line and cut (titles at 80, names at 100 characters), the whole text cut at 2000 characters. The title SHALL be the event's fixed title, except for `message`.

#### Scenario: Needs-human names the title
- **WHEN** ticket `app-7` titled `Fix login` reaches its send-back limit
- **THEN** the `needs-human` text contains `app-7`, `Fix login` and `app`, and the title is `Ticket needs you`

#### Scenario: Hostile ticket title
- **WHEN** a ticket title holds an ESC character, a line break and 500 characters
- **THEN** the text holds the title on one line, without the ESC character, cut at 80 characters, and the title header is the fixed event title

### Requirement: Event settings in orch.toml are checked at load
`[notify] channels` and each `[notify.events.<name>]` SHALL be checked at load: the name an event or group of the catalogue; keys only `enabled` (boolean), `priority` (`min`, `low`, `default`, `high`, `urgent`), `channels` (distinct names matching `[a-z][a-z0-9-]{0,39}`) and `repeat_minutes` (integer 0..10080). A failure SHALL name the key. Other `[notify]` keys SHALL stay unchecked.

#### Scenario: Misspelled event
- **WHEN** `orch.toml` has `[notify.events.merge-blokced]`
- **THEN** loading fails with a message naming `notify.events.merge-blokced`

#### Scenario: Bad priority
- **WHEN** `[notify.events.info] priority = "loud"`
- **THEN** loading fails with a message naming `notify.events.info.priority`

#### Scenario: Valid settings
- **WHEN** `[notify] channels = ["ntfy", "chat"]` and `[notify.events.merge-blocked]` sets `priority = "high"` and `repeat_minutes = 60`
- **THEN** the configuration loads

### Requirement: Event settings resolve in layers
An event's settings SHALL be the built-in defaults, replaced key by key by `[notify.events.<group>]`, then `[notify.events.<event>]`, then the active profile's group and event tables. Defaults: `action` on at `default`, `info` on at `low`, `pipeline-step` off, `repeat_minutes` 0, channels `[notify] channels`, else `hook` when a `notify` hook is registered, else `ntfy`. An event that ends up off SHALL be logged, not sent.

#### Scenario: Info turned off
- **WHEN** `[notify.events.info] enabled = false` and a release finishes
- **THEN** no channel receives `released` and one log line names `released` and `orch.toml`

#### Scenario: Event beats group
- **WHEN** `[notify.events.info] enabled = false` and `[notify.events.released] enabled = true`
- **THEN** `released` is sent and `ranking` is not

#### Scenario: No settings
- **WHEN** `orch.toml` has only `[notify] ntfy_url` and a ticket becomes ready to merge
- **THEN** the `ntfy` channel receives `ready-to-merge` at priority `default`

### Requirement: A profile overrides event settings while it is active
A `machine.toml` profile MAY hold `[profiles.<name>.notify.<event or group>]` with the keys of `[notify.events]`. While that profile is active in `orch run`, its tables SHALL override `orch.toml`. Outside `orch run` no profile applies. A log line for an event turned off by a profile SHALL name the profile.

#### Scenario: Silent off hours
- **WHEN** profile `night` sets `[profiles.night.notify.merge-blocked] enabled = false`, `night` is active and a ticket is sent back
- **THEN** no channel receives `merge-blocked` and one log line names `merge-blocked` and `profile night`

#### Scenario: Office hours unchanged
- **WHEN** the same file is loaded and profile `office`, without a `notify` table, is active and a ticket is sent back
- **THEN** `merge-blocked` is sent

#### Scenario: Command outside the loop
- **WHEN** `orch ask --answerer human` runs while the schedule's active window has a profile that turns `question` off
- **THEN** the `question` notification is sent

### Requirement: Channels are registered and several are used at once
A channel SHALL be a function registered with `hooks.channel(name)` that receives a `notify.Notification` (event, group, priority 1..5, title, text, db, subject) and returns whether it sent. orch SHALL call every channel of the event's settings in order. A name not registered SHALL be logged once per process. When no channel sent, orch SHALL write the console line as without a URL today.

#### Scenario: Two channels
- **WHEN** `[notify] channels = ["ntfy", "chat"]` and a plugin registered `chat`
- **THEN** a `question` notification reaches both `ntfy` and `chat`

#### Scenario: Unknown channel
- **WHEN** `[notify] channels = ["chta"]` and no module registered `chta`
- **THEN** one log line names `chta`, and the notification appears as a `NOTIFY` console line

#### Scenario: Built-in name reserved
- **WHEN** a plugin registers a channel named `ntfy`
- **THEN** the registration raises `ValueError`

### Requirement: A failing channel never stops the loop
An exception raised by a channel SHALL be logged with the channel name and the exception type, and SHALL NOT reach the caller, stop the loop or skip the event's other channels. `notify.event` SHALL NOT raise.

#### Scenario: Raising channel first
- **WHEN** `[notify] channels = ["chat", "ntfy"]` and `chat` raises `ConnectionError`
- **THEN** a log line names `chat` and `ConnectionError`, `ntfy` still receives the notification, and the loop pass continues

### Requirement: The built-in channels keep today's behaviour
The `ntfy` channel SHALL send as today (secret resolution, URL and token checks, `Title`, `Tags`, `Authorization`) and report not sent where today's code logs instead. The `hook` channel SHALL emit the `notify` hook event with the unchanged arguments `text` and `title`. Without `[notify] channels`, a registered `notify` hook SHALL replace `ntfy` as today.

#### Scenario: Notify hook replaces ntfy
- **WHEN** `orch.toml` sets `ntfy_url` but no `channels`, and a plugin registered a `notify` hook
- **THEN** the hook receives `text` and `title`, and no ntfy request is sent

#### Scenario: Hook and ntfy together
- **WHEN** `[notify] channels = ["ntfy", "hook"]` and a plugin registered a `notify` hook
- **THEN** both the ntfy request and the hook call happen

#### Scenario: No URL
- **WHEN** `ntfy_url = ""` and no other channel is configured
- **THEN** no request is sent and the notification appears as a `NOTIFY` console line

### Requirement: The ntfy channel sends the priority
The `ntfy` channel SHALL send the header `Priority` with `1` for `min`, `2` for `low`, `4` for `high` and `5` for `urgent`, and SHALL NOT send it for `default`.

#### Scenario: Low info event
- **WHEN** a `released` notification without settings goes to ntfy
- **THEN** the request carries `Priority: 2`

#### Scenario: Default action event
- **WHEN** a `question` notification without settings goes to ntfy
- **THEN** the request carries no `Priority` header

### Requirement: Repeats within repeat_minutes are dropped
With `repeat_minutes` n above 0, orch SHALL drop a notification of the same event and subject sent within n minutes after the last one it sent, with one log line naming the event and the subject. A notification without a subject and an event with n = 0 SHALL never be dropped. The record SHALL be kept in the process only.

#### Scenario: Same ticket twice
- **WHEN** `[notify.events.merge-blocked] repeat_minutes = 60` and ticket `app-7` is sent back twice within that time
- **THEN** only the first `merge-blocked` notification is sent and one log line names `merge-blocked` and `app:app-7`

#### Scenario: Another ticket
- **WHEN** the same setting applies and `app-7` and `app-8` are each sent back once
- **THEN** both notifications are sent

### Requirement: orch reports finished work as info events
orch SHALL send `pipeline-started` and `pipeline-finished` for a run, `pipeline-step` for a step done, `release-started` and `released` for a release, `restarted` when the restarted process completes `restart-self`, `change-merged` when a change merges into its base, `ranking` when a ranking is stored, `batch-chosen` when `propose` takes a batch, `provider-resumed` and `gate-flaky`, each once where orch logs it.

#### Scenario: Released change
- **WHEN** a pipeline run for change `login` releases `0.5.0`
- **THEN** one `released` notification names `0.5.0` and `login`

#### Scenario: Batch chosen
- **WHEN** `propose` takes batch `login` with candidate `app-3` titled `Add login`
- **THEN** one `batch-chosen` notification names `login`, `app-3` and `Add login`

#### Scenario: Step done is off by default
- **WHEN** no `[notify.events]` table exists and a pipeline step finishes
- **THEN** no channel receives `pipeline-step`

### Requirement: orch reports a filed flaky-test ticket
When orch files a flaky-test ticket, it SHALL send the `info` event `flaky-debt` once, naming the ticket's id, title and database as every ticket notification does. A check that files no ticket SHALL send none, and the per-gate `gate-flaky` event SHALL stay unchanged. (REQ-562)

#### Scenario: Ticket filed
- **WHEN** orch files `app-12` titled `Fix flaky test tests/a.py::t` in database `app`
- **THEN** one `flaky-debt` notification names `app-12`, the title and `app`, with the title header `Flaky test ticket`

#### Scenario: Open ticket, more flakes
- **WHEN** the ticket of `tests/a.py::t` is open and the test reaches the threshold again
- **THEN** no `flaky-debt` notification is sent, and each flaky gate still sends `gate-flaky`
