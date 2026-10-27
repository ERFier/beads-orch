## ADDED Requirements

### Requirement: A close during an agent run waits for a human
When the human task of a waiting `human:` step or the hold ticket of a held run is closed, orch SHALL advance or resume only when its `closed_at` lies outside every agent run of the running `orch run` and after its start. Otherwise the pipeline SHALL wait, log once and notify once, naming the ticket and `orch pipeline resume <repo>`, and `orch pipeline` SHALL show that text. A missing or unreadable `closed_at` SHALL count as inside a run.

#### Scenario: Agent closes the human task
- **WHEN** the pipeline of `r` waits at `human:check` for ticket `h` and an agent run closes `h` with `bd close`
- **THEN** the pipeline stays at `human:check`, the log and one notification name `h` and `orch pipeline resume r`, and the next step does not run

#### Scenario: Human closes between agent runs
- **WHEN** no agent run is running and none ran when `h` was closed
- **THEN** the pipeline continues after `human:check` at its next pass, as before this change

#### Scenario: Hold ticket closed during an agent run
- **WHEN** the pipeline of `r` is held at `command:install` and its hold ticket is closed while an agent run is running
- **THEN** the run stays held and the log names `orch pipeline resume r`

#### Scenario: Close before orch started
- **WHEN** `h` was closed before the running `orch run` started
- **THEN** the pipeline waits for `orch pipeline resume r`

### Requirement: orch pipeline resume confirms a close
`orch pipeline resume` SHALL accept a close that waits for a human: at the next pass a waiting `human:` step SHALL be done and a held run SHALL resume. A ticket found open again SHALL drop the wait for confirmation. The confirmation SHALL be kept in the repo's pipeline entry in `state.json`, and an entry without it SHALL load as before.

#### Scenario: Human confirms
- **WHEN** the pipeline of `r` waits because `h` was closed during an agent run and the user runs `orch pipeline resume r`
- **THEN** at the next pass `human:check` is done and the next step runs

#### Scenario: Confirmation from an agent run
- **WHEN** an agent run calls `orch pipeline resume r` while the pipeline waits for a confirmation
- **THEN** the command is refused and the pipeline keeps waiting

#### Scenario: Ticket reopened
- **WHEN** `h` was closed during an agent run and is then reopened
- **THEN** the pipeline waits for `h` as for any open human task, and closing `h` later outside every agent run lets it continue
