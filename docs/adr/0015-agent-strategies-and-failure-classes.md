# ADR-0015: Agent strategies, failure classes, provider pauses and the result target

Status: Accepted · Date: 2026-10-12 · Amends ADR-0007 Decision 2 (where `orch-agent result` writes) and Decision 4 (the refused command set) · Builds on ADR-0001 (extension points), ADR-0004 (stdlib only), ADR-0006 (loop safeguards), ADR-0007 (agent confinement)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0016](0016-tool-lists-and-codex.md) (D4): ticket waits only when every listed tool's provider is paused; [ADR-0017](0017-result-path-in-the-prompt.md) (D3, D5): result path is also $RESULT_PATH and {path} in rerun messages.

## Context

orch treats almost every agent run that ends without a usable result as a failed attempt. `agents.run_agent` builds the command from `C.tools[tool]["cmd"]` with `{prompt}` filled in (plus `add_dir_flag` per reference directory), runs it once through `util.sh` with the scrubbed environment (ADR-0007 Decision 3) and `ORCH_DB`, `ORCH_TICKET`, `ORCH_AGENT_CONFIG` and `ORCH_RUN_ID`, restores the ticket, checks the install, then reads and deletes `<cwd>/.orch-result.json`. It returns `(ok, res, meta)`; `meta["kind"]` comes from `failures.classify_agent(exc, returncode, has_result, stderr, seconds)`, which knows two classes:

- `tool`: an `OSError` starting the program, or a fast (< 60 s) non-zero exit without a result whose first non-empty stderr line matches the anchored usage-error pattern;
- `agent`: everything else, including a timeout and a missing or unreadable result file.

It decides from the exit code, the result file, the run time and the first stderr line, and it does not know which coding agent ran. The callers in `kinds.py` (`process_work`, `process_review`, `_process_meta` for plan and replan) send `tool` to `needs_human` and count everything else as a failed attempt; `process_answer` ignores `meta` and hands every failure to a human. `loop.next_ticket` has no notion of a tool being unavailable.

The run logs in `.orchestra/logs` show what that costs (`openspec/changes/agent-strategies/proposal.md`, "Why"):

- **Usage limits:** 46 runs ended with Claude Code's one-line message `You've hit your session limit · resets 4:20pm (Europe/Berlin)` (26) or `You've hit your weekly limit · resets Oct 11, 12pm (Europe/Berlin)` (20). Each was a failed attempt, so tickets escalated to `needs-human`; the escalations were undone by hand three times (`beads-orch-q5p`, `782.23`, `dwb.3`).
- **Network:** 6 runs ended with `API Error: Unable to connect to API (ConnectionRefused)` or `API Error: The socket connection was closed unexpectedly…`, each counted as an attempt. Three more runs on 2026-10-14 (sonnet twice, opus once on `beads-orch-4ie.25`) ended with `API Error: Connection refused — a firewall or proxy may be blocking it (ECONNREFUSED)` and also counted as attempts.
- **Runs that ended too early:** `claude -p` ends its turn while a background `pytest` still runs ("I'll wait for the background task's completion notification", no result file: `6rs.1`, `7gh.2`, `782.23`, `782.77`). The worktree was often finished; the next attempt started from scratch. `782.23` also timed out 12 s before finishing with substantial changes in the worktree.
- **Invalid result files:** reported precisely since `agent-hardening`, but one malformed JSON line still costs an attempt (`6rs.6`).
- **Result file in the wrong place (`beads-orch-u2x`):** plan, replan and answer runs start in the snapshot root, which is not a git work tree, while each repo copy below it is. An agent that `cd`s into a copy writes the result there (ADR-0007 Decision 2: git top level of the working directory), where orch never reads it. The prompts work around it with `cd "$SNAPSHOT" && $ORCH result`.

The installed Claude Code (2.1.296) offers `--session-id <uuid>` and `-r/--resume <id>` together with `-p` and knows `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS`. Every observed limit and network message was the only non-empty line on stdout, with an empty stderr.

This ADR records Decisions 1–6 of `openspec/changes/agent-strategies/design.md` (delta specs `agent-strategies`, `agent-failure-handling`, `agent-result`) with its Risks and Migration Plan. Decision 7 (the fake agent) is test infrastructure and is planned from the design; this ADR lists it as a contract surface. The security requirements of this change are written by the security-architect ticket of the epic; this ADR states the REQ-6 argument for matching agent output (Decision 2) and names the trust consequences.

## Decision

### 1. A strategy per coding agent in a registry; the classes common to all agents stay in orch

**New module `src/beads_orch/strategies.py`** (stdlib only):

```python
@dataclass(frozen=True)
class Failure:
    cls: str  # "quota" | "network"
    detail: str  # matched line, sanitised and capped (Decision 2)
    until: datetime | None = None  # quota: parsed reset time (aware, UTC), else None


class Strategy:
    name = "generic"
    default_provider: str | None = None  # None: the tool's own name
    sessions = False  # passes a session id and can resume

    def env(self) -> dict[str, str]:
        return {}

    def command(self, cmd: list[str], prompt: str, session: str, resume: bool) -> list[str]:
        """argv: each element of cmd with {prompt} replaced by prompt (generic ignores session/resume)."""
        return [c.replace("{prompt}", prompt) for c in cmd]

    def classify(self, stdout: str, stderr: str) -> Failure | None:
        return None
```

**Registry.** `hooks.STRATEGIES: dict[str, Strategy]` is filled by the decorator `@hooks.strategy(name)`, applied to a `Strategy` subclass; it stores an instance (`STRATEGIES[name] = cls()`) and returns the class. A second registration under one name replaces the first, as for `@hooks.kind`. The built-ins `generic` (today's behaviour: no patterns, no environment, no flags) and `claude-code` (Decision 2) are registered when `strategies` is imported; `agents` imports `strategies` at module level, so the built-ins exist before `load_plugins()` and a plugin may replace them.

**What a strategy decides:** only the agent-specific parts: its failure messages, its environment and its command line. **What orch decides for every agent** (in `agents.run_agent` and `failures.classify_agent`): `protocol`, `unfinished`, `tool` and `agent`.

**Classification order** after one run (verbatim from design Decision 1):

1. A readable result file: the run is used as today, and nothing is classified. A limit line next to a valid result never pauses anything.
2. An unreadable result file → `protocol`.
3. `strategy.classify` → `quota` or `network`.
4. `OSError`, or a usage error as today → `tool`.
5. No result file and an open question for the ticket → `agent`, as today: the callers' `q_open_for` check takes over.
6. No result file and either exit 0, or a timeout with `git status --porcelain` non-empty in a git working directory → `unfinished`.
7. Otherwise → `agent`.

"A git working directory" means: `git rev-parse --show-toplevel` in the run's `cwd` succeeds and resolves to `cwd` itself (a ticket worktree). The snapshot root of plan, replan and answer runs is not one, so a timed-out plan run is never `unfinished`, even when the snapshot lies inside another repo. A failing git call counts as "not changed".

**Module placement.** `strategies` imports `config`, `hooks`, `util` and the standard library, and nothing from `agents`, `kinds` or `loop`. It is used by `agents`, `kinds`, `loop` and `cli`. `docs/architecture.md` gains its row (planned, not written here): "`strategies.py` | the agent strategies `generic` and `claude-code`, `Failure`, `parse_reset`, `provider_of`, `validate_strategies`; registry in `hooks.STRATEGIES`", and the dependency line gains "`strategies` sits beside `hooks` and is used by `agents`, `kinds`, `loop` and `cli`".

### 2. `claude-code` matches only a sole stdout line; reset times are parsed by a pure function

**Patterns.** `ClaudeCode.classify(stdout, stderr)` returns a `Failure` only when standard output has **exactly one non-empty line** (lines split on `\n`, a trailing `\r` stripped, "empty" meaning only whitespace) and that line matches one of two anchored patterns; stderr is not read:

- `^You've hit your (session|weekly) limit · resets (?P<when>.{1,60})$` → `quota`, `until = parse_reset(when, now)`
- `^API Error: (Unable to connect to API \(ConnectionRefused\)|Connection refused — a firewall or proxy may be blocking it \(ECONNREFUSED\)|The socket connection was closed unexpectedly\..{0,200})$` → `network`, `until = None`

**Detail.** The matched line with every character in Unicode category `Cc` replaced by a space, then cut to its first 300 characters.

**Reset time.** A pure, module-level function:

```python
def parse_reset(when: str, now: datetime) -> datetime | None:
    """Aware UTC datetime of the stated reset, capped at now + 8 days; None if unreadable."""
```

- Accepted forms: `h[:mm]am|pm (Zone)` and `Mon d, h[:mm]am|pm (Zone)` (`Mon` = English three-letter month, `h` 1–12, `mm` 00–59, `d` 1–31).
- The zone must match `^[A-Za-z_]+(/[A-Za-z_+-]+){0,2}$` before it is passed to `zoneinfo.ZoneInfo`; any `ZoneInfoNotFoundError`, `ValueError` or `OSError` gives `None`.
- A time without a date means its next occurrence after `now` in that zone (`4:20pm` already passed today → tomorrow).
- A date without a year takes `now`'s year, or the next year if that lies more than one day in the past.
- Any failure gives `None`; the caller (Decision 4) then pauses for one hour.
- The result is capped at `now + 8 days`.
- On Windows without the `tzdata` package `ZoneInfo` fails for every zone, so every quota pause is one hour. That is safe and keeps the package stdlib-only (ADR-0004); `docs/extending.md` documents it.

**REQ-6 argument.** orch decides failure classes only from exit status and fixed positions of the output, with anchored patterns (REQ-6). This strategy stays inside that rule:

- The patterns are **constants in the package** with the literals that were observed; there are no operator-written patterns, so the matching surface is fixed and testable.
- Matched text is **data only**: it becomes a capped, sanitised detail for logs, `state.json`, `orch status`, a notification and a hook kwarg. It is never executed, evaluated, used as a path or passed as an argument. The reset time is parsed by a closed grammar into a `datetime`; the zone name passes a strict character-set check before `zoneinfo` sees it, and `zoneinfo` only reads the tz database.
- The worst a forged line can do is pause one provider for at most 8 days, visibly (`orch status`, log, notification) and reversibly (`orch unpause`). It needs the run to give up its whole result: a readable result file wins (order step 1).
- **The sole-line rule is stricter than the spec's first-or-last-line rule** (`agent-strategies`, "Agent output is matched only in fixed places", which stays the upper bound for every strategy). It matches what was observed, and it stops an agent that ticket text steered into printing the limit message at the end of a long run from pausing the queue for days.

**Command.** `sessions = True`, `default_provider = "anthropic"`. `command(cmd, prompt, session, resume)` fills `{prompt}` like `generic`, then appends `["--session-id", session]`, or for a resume `["--resume", session]`; for a resume the caller passes the continuation message (Decision 3) as `prompt`, so the ticket text is not sent again. `add_dir_flag` arguments are appended by `run_agent` after the strategy's argv, for the first run and the resume alike.

**Environment.** `env()` returns `{"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}`, which removes the main cause of `unfinished`; the continuation is the safety net. `run_agent` builds `extra_env = strategy.env() | bd_env(db) | {ORCH_*}`, so `util.sh` applies it after the ADR-0007 Decision 3 scrub, and `BEADS_DIR` and every `ORCH_*` variable win over a strategy value of the same name. A strategy's values are fixed by its code, never taken from ticket text or agent output.

### 3. One immediate free rerun inside `run_agent`

**Flow.** `run_agent` runs the command. When the run's class is `protocol` or `unfinished`, it runs once more, immediately and in the same call:

- with the strategy's resume (`command(cmd, message, session, resume=True)`) when `strategy.sessions` is true;
- otherwise with the original prompt plus `"\n\n## Previous run\n\n" + message` and a fresh session id.

There is exactly one free rerun per call; the second run's outcome is final, whatever its class. A second `quota` or `network` is handled by Decision 4 as usual.

**Messages** are constants in `agents.py` (verbatim from design Decision 3):

```python
CONTINUE_MSG = (
    "Your previous run ended before writing its result. Do not start over. Finish the remaining "
    "work, run tests in the foreground, then write the result with `$ORCH result` and end."
)
REPAIR_MSG = (
    "Your result file could not be read: {error}. Write the result again with `$ORCH result`; "
    "change nothing else."
)
```

`$ORCH` is rendered as for prompts (`orch-agent`). `{error}` is `meta["result_error"]`, which `run_agent` builds from the JSON parser's message and position (`result file invalid: <msg> (line L column C)`), never from file content. Neither message contains ticket or agent text.

**Per actual run** `run_agent` keeps everything it does today: the result file is deleted before the run; each run gets its own `ORCH_RUN_ID`, leftover scan, ticket restore and install check; and its own log file. The first run keeps today's name `{db}__{tid}__{tool}__{ts}.log`; the rerun writes `{db}__{tid}__{tool}__{ts}__rerun.log` with its own start time, so two runs in one second cannot collide. An `InstallChanged` from the first run is raised as today, without a rerun.

**Returned `meta`** describes the last run, plus:

- `meta["continued"] = "<class of the first run>"` (`"protocol"` or `"unfinished"`) when a rerun happened;
- `meta["session"]`: the last run's session id for a `sessions` strategy, else `None` (orch still creates a UUID per run, but a `generic` tool never sees it);
- `meta["provider"]`: `strategies.provider_of(tool)`;
- `meta["detail"]`: the class detail of the last run (Decision 4 and the `agent-failure-handling` spec): the `Failure.detail` for `quota`/`network`; `meta["result_error"]` for `protocol`; `"no result file"` or `"timeout after <n> s, worktree changed"` for `unfinished`; `"no result file"` or `"timeout after <n> s"` for `agent`.

`run_agent` logs one line per classified run: `<tid>: <class> — <detail>`.

**Session id and log.** `kinds.note_run(st, meta)` stores `st["session"] = {"tool": <tool>, "id": <meta["session"]>}` when `meta["session"]` is set (the tool is added to `meta` as `meta["tool"]`). For a `sessions` strategy the start line becomes `<tid> (<db>): starting <tool> (session <uuid>)`, and the resume's start line names the same uuid; `generic` keeps `starting <tool>`.

**Callers' attempt counting is unchanged**: `process_work`, `process_review` and `_process_meta` still count a failure where they do today; for a final `unfinished` the history reason is `meta["detail"]` (so "no result file", not "agent run failed"), for a final `protocol` it is `meta["result_error"]` as today.

**Wall time.** `timeout_s` applies **per actual run**. One `run_agent` call therefore lasts at most `2 × timeout_s` plus the per-run bookkeeping; with the default `timeout_s = 3600` that is two hours. A timeout only leads to a rerun when the worktree changed.

Rejected here: counting free reruns in ticket state across loop passes (see Rejected alternatives).

### 4. Pauses live in the state file; one helper in `kinds` applies them

**State.** A new top-level section of `state.json`:

```python
s["paused"] = {
    "<provider>": {
        "until": str,  # ISO-8601 UTC, e.g. "2026-10-12T14:20:00+00:00"
        "cls": str,  # "quota" | "network"
        "detail": str,  # Failure.detail (≤ 300 chars, no control characters)
        "step": int,  # network: index into NETWORK_STEPS; quota: 0
        "notified": bool,  # the pause's notification was sent
        "expired": bool,  # set by the loop when until has passed (optional, default False)
    }
}
```

`"paused"` joins `state._DICT_SECTIONS`, so `save_state` merges it per provider: a concurrent `orch unpause` and a running loop do not lose each other's changes. An entry is **active** when `expired` is not true and `until` is later than now. A malformed entry (not a dict, unparsable `until`) is treated as expired and logged once.

**Provider.** `strategies.provider_of(tool) -> str` = the tool's `provider` key if set, else the strategy's `default_provider`, else the tool's name (Decision 6).

**The helper:**

```python
NETWORK_STEPS = (1, 2, 5, 15)  # minutes


def handle_unavailable(db: str, tid: str, rc: dict, s: dict, meta: dict) -> bool:
    """Pause meta["provider"] on quota/network and reopen tid (True: caller returns);
    clear the provider's entry after a run with a readable result; False otherwise."""
```

Called by `process_work`, `process_review`, `_process_meta` (plan, replan) and `process_answer` right after `run_agent` and `note_run`:

- **`quota` or `network`:**
  - `quota`: `until = meta["until"] or now + 1 h` (`meta["until"]` is `Failure.until`, already capped at 8 days), `step = 0`.
  - `network`: if the provider's existing entry has `cls == "network"` (active or expired), `step = min(old_step + 1, 3)`, else `step = 0`; `until = now + NETWORK_STEPS[step]` minutes.
  - Writes the entry with `notified: False, expired: False`, sets the ticket `open` (role and labels unchanged), records no attempt, history entry or `needs-human`, and logs `<tid>: <cls> <provider> until <HH:MM local> — <detail>`.
  - If no active entry existed before: `notify(f"{provider} paused until <time>: {detail}", "Provider paused")`, sets `notified: True`, and `hooks.emit("provider_paused", provider=..., cls=..., until=<iso>, detail=..., db=db, ticket=tid)`. A raising handler is logged by `emit`; the pause holds.
  - Returns `True`; the processor returns at once. `process_answer` keeps the answer ticket's role and does not hand the question to a human.
- **A readable result** (`res is not None`): deletes `s["paused"][provider]` if present, which resets the network steps. Returns `False`.
- **Anything else:** returns `False`; the caller's existing path runs.

**The loop.**

- `loop.next_ticket(paused: frozenset[str] = frozenset())` skips a ready ticket whose role's tool (`C.roles[role]["tool"]`) has `provider_of(tool)` in `paused`. It logs `waiting for <provider> until <HH:MM local>` once per provider and pause, tracked in a module-level `_WAITING: dict[str, str]` (provider → `until`) like `_HELD`. Merges and roles of other providers continue. Roles of kinds without an agent (e.g. `openspec-archive`, `delegate`) are never skipped.
- `loop.run` computes `paused` from `s["paused"]` (active entries) after `load_state()` and before `next_ticket`.

Amended by ADR-0016 (Decision 1): a role may list several tools; a ticket waits only when every listed tool's provider is paused (`kinds.choose_tool(role_tools(rc), paused) is None`), and `_WAITING` logs once per provider set.
- **Expiry at the start of each pass:** `_expire_pauses(s, now)` marks every non-expired entry whose `until <= now` as `expired: True` (keeping `step`), logs `<provider> available again`, emits `provider_resumed(provider=..., cls=...)`, and drops it from `_WAITING`. The idle sleep stays `poll_s`, so a pause ends at most one poll late.

**`orch status`** prints, after its existing output and only when an active entry exists:

```
Paused providers:
  anthropic  quota  until 2026-10-12 16:20 (local)  You've hit your session limit · resets 4:20pm (Europe/Berlin)
```

**`orch unpause [provider]`:** loads the state, deletes the named entry (or all entries, expired ones included), saves, and prints `unpaused <provider>` per deleted entry or `nothing paused`; exit 0 in every case, including an unknown provider name. It is safe while the loop runs because of the per-provider merge, and the loop sees the change at its next pass (it reloads the state every pass). It does not emit `provider_resumed` (the loop does not see an expiry).

**Hook events.** `provider_paused` (kwargs `provider`, `cls`, `until`, `detail`, `db`, `ticket`) and `provider_resumed` (kwargs `provider`, `cls`) join `hooks.EVENTS`. `hooks.emit` catches and logs every handler error, so a hook can never stop the loop or undo a pause.

### 5. `ORCH_RESULT_FILE` names where orch reads the result

- **`run_agent`** passes `ORCH_RESULT_FILE=str(Path(cwd).resolve() / ".orch-result.json")`, the exact file it reads, together with the other `ORCH_*` variables.
- **`agentcli.result_target`** with the variable set (non-empty): uses it after checking that it is absolute, that its name is `.orch-result.json` and that its parent directory exists; otherwise `orch-agent result` writes nothing and exits 2 with `orch-agent result: ORCH_RESULT_FILE <reason>` (`is not absolute`, `does not name .orch-result.json`, `names a missing directory`). The message names the variable and the fixed reason, not the value. **Without the variable** (unset or empty, as in runs of older dispatchers) it keeps the git top-level rule of ADR-0007 Decision 2.
- **Prompts** drop the `cd "$SNAPSHOT" &&` workaround; a hand-written result file in the run's `cwd` keeps working.
- **Safety:** the agent can already write any file the operator can. The variable only tells `orch-agent` the path orch reads; the three checks keep a broken variable from writing elsewhere by accident. orch reads only the file it named; it never reads the variable back.
- **Amendment to ADR-0007 Decision 2:** `orch-agent result` writes to `ORCH_RESULT_FILE` when it is set; the git top-level rule applies only without it. The environment contract table of ADR-0007 Decision 3 gains `ORCH_RESULT_FILE`.

Amended by ADR-0017 (2026-10-14): the same path, from `agents.result_path(cwd)`, is also the prompt placeholder `$RESULT_PATH` and the `{path}` in `CONTINUE_MSG` and `REPAIR_MSG`, and bundled prompts name the hand-written-file way of ADR-0007 next to `$ORCH result`.

### 6. Tool keys and their validation

Two optional per-tool keys in `[tools.<name>]`:

- **`agent`**: a registered strategy name. Default (`config.tool_strategy(tool)`): `claude-code` when the base name of `cmd[0]` (`os.path.basename`, also splitting on `\`) is `claude` or `claude.exe` (case-insensitive for `.exe`), else `generic`.
- **`provider`**: whose capacity the tool uses; tools of one provider pause together. `config.tool_provider(tool)` returns the key's value or `None`; `strategies.provider_of(tool)` applies the defaults (`anthropic` for `claude-code` via `default_provider`, else the tool's name). The split keeps `config` free of the registry, which lives above it in the dependency order.

**At load** (`Config.load`, also on reload): `agent` and `provider`, when present, must be non-empty strings (`orch.toml: [tools.<name>] agent must be a non-empty string, got <value!r>`); for a tool whose `tool_strategy` is `claude-code`, no element of `cmd` may equal `--session-id`, `--resume`, `-r`, `--continue` or `-c`, or start with `--session-id=` or `--resume=` (`orch.toml: [tools.<name>] cmd must not contain <flag>: orch passes the session flags itself`). Each raises `ConfigError`: exit 2 at start, and a reload logs `config reload failed` and keeps the old configuration.

**Unknown names** can be judged only after plugins are loaded. `strategies.validate_strategies(cfg: Config) -> None` raises `ConfigError` (`orch.toml: [tools.<name>] agent names an unknown strategy <value!r>; known: <sorted names>`):

- `cli.main` calls it after `load_plugins()` (exit 2);
- `Config.reload_if_changed` runs it on the freshly loaded config **before** replacing the current one, through a module-level list `config.POST_LOAD_CHECKS: list[Callable[[Config], None]]` that `strategies` appends to at import. A failing check is a failed reload (logged, old config kept). `config` imports nothing new.

`preflight` is unchanged: it still resolves `cmd[0]`.

**Amendment to ADR-0007 Decision 4:** `unpause` joins the refused set, which becomes `{"run", "plan", "approve", "answer", "notify", "unpause"}`. `orch status` stays allowed.

## Rejected alternatives

- **Message patterns in `orch.toml`.** Operator-written regexes matched against agent output widen REQ-6's matching surface for no gain: the messages are per CLI, not per workspace, and need tests with the observed literals (Decision 1).
- **One function with `if agent == "claude"` branches.** Part 2 adds two CLIs, and plugins could not add any (Decision 1).
- **Counting free reruns in the ticket state across loop passes.** An immediate rerun keeps the worktree, session and context hot, and needs no new state or counter-reset rules (Decision 3).
- **A `needs-human` label per waiting ticket.** A session limit would flood the human with labels that clear themselves hours later. The pause is one fact about a provider, so it is shown once (Decision 4).
- **Searching upwards for the snapshot root** in `orch-agent result`. It depends on the directory layout (Decision 5).
- **A result directory instead of a file path.** One more convention to keep in sync between orch and `orch-agent` (Decision 5).

## Consequences and risks

- **Risk: Claude Code changes its message wording.** The run falls through to `agent`, today's behaviour. The log and `orch status` show the class, so a missing pattern is visible; a new text is added with its observed literal.
- **Risk: `--resume` in `-p` mode behaves differently from the help text, or `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` does not stop background Bash.** Both are covered by fakes in tests; a real run is a manual check by the user after merge (AGENTS.md must-do 6). Meanwhile a tool can be set to `agent = "generic"`.
- **Risk: a steered agent prints the limit text.** It counts only as the sole stdout line and without a readable result file, so the agent must give up its whole run. The effect is visible in `orch status`, capped at 8 days and ended with `orch unpause`.
- **Risk: an immediate continuation repeats a broken run.** Exactly one free rerun per call; the second outcome counts. One call may take up to `2 × timeout_s`.
- **Risk: the timezone database is missing on Windows.** One-hour pauses repeat until the limit resets; that costs a few runs without attempts per hour, not attempts.
- **New contract surfaces (additive):**
  - two optional tool keys, `agent` and `provider`;
  - two hook events, `provider_paused` and `provider_resumed`;
  - the agent environment variable `ORCH_RESULT_FILE`, and `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` for `claude-code` tools;
  - the state fields `s["paused"]` and `st["session"]`, which older versions ignore;
  - the command `orch unpause`;
  - the plugin decorator `@hooks.strategy` and the `Strategy`/`Failure` interface;
  - in the fake agent (`tests/fakes/agent`): `--session-id X` / `--resume X` anywhere in argv, the prompt store `<tempdir>/orch-fake-sessions/`, and the prompt markers `FAKE_FAIL: quota|network|unfinished|protocol` and `FAKE_FAIL_ALWAYS`.
- **BREAKING (behaviour):** existing tools whose program is `claude` switch to `claude-code` automatically: their command gets `--session-id <uuid>`, their environment `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`. The implementation ships a `changed` fragment (`changelog.d/+agent-strategies-claude-code.changed.md`) naming the opt-out `agent = "generic"`. A tool command that already passes a session flag now fails to load, naming the tool. No result-file field changes; nothing is removed.
- **Security:** matched agent output is data only (Decision 2, REQ-6 argument); strategy environment values are code constants and cannot override `ORCH_*` or `BEADS_DIR`; the rerun messages contain only orch's own text; `ORCH_RESULT_FILE` is validated before use and gives the agent no capability it lacked. Requirement text: the epic's security-architect ticket.
- **Hooks:** both new events go through `hooks.emit`, so a plugin hook can never stop the loop or prevent a pause.
- **No new dependency** (ADR-0004): `zoneinfo`, `datetime`, `uuid`, `re` and `dataclasses` are standard library; `tzdata` is not required.

## Implementation guidance

Work packages map to `openspec/changes/agent-strategies/tasks.md`. Packages 2.1, 2.2, 3.1, 3.2, 4.1, 5.1, 5.2, 5.3, 6.1 and 7.1 are `security-sensitive` (they run subprocesses, parse agent output, change the agent environment, plugin registration or the refusal guard); 2.3, 3.3, 4.2, 5.4 and 6.2 are docs-only; loop behaviour is proved end to end in `tests/test_flow.py` with the fakes.

**Touch points:**

| File | Change |
|---|---|
| `src/beads_orch/strategies.py` (new) | `Failure`, `Strategy`, `Generic`, `ClaudeCode`, `parse_reset`, `sanitise(line) -> str`, `provider_of`, `validate_strategies`, registration of the built-ins |
| `src/beads_orch/hooks.py` | `STRATEGIES`, `strategy(name)`; `EVENTS` gains `provider_paused`, `provider_resumed` |
| `src/beads_orch/failures.py` | `classify_agent` implements the seven-step order (signature below) |
| `src/beads_orch/agents.py` | `run_agent` uses the strategy, session id, `ORCH_RESULT_FILE`, free rerun, `meta` fields; `CONTINUE_MSG`, `REPAIR_MSG` |
| `src/beads_orch/kinds.py` | `handle_unavailable`, `NETWORK_STEPS`, `note_run` stores `st["session"]`; the four processors call the helper; final `unfinished` reason from `meta["detail"]` |
| `src/beads_orch/loop.py` | `next_ticket(paused=...)`, `_WAITING`, `_expire_pauses` at the start of each pass |
| `src/beads_orch/state.py` | `"paused"` in `_DICT_SECTIONS` |
| `src/beads_orch/agentcli.py` | `result_target` reads `ORCH_RESULT_FILE` |
| `src/beads_orch/config.py` | `tool_strategy`, `tool_provider`, the load checks, `POST_LOAD_CHECKS` run in `reload_if_changed` |
| `src/beads_orch/cli.py` | `validate_strategies` after `load_plugins()`; `orch status` block; `cmd_unpause`; `"unpause"` in `REFUSED_IN_AGENT_RUN` |
| `src/beads_orch/prompts/*.md` | drop `cd "$SNAPSHOT" &&`; first lines unchanged |

**Signatures:**

```python
# hooks.py
STRATEGIES: dict[str, "Strategy"] = {}


def strategy(name: str):
    """Register a Strategy subclass under name; a second registration replaces the first."""


# failures.py
def classify_agent(
    exc: object,
    returncode: int,
    has_result: bool,
    stderr: str,
    seconds: float,
    *,
    result_error: str | None = None,
    failure: "Failure | None" = None,  # strategy.classify(stdout, stderr), computed only without a readable result
    question_open: bool = False,  # bool(state.q_open_for(db, tid))
    timed_out: bool = False,
    worktree_changed: bool = False,  # Decision 1 git rule, computed only on timeout
) -> str:
    """The class by the seven-step order of ADR-0015 Decision 1; with a readable result
    "agent" as today (callers use the result)."""


# agents.py
def run_agent(db, tool, prompt, cwd, tid, add_dirs=(), *, keep_role_labels=False):
    """(ok, res, meta) of the last actual run; meta gains continued, session, provider, tool, detail
    and, for quota, until (datetime | None)."""


# config.py
def tool_strategy(tool: str, cfg: "Config | None" = None) -> str: ...
def tool_provider(tool: str, cfg: "Config | None" = None) -> str | None: ...


POST_LOAD_CHECKS: list[Callable[["Config"], None]] = []


# strategies.py
def provider_of(tool: str) -> str: ...
def validate_strategies(cfg: "Config") -> None: ...


# agentcli.py
def result_target(cwd: Path, env: Mapping[str, str] = os.environ) -> Path:
    """ORCH_RESULT_FILE when set (checked, ValueError naming the variable), else the git top-level rule."""


# cli.py
def cmd_unpause(a) -> int: ...
```

`run_agent` captures `stdout` (today it only writes it to the log); on a timeout it passes `e.stdout or ""` and `""` to `classify`. The existing callers' tests keep passing because `meta["kind"]` keeps the values `tool` and `agent` with today's meaning and the new values occur only in the new situations.

**Proving tests** (each ticket names its own): table-driven `tests/test_strategies.py` with the observed literals (both limit forms with a fixed `now`, `4:20pm` already passed → tomorrow, `Mars/Olympus` → `None`, a garbled time, 30 days ahead → capped, a limit line after other output, on stderr only, with `\r\n`, a 5000-character line with a tab → ≤ 300 characters without a tab); `tests/test_config.py` for defaults (`claude`, `claude.exe`, `opencode`), `agent = "cursor"` exit 2, a session flag exit 2, a reload with an unknown name keeping the old config, a plugin strategy loading; `tests/test_flow.py` with `FAKE_FAIL` for every class in work, review, plan, replan and answer runs (no attempt for `quota`/`network`, one free rerun for `unfinished`/`protocol`, `FAKE_FAIL_ALWAYS` counting one attempt with "no result file" or the parser error), pause and resume across passes, another provider continuing, a restart during a pause, a raising `provider_paused` handler, `orch unpause` while the loop runs, `--session-id` and `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` in a fake `claude-code` tool's argv and environment and neither for `generic`, a test strategy returning `ORCH_DB` being ignored for that key; `tests/test_agentcli.py` for `ORCH_RESULT_FILE` (from a repo copy below the snapshot root, and the three invalid forms writing nothing).

**Error paths:** an unreadable reset time pauses one hour; a malformed `paused` entry is treated as expired; a failing git call in the worktree rule means "not changed"; a failing hook or notification is logged and the pause holds; an invalid `ORCH_RESULT_FILE` makes `orch-agent result` exit 2 without writing; a strategy whose `classify` raises is caught in `run_agent`, logged as `<tid>: strategy <name> failed: <type>` and treated as `None`; a strategy whose `command` or `env` raises fails the run as `tool` (the configuration cannot start).

**Docs and files to update** (by the implementation): `docs/architecture.md` (module row and dependency line, the agent failure table with the new classes and actions, the agent environment contract with `ORCH_RESULT_FILE`, the pause in the state table, the security model note on output matching); `docs/extending.md` (the `agent` and `provider` keys, writing a plugin strategy with `@hooks.strategy`, the two events and their kwargs, `ORCH_RESULT_FILE`, the Windows `tzdata` note); `README.md` (`orch unpause`, paused providers in `orch status`); the template `src/beads_orch/templates/orch.toml` (commented `agent`/`provider` lines); `tests/fakes/agent` (design Decision 7); changelog fragments `+agent-strategies-tool-keys.added.md`, `+agent-strategies-claude-code.changed.md`, `+agent-strategies-free-rerun.changed.md`, `+agent-strategies-pause.added.md` and `+agent-strategies-result-target.fixed.md`.

## Migration

1. Release, then reinstall. Existing `claude` tools switch to `claude-code`: their command gets `--session-id`, their environment `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`. Workspaces whose tool command already passes a session flag remove it (orch refuses to load and names the tool).
2. Rollback per tool: `agent = "generic"`. Rollback of the release: the old version ignores `s["paused"]` and `st["session"]` (and rejects nothing in `[tools]`: unknown tool keys are ignored).
3. No state migration. Old state files have no `paused` and load unchanged.
4. This workspace's `orch.toml` needs no change; the `codex` tool stays `generic` until part 2.
5. **Manual step for the user after merge:** check a real `claude -p` run once for the session id, `--resume` and background tasks being off (AGENTS.md must-do 6). Copied prompts (`orch prompts --copy`) may drop `cd "$SNAPSHOT" &&`; prompts that keep it still work.
