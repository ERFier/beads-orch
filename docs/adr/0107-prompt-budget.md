# ADR-0107: A start-prompt budget per run, derived from the tool's context window, with deterministic cuts and a refusal before the start

Status: Accepted · Date: 2026-11-03 · Candidate `beads-orch-sk7v` · Spec `openspec/changes/prompt-budget` · Builds on [ADR-0063](0063-prompt-show.md) (`orch prompts show` builds the same parts as a run), [ADR-0022](0022-run-journal-and-usage.md) (the run journal), [ADR-0016](0016-tool-lists-and-codex.md) (tool lists), [ADR-0088](0088-model-tiers.md) (model tiers; REQ-456 "No higher tier for work roles" stays), [ADR-0015](0015-agent-strategies-and-failure-classes.md) (failure classes), [ADR-0086](0086-layered-config.md) (key catalog and trust classes), [ADR-0025](0025-candidate-ranking.md) (the rank prompt keeps `RANK_PROMPT_MAX`) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Edited in place: beads-orch-stse: budget clamped to an argv-safe 120 000 bytes for argv strategies (new decision, voids Known limit).

## Context

A prompt is a list of `agents.Part(source, kind, text, placeholders)`, sent as the plain concatenation of the texts (REQ-332). `agents.render_parts` gives the kinds `role-prompt` and `role-notes`; `agents.ticket_context_parts` gives `ticket`, `gate-command`, `ticket-notes`, `answers`, `findings`, `history` (the last two entries), `change-tickets` (at most 20 rows), `decisions` and `memory`; `kinds.meta_prompt_parts` adds `spec` and `earlier-attempt`, and `kinds.work_prompt_parts` adds `earlier-attempt`. The review and answer prompts concatenate `render(...)` and `ticket_context(...)` strings and keep no parts. `kinds._select_tool` chooses the tool before the claim and before the prompt is built. `Strategy.command` puts the whole prompt into one argv element, and Linux caps one argv element at 128 KiB (`MAX_ARG_STRLEN`).

Observations (proposal "Why"):

- **One ticket part broke a run at the argv limit.** On 2026-11-01 at 19:40, `beads-orch-24n4` failed at once with "needs human - environment/tool failure in claude-sonnet". The log shows `TOOL ERROR [Errno 7] Argument list too long: '.../bin/claude'`. The ticket's notes held 230 510 bytes in 95 flaky-test entries (the supervisor's copy `24n4-notes-2026-11-01.txt`). orch's own sink `beads.flaky_note` appends one entry per flaky gate with an output tail of up to 2 000 bytes, so these notes only grow.
- **No prompt part has a size limit.** Nothing in `ticket_context_parts`, `render_parts` or `meta_prompt_parts` checks a size. Only the rank step trims its input, to `candidates.RANK_PROMPT_MAX` (120 000 bytes).
- **The goal is a low start context, not a larger channel.** The user decided on 2026-11-01 that orch must keep an agent's start context low by itself. A prompt near 128 KiB is the defect, so passing the prompt through stdin or a file is not the fix. At about 20:25 the same day the user added that small-tier models may have only about 128 000 tokens of context. A large start prompt can overflow that window or push out what the agent learns in its first steps, and every start token is paid again on every turn.
- **Measured start prompts are small.** Measured on 2026-11-03 from the first user message of 1 639 Claude Code transcripts named in this workspace's run journal (`runs.jsonl`):

  | kind | runs | median bytes | p90 | max |
  |---|---|---|---|---|
  | work | 1 039 | 22 238 | 27 598 | 49 062 |
  | review | 400 | 18 800 | 21 914 | 31 505 |
  | answer | 69 | 19 483 | 23 226 | 31 538 |
  | plan | 51 | 20 058 | 21 667 | 27 502 |
  | replan | 48 | 27 882 | 35 643 | 39 945 |
  | rank | 32 | 108 957 | 118 010 | 127 217 |

  Per section, over the same work, review, answer, plan and replan prompts (bytes, median / p90 / max):

  | section | median | p90 | max |
  |---|---|---|---|
  | ticket notes (105 prompts) | 506 | 903 | 3 865 |
  | answered questions | 2 410 | 4 378 | 9 039 |
  | findings | 1 439 | 3 439 | 7 269 |
  | earlier failed attempts | 339 | 1 889 | 3 120 |
  | open tickets of the change | 1 993 | 3 429 | 4 825 |
  | project decisions | 5 047 | 7 143 | 9 663 |

**No saving is claimed beyond the cut of oversized parts.** With the defaults of this ADR, no measured prompt is cut; only the 24n4 notes would have been. This ADR claims no saving of tokens or cost beyond that. The journal field `prompt` (Decision 9) measures it after the release (Workflow follow-up of `openspec/changes/prompt-budget/tasks.md`).

This ADR takes the candidate `beads-orch-sk7v`.

Goals:
- no agent run starts with a prompt over a budget derived from its tool's context window;
- a part that grows without bound is cut deterministically, with a marker the agent can act on;
- a ticket that cannot fit gets a clear reason before any run starts and is never classified as an environment or tool failure;
- operators can see and tune the budget: `orch prompts show` before a run, the journal after it.

Non-goals: a tokenizer or summarisation by a model; a new channel for the prompt (stdin, file); the rank prompt; moving work to a higher tier; compacting other notes sinks.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/prompt-budget`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/prompt-budget). The ADDED requirements have the reserved ids REQ-524..REQ-532, in spec order. The new capability is `prompt-budget`; the modified capabilities are `prompt-show` and `run-journal`, each with one ADDED requirement. No existing requirement changes its text.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-524 | Tools declare a context window and the workspace sets the start share | prompt-budget | ADDED |
| REQ-525 | orch estimates tokens and derives a run's budget deterministically | prompt-budget | ADDED |
| REQ-526 | Growing prompt parts have caps and are cut deterministically | prompt-budget | ADDED |
| REQ-527 | A cut part carries an orch-formatted marker | prompt-budget | ADDED |
| REQ-528 | Over the total budget orch cuts further or does not start | prompt-budget | ADDED |
| REQ-529 | Tool choice skips tools whose budget cannot hold the core | prompt-budget | ADDED |
| REQ-530 | orch keeps the flaky-test notes compact | prompt-budget | ADDED |
| REQ-531 | orch prompts show prints sizes, cuts and the budget | prompt-show | ADDED |
| REQ-532 | An agent run line records its start prompt size | run-journal | ADDED |

The new risk is R-205 (see "Consequences and risks"). The security-architecture ticket of this change indexes REQ-524..REQ-532 and writes R-205 into the risk register and the threat model.

## Decision

### Decision 1: The window belongs to the tool, the share to the workspace (REQ-524)

| Key | Type and range | Default | Class |
|---|---|---|---|
| `tools.*.context_tokens` (`[tools.<name>] context_tokens`) | integer, 8 000 to 10 000 000 | unset = 128 000 | `exec` (like the other tool keys) |
| `general.prompt_share_pct` (`[general] prompt_share_pct`) | integer, 1 to 50 | 10 | `policy` |

128 000 is the smallest window the user named for lower-tier models. Any other value (out of range, not an integer, a boolean) is a configuration error naming the key, and the tool for `context_tokens`: exit 2 at start, and a reload keeps the previous configuration.

Rejected:
- **A window per tier.** One tier holds tools of different providers with different windows, and model-tiers keeps tiers to `tier` and `capabilities`.
- **A share per role.** The budget's purpose is to leave the window to the work, which does not depend on the role. Per-part caps already tune the content per repo.
- **A fixed byte limit only.** It cannot follow a tool's window, and the user asked for a budget relative to the window.

### Decision 2: Tokens are estimated as bytes / 4 (REQ-525)

`estimate(text) = ceil(len(text.encode("utf-8")) / 4)`. The start budget of a run is `floor(context_tokens * prompt_share_pct / 100)` of the tool the run uses. Caps are in estimated tokens too, so a cap of `n` allows `4 n` bytes. The budget applies to the prompts of the kinds `work`, `plan`, `replan`, `review` and `answer`, which hold ticket context. The same inputs always give the same prompt.

Rejected:
- **A tokenizer library.** It would be a runtime dependency (ADR-0004), and every provider tokenizes differently.
- **Counting characters.** Non-ASCII text uses more tokens per character, and bytes are what the argv limit counts.

### Decision 3: Default caps from the measurements (REQ-526)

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

`[repos.<db>.prompt_caps]` (catalog keys `repos.*.prompt_caps.<kind>`, class `policy`) accepts these nine keys, each an integer from 100 to 100 000 estimated tokens. An unknown key in the table is a configuration error naming the repo and the key. The default budget of 12 800 tokens (51 200 bytes) holds the largest measured work prompt (49 062 bytes), and every default cap lies above the largest measured part of its kind.

Rejected:
- **Caps as shares of the budget.** A fixed cap is easier to read in `orch prompts show`, and the total stage (Decision 5) already adapts to small budgets.
- **Lower defaults now.** Without data per run, a lower cap would cut prompts that worked. The journal field (Decision 9) gives the data for tuning, as a Workflow follow-up.

### Decision 4: Cut whole lines from the less relevant end and mark the cut (REQ-526, REQ-527)

`cut` works on the part's body: the text after the part's orch-written heading line, such as `## Ticket notes`. The heading and the leading blank line always stay.
- A kind that keeps its end drops whole lines from the start of the body. A kind that keeps its start drops whole lines from the end.
- One line longer than what is left is cut at a UTF-8 character boundary.
- The marker is one line, directly under the heading: `[cut by orch: <kind> <orig> bytes, kept the <newest|first> <kept> bytes, <n> lines left out; full text: <where>]`. `newest` is written for kinds whose "keeps" column says newest, `first` for the others.
- `where` is `bd show <id>` for `ticket-notes`, `bd memories` for `memory`, and `not available to this run` for the parts from orch's state and the configuration.
- If the kept body has an odd number of lines starting with three backticks, orch closes the cut fence: it adds a fence line at the cut side, so a cut never leaves later sections inside a fence or untrusted text outside one.
- The same inputs always give the same output. The marker and the added fence line count toward the cap.

Rejected:
- **Cutting characters at an arbitrary point.** It splits entries and is harder for the agent to follow.
- **Keeping the oldest notes.** In orch's sinks and in human notes, the newest entry is the relevant one.
- **Moving the marker to the end of the prompt.** The marker must stay in its section, so it is clear which text was cut.

### Decision 5: Total stage, then the core check (REQ-528)

`fit` first applies the caps. If the total is still over the budget, it cuts further, one kind at a time, in this fixed order: `memory`, `change-tickets`, `history`, `role-notes`, `decisions`, `ticket-notes`, `spec`, `answers`, `findings`. Each kind is cut to what still fits, down to its heading and marker alone. Findings come last because the agent must address them.

The core is the parts that are never cut: `role-prompt`, `ticket` (title and description), `gate-command` and `earlier-attempt`, plus every marker. If the core does not fit, `fit` reports the core size instead of a prompt, and the run does not start: the ticket gets needs-human with the reason `ticket context <N> KiB over the budget <M> KiB of tool <T>; split or compact the ticket`. That is not an environment or tool failure, counts no attempt and pauses no provider.

Rejected:
- **Cutting the ticket description.** It is the task itself, and the user asked that a ticket too big for any budget goes to a human.
- **Cutting the role prompt.** It carries the rules and the first line by which the fake agent recognises the role.
- **Refusing as soon as the capped total is over the budget.** A ticket would then stop for parts that can safely be shortened.

### Decision 6: The budget takes part in the tool choice (REQ-529)

Before the claim, orch builds the ticket's parts with the run-time placeholders literal, as `orch prompts show` does, and computes the core size. `_select_tool` treats a tool whose budget is below the core size as unavailable for this ticket. This is the same rule as a paused provider, but it applies to this ticket only. So:
- the tool-selection order and "stay with the ticket's last tool" apply among the fitting tools;
- a tier role uses its derived list, and model-tiers' rule that work roles never move to a higher tier (REQ-456) stays;
- a review keeps its floor and family rules among the fitting tools.

If no tool of the role's list fits, or every fitting tool is paused, the outcomes differ:
- **No tool fits:** the ticket gets needs-human with the reason of Decision 5. `T` is the role's tool with the largest budget. No attempt is counted, and no provider is paused.
- **Fitting tools exist but all are paused:** the ticket waits as for any paused list.

After the prompt is built with the real paths, `fit` runs once more. If the core still does not fit, the same needs-human applies. The literal and real paths differ only by a few hundred bytes.

Rejected:
- **Moving a work ticket to a higher tier.** That contradicts model-tiers REQ-456, and needs-human with the reason is what the candidate asks for when nothing fits.
- **Choosing the tool after building the prompt.** The prompt depends on the chosen tool's budget, and tool-selection's session reuse needs the choice first.

### Decision 7: The review and answer prompts use the same parts (REQ-525)

The review and answer prompts are built as part lists (`kinds.review_prompt_parts`, `kinds.answer_prompt_parts`) and sent as their concatenation. Their text without cuts is byte for byte the text sent before this change. They pass through `fit` like `work`, `plan` and `replan`. The rank prompt and the prompts without ticket context are not changed.

Rejected: **a separate size check for these two kinds.** Two mechanisms would diverge, and `orch prompts show` could not show them later.

### Decision 8: orch's flaky-test notes become a summary (REQ-530)

`beads.flaky_note(db, tid, cmd, tail, tests)` reads the notes of `Flaky tests in the <db> gate` (`orch-key` `flaky:<db>`), parses two forms with strict patterns, and writes the result with `bd update <id> --notes <text>`, the text as one argument behind the fixed flag:
- its own summary lines, `- <test>: <n>x, first <date> <ticket>, last <date> <ticket>`;
- the legacy raw entries, a date line `<YYYY-MM-DD> <ticket> <cmd>`, optionally after a line of test ids.

The rewritten notes hold:
- the line `orch flaky summary (rewritten on every flake)`;
- at most 50 test lines, ordered by last date, newest first, with `… and <n> more tests` when longer;
- `Newest output (<date> <ticket>):` and that flake's tail, cut to 2 000 bytes, in a fence.

A flake without test ids counts under the gate command, cut to 120 characters. Text of neither form is dropped. The notes of this ticket are orch's sink by its description (`FLAKY_DESC`, updated to say that orch rewrites them and that people comment instead). It no longer appends raw entries. Parsed values are only written back into the notes and never used as commands or paths.

Rejected:
- **Keeping counts in `state.json`.** That adds a state field for data the notes already show, and the notes are where people look.
- **Appending shorter raw entries.** The notes would still grow without bound.
- **Appending to the comments instead.** Comments also grow without bound and are not cut in the prompt.

### Decision 9: Show and record the size (REQ-531, REQ-532)

`orch prompts show` prints, per part header, `<bytes> B, ~<tokens> tok` and, for a cut part, `cut from <orig> B`. Its last line is `start prompt ~<tokens> tok of budget <budget> (tool <T>: context_tokens <C>, share <P>%)`. The new option `--tool T` picks the tool, which must be one of the role's tools (otherwise exit 2). Without it, prompts show uses the ticket's last tool when that tool is one of the role's tools, otherwise the first tool of the role's list or derived list; it never checks whether a provider is paused. `--json` adds `bytes`, `tokens` and `cut` (`null` or `{"bytes": <orig>, "lines": <n>}`) per part, and `budget` (`tool`, `context_tokens`, `share_pct`, `tokens`) at the top.

The journal line of an agent run of the five kinds gets `prompt`: `{"bytes", "tokens", "budget", "context_tokens", "cut": [<kind>, ...]}`, `cut` sorted and empty when nothing was cut. Older lines lack it, readers accept that, and `orch metrics` ignores it.

Rejected: **a separate journal line type.** The size belongs to the run, and readers already key by run.

### Decision 10: No Feature registration

The budget is always on, with defaults, and no key turns a function on. So no Feature is registered (the openspec config rule only applies to opt-in settings).

### `{prompt}` stays in argv

With the defaults, the budget keeps every prompt far below the argv limit: a tool without `context_tokens` gets 51 200 bytes. No strategy changes how it passes the prompt.

Known limit: the budget follows the declared window, so a tool with a large window (for example `context_tokens = 1 000 000` at the default share, a budget of 400 000 bytes) no longer bounds the prompt below 128 KiB by itself. The default caps still bound the cuttable parts to at most 80 000 bytes together, so only a core (role prompt, ticket description, gate command, earlier-attempt refs) of more than about 50 000 bytes can reach the limit. Such a run fails at the argv limit as before this change. The original change adds no argv cap.

Decision (`beads-orch-stse`): the budget of a run is also clamped to an argv-safe byte ceiling for every strategy that passes `{prompt}` as one argv element: `budget bytes = min(floor(context_tokens * prompt_share_pct / 100) * 4, 120 000)`, that is 30 000 estimated tokens at most. The ceiling is a constant below `MAX_ARG_STRLEN` (131 072 bytes) that leaves room for the other arguments, and it is not configurable. A core above the clamped budget then gets the REQ-528 needs-human reason (Decision 5) instead of failing at the argv limit as an environment/tool failure, and the tool choice (Decision 6) skips such a tool for that ticket. The reason's `M` is computed from the clamped budget, so `N > M` still holds. `orch prompts show` and the journal field `prompt` report the clamped budget. A strategy that does not use argv for the prompt is not clamped. The clamp lowers no budget below the default 12 800 tokens (51 200 bytes), so the defaults and the 1 639 measured prompts are unaffected. The clamp is built (REQ-657, `beads-orch-8ar5f`), so the known limit above no longer applies.

## Invariants

- **No push, tag or branch move** is added. Merges still go only through `merge_into`.
- **Hooks never stop the loop:** no hook event is added.
- **Untrusted text:** cut text stays inside its own section, under its orch-written heading. The marker and the fence that closes a cut are orch-formatted, and no cut text becomes a command, path or argument. The flaky summary writes parsed ticket values back into notes only.
- **No `shell=True`:** `{prompt}` stays one argv element. `bd update --notes` takes the text as one argument.
- **Prompt contract:** the role prompt is never cut, so its first line, by which the fake agent recognises the role, is unchanged. The spec headings `## Spec Kit input`, `## OpenSpec input` and `## Changes since the last plan` stay, because a cut keeps the heading line.
- **Backwards compatibility:** all keys are optional. The result file is unchanged. A journal field is added and none is removed.
- **No runtime dependency** (ADR-0004): `budget.py` is standard library only.

## Consequences and risks

- **New (contract changes):**
  - `orch.toml`: `[tools.<name>] context_tokens` (class `exec`, 8 000..10 000 000, default 128 000), `[general] prompt_share_pct` (class `policy`, 1..50, default 10), `[repos.<db>.prompt_caps] <kind>` (class `policy`, 100..100 000, nine kinds, defaults of Decision 3);
  - the option `orch prompts show --tool`, and the `--json` fields `bytes`, `tokens` and `cut` per part and `budget`;
  - the journal field `prompt` of agent run lines;
  - the needs-human reason `ticket context <N> KiB over the budget <M> KiB of tool <T>; split or compact the ticket`;
  - the summary form of the flaky-test ticket's notes.

  No new state field, hook event, Beads label, result-file field, CLI command, Feature or dependency. Fragments (docs ticket): `added` for the keys, the option and the journal field; `changed` for the cuts, the refusal and the flaky summary.
- **Not breaking.** Every new key is optional and has a default, and the defaults cut none of the 1 639 measured prompts. A ticket whose core exceeds every budget of its role now stops before the start as needs-human with a reason. Before this change it was sent anyway, or failed at the argv limit as an environment/tool failure.
- **R-205: a cut hides text the agent needs, or changes how it reads the boundary between untrusted text and orch's headings.** Mitigations: the marker names what was cut and where the full text is; the newest end is kept; fences are balanced; the defaults cut none of the measured prompts; findings are cut last; the core is never cut. Residual: an agent may miss an older note it would have needed; it can fetch it with `bd show`. The security-architecture ticket writes the risk entry.
- **Estimate error.** bytes/4 overestimates tokens for English prose and underestimates them for some non-Latin scripts. The share keeps most of the window free, so the error cannot overflow a window.
- **Lost update in the flaky summary.** Two gates that flake at the same time can read the same notes, and one count is lost. Accepted: the summary is a hint for people, not a gate input.
- **Dropped text in the flaky notes.** Text of neither form, written by people into this ticket's notes, is dropped at the next flake. The new `FLAKY_DESC` says to use comments.
- **One more prompt build before the claim** (Decision 6). It reads the same ticket data the run reads anyway; no extra `bd` call per tool.
- **Out of scope, as follow-up candidates:** the rank prompt under the budget (measured median 108 957 bytes); setting `context_tokens` on this repo's tools.

## Migration

Affected workspaces: none must act.

1. Release the change. No configuration change is needed: with no new key set, every tool's budget is 12 800 tokens, which holds every measured prompt.
2. Optionally set `context_tokens` per tool from the model's documented window, and check with `orch config show` and `orch prompts show --ticket <id> --tool <tool>`. For this repo that is the Workflow follow-up.
3. The first flake after the upgrade rewrites the flaky ticket's notes into the summary; for this repo that leaves the `beads-orch-24n4` notes at about 5 KB.

Rollback: an older orch ignores the new keys only if they are absent, so remove `context_tokens`, `prompt_share_pct` and `[repos.<db>.prompt_caps]` before downgrading. The summary notes stay readable as text, and an older orch appends raw entries after them again.

## Implementation guidance

The tasks of `openspec/changes/prompt-budget/tasks.md` cut the work. One new module, `budget.py`.

### Module `budget.py` and its place

`src/beads_orch/budget.py` imports only the standard library and `config` (for `C` in `budget_of` and `caps_of`); it never imports `agents`, `kinds`, `gitops`, `beads`, `journal` or `cli`. It is imported by `kinds` (fitting and the tool skip) and `cli` (`orch prompts show`). `agents` does not import it: `kinds` passes the journal field to `run_agent` as a plain dict. Direction: `config`/`util` ← `budget` ← `kinds`/`cli`. The docs ticket adds the row to the module table of `docs/architecture.md` and the sentence to "Dependency direction".

Because `budget` must not import `agents.Part`, it works on a structural type and returns new texts; `kinds` and `cli` rebuild the parts with `part._replace(text=...)`.

```python
TOKEN_BYTES = 4
DEFAULT_CONTEXT_TOKENS = 128_000
DEFAULT_SHARE_PCT = 10
CONTEXT_RANGE = (8_000, 10_000_000)
SHARE_RANGE = (1, 50)
CAP_RANGE = (100, 100_000)
DEFAULT_CAPS: dict[str, int]          # the nine kinds of Decision 3
KEEP_END: frozenset[str]              # {"ticket-notes", "answers", "history"}; all others keep their start
NEWEST: frozenset[str]                # kinds whose marker says "newest": ticket-notes, answers, findings, history
CUT_ORDER: tuple[str, ...]            # Decision 5
CORE_KINDS: frozenset[str]            # {"role-prompt", "ticket", "gate-command", "earlier-attempt"}
NOT_AVAILABLE = "not available to this run"

class PartLike(Protocol):
    @property
    def kind(self) -> str: ...
    @property
    def text(self) -> str: ...

@dataclass(frozen=True)
class Budget:
    tool: str
    context_tokens: int
    share_pct: int
    tokens: int                       # floor(context_tokens * share_pct / 100)

@dataclass(frozen=True)
class Cut:
    kind: str
    orig_bytes: int
    kept_bytes: int
    lines: int                        # lines left out

@dataclass(frozen=True)
class Fitted:
    texts: tuple[str, ...]            # same order and length as the input parts
    cuts: tuple[Cut | None, ...]
    bytes: int
    tokens: int
    budget: Budget
    def journal(self) -> dict[str, object]: ...   # the REQ-532 object

@dataclass(frozen=True)
class TooLarge:
    core_bytes: int
    core_tokens: int
    budget: Budget
    def reason(self) -> str: ...      # "ticket context <N> KiB over the budget <M> KiB of tool <T>; split or compact the ticket"

def estimate(text: str) -> int
def budget_of(tool: str) -> Budget
def caps_of(db: str) -> dict[str, int]            # DEFAULT_CAPS overlaid with C's repo table
def where_of(kind: str, tid: str) -> str          # "bd show <tid>", "bd memories" or NOT_AVAILABLE
def cut(kind: str, text: str, cap_tokens: int, where: str) -> tuple[str, Cut | None]
def core_size(parts: Sequence[PartLike], tid: str) -> int   # bytes
def fit(parts: Sequence[PartLike], budget: Budget, caps: Mapping[str, int], tid: str) -> Fitted | TooLarge
```

Rules for the implementer:
- `N` in the reason is `ceil(core_bytes / 1024)` and `M` is `floor(budget.tokens * TOKEN_BYTES / 1024)`, so `N > M` always.
- `core_size` counts the core parts plus, for every non-empty cuttable part, its heading line, the blank line and its marker when cut to nothing (the largest marker the part can get), so the pre-claim check of Decision 6 never admits a ticket that `fit` then refuses for marker size.
- A part whose first line is not an orch heading (it does not start with `#`) is cut as if its heading were empty: the marker becomes its first line.
- A part of a kind not in `DEFAULT_CAPS` and not in `CORE_KINDS` passes unchanged and counts toward the total (the rank prompt never reaches `fit`).
- `cut` runs in time linear in the text length (the growth check of task 2.2).
- Over-budget detection compares estimated tokens of the whole concatenation, not the sum of per-part ceilings, so `Fitted.tokens == estimate("".join(texts))`.

### Changes by area

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; `docs/security/security-requirements.md`, `risk-register.md`, `threat-model.md` (R-205, section `## prompt budget (ADR-0107)`) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Configuration | `confkeys.py`: `tools.*.context_tokens` (`exec`), `general.prompt_share_pct` (`policy`), `repos.*.prompt_caps.<kind>` for the nine kinds (`policy`), defaults from `budget` constants written as literals if `confkeys` may not import `budget`, pinned by an equality test; `config.py`: range checks naming the tool/repo and the key, unknown cap kind refused, `Config.prompt_caps: dict[str, dict[str, int]]` by repo | 1, 3 | `tests/unit/test_prompt_budget_config.py` (new, `test_req524_…`, `test_req526_…`), `tests/unit/test_req_layered_catalog.py`, `tests/unit/test_config_tiers.py` |
| Estimate, cut, fit | `budget.py` (new) as above | 2, 4, 5 | `tests/unit/test_prompt_budget.py` (new, `test_req525_…`, `test_req526_…`, `test_req527_…`, `test_req528_…`, growth check) |
| Fitted prompts and refusal | `kinds.work_prompt_parts(…, tool: str)` and `kinds.meta_prompt_parts(…, tool: str)` return the fitted parts or `budget.TooLarge`; new `kinds.review_prompt_parts` and `kinds.answer_prompt_parts` (unfitted text byte for byte today's); each `_process_*` sends the fitted concatenation or calls `gitops.needs_human(db, tid, too_large.reason())` without starting the agent and without counting an attempt; `agents.py` part kinds and order unchanged | 5, 7 | `tests/unit/test_prompt_parts.py`, `tests/unit/test_review_prompt.py`, `tests/integration/test_decisions_prompt.py` |
| Tool skip | `kinds._select_tool(s, db, tid, role, rc, *, avoid_family=None, floor=None, core_bytes: int \| None = None)`; tools with `budget_of(t).tokens * 4 < core_bytes` are skipped before `pick_tool`'s availability rules; returns the `TooLarge` of the largest-budget tool when none fits, `None` (wait) when only paused tools fit; the switch log line names `budget` | 6 | `tests/unit/test_tool_selection.py` (`test_req529_…`), `tests/integration/test_tiers.py` |
| Flaky summary | `beads.flaky_note` (same signature): parse summary and legacy forms, write `bd update <id> --notes <text>`; `FLAKY_DESC` updated | 8 | `tests/unit/test_flaky_summary.py` (new, `test_req530_…`), `tests/integration/test_req_gate_flaky.py` |
| Show | `cli.py` `orch prompts show --tool`, header sizes, last budget line, JSON `bytes`/`tokens`/`cut`/`budget`; a tool not of the role exits 2 | 9 | `tests/unit/test_prompt_show.py`, `tests/unit/test_prompt_show_security.py`, `tests/integration/test_prompt_show_cli.py` (`test_req531_…`) |
| Journal | `agents.run_agent(…, prompt_meta: dict[str, object] \| None = None)` passed to `agents._journal_run`, written as `prompt`; `orch metrics` unchanged | 9 | `tests/unit/test_req_run_journal_agents.py` (`test_req532_…`), `tests/integration/test_req_metrics.py` |
| Flow | a tool at `context_tokens = 8000` and a work ticket whose description alone exceeds its budget: needs-human with the reason, no fake-agent call, attempt count 0 | 5, 6 | `tests/e2e/test_prompt_budget.py` (new) |
| Docs | `docs/architecture.md` (agent contract: the prompt budget; module row and dependency direction of `budget`), `docs/extending.md` (part kinds and caps), regenerated `docs/reference/configuration.md` and `docs/reference/prompts.md`, the templates `orch.toml` and `orch-workspace.toml`, fragments `+prompt-budget.added.md` and `+prompt-budget.changed.md` | all | `tests/unit/test_docs_site.py`, `tests/unit/test_docs_reference.py`, `tests/integration/test_workspace_template.py` |

Error paths:
- a key out of range, of the wrong type, or an unknown cap kind: configuration error naming the key (and the tool or repo), exit 2 at start, the previous configuration kept on reload;
- the core over the budget of every tool of the role, before the claim or after the real build: needs-human with the reason, no agent start, no attempt, no provider pause, not an environment/tool failure;
- only paused tools fit: the ticket waits, as for any paused list;
- `orch prompts show --tool T` with `T` not of the role: exit 2 naming the tool and the role;
- `flaky_note` cannot read the notes (`bd show` fails): it logs and writes nothing, as today a failed append; a failed `bd update --notes` is logged and never stops the gate.

Tickets touching `kinds._select_tool`, the `_process_*` refusals, `beads.flaky_note` (a `bd` subprocess that writes parsed ticket text), `cut` and its fence balancing (untrusted text boundaries) and `orch prompts show` are `security-sensitive`.
