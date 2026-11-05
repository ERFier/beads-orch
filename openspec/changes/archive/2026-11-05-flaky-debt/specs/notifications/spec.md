## MODIFIED Requirements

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

## ADDED Requirements

### Requirement: orch reports a filed flaky-test ticket
When orch files a flaky-test ticket, it SHALL send the `info` event `flaky-debt` once, naming the ticket's id, title and database as every ticket notification does. A check that files no ticket SHALL send none, and the per-gate `gate-flaky` event SHALL stay unchanged. (REQ-562)

#### Scenario: Ticket filed
- **WHEN** orch files `app-12` titled `Fix flaky test tests/a.py::t` in database `app`
- **THEN** one `flaky-debt` notification names `app-12`, the title and `app`, with the title header `Flaky test ticket`

#### Scenario: Open ticket, more flakes
- **WHEN** the ticket of `tests/a.py::t` is open and the test reaches the threshold again
- **THEN** no `flaky-debt` notification is sent, and each flaky gate still sends `gate-flaky`
