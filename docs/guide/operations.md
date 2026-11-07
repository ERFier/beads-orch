# Operating orch

How to steer a running dispatcher and what to do when it stops.

- **Expedite.** `orch expedite <ticket>` or `--change <name>` runs a ticket tree or an OpenSpec change first, and it also orders the merge queue (expedited units merge first within a target); `orch unexpedite` removes the mark. New work starts only while the tickets in review or merge plus the running new work are below `wip_limit`. See [Use](../../README.md#use) and [ADR-0021](../adr/0021-dispatch-order-wip-limit-and-expedite.md). The mechanism is in [Dispatch order](how/dispatch-order.md).
- **Pauses.** A provider that hits a usage limit pauses by itself; `orch pause <provider>` and `orch pause --all` pause by hand, `orch unpause` ends a pause. To finish started work and start nothing new, use `orch drain` and `orch undrain` ([Drain](how/drain.md)). See [Provider pauses](../architecture.md#provider-pauses) and [ADR-0030](../adr/0030-short-commands-and-manual-pause.md). The mechanism is in [Pauses](how/pauses.md).
- **Office hours.** A machine-local `machine.toml` gives your own work more of the machine during set hours. See [Office hours](../../README.md#office-hours), [Office hours](../extending.md#office-hours-machine-local-machinetoml-adr-0045) and [ADR-0045](../adr/0045-office-hours.md).
- **What is running.** `orch status` shows running jobs and waiting starts, and `orch queue` the dispatch order. See [Runtime progress and the dispatch queue](../extending.md#runtime-progress-and-the-dispatch-queue-adr-0057) and [ADR-0057](../adr/0057-runtime-visibility.md).
- **Recovery.** Ctrl+C is two-step, and the next run recovers an interrupted ticket after a crash. See [Dispatcher lifecycle](../architecture.md#dispatcher-lifecycle), [Crash recovery](../architecture.md#crash-recovery) and [Possibly-orphaned tickets](../architecture.md#possibly-orphaned-tickets).
- **Releases.** The release pipeline (`[repos.<db>.release]`) makes the version, the release commit, the merge into the release branch and a new annotated tag. `orch release start` asks for a run at any time, `orch release after <id>` flags a ticket so a release starts after it merges (`--off` removes the flag), and `orch release` shows, pauses, resumes and skips; no `orch.toml` edit is needed. orch never pushes; you do. See [Release pipeline](../extending.md#release-pipeline-reposdbrelease), [The release](../extending.md#the-release) and [ADR-0103](../adr/0103-release-pipeline.md). The mechanism is in [Change pipeline](how/change-pipeline.md).

## Context windows and the prompt budget

Every agent run starts with a prompt: the role's instructions, the ticket, and the context orch adds (ticket notes, answers, findings, history, spec text and so on). A model reads only so much at once, so orch keeps the start prompt inside a budget that follows the window of the tool that runs the agent. The budget is always on. Most of the time you only set the window, once per tool.

### The window: `context_tokens`

`[tools.<name>] context_tokens` is the context window of the model that tool runs, in tokens (8 000 to 10 000 000). It is the window, not the size of the answer. The default is 128 000. That is a conservative value on purpose: many locally hosted models have 128k or less, and a budget that is too large for the model fails or overfills it. Set the real window for each tool after you install:

- a frontier model with a 1M window: `context_tokens = 1000000`;
- a local model: the window you run it with. For Ollama that is the `num_ctx` you set, not the largest context the model could take.

### The start budget: `prompt_share_pct`

The start budget of a run is `context_tokens` times `general.prompt_share_pct` (default 10 %) of the tool that run uses. orch estimates tokens as a quarter of the UTF-8 bytes of the text, rounded up, so one token is about four bytes. Worked examples at the default share:

| Tool window (`context_tokens`) | Start budget (tokens) | About this many bytes |
|---|---|---|
| 1 000 000 (frontier model) | 100 000 | 400 000 |
| 500 000 | 50 000 | 200 000 |
| 272 000 | 27 200 | 108 800 |
| 128 000 (the default) | 12 800 | 51 200 |
| 32 000 (local model) | 3 200 | 12 800 |

The estimate is approximate, but it is the same for the same inputs, so a run with the same ticket and configuration gets the same prompt.

### What is cut, in what order, and what never is

The budget works in three steps:

1. **Caps per part.** Each part that can grow has a cap in tokens. The defaults are ticket notes 1 500, answers 3 000, findings 2 500, history 1 000, change tickets 1 500, role notes 2 000, spec 4 000, decisions 3 000 and memory 1 500. A part over its cap is cut by whole lines. Per repo you can change them with `[repos.<db>.prompt_caps]`, each from 100 to 100 000.
2. **The total.** If the capped prompt is still over the budget, orch cuts further, one part at a time, in this order: memory, change tickets, history, role notes, decisions, ticket notes, spec, answers, and findings last, because the agent must address findings.
3. **Never cut.** The role prompt, the ticket title and description, the gate command, the references to an earlier attempt, and the markers orch writes.

A cut part keeps its heading and gets one marker line under it, for example `[cut by orch: ticket-notes ... full text: bd show <id>]`. The agent sees what was left out and where the full text is. Nothing is cut silently.

### When the core does not fit

If the core alone (the parts that are never cut) is over the budget, orch does not start the run. The ticket goes to **needs-human** with the reason `ticket context <N> KiB over the budget <M> KiB of tool <T>; split or compact the ticket` ([REQ-528](../../openspec/specs/prompt-budget/spec.md)). This is not a tool failure: no attempt is counted and no provider is paused. When a role has several tools, orch first picks among those whose budget holds the core. Only when no tool of the role fits does the ticket stop.

The fix is usually to split the ticket or shorten its description. Raise `context_tokens` or `prompt_share_pct` only when the tool's real window is larger than what you configured.

### The argv ceiling

A tool whose command passes the prompt as one argument (`{prompt}` in its command) is limited by the operating system: on Linux one argument may hold about 128 KiB. At the default budget (51 200 bytes) a prompt is far below that. A large window raises the budget, but the default caps still bound the cuttable parts to about 80 000 bytes together, so only a core above about 50 000 bytes (a very large ticket description) can reach the limit. Such a tool's budget is therefore capped at 120 000 bytes (ADR-0107, REQ-657), and a core above it gets the needs-human reason above, with `M` taken from the clamped budget, instead of failing at the argument limit. The fix is the same: split the ticket.

### How to check it

- `orch prompts show --ticket <id> --tool <tool>` prints each part with its size and any cut, and ends with the budget line `start prompt ~<tokens> tok of budget <budget> (tool <T>: context_tokens <C>, share <P>%)`. `--json` gives the sizes, cuts and budget as data. Use it before a run to see what the agent would get.
- `orch config show` prints the effective `context_tokens` and `prompt_share_pct` with where each value comes from.
- The run journal records each agent run's `prompt`: bytes, tokens, budget, `context_tokens` and the kinds that were cut. Older journal lines have no such field. See [Run journal](how/run-journal.md).

### Trade-offs: richer context or cost

A bigger budget gives agents more of the ticket's history, so they ask fewer questions and make better first attempts. The price is more input tokens on every run, more cost and slower runs. Keep the default 10 % for most work. Raise `prompt_share_pct` when the journal shows cut kinds on tickets that needed that history, and the tool's real window is clearly larger than its budget. Do not raise it for a small or local model, and do not raise it above what the window really is: a budget larger than the window makes the request fail. Raising the share does not raise the caps: a part still stops at its cap, so to keep more of one part, raise its entry in `prompt_caps`. The share can go up to 50 %.
