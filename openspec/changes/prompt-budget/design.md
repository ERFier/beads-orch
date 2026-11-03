# Design

## Context

This design fits the following code facts (develop at 7b76fa0a):
- `agents.Part(source, kind, text, placeholders)` is one sourced piece of a prompt. The prompt is the plain concatenation of the parts' texts (REQ-332). `orch prompts show` builds the same parts (prompt-show).
- `agents.render_parts` returns the kinds `role-prompt` and `role-notes`. `agents.ticket_context_parts` returns `ticket`, `gate-command`, `ticket-notes`, `answers`, `findings`, `history` (the last two entries), `change-tickets` (at most 20 rows), `decisions` and `memory`. `kinds.meta_prompt_parts` adds `spec` and `earlier-attempt`. `kinds.work_prompt_parts` adds `earlier-attempt`.
- The review prompt (`kinds.py` near line 897) and the answer prompt (near line 1197) concatenate `render(...)` and `ticket_context(...)` strings. They do not keep the parts.
- `kinds._select_tool(s, db, tid, role, rc)` chooses the tool before the claim and before the prompt is built. It follows tool-selection (first available, stay with the ticket's last tool) and model-tiers (derived lists, the review floor).
- `Strategy.command` replaces `{prompt}` in the tool's argv list. Linux caps one argv element at 128 KiB (`MAX_ARG_STRLEN`).
- The ticket notes are appended (`bd update --append-notes`), so their newest text is at the end. `st["findings"]` is built newest first, because `kinds` prepends a new note. The answered questions are sorted oldest first. `decisions.DECISIONS_MAX` (6 000) bounds the selected records, `decisions_file` is cut to its last 5 000 characters, and the pending decisions have no bound. `memories_text` cuts each entry to 400 characters but not the number of entries.
- `beads.flaky_note` creates or reuses `Flaky tests in the <db> gate` (`orch-key` `flaky:<db>`) and appends an entry with the test ids, the date, the ticket, the gate command and `tail[-2000:]`.
- The journal line of an agent run is written by `agents._journal_run`. Usage comes from the strategy's `usage` reader (run-metrics).
- `confkeys.Key` registers a key with a trust class. `tools.*` keys are class `exec`, `general.*` keys class `policy`. `repos.*.<table>.<key>` keys exist (`repos.*.pipeline.*`, `repos.*.release.*`).

The measurements in the proposal's Why come from the first user message of 1 639 Claude Code transcripts that the workspace journal names.

Security contracts touched: the security model of `docs/architecture.md` (ticket text is untrusted and never becomes code or arguments) and the trust classes of keys (ADR-0086).

## Goals / Non-Goals

Goals:
- No agent run starts with a prompt over a budget derived from its tool's context window.
- A part that grows without bound is cut deterministically, with a marker the agent can act on.
- A ticket that cannot fit gets a clear reason before any run starts. It is never classified as an environment or tool failure.
- Operators can see and tune the budget: `orch prompts show` before a run, the journal after it.

Non-goals:
- A tokenizer, or summarisation by a model.
- A new channel for the prompt (stdin, file).
- The rank prompt (it keeps `RANK_PROMPT_MAX`).
- Moving work to a higher tier.

## Decisions

### Decision 1: The window belongs to the tool, the share to the workspace

`[tools.<name>] context_tokens` is an integer from 8 000 to 10 000 000, class `exec` like the other tool keys. Unset means 128 000, the smallest window the user named for lower-tier models. `[general] prompt_share_pct` is an integer from 1 to 50, class `policy`, default 10. Any other value is a configuration error naming the key: exit 2 at start, and a reload keeps the previous configuration.

Rejected:
- A window per tier. One tier holds tools of different providers with different windows, and model-tiers keeps tiers to `tier` and `capabilities` (proposal, Out of scope).
- A share per role. The budget's purpose is to leave the window to the work, which does not depend on the role. Per-part caps already tune the content per repo.
- A fixed byte limit only. It cannot follow a tool's window, and the user asked for a budget relative to the window.

### Decision 2: Tokens are estimated as bytes / 4

`estimate(text) = ceil(len(text.encode("utf-8")) / 4)`. `budget = floor(context_tokens * prompt_share_pct / 100)`. Caps are also in estimated tokens, so a cap of `n` allows `4 n` bytes.

Rejected:
- A tokenizer library. It would be a runtime dependency (ADR-0004), and every provider tokenizes differently.
- Counting characters. Non-ASCII text uses more tokens per character, and bytes are what the argv limit counts.

### Decision 3: Defaults from the measurements

| kind | default cap (tokens) | bytes | largest measured | keeps |
|---|---|---|---|---|
| `ticket-notes` | 1 500 | 6 000 | 3 865 | newest (end) |
| `answers` | 3 000 | 12 000 | 9 039 | newest (end) |
| `findings` | 2 500 | 10 000 | 7 269 | newest (start) |
| `history` | 1 000 | 4 000 | 3 120 | newest (end) |
| `change-tickets` | 1 500 | 6 000 | 4 825 | first rows (start) |
| `role-notes` | 2 000 | 8 000 | not measured apart | start |
| `spec` | 4 000 | 16 000 | not measured apart | start |
| `decisions` | 3 000 | 12 000 | 9 663 | start |
| `memory` | 1 500 | 6 000 | not measured apart | start |

`[repos.<db>.prompt_caps]` accepts these nine keys, each an integer from 100 to 100 000, class `policy`. An unknown key in the table is a configuration error naming it. The default budget of 12 800 tokens (51 200 bytes) holds the largest measured work prompt (49 062 bytes).

Rejected:
- Caps as shares of the budget. A fixed cap is easier to read in `orch prompts show`, and the total stage (Decision 5) already adapts to small budgets.
- Lower defaults now. Without data per run, a lower cap would cut prompts that worked. The journal field (Decision 9) gives the data for tuning, as a Workflow follow-up.

### Decision 4: Cut whole lines from the less relevant end and mark the cut

`cut(part, cap, where)` works on the part's body: the text after the part's orch-written heading line, such as `## Ticket notes`. The heading and the leading blank line always stay.
- A kind that keeps its end drops whole lines from the start of the body. A kind that keeps its start drops whole lines from the end.
- One line longer than what is left is cut at a UTF-8 character boundary.
- The marker is one line, directly under the heading: `[cut by orch: <kind> <orig> bytes, kept the <newest|first> <kept> bytes, <n> lines left out; full text: <where>]`.
- `where` is `bd show <id>` for `ticket-notes`, `bd memories` for `memory`, and `not available to this run` for the parts from orch's state and the configuration.
- If the kept body has an odd number of lines starting with three backticks, orch closes the cut fence: it adds a fence line at the cut side, so a cut never leaves later sections inside a fence or untrusted text outside one.
- The same inputs always give the same output. The marker counts toward the cap.

Rejected:
- Cutting characters at an arbitrary point. It splits entries and is harder for the agent to follow.
- Keeping the oldest notes. In orch's sinks and in human notes, the newest entry is the relevant one.
- Moving the marker to the end of the prompt. The marker must stay in its section, so it is clear which text was cut.

### Decision 5: Total stage, then the core check

`fit(parts, budget)` first applies the caps. If the total is still over the budget, it cuts further, one kind at a time, in this fixed order: `memory`, `change-tickets`, `history`, `role-notes`, `decisions`, `ticket-notes`, `spec`, `answers`, `findings`. Each kind is cut to what still fits, down to its marker alone. Findings come last because the agent must address them.

The core is the parts that are never cut: `role-prompt`, `ticket` (title and description), `gate-command` and `earlier-attempt`, plus every marker. If the core does not fit, `fit` reports the core size instead of a prompt, and the run does not start.

Rejected:
- Cutting the ticket description. It is the task itself, and the user asked that a ticket too big for any budget goes to a human.
- Cutting the role prompt. It carries the rules and the first line by which the fake agent recognises the role.
- Refusing as soon as the capped total is over the budget. A ticket would then stop for parts that can safely be shortened.

### Decision 6: The budget takes part in the tool choice

Before the claim, orch builds the ticket's parts with the run-time placeholders literal, as `orch prompts show` does, and computes the core size. `_select_tool` treats a tool whose budget is below the core size as unavailable for this ticket. This is the same rule as a paused provider, but it applies to this ticket only. So:
- the tool-selection order and "stay with the ticket's last tool" apply among the fitting tools;
- a tier role uses its derived list, and model-tiers' rule that work roles never move to a higher tier stays;
- a review keeps its floor and family rules among the fitting tools.

If no tool of the role's list fits, or every fitting tool is paused, the outcomes differ:
- No tool fits: the ticket gets needs-human with `ticket context <N> KiB over the budget <M> KiB of tool <T>; split or compact the ticket`. `T` is the role's tool with the largest budget. No attempt is counted, and no provider is paused.
- Fitting tools exist but all are paused: the ticket waits as for any paused list.

After the prompt is built with the real paths, `fit` runs once more. If the core still does not fit, the same needs-human applies. The literal and real paths differ only by a few hundred bytes.

Rejected:
- Moving a work ticket to a higher tier. That contradicts model-tiers REQ-456, and needs-human with the reason is what the candidate asks for when nothing fits.
- Choosing the tool after building the prompt. The prompt depends on the chosen tool's budget, and tool-selection's session reuse needs the choice first.

### Decision 7: The review and answer prompts use the same parts

The review and answer prompts are built as part lists (`review_prompt_parts`, `answer_prompt_parts`) and sent as their concatenation. Their text without cuts is byte for byte the text sent before this change. They pass through `fit` like `work`, `plan` and `replan`. The rank prompt and the prompts without ticket context are not changed.

Rejected:
- A separate size check for these two kinds. Two mechanisms would diverge, and `orch prompts show` could not show them later.

### Decision 8: orch's flaky-test notes become a summary

`flaky_note(db, tid, cmd, tail, tests)` reads the flaky ticket's notes, parses two forms, and writes the result with `bd update <id> --notes <text>`, as one argument behind the fixed flag:
- its own summary lines, `- <test>: <n>x, first <date> <ticket>, last <date> <ticket>`;
- the legacy raw entries, a date line `<YYYY-MM-DD> <ticket> <cmd>`, optionally after a line of test ids.

The rewritten notes hold:
- the summary line `orch flaky summary (rewritten on every flake)`;
- at most 50 test lines, ordered by last date, newest first, with `… and <n> more tests` when longer;
- `Newest output (<date> <ticket>):` and that flake's tail, cut to 2 000 bytes, in a fence.

A flake without test ids counts under the gate command, cut to 120 characters. Text of neither form is dropped. The notes of this ticket are orch's sink by its description (`FLAKY_DESC`, updated to say so). Parsed values are only written back into the notes and never used as commands or paths.

Rejected:
- Keeping counts in `state.json`. That adds a state field for data the notes already show, and the notes are where people look.
- Appending shorter raw entries. The notes would still grow without bound.
- Appending to the comments instead. Comments also grow without bound and are not cut in the prompt.

### Decision 9: Show and record the size

`orch prompts show` prints, per part header, `<bytes> B, ~<tokens> tok` and, for a cut part, `cut from <orig> B`. Its last line is `start prompt ~<tokens> tok of budget <budget> (tool <T>: context_tokens <C>, share <P>%)`. `--tool T` picks the tool, which must be one of the role's tools. Without it, prompts show uses the ticket's last tool when that tool is one of the role's tools. Otherwise it uses the first tool of the role's list or derived list, and it never checks whether a provider is paused. `--json` adds `bytes`, `tokens` and `cut` (`null` or `{"bytes": <orig>, "lines": <n>}`) per part, and `budget` (`tool`, `context_tokens`, `share_pct`, `tokens`) at the top.

The journal line of an agent run gets `prompt`: `{"bytes", "tokens", "budget", "context_tokens", "cut": [<kind>, ...]}`. Older lines lack it, and `orch metrics` ignores it.

Rejected:
- A separate journal line type. The size belongs to the run, and readers already key by run.

### Decision 10: No Feature registration

The budget is always on, with defaults, and no key turns a function on. So no Feature is registered (the openspec config rule only applies to opt-in settings).

## Invariants

- **No push, tag or branch move** is added. Merges still go only through `merge_into`.
- **Hooks never stop the loop:** no hook event is added.
- **Untrusted text:** cut text stays inside its own section, under its orch-written heading. The marker and the fence that closes a cut are orch-formatted, and no cut text becomes a command, path or argument. The flaky summary writes parsed ticket values back into notes only.
- **No `shell=True`:** `{prompt}` stays one argv element. `bd update --notes` takes the text as one argument.
- **Prompt contract:** the role prompt is never cut, so its first line, by which the fake agent recognises the role, is unchanged. The spec headings `## Spec Kit input`, `## OpenSpec input` and `## Changes since the last plan` stay, because a cut keeps the heading line.
- **Backwards compatibility:** all keys are optional. The result file is unchanged. A journal field is added and none is removed.

## Risks / Trade-offs

- **R-205: a cut hides text the agent needs, or changes how it reads the boundary between untrusted text and orch's headings.**
  - Mitigations: the marker names what was cut and where the full text is; the newest end is kept; fences are balanced; the defaults cut none of the 1 639 measured prompts; findings are cut last; the core is never cut.
  - Residual: an agent may miss an older note it would have needed. It can fetch the note with `bd show`.
- **Estimate error.** bytes/4 overestimates tokens for English prose and underestimates them for some non-Latin scripts. The share keeps most of the window free, so the error cannot overflow a window.
- **Lost update in the flaky summary.** Two gates that flake at the same time can read the same notes, and one count is lost. Accepted: the summary is a hint for people, not a gate input.
- **Dropped text in the flaky notes.** Text of neither form, written by people into this ticket's notes, is dropped at the next flake. The new `FLAKY_DESC` says to use comments.

## Migration Plan

- No configuration change is needed. With no new key set, every tool's budget is 12 800 tokens, which holds every measured prompt.
- The first flake after the upgrade rewrites `beads-orch-24n4`'s notes into the summary. That leaves the 24n4 notes at about 5 KB.
- Rollback: an older orch ignores the new keys only if they are absent. Remove them before downgrading. The summary notes stay readable as text.

## Open Questions

None. The user's goal list (2026-11-01, notes of `beads-orch-sk7v`) fixes the scope, and the defaults come from the measurements.
