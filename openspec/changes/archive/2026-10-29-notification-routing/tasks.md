# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-342..REQ-352 and the ADR the reserved number ADR-0067; keep them. The MODIFIED requirements of `office-hours`, `secrets` and `workspace-doctor` keep their ids.

There is no new e2e test. The catalogue, the checks, the resolution, the fan-out, the repeat suppression, the ntfy request and the text of each event are pure or in-process (unit, with recording channels and a stubbed `urllib.request.urlopen` as `tests/unit/test_notify.py` does today). That the pipeline and the change merge send their events at the right point needs git and the fake `bd` (integration, with a plugin channel that records). `tests/fakes/` does not change. No existing test is weakened; a test that asserts a notification's exact text is extended for the readable names, never loosened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0067-notification-routing.md`.
  - Content:
    - design Decisions 1–9, their rejected alternatives, the invariants and the risks;
    - the observations of the proposal's Why (15 callers on 2026-10-29; the silent releases 0.34.1 and 0.34.2 on 2026-10-27; the supervisor's console parsing);
    - amends ADR-0035 (`[notify] events` may hold tables), ADR-0045 (a profile's `notify` table) and ADR-0065 (the `notifications` feature counts `[notify] channels` and checks channel names);
    - names the candidate `beads-orch-qdz1` and the requirements REQ-342..REQ-352;
    - says the change is not BREAKING and lists what it adds: the `orch.toml` keys `[notify] channels` and `[notify.events.<name>]` (`enabled`, `priority`, `channels`, `repeat_minutes`), the `machine.toml` table `[profiles.<name>.notify.<name>]`, the plugin API `hooks.channel`, `hooks.CHANNELS`, `notify.Notification` and `notify.event`; no state field, result-file field, journal field, hook event, kind, label, CLI command or option, module or dependency.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style, and "Amended by ADR-0067" with the topic to the status lines of ADR-0035, ADR-0045 and ADR-0065.
  - In `docs/security/threat-model.md`:
    - add STRIDE rows for notifications: ticket, candidate, batch and change text flows into notifications to an external service (**T**, **I**). Mitigations: cleaned, one line and cut per field, the whole text cut, the `Title` header a fixed catalogue string, plain text only. A plugin channel is plugin code with the dispatcher's rights (as every plugin); a raising channel is caught (**D**). Fold them into existing risks where they fit; take a new `R-` id only with `orch-agent ids R-`;
    - add the index lines REQ-342..REQ-352 with class `spec`, and a mapping paragraph in the style of REQ-338..REQ-341 (status **planned**).
  - Files: `docs/adr/0067-notification-routing.md`, `docs/adr/0035-secrets.md`, `docs/adr/0045-office-hours.md`, `docs/adr/0065-config-coverage.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Catalogue and settings checks

- [ ] 2.1 The catalogue and the shared checker in `config.py`, the load check and the `secrets` exception (design Decisions 1 and 4).
  - `config.py`:
    - `NOTIFY_EVENTS`: event name → `(group, title)` for the 21 events of Decision 1; `NOTIFY_GROUPS = ("action", "info")`; `NOTIFY_PRIORITIES = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5}`;
    - `check_notify_table(table, where) -> list[str]` (Decision 4), each problem naming the full key;
    - at load: `[notify] channels` (a list of distinct names matching `[a-z][a-z0-9-]{0,39}`) and `[notify.events]` through the checker; the first problem raises `ConfigError`. Other `[notify]` keys stay unchecked.
  - `secrets.py`: `check_tables` lets `[notify] events` hold a table; every other `[notify]` key except `ntfy_url` and `ntfy_token` is still refused as a table.
  - Files: `src/beads_orch/config.py`, `src/beads_orch/secrets.py`, `tests/unit/test_config_notify.py` (new), `tests/unit/test_secrets.py`.
  - Verify (unit):
    - `test_req342_catalogue`: every event has group `action` or `info`, a non-empty one-line title, a name matching `[a-z][a-z0-9-]{0,39}`, and no event is named `action` or `info`.
    - `test_req344_checks`, parametrized: scenarios "Misspelled event", "Bad priority" and "Valid settings", plus an unknown key in an event table, `enabled = "yes"`, a repeated channel name, a channel `Chat`, `repeat_minutes` -1 and 10081, and `[notify] channels = "ntfy"`; each failure names the full key.
    - `test_req344_other_keys_unchecked`: an unknown string key under `[notify]` still loads.
    - In `tests/unit/test_secrets.py`, extend the malformed-reference cases with the scenarios "Event settings are not a reference" (loads, no secret read) and "Table under another notify key" (fails naming `[notify] ntfy_topic`); the existing cases pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_config_notify.py tests/unit/test_secrets.py`

- [ ] 2.2 A profile's `notify` table in `machine.toml` (design Decisions 3 and 4).
  - `schedule.py`: `notify` joins the known profile keys; `Profile.notify: Mapping[str, Mapping[str, object]]` (default empty) is checked with `config.check_notify_table(table, f"profiles.{name}.notify")`, a problem raising `ScheduleError` with that key. `schedule` imports `config` directly.
  - Files: `src/beads_orch/schedule.py`, `tests/unit/test_schedule.py`.
  - Verify (unit): extend the settings-file cases of `tests/unit/test_schedule.py` with the scenarios "Notification settings in a profile" and "Unknown event in a profile"; the existing scenarios of "The settings file is checked" pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_schedule.py`

## 3. Events and channels

- [ ] 3.1 The channel registry, `notify.event`, resolution, fan-out and repeats (design Decisions 2, 3, 5 and 6).
  - `hooks.py`: `CHANNELS` and `channel(name, *, builtin=False)` (Decision 5): a name matching `[a-z][a-z0-9-]{0,39}`, `ntfy` and `hook` reserved for `builtin=True` (`ValueError` otherwise), a second plugin registration replaces the first with a log line.
  - `notify.py`:
    - the frozen dataclass `Notification(event, group, priority, title, text, db, subject)`;
    - `settings(event) -> (enabled, priority, channels, repeat_minutes, where)`: the layers of Decision 3 from `C.notify` and `schedule.current().profile`;
    - `event(name, text, *, db=None, subject=None, title=None) -> None`: an unknown event name is logged and sent as `message`; off → log line naming the layer; repeat → log line (Decision 6); else each channel in order, each call caught (`notify: channel <name> failed: <Type>`), unknown channel names logged once per process, the console fallback when no channel sent; never raises;
    - the built-in channels `ntfy` (today's code moved into a function that returns whether it sent) and `hook`;
    - `notify(text, title="orch")` sends `message` with the caller's title.
  - Files: `src/beads_orch/hooks.py`, `src/beads_orch/notify.py`, `tests/unit/test_notify.py`, `tests/unit/test_notify_routing.py` (new).
  - Verify (unit, recording channels registered in the test and removed after it, a stubbed `urlopen`):
    - `test_req342_plugin_message`: scenario "Plugin uses the old function".
    - `test_req345_layers`, parametrized: scenarios "Info turned off", "Event beats group" and "No settings", plus `channels` from `[notify] channels` and a profile layer over an event layer.
    - `test_req346_profile`, parametrized: scenarios "Silent off hours" and "Office hours unchanged" with `schedule.update` over a loaded settings file; "Command outside the loop" with `schedule.current()` at `Active()`.
    - `test_req347_channels`, parametrized: scenarios "Two channels", "Unknown channel" (the log line once for two notifications) and "Built-in name reserved".
    - `test_req348_raising_channel`: scenario "Raising channel first"; also a channel returning a non-bool counts as not sent and `event` still returns `None`.
    - `test_req349_builtin_channels`, parametrized: scenarios "Notify hook replaces ntfy", "Hook and ntfy together" and "No URL". The existing tests of `tests/unit/test_notify.py` (secret resolution, scheme and token checks, `HTTPError` logging) pass unchanged against the `ntfy` channel.
    - `test_req351_repeats`, parametrized: scenarios "Same ticket twice" and "Another ticket", a notification without `subject` never dropped, and `repeat_minutes = 0` never drops; time comes from an injected clock, not from waiting.
  - TEST: `python -m pytest -q tests/unit/test_notify.py tests/unit/test_notify_routing.py`

- [ ] 3.2 The ntfy priority and the `notifications` feature (design Decisions 7 and 8).
  - `notify.py`: the `ntfy` channel adds `Priority: <n>` unless the priority is 3; the feature `notifications` gets the keys `("notify.ntfy_url", "notify.channels")`, `configured` true for either key or a registered `notify` hook, and a `check` naming each channel of `[notify] channels` and `[notify.events.*] channels` that `hooks.CHANNELS` does not hold (`channel <name> is not registered`).
  - Files: `src/beads_orch/notify.py`, `tests/unit/test_notify.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify (unit):
    - `test_req350_priority`, parametrized over the five names: scenarios "Low info event" and "Default action event".
    - In `tests/unit/test_doctor_config_coverage.py`, add the scenarios "Channels count" and "Unregistered channel"; "Notify hook counts" and the other existing cases pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_notify.py tests/unit/test_doctor_config_coverage.py`

## 4. Callers

- [ ] 4.1 Today's notifications become typed `action` events with readable names (design Decisions 1 and 2).
  - Each caller of the Context table sends `notify.event(<event>, text, db=..., subject=...)`:
    - `kinds.py` and `cli.py` (`cmd_ask`, `cmd_notify`): `question`, subject the question's ticket key (`cmd_notify`: none);
    - `loop.notify_human_tasks`: `human-task`; `loop.py`: `approval-void`;
    - `gitops.py`: `ready-to-merge` (three places), `merge-blocked`, `merge-blocked-env`, `needs-human` (the optional `title` parameter of `needs_human`, else one `issue()` read; a failed read leaves the title out);
    - `kinds.py`: `provider-paused`, subject the provider;
    - `pipeline._close_needs_confirm`: `pipeline-close-check`, subject `<db>`; `pipeline._release_commit`: `release-started` with the change name.
  - Ticket texts name `<id> <title> (<db>)` with the title through `approval.clean` and `flow.one_line(…, 80)`; free text keeps its current cut; the whole text is cut at 2000 characters with `CUT_NOTE`.
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/kinds.py`, `src/beads_orch/loop.py`, `src/beads_orch/gitops.py`, `src/beads_orch/pipeline.py`, the unit tests that assert these notifications (extended, not loosened), `tests/unit/test_notify_text.py` (new).
  - Verify (unit):
    - `test_req342_events_of_callers`, parametrized over the callers with stubbed `bd` reads: each sends exactly one notification of its event (scenario "Sent-back ticket").
    - `test_req343_text`, parametrized: scenarios "Needs-human names the title" and "Hostile ticket title", plus a 5000-character `why` cut at the text limit.
    - `test_req342_no_untyped_callers`: no module of `src/beads_orch` other than `notify.py` calls `notify.notify` (a unit test reads the sources with `ast`, as `tests/unit/test_pipeline_ast.py` does).
  - TEST: `python -m pytest -q tests/unit`

- [ ] 4.2 The `info` events (design Decision 9).
  - Send each event of Decision 9 once at its point: `pipeline._begin`, `pipeline._advance`, `pipeline._step_once`, `pipeline._release`, `pipeline._restart_self` (restarted process, with `beads_orch.__version__`), the `propose` step when it takes a batch from `next_batch` (the batch name and its candidates' ids and titles from the stored ranking), `gitops` at the change merge and at `gate_flaky`, `kinds.process_rank` after the ranking is stored, `loop.py` at `provider_resumed`. A notification never changes the run's state.
  - Files: `src/beads_orch/pipeline.py`, `src/beads_orch/gitops.py`, `src/beads_orch/kinds.py`, `src/beads_orch/loop.py`, `tests/integration/test_notify_events.py` (new), `tests/integration/test_pipeline_release.py`.
  - Verify (integration, a temporary git repo, the fake `bd` and a plugin file that registers a recording channel, `[notify] channels = ["record"]`):
    - `test_req352_pipeline_run`: a run for change `login` through `release` records, in order, `pipeline-started`, `release-started`, `released` (scenario "Released change") and `pipeline-finished`, each once, and no `pipeline-step` (scenario "Step done is off by default"); with `[notify.events.pipeline-step] enabled = true` one `pipeline-step` per step done.
    - `test_req352_change_merged`: a change merge records one `change-merged` naming the change and the epic title.
    - Unit, in `tests/unit/test_notify_text.py`: `test_req352_batch_chosen` (scenario "Batch chosen"), and `ranking`, `restarted`, `provider-resumed` and `gate-flaky` each sent once by its function with stubbed collaborators.
  - TEST: `python -m pytest -q tests/integration/test_notify_events.py tests/integration/test_pipeline_release.py tests/unit/test_notify_text.py`

## 5. Docs

- [ ] 5.1 Update the user docs, the templates and add the fragment.
  - `docs/extending.md`:
    - a section "Notifications": the catalogue with groups and titles, `[notify] channels`, `[notify.events.<name>]`, the layers, `repeat_minutes`, the ntfy priority, the console fallback, how to keep today's silence (`[notify.events.info] enabled = false`), "Migration: none" and the rollback note of design "Migration Plan";
    - "Plugins": `hooks.channel`, `notify.Notification`, `notify.event`, that a channel must not raise (it is caught anyway), returns whether it sent, escapes markup itself and reads its secrets with `secrets.resolve`; the `notify` hook row says it is the built-in channel `hook`;
    - the office-hours section: the profile table `[profiles.<name>.notify.<name>]` with an off-hours example.
  - `docs/architecture.md`: the `notify.py` row (events, channels, layers), the `hooks.py` channel registry, `schedule` importing `config`.
  - `README.md`: the `[notify]` part names `channels` and `[notify.events]`.
  - `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: a commented `channels` line and a commented `[notify.events.info]` example.
  - `changelog.d/+notification-routing.added.md`: one `added` fragment ("Notifications are typed events with per-event settings in `[notify.events]`, per-window settings in `machine.toml` profiles and several channels at once; orch now also reports runs, releases, change merges and rankings as low-priority `info` events, which `[notify.events.info] enabled = false` turns off.").
  - Files: `docs/extending.md`, `docs/architecture.md`, `README.md`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `changelog.d/+notification-routing.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under added. The existing template and doc tests pass (unit, plus `tests/integration/test_extending.py`), and both templates load with the commented lines enabled (extend the template test).
  - TEST: `python -m pytest -q tests/unit tests/integration/test_extending.py`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate notification-routing --strict`. Check that every scenario of the delta specs has a test named in tasks 2–4, and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate notification-routing --strict`

## Workflow follow-up

- Close candidate `beads-orch-qdz1` with the change (pipeline step `close-candidates`).
- After the release that ships notification-routing, and after `orch run` restarted on it, check that the release of the next change sends one `released` notification at priority low to this repo's ntfy topic, and that a ticket's `needs-human` notification names its title.
- Then the human removes the supervisor script's console parsing for the events orch now sends itself (run started or finished, release, change merged, ranking, batch chosen, restart), keeping its own wake-up logic.
- Optional, on the user's machine only: an off-hours profile in `~/.config/orch/machine.toml` with `[profiles.<name>.notify.<event or group>]` settings, after orch runs the release (an older orch refuses the table).
