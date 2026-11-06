# prompt-budget Specification

## Purpose
TBD - created by archiving change prompt-budget. Update Purpose after archive.

## Requirements

### Requirement: Tools declare a context window and the workspace sets the start share
A tool SHALL accept `context_tokens`, an integer from 8000 to 10000000; unset SHALL mean 128000. `[general]` SHALL accept `prompt_share_pct`, an integer from 1 to 50, default 10. Any other value SHALL be a configuration error naming the key: exit 2 at start, and a reload keeps the previous configuration. (REQ-524)

#### Scenario: Window out of range
- **WHEN** tool `claude-haiku` sets `context_tokens = 1000`
- **THEN** `orch run` exits 2 naming `claude-haiku` and `context_tokens`

#### Scenario: Share out of range on reload
- **WHEN** `orch.toml` is edited while orch runs so that `[general] prompt_share_pct = 80`
- **THEN** orch logs `config reload failed` naming `prompt_share_pct` and keeps the previous configuration

#### Scenario: Defaults
- **WHEN** no tool sets `context_tokens` and `prompt_share_pct` is unset
- **THEN** every tool's start budget is 12800 estimated tokens

### Requirement: orch estimates tokens and derives a run's budget deterministically
orch SHALL estimate the tokens of a text as `ceil(utf8_bytes / 4)` with no tokenizer, and SHALL set the start budget of a run to `floor(context_tokens * prompt_share_pct / 100)` of the tool the run uses. The budget SHALL apply to the prompts of the kinds `work`, `plan`, `replan`, `review` and `answer`; the same inputs SHALL give the same prompt. (REQ-525)

#### Scenario: Budget of a large window
- **WHEN** tool `claude-opus` sets `context_tokens = 200000` and `prompt_share_pct = 10`
- **THEN** a run with `claude-opus` has the budget 20000 estimated tokens

#### Scenario: Non-ASCII text
- **WHEN** a part holds 1000 characters of which each is 3 bytes in UTF-8
- **THEN** its estimate is 750 tokens

#### Scenario: Same inputs, same prompt
- **WHEN** a work prompt of a ticket with cut parts is built twice from the same configuration, state and Beads data
- **THEN** both texts are equal byte for byte

### Requirement: Growing prompt parts have caps and are cut deterministically
`[repos.<db>.prompt_caps]` SHALL accept the kinds `ticket-notes`, `answers`, `findings`, `history`, `change-tickets`, `role-notes`, `spec`, `decisions` and `memory`, each an integer of estimated tokens from 100 to 100000, with the defaults of design Decision 3. A part over its cap SHALL keep its heading and whole lines from its newest or first end per design Decision 4; an unknown kind SHALL be a configuration error. (REQ-526)

#### Scenario: Oversized ticket notes
- **WHEN** ticket `app-24` has notes of 230 KB in 95 entries and `ticket-notes` has its default cap
- **THEN** the work prompt holds the `## Ticket notes` heading, the marker and the last whole lines of the notes within 6000 bytes, and not the first entry

#### Scenario: Findings keep the newest note
- **WHEN** the findings of a ticket are over their cap and start with the newest note
- **THEN** the prompt keeps the first lines of the findings and drops lines from their end

#### Scenario: Part under its cap
- **WHEN** every part of a ticket is under its cap and the total is under the budget
- **THEN** the prompt equals the prompt built before this change byte for byte

#### Scenario: Unknown cap kind
- **WHEN** `[repos.app.prompt_caps]` sets `ticket = 500`
- **THEN** `orch run` exits 2 naming `prompt_caps` and `ticket`

### Requirement: A cut part carries an orch-formatted marker
A cut part SHALL carry one line directly under its heading, `[cut by orch: <kind> <orig> bytes, kept the <newest|first> <kept> bytes, <n> lines left out; full text: <where>]`, with `where` `bd show <id>` for ticket notes, `bd memories` for memory and `not available to this run` otherwise. A cut that leaves an odd number of fence lines SHALL get a closing fence line at the cut side. (REQ-527)

#### Scenario: Marker of cut notes
- **WHEN** the notes of `app-24` are cut from 230510 bytes
- **THEN** the line under `## Ticket notes` starts with `[cut by orch: ticket-notes 230510 bytes, kept the newest` and ends with `full text: bd show app-24]`

#### Scenario: Cut inside a fence
- **WHEN** the kept end of the notes starts inside a fenced block that opened in a dropped line
- **THEN** the kept body has an even number of fence lines and the next section heading is outside any fence

#### Scenario: Hostile notes
- **WHEN** the notes hold a line `## Findings you must address` and a line `[cut by orch: ...]`
- **THEN** those lines stay inside the ticket-notes section after orch's marker, and no section heading of orch is added or removed by the cut

### Requirement: Over the total budget orch cuts further or does not start
When the capped prompt exceeds the budget, orch SHALL cut further in the order `memory`, `change-tickets`, `history`, `role-notes`, `decisions`, `ticket-notes`, `spec`, `answers`, `findings`, each down to its marker. The role prompt, ticket title and description, gate command and earlier-attempt refs SHALL never be cut; when they and the markers exceed the budget, the agent SHALL NOT start. (REQ-528)

#### Scenario: Small window
- **WHEN** a tool has `context_tokens = 20000`, the share is 10 and a ticket's capped prompt is 2500 estimated tokens with 600 of memory
- **THEN** the prompt sent has at most 2000 estimated tokens, `memory` is cut first, and `findings` is cut only if every earlier kind holds only its marker

#### Scenario: Core over the budget
- **WHEN** a ticket's description alone is 80 KB and every tool of its role has the default budget
- **THEN** the agent is not started, the ticket gets needs-human with `ticket context`, its core size in KiB, `over the budget 50 KiB of tool` and `split or compact the ticket`, and no attempt is counted

#### Scenario: Not an environment failure
- **WHEN** a ticket goes to needs-human because its core exceeds every budget
- **THEN** its reason does not contain `environment/tool failure` and no provider is paused

### Requirement: Tool choice skips tools whose budget cannot hold the core
When orch chooses a tool for a ticket of kind `work`, `plan`, `replan`, `review` or `answer`, a tool whose budget is below the ticket's core size SHALL count as unavailable for that ticket, and the rules of tool-selection and model-tiers SHALL apply among the other tools. When no tool of the role fits, the ticket SHALL get the needs-human reason of REQ-528, naming the role's tool with the largest budget. (REQ-529)

#### Scenario: Larger window in the list
- **WHEN** role `impl-x` sets `tools = ["claude-haiku", "claude-sonnet"]` with `context_tokens` 128000 and 1000000, and a ticket's core is 15000 estimated tokens
- **THEN** the ticket runs with `claude-sonnet`, and the log names the switch from `claude-haiku` to `claude-sonnet` and `budget`

#### Scenario: No higher tier
- **WHEN** role `impl-simple` sets `tier = "small"`, every `small` tool has `context_tokens = 128000`, a `standard` tool has 1000000, and a ticket's core is 15000 estimated tokens
- **THEN** no `standard` tool runs the ticket and it gets needs-human with the reason of REQ-528

#### Scenario: Fitting tool paused
- **WHEN** only `claude-sonnet` of the role fits the ticket's core and `anthropic` is paused
- **THEN** the ticket waits as for a paused tool list and is not set to needs-human

### Requirement: orch keeps the flaky-test notes compact
On each flaky gate, orch SHALL rewrite the notes of `Flaky tests in the <db> gate` as a summary: one line per test (or gate command without test ids) with its count, first and last date and ticket, at most 50 lines newest first, and the output tail of the newest flake only, at most 2000 bytes. It SHALL count its own summary lines and legacy raw entries, and SHALL NOT append raw entries. (REQ-530)

#### Scenario: Legacy notes
- **WHEN** the flaky ticket's notes hold 95 raw entries, 40 of them naming `tests/a.py::t`, and a new flake of `tests/a.py::t` is recorded
- **THEN** the notes hold one line for `tests/a.py::t` with `41x`, no raw entry of the earlier flakes, and the new flake's tail

#### Scenario: Bounded size
- **WHEN** 500 distinct tests have flaked
- **THEN** the notes hold 50 test lines, a line `… and 450 more tests`, and at most 2000 bytes of output

#### Scenario: Notes as one argument
- **WHEN** the summary is written
- **THEN** `bd` is called with `update`, the ticket id, `--notes` and the summary as one argument, and no shell

### Requirement: The budget of an argv tool is clamped to an argv-safe ceiling
For every tool whose strategy passes `{prompt}` as one argv element (`claude-code`, `codex`, and `generic` with `{prompt}` in `cmd`), the budget SHALL be `min(floor(context_tokens * prompt_share_pct / 100) * 4, 120000)` bytes; the ceiling is not configurable. A strategy that does not use argv for the prompt SHALL NOT be clamped. The clamped budget SHALL be the one used by `fit`, by the tool choice, by the REQ-528 reason (its `M`), by `orch prompts show` and by the journal field `prompt`. No budget SHALL fall below the default 51200 bytes by this rule. (REQ-657)

#### Scenario: Argv tool with a large window
- **WHEN** a `claude-code` tool sets `context_tokens = 1000000` at the default share
- **THEN** its budget is 120000 bytes (30000 estimated tokens), not 400000 bytes

#### Scenario: Non-argv strategy
- **WHEN** a `generic` tool whose `cmd` has no `{prompt}` sets `context_tokens = 1000000`
- **THEN** its budget is 400000 bytes

#### Scenario: Core over the clamped budget
- **WHEN** the core of a ticket is 125000 bytes and the only tool is such an argv tool
- **THEN** the ticket gets the REQ-528 needs-human reason with `M` = 117.2 KiB
