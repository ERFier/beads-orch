# Design

## Context

See proposal.md (Why). This change is built on `agent-strategies` (part 1) without a release in between. After part 1:

- **`strategies.py`** has `Strategy`, the `generic` and `claude-code` strategies and the registry `hooks.STRATEGIES`.
- **`config.tool_strategy(tool)` and `config.tool_provider(tool)`** resolve a tool's strategy and provider.
- **`agents.run_agent(db, tool, …)`** runs one tool, with the free continuation and repair run inside, and returns `meta["provider"]`, `meta["session"]` and the class.
- **`kinds.handle_unavailable`** pauses a provider; `s["paused"]` holds the pauses.
- **`loop.next_ticket(paused=…)`** skips tickets whose role's single tool is paused.
- **`st["session"] = {"tool", "id"}`** records the last run's tool and session per ticket.
- **Roles still name one tool:**
  - `kinds.py` passes `rc["tool"]` to `run_agent` and to `gitops.commit_body`;
  - `preflight.check` collects `role_cfg["tool"]`.
- **Codex:**
  - `codex-cli 0.162.1` is installed in the devcontainer;
  - `codex exec` has `--dangerously-bypass-approvals-and-sandbox`, `--add-dir`, `--json`, and `codex exec resume [SESSION_ID] [PROMPT]`;
  - it has no option to choose the session id at start.

**Archive order:** this change's deltas for `agent-strategies` and `agent-failure-handling` modify capabilities that part 1 creates. Part 1 must be archived first. The plan ticket of this change depends on part 1's epic, which closes only after its archive.

## Goals / Non-Goals

**Goals:**
- Work continues on another provider when the preferred one is paused, without attempts.
- `codex` works out of the box on Linux with the trust level the user chose.

**Non-Goals:**
- Choosing a tool by cost, speed or family. The list order is the only preference.
- Codex session resume and codex message patterns, until observed.

## Decisions

### 1. One resolver for the tool of a run

- **New:** `config.role_tools(rc) -> list[str]`, returning `rc["tools"]` or `[rc["tool"]]`.
- **New:** `kinds.pick_tool(s, db, tid, rc) -> str | None`:
  1. If `st["session"]["tool"]` is in the role's list and its provider is not paused, return it.
  2. Otherwise return the first listed tool whose provider is not paused.
  3. Otherwise return `None`.
- **Callers:** every processor calls `pick_tool` instead of reading `rc["tool"]`. When the chosen tool differs from `st["session"]["tool"]`, it logs `switching <old> → <new>` and calls `run_agent` without resume.
  - Part 1's free continuation lives inside one `run_agent` call, so it always resumes the same tool.
  - A switch can only happen between calls, after a `quota` or `network` result that counted no attempt.
- **`next_ticket(paused=…)`** uses the same rule without state: a ticket is skippable when `pick_tool` would return `None`. The function is shared so the loop and the processors cannot disagree.

Rejected: *Trying the next tool inside the same `run_agent` call after a quota result.* The pause has to be written to the state and logged first. The next loop pass picks the ticket again within `poll_s`, and the processor path stays the single place that writes pauses.

### 2. Commit trailer and status follow the run

- **Commit trailer:** `commit_body(tid, res, tool)` already takes the tool. The processors pass the tool that ran, from `meta["tool"]`, which `run_agent` now returns.
- **`orch status`** lists tools with strategy, provider, family and model, and marks paused providers.
- **The start log line** becomes `starting <tool> [<family>/<model>] (session <uuid>)`, leaving out the parts that are unset.

### 3. Validation

**`config.load` checks:**
- `tools` and `tool` are exclusive;
- `tools` is a non-empty list of defined tool names without duplicates;
- `family` and `model` are non-empty strings.

Errors raise `ConfigError`: exit 2 at start, kept config on reload.

**`preflight.check`** iterates `role_tools(rc)` for every role. It keeps its rule of checking each program once and labelling the first role that uses it.

### 4. The codex strategy

```python
@strategy("codex")
class Codex(Strategy):
    default_provider = "openai"
    default_family = "gpt"
    sessions = False
```

- **No message patterns.** The usage error is already `tool` through orch's generic rule.
- **Continuation and repair** are fresh runs with the `## Previous run` section (part 1, Decision 3).
- **`default_family`** is added to the base `Strategy` (`None`), and `claude-code` gets `"claude"`.
- **Default for codex commands:** `config.tool_strategy` maps the program base names `codex` and `codex.exe` to `codex`.

Rejected:
- *Resume with `codex exec resume --last`.* It picks the most recent session on the machine, which may be the human's interactive one.
- *Resume via the session id in codex's output.* `codex exec` prints `session id: <uuid>` in its header (seen in the spike of 2026-10-12), and `--json` emits it as an event. Reading it is possible later, but it is not done now: it means parsing agent output for an identifier that is then passed as an argument, which needs its own REQ-6 rule. That is worth it only once continuations are observed to matter for codex.

### 5. Template and trust model

- **The template's `[tools.codex]`** becomes `cmd = ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"]`, with a comment on the trust model.
  - The minimum codex-cli version is 0.160: the version that removed `--full-auto` and was used in the Windows spikes.
  - The version installed here, 0.162.1, has the flag.
- **ADR-0016** records the trust model, the user's decision of 2026-10-07: no codex OS sandbox, the same isolation as the Claude tools (worktree plus devcontainer). `docs/architecture.md`'s security model gets a line about it.

### 6. The Linux spike is a human task before the codex tasks

- **Why a human runs it:** it starts a real agent (AGENTS.md must-do 6), so it is a `human-task` ticket.
- **The user runs** the template command in a throwaway worktree in the devcontainer and records the results in the ticket's notes. A codex run needs:
  - the orch environment variables set;
  - a file edit;
  - `bd list`;
  - `orch-agent ask --help` on `PATH`.
- **Order:** the codex strategy and the template tasks depend on it. Tool lists do not.

## Risks / Trade-offs

- **[Switching tools mid-ticket loses the session's context]** → The new tool gets the ticket context, the findings and the history (`ticket_context`), and the worktree with all changes. That is the same information a retry after a failed attempt has today.
- **[Codex works differently from Claude Code in the same prompts]** → The prompts are CLI-neutral since `agent-hardening` (`$ORCH`, foreground tests). The Linux spike checks the basics. Review roles stay on Claude unless the operator lists codex for them.
- **[An operator lists tools of the same provider]** → Allowed but useless for pauses; `orch status` shows the providers, so it is visible.

## Migration Plan

1. Implemented after part 1 in the same development line; one release ships both.
2. Workspaces keep `tool = "x"`. To use alternatives, set `tools = [...]`.
3. Workspaces with the old template codex command replace it, as described in the `fixed` fragment.
4. This workspace: after the release, the user decides which roles get `tools = [..., "codex"]`. That is a manual `orch.toml` edit on a `chore/` branch, not part of the change's commits.

## Open Questions

None that change specs or tasks. Whether codex continuations need resume is decided from observed runs later.
