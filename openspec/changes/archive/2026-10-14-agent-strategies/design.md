# Design

## Context

See proposal.md (Why) for the observed failures. The current code:

- **`agents.run_agent`:**
  - builds the command from `C.tools[tool]["cmd"]` with `{prompt}` filled in, and appends `add_dir_flag` per reference directory;
  - runs it once through `util.sh` with the scrubbed environment (ADR-0007 Decision 3) and `ORCH_DB`, `ORCH_TICKET`, `ORCH_AGENT_CONFIG` and `ORCH_RUN_ID`;
  - restores the ticket, checks the install, then reads and deletes `<cwd>/.orch-result.json`;
  - returns `(ok, res, meta)`, where `meta["kind"]` comes from `failures.classify_agent` (`tool` or `agent`) and `meta["result_error"]` holds the parser error.
- **Callers in `kinds.py`:** `process_work`, `process_review`, `_process_meta` (plan, replan) and `process_answer`.
  - The first three send `tool` to `needs_human` and count everything else as a failure through their own paths: `fail`, review `attempts`, `needs_human` for plan and replan.
  - `process_answer` ignores `meta`: any failure hands the question to a human.
- **Run timeouts:** a timeout raises `TimeoutExpired` inside `run_agent`; the log file gets `TIMEOUT`.
- **`loop.next_ticket`** picks the first ready ticket whose role exists at the repo's level. It has no notion of a tool being unavailable.
- **The state file** is merged on save (dispatcher-lifecycle, "Concurrent commands do not lose state changes"), so a CLI command can write a top-level key while the loop runs.
- **`agentcli.result_target`** writes to the git top level of the working directory (ADR-0007 Decision 2).
- **The installed Claude Code (2.1.296)** offers `--session-id <uuid>` and `-r/--resume <id>` together with `-p`, and contains `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS`. All observed limit and network messages were the only non-empty line on stdout, with an empty stderr. Observed network messages: `API Error: Unable to connect to API (ConnectionRefused)`, `API Error: The socket connection was closed unexpectedly…` and, on 2026-10-14 (3 runs), `API Error: Connection refused — a firewall or proxy may be blocking it (ECONNREFUSED)`.

## Goals / Non-Goals

**Goals:**
- One place per coding agent for everything CLI-specific, so part 2 can add codex and opencode without touching the loop.
- No attempt is lost to a limit, an outage, a run that ended too early or a malformed result file.

**Non-Goals:**
- Several tools per role, and switching tools within a ticket (part 2).
- Pausing *all* remote providers on a network error. With one tool per role, pausing the failing provider is enough; part 2 can widen the scope.
- Parsing usage or cost from the output (`beads-orch-8m8`).

## Decisions

### 1. A strategy is a small class in a registry; the classes common to all agents stay in orch

New module `strategies.py` with:

```python
@dataclass(frozen=True)
class Failure:
    cls: str  # "quota" | "network"
    detail: str  # matched line, sanitised and capped
    until: datetime | None = None  # quota: parsed reset time (UTC), else None


class Strategy:
    name = "generic"
    default_provider: str | None = None  # None: the tool's own name
    sessions = False  # passes a session id, can resume

    def env(self) -> dict[str, str]:
        return {}

    def command(self, cmd, prompt, session, resume): ...  # argv
    def classify(self, stdout, stderr) -> Failure | None:
        return None
```

- **Registry:** `hooks.STRATEGIES`, filled by the decorator `@hooks.strategy(name)`, like `@hooks.kind`. Built-in: `generic` and `claude-code`.
- **What a strategy decides:** only the agent-specific parts, namely its messages, environment and command line.
- **What orch decides for every agent,** in `agents.run_agent`:
  - `protocol` and `unfinished`, from the result file, exit status, timeout and worktree;
  - `tool`, as today;
  - `agent`.
- **Classification order** after a run:
  1. A readable result file: the run is used as today, and nothing is classified. A limit line next to a valid result never pauses anything.
  2. An unreadable result file → `protocol`.
  3. `strategy.classify` → `quota` or `network`.
  4. `OSError`, or a usage error as today → `tool`.
  5. No result file and an open question for the ticket → `agent`, as today: the callers' `q_open_for` check takes over.
  6. No result file and either exit 0, or a timeout with `git status --porcelain` non-empty in a git working directory → `unfinished`.
  7. Otherwise → `agent`.

Rejected:
- *Message patterns in `orch.toml`.* They would be operator-written regexes matched against agent output. That widens REQ-6's matching surface for no gain: the messages are per CLI, not per workspace, and need tests with the observed literals.
- *One big function with `if agent == "claude"` branches.* Part 2 adds two CLIs, and plugins could not add any.

### 2. `claude-code` matches only a sole stdout line

- **Patterns:** the strategy matches when standard output has exactly one non-empty line (trailing `\r` stripped) against two anchored patterns (the network one has three alternatives):
  - `^You've hit your (session|weekly) limit · resets (?P<when>.{1,60})$`
  - `^API Error: (Unable to connect to API \(ConnectionRefused\)|Connection refused — a firewall or proxy may be blocking it \(ECONNREFUSED\)|The socket connection was closed unexpectedly\..{0,200})$`
- **Why the sole-line rule:** it is stricter than the general rule in the spec (first or last line), and it reflects what was observed. It stops an agent that was steered by ticket text into printing the limit message at the end of a long run from pausing the queue for days.
- **The detail** is the matched line: control characters become spaces, and it is cut to 300 characters.
- **Reset time parsing** is a pure function `parse_reset(when, now)`:
  - the forms `h[:mm]am|pm (Zone)` and `Mon d, h[:mm]am|pm (Zone)`;
  - the zone name must match `^[A-Za-z_]+(/[A-Za-z_+-]+){0,2}$` and load with `zoneinfo.ZoneInfo`;
  - a time without a date means its next occurrence after `now`;
  - a date without a year takes `now`'s year, or the next year if that lies more than a day in the past;
  - any failure gives `None`: the caller pauses for one hour;
  - the result is capped at `now + 8 days`.
  - On Windows without the `tzdata` package `ZoneInfo` fails, so the pause is one hour. It is stdlib-only and safe; it is documented.
- **Command and environment:**
  - `command` appends `--session-id <uuid>`; for a resume it appends `--resume <uuid>` and puts the continuation message in place of `{prompt}`.
  - `env` returns `{"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}`, so the main cause of `unfinished` disappears and the continuation is only the safety net.

### 3. The free rerun happens inside `run_agent`

- **Flow:** `run_agent` runs the command. On `protocol` or `unfinished` it runs once more, immediately and in the same call:
  - with the strategy's resume when `sessions` is true;
  - otherwise with the original prompt plus a section `## Previous run` holding the fixed detail.
- **The messages are constants in `agents.py`** and contain no ticket or agent text, only orch's own detail, which the parser built from its message and position:
  - `CONTINUE_MSG`: "Your previous run ended before writing its result. Do not start over. Finish the remaining work, run tests in the foreground, then write the result with `$ORCH result` and end."
  - `REPAIR_MSG`: "Your result file could not be read: <parser error>. Write the result again with `$ORCH result`; change nothing else."
- **Per actual run:** each run gets its own log file, `ORCH_RUN_ID`, leftover scan, ticket restore and install check.
- **The returned `meta`** describes the last run and gets `meta["continued"] = "<class of the first run>"`. The callers' attempt counting stays where it is.
- **Session id and log:**
  - `meta["session"]` is the session id;
  - `note_run` stores `st["session"] = {"tool": ..., "id": ...}`;
  - the start log line becomes `starting <tool> (session <uuid>)` for session strategies.

Rejected: *Counting free reruns in the ticket state across loop passes.* An immediate rerun keeps the worktree, session and context hot, and needs no new state or counter reset rules.

### 4. Pauses live in the state file; one helper in `kinds` applies them

- **State:** `s["paused"] = {provider: {"until": ISO-8601 UTC, "cls": "quota"|"network", "detail": str, "step": int, "notified": bool}}`.
- **The helper `kinds.handle_unavailable(db, tid, rc, s, meta) -> bool`** is called by every processor right after `run_agent` and `note_run`:
  - on `quota` or `network` it writes the pause, sets the ticket `open`, logs, notifies, emits `provider_paused` once per new pause, and returns `True`, so the processor returns;
  - on a run that left a readable result, it deletes the provider's entry, which resets the network steps.
  - `process_answer` gets the same call, so a limit no longer hands the question to a human.
- **The provider** of a run is resolved by `config.tool_provider(tool)` (Decision 6) and returned in `meta["provider"]`.
- **Network steps:** `step` = index into `(1, 2, 5, 15)` minutes. A new network failure while an expired entry exists uses `step + 1`, capped at 3.
- **The loop:**
  - `run` passes the paused set to `next_ticket(paused=...)`, which skips a ticket whose role's tool's provider is paused. It logs `waiting for <provider> until <time>` once per provider and pause, tracked like `_HELD`.
  - At the start of each pass the loop checks expired pauses. It logs `<provider> available again`, emits `provider_resumed`, and keeps the entry only for its `step`, marked expired.
  - The idle sleep stays `poll_s`, so a pause ends at most one poll late.
- **`orch status`** prints a `Paused providers:` block.
- **`orch unpause [provider]`:**
  - loads the state, deletes the entries, saves;
  - joins the refusal guard (ADR-0007 Decision 4);
  - is safe while the loop runs because `save_state` merges per key.
- **Hook events:** `provider_paused` and `provider_resumed` join `hooks.EVENTS`.

Rejected: *A `needs-human` label per waiting ticket.* A session limit would flood the human with labels that clear themselves hours later. The pause is one fact about a provider, so it is shown once.

### 5. `ORCH_RESULT_FILE` names where orch reads the result

- **What orch passes:** `run_agent` passes `ORCH_RESULT_FILE=<absolute path of cwd/.orch-result.json>`.
- **What `agentcli.result_target` does:**
  - with the variable set, it uses it after checking that it is absolute, that its name is `.orch-result.json` and that its directory exists;
  - otherwise it exits non-zero naming the variable;
  - without the variable it keeps the git top-level rule.
- **Prompts:** they drop `cd "$SNAPSHOT" &&`.
- **This amends ADR-0007 Decision 2** in ADR-0015.
- **Why it is safe:** the agent can already write any file the operator can. The variable only tells `orch-agent` the path orch reads, and the checks keep a broken variable from writing elsewhere by accident.

Rejected:
- *Searching upwards for the snapshot root.* It depends on directory layout.
- *A result directory instead of a file path.* That would be one more convention to keep in sync.

### 6. Tool keys and validation

- **`config.tool_strategy(tool)`** and **`config.tool_provider(tool)`** apply the defaults from the spec (base name of `cmd[0]`: `claude` or `claude.exe`).
- **`config.load`** checks types (a non-empty string), and for `claude-code` tools that `cmd` contains none of `--session-id`, `--resume`, `-r`, `--continue`, `-c`. It raises `ConfigError` (exit 2, reload keeps the old config).
- **Unknown `agent` names** can only be judged after plugins are loaded. A `validate_strategies()` check runs after `load_plugins()` in `cli.main` and after a successful reload; it raises `ConfigError` on an unknown name.
- **`preflight`** is unchanged.

### 7. Fake agent

- **`tests/fakes/agent`** accepts `--session-id X` and `--resume X` anywhere in argv.
- **On a first run** it stores the prompt under `<tempdir>/orch-fake-sessions/<X>`. That location is outside the worktree, so `git status` stays clean.
- **On `--resume X`** it reloads that prompt and behaves as for it.
- **`FAKE_FAIL: quota|network|unfinished|protocol`** in the prompt makes the first run of a ticket print the observed literal text and exit:
  - `quota`: `You've hit your session limit · resets 4:20pm (Europe/Berlin)`
  - `network`: `API Error: Unable to connect to API (ConnectionRefused)`
  - `unfinished`: "I'll wait for the background task's completion notification." with exit 0 and no result
  - `protocol`: a result file with an invalid escape
  - "First run of a ticket" is tracked in the same temp directory, keyed by db and ticket.
- **`FAKE_FAIL_ALWAYS`** repeats the failure on every run.
- **Tests** set `agent = "claude-code"` explicitly on the fake tool when they need sessions, because its program is `python`.

## Risks / Trade-offs

- **[Claude Code changes its message wording]** → The run falls through to `agent`, today's behaviour. `orch status` and the log show the class, so a missing pattern is visible. A new text is added with its observed literal.
- **[`--resume` in `-p` mode behaves differently from the help text, or `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` does not stop background Bash]** → Both are covered by fakes in tests. A real run is a manual check by the user after the change is merged (AGENTS.md must-do 6); a tool can be set to `agent = "generic"` meanwhile.
- **[A steered agent prints the limit text]** → It only counts as the sole stdout line and without a result file, so the agent must give up its whole run to do it. The effect is visible in `orch status`, capped at 8 days and ended with `orch unpause`.
- **[An immediate continuation repeats a broken run]** → Exactly one free rerun per call; the second outcome counts.
- **[The timezone database is missing on Windows]** → One-hour pauses repeat until the limit resets; that costs a few no-attempt runs per hour, not attempts.

## Migration Plan

1. Release, then reinstall. Existing `claude` tools switch to `claude-code`: their command gets `--session-id`, and their environment `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`.
2. Rollback per tool: `agent = "generic"`. Rollback of the release: the old version ignores `s["paused"]` and `st["session"]`.
3. No state migration. Old state files have no `paused`.
4. This workspace's `orch.toml` needs no change. The `codex` tool stays `generic` until part 2.

## Open Questions

None that change the specs or tasks. The real-run behaviour of `--resume` is checked manually after merge (Risks).
