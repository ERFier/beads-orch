# manual-pause Specification

## Purpose
TBD - created by archiving change short-commands. Update Purpose after archive.

## Requirements

### Requirement: A human can pause a provider
`orch pause <provider>` SHALL set a pause of class `manual` for a provider of a configured tool, with optional `--for <n>m|h|d` or `--until HH:MM|YYYY-MM-DDTHH:MM` and `--reason TEXT`, storing who set it and since when. Without an end it SHALL last until `orch unpause`. The loop SHALL treat it like any provider pause and count no attempt. An unknown provider, a past end or one beyond the pause horizon SHALL exit 1.

#### Scenario: Pause until unpaused
- **WHEN** a human runs `orch pause anthropic --reason "token budget"` while the loop runs
- **THEN** from its next pass orch starts no run with an `anthropic` tool, tickets with another available tool continue, and the pause stays until `orch unpause anthropic`

#### Scenario: Pause for a time
- **WHEN** a human runs `orch pause openai --for 2h`
- **THEN** orch starts no `openai` run until the stored end, then logs that `openai` is available again

#### Scenario: Unknown provider
- **WHEN** a human runs `orch pause nobody`
- **THEN** the command exits 1, names the configured providers and changes no state

### Requirement: An automatic pause does not replace a manual one
While a manual pause of a provider is active, a quota or network failure of a run with that provider SHALL reopen the ticket as before but SHALL NOT replace the manual entry, and a run with a readable result SHALL NOT remove it.

#### Scenario: Quota during a manual pause
- **WHEN** a run that started before `orch pause anthropic` hits a session limit
- **THEN** the ticket is reopened without an attempt, and `orch status` still shows the manual pause with its reason and end

### Requirement: A human can pause all dispatching
`orch pause --all` SHALL hold the start of every ticket and every agent run of the loop, including the approval summary, with the same `--for`, `--until` and `--reason` options. The merge pass with its merge gates, the gate-debt check and pipeline steps that run no agent SHALL continue. orch SHALL log once when the hold starts and once when it ends. `orch pause` without a provider or `--all` SHALL exit 2.

#### Scenario: Maintenance hold
- **WHEN** a human runs `orch pause --all` while ticket A is ready and ticket B carries `ready-to-merge` with an approval
- **THEN** at the next pass orch merges B, does not start A, and logs `dispatch paused`

#### Scenario: Hold ends
- **WHEN** the human runs `orch unpause` during the hold
- **THEN** orch logs `dispatch resumed` and dispatches A at its next pass

### Requirement: Manual pauses are shown
`orch status` SHALL show for each manual pause and for the dispatch hold who set it, since when, until when (or `until orch unpause`) and the reason. The reason SHALL be shown without control characters and cut to 200 characters. `orch pause` SHALL be refused inside an agent run like the other dispatcher commands.

#### Scenario: Status of a manual pause
- **WHEN** `anthropic` is paused by `orch pause anthropic --until 18:00 --reason "budget"`
- **THEN** `orch status` shows `anthropic`, `manual`, who set it, `18:00` and `budget`

#### Scenario: Pause inside an agent run
- **WHEN** an agent run calls `orch pause --all` against its own workspace
- **THEN** the command is refused and the state is unchanged
