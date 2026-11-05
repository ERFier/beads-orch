# Proposal

## Why

- **One ticket part broke a run at the argv limit.** On 2026-11-01 at 19:40, `beads-orch-24n4` failed at once with "needs human - environment/tool failure in claude-sonnet". The log shows `TOOL ERROR [Errno 7] Argument list too long: '.../bin/claude'`. The ticket's notes held 230 510 bytes in 95 flaky-test entries (the supervisor's copy `24n4-notes-2026-11-01.txt`). orch's own sink `beads.flaky_note` appends one entry per flaky gate with an output tail of up to 2 000 bytes, so these notes only grow.
- **No prompt part has a size limit.** `agents.ticket_context_parts` adds the description, the gate command, the full ticket notes, every answered question, the findings, the last two history entries, the change tickets, the decisions and the memories. `render_parts` adds the role notes. `meta_prompt_parts` adds the spec input. Nothing checks a size. `Strategy.command` puts the whole prompt into one argv element, and Linux caps one argv element at 128 KiB. Only the rank step trims its input, to `candidates.RANK_PROMPT_MAX` (120 000 bytes).
- **The goal is a low start context, not a larger channel.** The user decided on 2026-11-01 that orch must keep an agent's start context low by itself. A prompt near 128 KiB is the defect, so passing the prompt through stdin or a file is not the fix. At about 20:25 the user added that small-tier models may have only about 128 000 tokens of context. A large start prompt can overflow that window or push out what the agent learns in its first steps, and every start token is paid again on every turn.
- **Measured start prompts are small.** Measured on 2026-11-03 from the first user message of 1 639 Claude Code transcripts named in this workspace's run journal (`runs.jsonl`):

  | kind | runs | median bytes | p90 | max |
  |---|---|---|---|---|
  | work | 1 039 | 22 238 | 27 598 | 49 062 |
  | review | 400 | 18 800 | 21 914 | 31 505 |
  | answer | 69 | 19 483 | 23 226 | 31 538 |
  | plan | 51 | 20 058 | 21 667 | 27 502 |
  | replan | 48 | 27 882 | 35 643 | 39 945 |
  | rank | 32 | 108 957 | 118 010 | 127 217 |

  Per section, over the same work, review, answer, plan and replan prompts (bytes, median / p90 / max): ticket notes 506 / 903 / 3 865 (105 prompts), answered questions 2 410 / 4 378 / 9 039, findings 1 439 / 3 439 / 7 269, earlier failed attempts 339 / 1 889 / 3 120, open tickets of the change 1 993 / 3 429 / 4 825, project decisions 5 047 / 7 143 / 9 663.
- **The defaults below cut none of the measured prompts.** With the token estimate of one token per 4 bytes, the default budget for a tool without a declared window is 12 800 tokens (51 200 bytes). That holds the largest measured work prompt (49 062 bytes). Every default part cap lies above the largest measured part of its kind. Only the 24n4 notes would have been cut. No saving of tokens or cost is claimed beyond that. The journal fields this change adds measure it after the release (Workflow follow-up).

Candidates: beads-orch-sk7v

This change takes the candidate `beads-orch-sk7v`.

## What Changes

- **Context window per tool (REQ-524).** `[tools.<name>] context_tokens` declares the tool's context window in tokens (8 000 to 10 000 000). If unset, orch uses 128 000. `[general] prompt_share_pct` sets the share of the window for the start prompt (1 to 50, default 10).
- **Deterministic budget (REQ-525).** orch estimates tokens as `ceil(utf8_bytes / 4)`, with no tokenizer. The start budget of a run is `floor(context_tokens * prompt_share_pct / 100)` of the tool the run uses. It applies to the prompts of the kinds `work`, `plan`, `replan`, `review` and `answer`, which hold ticket context.
- **Part caps with deterministic cuts (REQ-526).** `[repos.<db>.prompt_caps]` sets a cap in estimated tokens per growing part kind: `ticket-notes`, `answers`, `findings`, `history`, `change-tickets`, `role-notes`, `spec`, `decisions` and `memory`. Each kind has a default above its largest measured size. A part over its cap keeps whole lines from its newest or most relevant end.
- **Cut marker (REQ-527).** A cut part gets one orch-formatted line inside its own section, right under its heading. The line names the kind, the original and kept size, the number of lines left out, and where the full text is (`bd show <id>` for ticket parts).
- **Total budget and refusal (REQ-528).** If the capped prompt is still over the budget, orch cuts the cuttable parts further in a fixed order. If the core alone does not fit (role prompt, ticket title and description, gate command, earlier-attempt refs and the markers), the run does not start. The ticket gets needs-human with the reason `ticket context N KiB over the budget M KiB of tool T; split or compact the ticket`. That is not an environment or tool failure and counts no attempt.
- **Tool choice respects the budget (REQ-529).** A tool whose budget cannot hold the ticket's core counts as unavailable for that ticket when orch chooses a tool. orch then takes another tool of the role's list (listed or derived) with a larger window. It never moves to a higher tier than model-tiers allows. If no tool of the role fits, the ticket gets the needs-human reason above.
- **orch keeps its flaky-test notes compact (REQ-530).** `flaky_note` rewrites the notes of `Flaky tests in the <db> gate` as a per-test summary: one line per test with its count and the first and last date and ticket, at most 50 lines, plus the output tail of the newest flake only. It no longer appends raw entries.
- **`orch prompts show` shows sizes and cuts (REQ-531).** Every part shows its bytes, its estimated tokens and whether it was cut. A last line shows the total against the budget of the tool. `--tool T` picks the tool, and `--json` gets the same fields.
- **The journal records the start prompt (REQ-532).** The journal line of an agent run gets `prompt`: bytes, estimated tokens, budget, the tool's `context_tokens`, and the cut part kinds.
- **`{prompt}` stays in argv.** The budget keeps every prompt far below the argv limit. No strategy changes how it passes the prompt.
- **Docs.** ADR-0107; `docs/architecture.md` (agent contract: the prompt budget); `docs/extending.md` (prompt parts and their caps); `docs/reference/configuration.md` and `docs/reference/prompts.md` (generated); the security docs (REQ-524 to REQ-532, R-205); `added` and `changed` fragments.

New: the `orch.toml` keys `[tools.<name>] context_tokens`, `[general] prompt_share_pct` and `[repos.<db>.prompt_caps] <kind>`, the option `orch prompts show --tool`, the journal field `prompt` of agent run lines, and the `--json` fields `bytes`, `tokens` and `cut` per part and `budget` of `orch prompts show`. No new state field, hook event, Beads label, result-file field, CLI command or dependency.

Not breaking: every new key is optional and has a default. The defaults cut none of the 1 639 measured prompts. A ticket whose core exceeds every budget of its role now stops before the start as needs-human with a reason. Before this change it was sent anyway, or failed at the argv limit as an environment/tool failure.

Out of scope:
- The rank prompt. It keeps its own trim to `RANK_PROMPT_MAX` (candidate-ranking). Its measured median is 108 957 bytes, which is far above any default budget here. Bringing rank under the budget is a Workflow follow-up candidate.
- Passing the prompt through stdin or a file. The user ruled this out on 2026-11-01.
- A tokenizer, or model summarisation of cut text. Cuts are deterministic.
- A context-size field on tiers. `context_tokens` belongs to a tool, and model-tiers keeps `tier` and `capabilities` only.
- Moving a work ticket to a higher tier because of its size. model-tiers REQ-456 ("No higher tier for work roles") stays.
- Compacting other notes sinks. The flaky-test ticket is orch's only sink that appends without a bound. Gate debt does not write ticket notes.
- Setting `context_tokens` for this repo's tools. That uses what the change adds and is a Workflow follow-up.

## Capabilities

### New Capabilities

- `prompt-budget`:
  - Tools declare a context window, and the workspace sets the start share (REQ-524).
  - orch estimates tokens and derives a run's budget deterministically (REQ-525).
  - Growing parts have caps and are cut deterministically (REQ-526).
  - A cut part carries an orch-formatted marker (REQ-527).
  - Over the total budget, orch cuts further or does not start (REQ-528).
  - Tool choice skips tools whose budget cannot hold the core (REQ-529).
  - orch keeps the flaky-test notes compact (REQ-530).

### Modified Capabilities

- `prompt-show`: new requirement "orch prompts show prints sizes, cuts and the budget" (REQ-531).
- `run-journal`: new requirement "An agent run line records its start prompt size" (REQ-532).

## Impact

- **Code:**
  - `budget.py` (new, stdlib only): `estimate(text)`, `budget_of(tool)`, `caps_of(db)`, `cut(part, cap, where)`, `fit(parts, budget)`, `core_size(parts)`; the default caps and the cut order.
  - `agents.py`: the `Part` kinds of the growing parts are unchanged. `ticket_context_parts` and `render_parts` return the full texts, and `fit` cuts them.
  - `kinds.py`: `work_prompt_parts` and `meta_prompt_parts` take the chosen tool and apply `fit`. The review and answer prompts are built from parts and fitted. `_select_tool` gets a ticket's core size and skips tools whose budget is smaller. `_process_*` set needs-human when no tool fits.
  - `beads.py`: `flaky_note` rewrites the notes as the per-test summary.
  - `journal.py`: the `prompt` field.
  - `cli.py`: `orch prompts show --tool`, sizes in the text and JSON output.
  - `confkeys.py` and `config.py`: the three keys with their ranges.
- **Tests:**
  - `tests/unit`: the estimate, the budget, each cut side, the marker, fence balancing, the cut order, the refusal, the tool skip with stubbed state, the flaky summary with a stubbed `bd`, the journal field, the prompts-show fields, and the catalog of the new keys.
  - `tests/integration`: `orch prompts show --ticket` on a ticket with oversized notes, through the fake `bd`; a flaky gate rerun writing the summary.
  - `tests/e2e`: one flow with the fake agent where a ticket with oversized notes runs with a cut prompt, and one where a core over every budget goes to needs-human without starting the agent.
- **Invariants:** no push, tag or branch move is added. Merges still go only through `merge_into`. No hook event is added, so "hooks never stop the loop" is untouched. Cut text stays inside its untrusted section, and the marker is orch-formatted. `{prompt}` stays one argv element, with no `shell=True`. Role detection by the prompt's first line is unchanged, because the role prompt is never cut.
