# agent-failure-handling Specification

## Purpose
Defines how orch classifies an agent run that produced no usable result, and what it does for each class in every run kind, so that usage limits, outages and runs that ended too early do not count as failed attempts.

## Requirements

### Requirement: Usage limits pause the provider without an attempt
When the strategy recognises a usage-limit message, orch SHALL classify the run as `quota`, SHALL NOT count an attempt, record a history entry or add `needs-human`, SHALL set the ticket back to `open` with its role unchanged, and SHALL pause the tool's provider until the reset time stated in the message.

#### Scenario: Session limit during a work run
- **WHEN** a `claude-code` work run prints only `You've hit your session limit · resets 4:20pm (Europe/Berlin)` and writes no result file
- **THEN** the ticket is `open` with its attempt count and role unchanged, and the provider `anthropic` is paused until the next 16:20 in Europe/Berlin

#### Scenario: Weekly limit with a date
- **WHEN** a run prints `You've hit your weekly limit · resets Oct 11, 12pm (Europe/Berlin)` on 2026-10-09
- **THEN** the provider is paused until 2026-10-11 12:00 in Europe/Berlin

#### Scenario: Limit during a review, plan or answer run
- **WHEN** a review, plan, replan or answer run hits a usage limit
- **THEN** that ticket is `open` again without an attempt, the answer ticket keeps its role and is not handed to a human, and the provider is paused

### Requirement: Reset times are read safely
orch SHALL accept a reset time only in the observed forms `<h>[:<mm>]am|pm (<zone>)` and `<Mon> <d>, <h>[:<mm>]am|pm (<zone>)`, with an IANA zone name known to the running Python. A time without a date SHALL mean its next occurrence. When the time cannot be read, orch SHALL pause for one hour; a reset more than 8 days ahead SHALL be capped at 8 days.

#### Scenario: Unknown zone
- **WHEN** the message ends with `resets 4:20pm (Mars/Olympus)`
- **THEN** the provider is paused for one hour from now

#### Scenario: Far-away reset
- **WHEN** the stated reset is 30 days ahead
- **THEN** the pause ends 8 days from now

### Requirement: Network failures pause the provider with backoff
When the strategy recognises a connection message, orch SHALL classify the run as `network`, SHALL NOT count an attempt, SHALL set the ticket back to `open`, and SHALL pause the tool's provider for 1, 2, 5 and then 15 minutes on consecutive network failures of that provider. A run of that provider that leaves a result file SHALL reset the steps.

#### Scenario: Connection refused twice
- **WHEN** two consecutive runs of `anthropic` tools print `API Error: Unable to connect to API (ConnectionRefused)`
- **THEN** the first pauses `anthropic` for 1 minute and the second for 2 minutes, and no attempt is counted

#### Scenario: Socket closed
- **WHEN** a run prints `API Error: The socket connection was closed unexpectedly. For more information, pass `verbose: true` in the second argument to fetch()`
- **THEN** the run is classified as `network`

#### Scenario: Connection refused with ECONNREFUSED
- **WHEN** a run prints `API Error: Connection refused — a firewall or proxy may be blocking it (ECONNREFUSED)` as its only non-empty stdout line
- **THEN** the run is classified as `network`

### Requirement: Tickets of a paused provider wait
While a provider is paused, orch SHALL NOT start runs with tools of that provider. A ticket SHALL wait only when every tool of its role uses a paused provider; it SHALL then stay `open` and SHALL NOT get `needs-human`. Roles with an available tool and merges SHALL continue. When a pause ends, the waiting tickets SHALL be dispatched again without manual action.

#### Scenario: Other provider continues
- **WHEN** `anthropic` is paused and a ready ticket's role uses a tool with provider `qwen`
- **THEN** orch dispatches that ticket

#### Scenario: Pause ends
- **WHEN** the pause of `anthropic` ends while orch runs
- **THEN** orch logs that the provider is available again and dispatches its waiting tickets on the next loop pass

#### Scenario: Role with an alternative
- **WHEN** `anthropic` is paused and a ready ticket's role has `tools = ["claude-opus", "codex"]`
- **THEN** orch dispatches that ticket with `codex`

#### Scenario: All tools paused
- **WHEN** `anthropic` and `openai` are paused and a role has `tools = ["claude-opus", "codex"]`
- **THEN** its tickets stay `open` without `needs-human`

### Requirement: Pauses survive a restart and are visible
orch SHALL store pauses in its state file with provider, class, end time and detail, so a restarted orch keeps them. `orch status` SHALL list every active pause with these fields. orch SHALL log and notify once when a pause starts and log once when it ends, and SHALL emit the hook events `provider_paused` and `provider_resumed`.

#### Scenario: Restart during a pause
- **WHEN** orch is stopped and started again before a pause ends
- **THEN** it does not start runs for that provider until the stored end time

#### Scenario: Status
- **WHEN** `anthropic` is paused by a session limit
- **THEN** `orch status` shows `anthropic`, `quota`, the end time and the matched message

#### Scenario: Failing hook
- **WHEN** a `provider_paused` handler raises
- **THEN** orch logs the error and the pause still takes effect

### Requirement: A human can end a pause early
`orch unpause <provider>` SHALL end that provider's pause of any class, manual included, and `orch unpause` without an argument SHALL end all provider pauses and the dispatch hold of `orch pause --all`. It SHALL print each pause it ended with its class and who set a manual one, and exit 0 when nothing was paused. It SHALL be refused inside an agent run like the other dispatcher commands, and it SHALL NOT lose concurrent state changes of a running loop.

#### Scenario: Unpause while orch runs
- **WHEN** a human runs `orch unpause anthropic` while the loop waits for that provider
- **THEN** the loop dispatches `anthropic` tickets on its next pass

#### Scenario: Unpause ends a manual pause and the hold
- **WHEN** `anthropic` is paused by `orch pause anthropic`, dispatching is held by `orch pause --all`, and a human runs `orch unpause`
- **THEN** the command prints both as ended and the next pass dispatches again

### Requirement: A run that ended too early is continued once for free
orch SHALL classify a run as `unfinished` when it leaves no result file and either exits 0, or times out in a worktree with uncommitted changes, unless the run asked a question that is still open. orch SHALL continue it once without counting an attempt: by resuming its session with a fixed message when the strategy supports resume, otherwise by a fresh run. The fixed message SHALL name both ways to write the result, `$ORCH result` and writing the JSON object with a file-writing tool to the run's absolute result path, so that a run whose result command was refused can finish. orch SHALL NOT read the agent's output to decide whether a command was refused. If the continuation is again `unfinished`, it SHALL count as a failed attempt.

#### Scenario: Agent ended waiting for background tests
- **WHEN** a `claude-code` work run exits 0 with the last line "I'll wait for the background task's completion notification" and no result file, and the resumed session then writes a done result
- **THEN** the ticket proceeds to the gate with its attempt count unchanged

#### Scenario: Result command refused, continuation writes the file
- **WHEN** an answer run exits 0 without a result file because its tool may not run `orch-agent result`, and the resumed session writes the answer to the result path given in the continuation message
- **THEN** the question is answered and no attempt is counted

#### Scenario: Twice unfinished
- **WHEN** both the run and its continuation end without a result file
- **THEN** one failed attempt is counted with the reason "no result file"

#### Scenario: Run that asked a question
- **WHEN** a run exits 0 without a result file after asking a question with `$ORCH ask`
- **THEN** orch does not continue it and the ticket waits for the answer, as before

#### Scenario: Timeout without changes
- **WHEN** a run times out and its worktree has no uncommitted changes
- **THEN** the run counts as a failed attempt as before

### Requirement: Classes and details are shown, not raw output
For every classified run orch SHALL log the class and a detail: the matched line for `quota` and `network`, or a fixed text such as "no result file", "result file invalid: <parser error>" or "timeout after <n> s, worktree changed". `needs-human` reasons and state history SHALL use the same detail. The full output SHALL stay only in the run's log file.

#### Scenario: Quota log line
- **WHEN** a run hits a session limit
- **THEN** orch logs one line naming the ticket, `quota`, the provider and the pause's end time

### Requirement: Unrecognised failures keep today's handling
A run that the strategy does not recognise and that is neither `unfinished` nor `protocol` SHALL be classified as before: `tool` when the program cannot start or rejects its command line, otherwise `agent`, a failed attempt with escalation.

#### Scenario: Unknown error message
- **WHEN** a run exits 1 with `Error: something new` and no result file
- **THEN** a failed attempt is counted, as before this change
