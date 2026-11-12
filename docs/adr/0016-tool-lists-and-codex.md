# ADR-0016: Tool lists per role, model family and model, and the codex strategy

Status: Accepted (Decision 4's "no message patterns" amended by ADR-0100) · Date: 2026-10-14 · Amends ADR-0015 Decision 4 (the loop's waiting rule for "a role's single tool") · Builds on ADR-0001 (extension points), ADR-0004 (stdlib only), ADR-0007 (agent confinement), ADR-0015 (strategies, providers, pauses)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0027](0027-role-catalog-and-cross-family-review.md) (D1, D4): reviews avoid implementer's family, may pick a tool outside the role list; [ADR-0088](0088-model-tiers.md) (D1, D4): tier floor in tool selection; family/model no longer only informational; [ADR-0100](0100-codex-out-of-credits-is-quota.md) (D4): codex out-of-credits literal classifies as quota.

## Context

After ADR-0015 every tool has a strategy and a provider, a `quota` or `network` run pauses its provider in `s["paused"]` without an attempt, and `st["session"] = {"tool", "id"}` records the last run's tool and session per ticket. A role still names exactly one tool:

- `kinds.py` passes `rc["tool"]` to `run_agent` in `process_work`, `process_review`, `process_answer` and `_process_meta` (plan, replan), and to `gitops.commit_body(tid, res, rc["tool"])` at both commit sites of `process_work`;
- `loop.next_ticket(paused, paused_until)` skips a ready ticket when `provider_of(rc["tool"])` is in `paused`, and logs `waiting for <provider> until <HH:MM>` once per provider and pause (`_WAITING: dict[str, str]`);
- `preflight.check` collects `role_cfg["tool"]` per role and checks each tool's `cmd[0]` once, labelled with the first role that uses it.

So when Anthropic's weekly limit is hit, every role waits for days, although `orch.toml` already defines a `codex` tool that could do the same work (`openspec/changes/agent-tool-lists/proposal.md`, "Why").

The codex tool itself is broken in both bundled templates, `src/beads_orch/templates/orch.toml` and `src/beads_orch/templates/orch-workspace.toml`: `[tools.codex]` uses `cmd = ["codex", "exec", "--full-auto", "{prompt}"]`, and codex-cli 0.160 removed `--full-auto`. Two runs of `7gh.5` failed within a second with `error: unexpected argument --full-auto` (`beads-orch-32o`), so every new workspace inherits a broken `impl-codex` role. This workspace's own `orch.toml` already uses `--dangerously-bypass-approvals-and-sandbox`, the user's decision of 2026-10-07.

Codex had only run on Windows. The Linux spike of 2026-10-12 (design Decision 6, a human task; codex-cli 0.162.1, model gpt-6.1-sol, a detached throwaway worktree in the devcontainer with `ORCH_DB`, `ORCH_TICKET`, `ORCH_AGENT_CONFIG` and `BEADS_DIR` set and `<data_dir>/bin` first on `PATH`) succeeded in all four steps: a README edit, `bd list --limit 3` against the real database, `orch-agent ask --help`, and `git status --short` showing ` M README.md`. The notes are on `beads-orch-32o`. `codex exec` has `--dangerously-bypass-approvals-and-sandbox`, `--add-dir`, `--json` and `codex exec resume [SESSION_ID] [PROMPT]`, but no option to choose the session id at start; it prints `session id: <uuid>` in its header.

Later candidates need to know which model family a tool uses: cross-model review (`beads-orch-afi`), the role catalogue for the planner (`beads-orch-0ys`) and usage reports by provider (`beads-orch-8m8`).

This ADR records Decisions 1–5 of `openspec/changes/agent-tool-lists/design.md` (delta specs `tool-selection`, `agent-strategies`, `agent-failure-handling`) with its Risks and Migration Plan. Decision 6 (the Linux spike) is done and is summarised above. The security requirements of the change are written by the epic's security-architect ticket; this ADR states the codex trust model (Decision 5).

## Decision

### 1. A role lists equivalent tools; one shared rule picks the tool of a run

**Role key.** `[roles.<name>] tools` is an ordered list of tool names, preferred tool first. It is exclusive with `tool`; `tool = "x"` means `tools = ["x"]`. `escalate_to` stays role-level: escalation moves to another tier, the list holds alternatives on the same tier. Validation is Decision 3.

```python
# config.py
def role_tools(rc: dict) -> list[str]:
    """rc["tools"] when set, else [rc["tool"]] when set, else [] (agentless kinds)."""
```

**The selection rule** (verbatim from design Decision 1):

1. If `st["session"]["tool"]` is in the role's list and its provider is not paused, return it.
2. Otherwise return the first listed tool whose provider is not paused.
3. Otherwise return `None`.

**Where it lives.** The rule is one stateless function in `kinds.py`; `pick_tool` is its stateful wrapper for the processors, and `loop.next_ticket` calls the stateless function directly. `loop` already imports `kinds`, and `kinds` imports `strategies` (allowed by the ADR-0015 dependency line), so no import direction changes.

```python
# kinds.py
def paused_providers(s: dict, now: datetime | None = None) -> frozenset[str]:
    """Providers with an active entry in s["paused"] (state.pause_entries(s, now or now_utc), e["active"])."""


def choose_tool(tools: list[str], paused: frozenset[str], last: str | None = None) -> str | None:
    """The selection rule over a paused set. A name not in C.tools counts as not paused
    (its provider is unknown; the run fails as it does today)."""


def pick_tool(s: dict, db: str, tid: str, rc: dict) -> str | None:
    """choose_tool(role_tools(rc), paused_providers(s), last) with last = the ticket's
    st["session"]["tool"] when it is a str; reads s["tickets"].get(key(db, tid)) and
    never creates a ticket entry."""
```

`choose_tool` returns `None` exactly when every listed tool's provider is in `paused` (with `last` set or not, because `last` is only returned when it is listed and not paused). `next_ticket` therefore decides "this ticket waits" with `choose_tool(role_tools(rc), paused) is None` and needs no ticket state, and a processor called on the same `s` cannot get `None` for a ticket the loop dispatched.

**Callers.** `process_work`, `process_review`, `_process_meta` and `process_answer` call `pick_tool` instead of reading `rc["tool"]` and pass the result to `run_agent`:

- `process_work` and `_process_meta` pass their own ticket id; `process_review` passes the review ticket id `rid` (its session is stored in the review ticket's state, as in ADR-0015); `process_answer` passes the answer ticket id (it calls no `note_run`, so it always gets the first available tool).
- **`None`** (only possible if the state changed between `next_ticket` and the processor): the processor sets the ticket `open`, logs `<tid>: no available tool for role <role>`, and returns. No attempt, no history entry, no `needs-human`.
- **A switch:** when `st["session"]["tool"]` is set and differs from the chosen tool, the processor logs `<tid>: switching <old> → <new>` before calling `run_agent`. The run is a fresh run (a new session; `run_agent` resumes only inside its own free rerun, ADR-0015 Decision 3), in the same worktree, and counts no attempt: the run that led to the switch was a `quota` or `network` run, which counted none.
- A switch can only happen **between** `run_agent` calls. The free continuation and repair of ADR-0015 Decision 3 stay inside one call and always use that call's tool.

**Recording the tool of every run.** `run_agent` already returns `meta["tool"]` (ADR-0015); this is now a contract: `meta["tool"]` is the tool the last actual run used. `kinds.note_run(st, meta)` stores `st["session"] = {"tool": meta["tool"], "id": meta.get("session")}` whenever `meta["tool"]` is set, so the `id` is `None` for strategies without sessions. Without that, a `generic` or `codex` run would leave no trace and step 1 of the rule could never keep a ticket on `codex`.

**Amendment to ADR-0015 Decision 4 (the loop).** A ready ticket of an agent kind waits only when `choose_tool(role_tools(rc), paused) is None`, i.e. when **every** listed tool's provider is paused; ADR-0015's rule "skips a ready ticket whose role's tool has `provider_of(tool)` in `paused`" is the special case of a one-element list. Roles of `AGENTLESS_KINDS` are never skipped, as before. The waiting log is kept once per provider set and pause:

- `_WAITING` becomes `dict[tuple[str, ...], tuple[str, ...]]`: key = the distinct providers of the role's listed tools in list order, value = their `paused_until` texts in the same order. A changed value logs again.
- Log line: `waiting for <p1> until <HH:MM>` for one provider (unchanged), and `waiting for <p1> until <HH:MM>, <p2> until <HH:MM>` for several, joined with `, ` in list order.
- `_expire_pauses` drops every `_WAITING` key that contains the expired provider.

### 2. The trailer, the start line and `orch status` name the tool that ran

- **Commit trailer.** Both `commit_all` calls in `process_work` use `commit_body(tid, res, meta["tool"])`, the tool of the run whose result is committed. `commit_body`'s signature is unchanged.
- **Start log line** (built in `agents.run_agent` for the first run and the rerun):
  - family and model set: `<tid> (<db>): starting <tool> [<family>/<model>] (session <uuid>)`
  - family only: `starting <tool> [<family>] (session <uuid>)`
  - model only: `starting <tool> [/<model>] (session <uuid>)`
  - neither: `starting <tool> (session <uuid>)`
  - The ` (session <uuid>)` part appears only for a `sessions` strategy, as in ADR-0015; e.g. a codex tool without `model` logs `starting codex [gpt]`.
- **`orch status`** prints a tools block after the per-database lines and before `Paused providers:`, one line per tool in `[tools]` order, columns separated by two spaces, an unset family or model shown as `-`, and `paused` appended when the provider has an active pause entry:

```
Tools:
  claude-opus  claude-code  anthropic  claude  opus  paused
  codex  codex  openai  gpt  -
```

### 3. Validation at load

**Roles** (new `_check_role_tools(roles, tools)` in `config.py`, called by `Config.load` after `_check_tool_keys`):

- both `tool` and `tools` set → `orch.toml: [roles.<name>] sets both tool and tools; use one`
- `tools` not a list, empty, or an element that is not a non-empty string → `orch.toml: [roles.<name>] tools must be a non-empty list of tool names, got <value!r>`
- an element not in `[tools]` → `orch.toml: [roles.<name>] tools names an undefined tool <t!r>`
- an element twice → `orch.toml: [roles.<name>] tools lists <t!r> twice`

The single key `tool` is not newly checked (an undefined `tool` behaves as today), so the change stays additive for existing configs.

**Tools:** `family` and `model`, when present, must be non-empty strings. `_check_tool_keys` checks them with `agent` and `provider` and its existing message: `orch.toml: [tools.<name>] family must be a non-empty string, got 3`.

Every error raises `ConfigError`: exit 2 at start; a reload logs `config reload failed` and keeps the previous configuration (both through `Config.load`, as today).

**Preflight.** `preflight.check` iterates `role_tools(role_cfg)` for every role in `cfg.roles` order and every tool in list order. It keeps its rules: each tool name is collected once (`tool_first_role`), each program `cmd[0]` is checked once, and the label is `tool:<tool>, role:<first role that lists it>`.

### 4. The `codex` strategy

```python
# strategies.py
class Strategy:
    ...
    default_family: str | None = None  # new; None: unset


class ClaudeCode(Strategy):
    ...
    default_family = "claude"


@hooks.strategy("codex")
class Codex(Strategy):
    name = "codex"
    default_provider = "openai"
    default_family = "gpt"
    sessions = False
```

- `Codex` inherits `env()` (empty), `command()` (fills `{prompt}`, ignores session and resume) and `classify()` (`None`): **no message patterns**. The only observed codex failure, the usage error, is already `tool` by orch's generic rule.
- **Continuation and repair** are fresh runs with the original prompt plus the `## Previous run` section (ADR-0015 Decision 3, `sessions = False` path).
- **Default strategy.** `config._strategy_name` maps a program base name `codex`, or `codex.exe` (case-insensitive `.exe`), to `codex`, by the same rule and splitting as `claude`/`claude.exe` → `claude-code`; everything else stays `generic`. The default provider follows from `default_provider`: `openai`.
- **Family resolution:** the tool's `family` key, else the strategy's `default_family`, else unset. `model` has no default.

```python
# config.py
def tool_family(tool: str, cfg: Config | None = None) -> str | None: ...  # the key only
def tool_model(tool: str, cfg: Config | None = None) -> str | None: ...


# strategies.py
def family_of(tool: str) -> str | None:
    """The tool's family key, else its strategy's default_family, else None."""
```

`family` and `model` are **informational**: they appear in the start line and in `orch status`, and no dispatch decision depends on them in this change.

### 5. The template codex command and the trust model

- **Both templates** (`templates/orch.toml` and `templates/orch-workspace.toml`) get `cmd = ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"]`, with a comment naming the minimum codex-cli version and the trust model. **Minimum codex-cli: 0.160**, the version that removed `--full-auto` and was used in the Windows spikes; 0.162.1 is the version installed in the devcontainer and passed the Linux spike.
- **Trust model** (the user's decision of 2026-10-07): codex runs without its own OS sandbox and without approval prompts. Its isolation is the same as that of the Claude tools: the ticket's git worktree, the scrubbed agent environment and the refusal guard (ADR-0007), and the deployment assumption that the dispatcher runs in a container or VM with only the workspace mounted (the devcontainer). A codex sandbox would block `bd`, `orch-agent` and writes outside the worktree that the prompts need, and it would give codex a different trust level from the other tools for no gain under that assumption.
- **Line planned for the security model in `docs/architecture.md`** (written by the implementation, not here): "**Codex tools (ADR-0016):** the template runs `codex exec --dangerously-bypass-approvals-and-sandbox`, so codex has no OS sandbox of its own and the same isolation as the Claude tools: the worktree, the scrubbed environment and the container or VM the dispatcher runs in."

## Rejected alternatives

- **Trying the next tool inside the same `run_agent` call after a `quota` result.** The pause has to be written to the state and logged first. The next loop pass picks the ticket again within `poll_s`, and the processor path (`handle_unavailable`) stays the single place that writes pauses (Decision 1).
- **`codex exec resume --last`.** It resumes the most recent session on the machine, which may be the human's interactive one (Decision 4).
- **Resume via the session id parsed from codex output** (`session id: <uuid>` in the header, or the `--json` event). It means parsing agent output for an identifier that is then passed as an argument, which needs its own REQ-6 rule; worth it only once continuations are observed to matter for codex (Decision 4).
- **Choosing a tool by cost, speed or family.** The list order is the only preference; `family` and `model` stay informational until a later change (`beads-orch-afi`, `beads-orch-0ys`) builds on them.

## Consequences and risks

- **Risk: a switch loses the session's context.** The new tool gets `ticket_context` (ticket, findings, history) and the worktree with all changes, the same information a retry after a failed attempt has today. The ticket then stays on the new tool while it is available (rule step 1), so it does not switch back and lose context a second time.
- **Risk: an operator lists tools of one provider.** Allowed but useless for pauses: they pause together. `orch status` shows each tool's provider, so it is visible.
- **Risk: codex behaves differently from Claude Code on the same prompts.** The prompts are CLI-neutral since `agent-hardening` (`$ORCH`, foreground tests); the Linux spike checked the basics. Review roles stay on Claude unless the operator lists codex for them.
- **Risk: a codex limit or network message is not recognised.** Without patterns such a run is `agent` and counts an attempt, as for every generic tool today. Patterns are added with their observed literals.
- **New contract surfaces (additive):**
  - the role key `tools`;
  - the tool keys `family` and `model`;
  - the built-in strategy `codex`, `Strategy.default_family`, and the default `codex` strategy for `codex`/`codex.exe` programs;
  - `meta["tool"]` from `run_agent` as the tool that ran, and `st["session"]["id"]` may now be `None`;
  - the log lines `switching <old> → <new>`, `no available tool for role <role>`, the multi-provider `waiting for …` and the start line with `[<family>/<model>]`;
  - the `Tools:` block of `orch status`.
- **BREAKING (behaviour), small:** an existing tool whose program is `codex` switches from `generic` to `codex`: its provider becomes `openai` instead of the tool's name (relevant only for `orch unpause <name>` and `orch status`), and its family `gpt`. Its argv and environment are unchanged. Opt-out: `agent = "generic"` and `provider = "<name>"`.
- **No result-file field, event, kind or prompt placeholder changes.** No new module; `docs/architecture.md`'s `strategies.py` row gains `codex` and `family_of`.
- **Security:** no new subprocess, parsing of agent output or argument from agent text. The tool name passed to `run_agent` comes from `orch.toml` (the role's list) or from `st["session"]["tool"]` only when that name is in the role's list, so a tampered state file cannot choose an unlisted tool. The codex trust model is Decision 5; requirement text: the epic's security-architect ticket.
- **No new dependency** (ADR-0004).

## Implementation guidance

Work packages map to `openspec/changes/agent-tool-lists/tasks.md`. Packages 2.2 (tool choice per run, `run_agent` callers), 2.3 (preflight, commit trailer) and 4.2 (a new strategy and its default) are `security-sensitive`; 4.3 is too, because it changes the agent command of the template. 2.4 and 3.2 are docs-only. Loop behaviour is proved end to end in `tests/test_flow.py` with the fakes.

**Touch points:**

| File | Change |
|---|---|
| `src/beads_orch/config.py` | `role_tools`, `tool_family`, `tool_model`, `_check_role_tools`; `family`/`model` in `_check_tool_keys`; `codex`/`codex.exe` in `_strategy_name` |
| `src/beads_orch/strategies.py` | `Strategy.default_family`, `ClaudeCode.default_family = "claude"`, `Codex`, `family_of` |
| `src/beads_orch/agents.py` | the start line with `[<family>/<model>]` for both runs; `meta["tool"]` documented as the tool that ran |
| `src/beads_orch/kinds.py` | `paused_providers`, `choose_tool`, `pick_tool`; the four processors use `pick_tool`, log a switch, handle `None`; `note_run` records the tool of every run; `commit_body(tid, res, meta["tool"])` at both sites |
| `src/beads_orch/loop.py` | `next_ticket` uses `choose_tool(role_tools(rc), paused)`; `_WAITING` per provider set; `_expire_pauses` drops keys with the provider |
| `src/beads_orch/gitops.py` | none (`commit_body` already takes the tool) |
| `src/beads_orch/preflight.py` | iterate `role_tools(role_cfg)` |
| `src/beads_orch/cli.py` | `cmd_status` tools block |
| `src/beads_orch/templates/orch.toml`, `orch-workspace.toml` | the codex command and trust-model comment; commented `tools = [...]`, `family`, `model` examples |
| `tests/fakes/agent` | none: the fake is reused under two tool names with providers `anthropic` (`agent = "claude-code"`) and `openai` (`agent = "codex"`); `FAKE_FAIL: quota` on the first tool triggers the switch |

**Error paths:** an invalid `tools`, `family` or `model` is a `ConfigError` (exit 2, reload keeps the old config); `pick_tool` returning `None` reopens the ticket without an attempt; a malformed `st["session"]` (not a dict, `tool` not a str) counts as no last tool; a name in `tools` that later disappears from `[tools]` cannot happen without a failed reload; an undefined single `tool` behaves as today.

**Proving tests** (each ticket names its own): `tests/test_config.py` for `role_tools` (`tool` → `["x"]`, neither → `[]`), each of the four role errors and `family = 3` exiting 2 with the role or tool and key named, a reload with an invalid list keeping the old config, and the defaults `codex`/`openai`/`gpt` and `claude-code`/`anthropic`/`claude`; a new `tests/test_tool_selection.py` table-driven over `choose_tool` (last listed and free, last paused, last unlisted, all paused, an undefined name); `tests/test_preflight.py` for a missing second tool labelled `tool:codex, role:<role>`; `tests/test_flow.py` for a ticket on the second tool with `anthropic` paused and the switch logged, `FAKE_FAIL: quota` on the first tool leading to the second tool in the same worktree with attempts unchanged and that tool's `coauthor` trailer, the ticket staying on the second tool after `orch unpause` while a new ticket uses the first, both providers paused leaving the ticket `open` without `needs-human` and logging the two-provider waiting line, a single-tool role behaving as in ADR-0015, an unfinished codex run continued fresh with `## Previous run` and no session flag, and `orch status` showing the tools block with `paused`; `tests/test_init.py` asserting that `--full-auto` appears nowhere in `src/beads_orch/templates` and that `orch init` output loads.

**Docs and files to update** (by the implementation): `docs/extending.md` (`tools` and the selection rule, `family`, `model`, the `codex` strategy, `default_family` for plugin strategies, the minimum codex-cli version and trust model); `docs/architecture.md` ("A ticket's life": tool choice and switch; the `strategies.py` row; the security model line of Decision 5); `README.md` (the tools block of `orch status`); changelog fragments `+agent-tool-lists-tools.added.md`, `+agent-tool-lists-family.added.md` and `+agent-tool-lists-codex-template.fixed.md` (with the migration note below and the `generic` → `codex` default for existing codex tools).

## Migration

1. Additive config: `tools`, `family` and `model` are optional. `tool = "x"` keeps working unchanged.
2. Workspaces with the old template codex command (`codex exec --full-auto {prompt}`) replace it with `["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"]` and install codex-cli 0.160 or later; the `fixed` fragment says so. Without the edit the tool fails as `tool` (usage error) as it does today.
3. Existing codex tools become `codex`/`openai`; set `agent = "generic"` (and `provider`) to keep the old values.
4. No state migration: `st["session"]["tool"]` already exists; entries with `id = None` are ignored by older versions, which read only ADR-0015's fields.
5. Rollback of the release: an older version rejects nothing new in `[tools]`, but it ignores `tools` in a role and finds no `tool`, so roles using `tools` must be changed back to `tool` before a downgrade.
6. This workspace: after the release, the user decides which roles get `tools = [..., "codex"]`, as a manual `orch.toml` edit on a `chore/` branch.

## Amendment (2026-11-01, beads-orch-yv5: the program-name rule, clarified)

This note clarifies Decision 4's "Default strategy" bullet. The decision is unchanged. Release 0.8.0 (`beads-orch-79i.49`) matched the codex program name case-insensitively as a whole, against this bullet and the human answer to `beads-orch-79i.28`. The human answer to `beads-orch-nqju` confirms the rule as written, for `claude` and `codex` alike:

- The **base name** is the last element of `cmd[0]` split on `/` and `\`.
- The **stem** must equal `claude` or `codex` exactly, in lower case. The base name may add a `.exe` suffix in any letter case. Nothing else matches.

| base name | strategy |
|---|---|
| `claude`, `claude.exe`, `claude.EXE` | `claude-code` |
| `codex`, `codex.exe`, `codex.EXE`, `C:\x\codex.Exe` | `codex` |
| `Claude`, `CLAUDE.EXE`, `Codex`, `CODEX.EXE`, `codex.exe.bak`, `codexx`, `codex-wrapper` | `generic` |

A tool whose program is written in other letter cases sets `agent` explicitly (`agent = "codex"` or `agent = "claude-code"`).

**Implementation guidance.** One shared predicate in `src/beads_orch/config.py`, used for both programs:

```python
def _prog_is(prog: str, stem: str) -> bool:
    """True if base name `prog` is `stem` or `stem` + `.exe` (suffix in any case)."""
    return prog == stem or (prog[:-4] == stem and prog[-4:].lower() == ".exe")
```

`_strategy_name` returns `claude-code` for `_prog_is(prog, "claude")`, `codex` for `_prog_is(prog, "codex")`, else `generic`. The REQ-91 check (`_CODEX_RESUME`) keeps going through `_strategy_name`, so it follows the same rule. This has no security impact: the codex strategy matches no output, and a `CODEX.EXE` program falls back to `generic`, which adds no flags either.

**Tests to change:** `tests/unit/test_config.py` (the `_strategy_name` table: keep `claude.EXE` and `C:\x\codex.EXE` → strategy, change `C:\x\CODEX.EXE` → `generic`, add `CLAUDE.EXE` and `Codex` → `generic`); `tests/unit/test_strategies.py` (`test_req90_d_*`: `C:\x\CODEX.EXE` → `generic`, the provider and family case uses `C:\x\codex.EXE`). These follow REQ-74 (f) test (d) in `docs/security/security-requirements.md`, which this ticket corrects. A `fixed` changelog fragment corrects the 0.8.0 line "`CODEX.EXE` now gets the `codex` strategy": only the `.exe` suffix ignores letter case, and `CODEX.EXE` stays `generic` unless `agent = "codex"` is set. The `agent-strategies` living spec names `codex.exe` and `claude.exe` already; its requirement sentence gains "(the stem exactly as written, the `.exe` suffix in any letter case)".
