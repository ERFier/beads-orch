# Proposal

## Why

orch treats almost every agent run that ends without a usable result as a failed attempt, so outages and usage limits burn the queue. `failures.classify_agent` knows two classes: `tool` (the program cannot start or rejects its command line) and `agent` (everything else). It decides from the exit code, whether a result file exists, run time and the first stderr line, and it does not know which coding agent ran.

The run logs in `.orchestra/logs` show what that costs:

- **Usage limits:** 46 runs ended with Claude Code's one-line message `You've hit your session limit · resets 4:20pm (Europe/Berlin)` (26) or `You've hit your weekly limit · resets Oct 11, 12pm (Europe/Berlin)` (20). Each counted as a failed attempt, so tickets escalated and ended at `needs-human`. The escalations had to be undone by hand three times (notes of `beads-orch-q5p`, `782.23`, `dwb.3`). The statistics count these as "no reply" runs: 44 in `782` and `xgb`.
- **Network:** 6 runs ended with `API Error: Unable to connect to API (ConnectionRefused)` or `API Error: The socket connection was closed unexpectedly…`. Each counted as an attempt.
- **Runs that ended too early:** several runs exited with a last message such as "I'll wait for the background task's completion notification" and no result file (`6rs.1`, `7gh.2`, `782.23`, `782.77`). `claude -p` ends its turn while a background `pytest` still runs. The work in the worktree was often finished, but the run counted as failed, and the next attempt started from scratch. `782.23` also timed out 12 s before finishing with substantial changes in the worktree.
- **Invalid result files:** since `agent-hardening` orch reports them precisely (`result file invalid: … (line 3 column 41)`), but a run that finished its work still counts as failed for one malformed JSON line (`6rs.6`).
- **Result file in the wrong place (`beads-orch-u2x`):** plan, replan and answer runs start in the snapshot root, which is not a git work tree, but each repo copy below it is. An agent that `cd`s into a copy and runs `orch-agent result` writes the file into that copy, where orch never reads it. The prompts work around this with `cd "$SNAPSHOT" && $ORCH result`.

This change is part 1 of candidate `beads-orch-w0w`. Part 1 covers what the queue loses most today: failure classes, a strategy for Claude Code, pausing and resuming, and the result target. Part 2 (several tools per role, codex, opencode) is a separate change built on this one.

## What Changes

**Agent strategies**

- A **strategy** per coding agent describes how orch talks to that CLI. Strategies are in a registry, like run kinds and spec formats, and plugins can register more. A strategy:
  - recognises the agent's failure messages on the first and last non-empty output lines;
  - adds environment variables to the run;
  - starts a run with a session id chosen by orch and can resume that session.
- **Built-in strategies:**
  - `claude-code`: the observed limit and network messages above. It sets `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, starts with `--session-id <uuid>` and resumes with `--resume <uuid>`.
  - `generic`: no message patterns, no resume. This is today's behaviour.
- **Two new optional keys per tool in `orch.toml`:**
  - `agent`: the strategy, `claude-code` or `generic`. Default: `claude-code` when the command's program is `claude`, otherwise `generic`.
  - `provider`: whose capacity the tool uses. Default: `anthropic` for `claude-code`, otherwise the tool's own name. Tools of one provider pause together.
  - Both are validated at load and on reload.
- Strategies contain **only observed messages.** Anything else falls through to today's classification until it has been seen.

**Failure classes and what orch does**

Every run kind is covered: work, review, plan, replan and answer.

| Class | When | What orch does |
|---|---|---|
| `quota` | the strategy recognises a usage-limit message | No attempt. orch pauses the provider until the stated reset time. When the time cannot be read, it pauses for one hour. A reset more than 8 days ahead is capped. |
| `network` | the strategy recognises a connection message | No attempt. orch pauses the provider for 1, 2, 5, then 15 minutes on consecutive network failures. The steps reset after a run with a result. |
| `unfinished` | no result file, and either exit status 0, or a timeout with uncommitted changes in a worktree | One free continuation: the same session resumed with a fixed message "finish, run tests in the foreground, write the result", or a fresh run when the strategy cannot resume. A repeat counts as an attempt. |
| `protocol` | a result file that cannot be read | One free repair run: the session resumed with the parser error. A repeat counts as an attempt with the parser error. |
| `tool` | as today | `needs-human` naming the tool, no attempt. |
| `agent` | everything else | A failed attempt, escalation as today. |

- **While a provider is paused:**
  - Tickets whose role uses it stay `open` and wait. Other roles keep running.
  - orch logs the pause once, notifies once, and emits the new hook events `provider_paused` and `provider_resumed`.
- **The pause is stored in `state.json`,** so it survives a restart.
  - `orch status` lists paused providers with their class, end time and the matched message.
  - A new command `orch unpause [<provider>]` ends a pause early, for example after a plan upgrade.
- **Detail text:** log lines, `needs-human` reasons and `orch status` show the class and a short detail, for example `quota anthropic until 16:20`. The detail is the matched line, capped at 300 characters with control characters replaced, or a fixed text such as "no result file". The full output stays in the run's log file only.

**Result target (`beads-orch-u2x`)**

- orch passes the absolute path where it reads the result file as `ORCH_RESULT_FILE`. `orch-agent result` writes there, from any working directory.
- Without the variable, as in older runs, it keeps writing to the git top level of the working directory.
- A hand-written result file keeps working.
- The workaround `cd "$SNAPSHOT" &&` is removed from the bundled prompts.

**Records**

- **ADR-0015** records:
  - the strategy interface;
  - the failure classes and their actions;
  - the pause state;
  - the session id;
  - `ORCH_RESULT_FILE`, which amends ADR-0007 Decision 2.
- Docs, the template `orch.toml` and changelog fragments are updated.

## Capabilities

### New Capabilities

- `agent-strategies`:
  - the strategy registry;
  - the `agent` and `provider` tool keys and their defaults;
  - the session id and resume;
  - the environment a strategy adds;
  - the security rules for matching agent output.
- `agent-failure-handling`:
  - the failure classes and the action for each, in every run kind;
  - the free continuation and repair run;
  - provider pause and resume, with `orch status`, `orch unpause` and the hook events.

### Modified Capabilities

- `agent-result`:
  - `orch-agent result` writes to the run's result path.
  - An unreadable result file first gets a repair run; only a repeat is a failed attempt with the parser error.

## Impact

- **Code:**
  - `failures.py` (classes);
  - a new strategy module with the `claude-code` and `generic` strategies;
  - `agents.run_agent` (command and environment from the strategy, session id, free rerun, `ORCH_RESULT_FILE`);
  - `kinds.py` (every processor handles `quota` and `network` by reopening the ticket without an attempt);
  - `loop.next_ticket` (skip roles whose provider is paused);
  - `agentcli.result_target`;
  - `config.py` (tool keys);
  - `hooks.EVENTS` and a registration decorator;
  - `cli.py` (`orch status`, `orch unpause`, refusal guard).
- **State:** a new top-level field `paused` (`{provider: {until, cls, detail, step}}`) and the last session id per ticket. Old state files load unchanged.
- **Agent environment:**
  - new `ORCH_RESULT_FILE`;
  - `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` for `claude-code` tools.
- **Command lines:** `claude-code` tools get `--session-id <uuid>` appended, and resumed runs get `--resume <uuid>`. A tool command that already passes either flag is rejected at load, naming the tool.
- **Behaviour change** (a `changed` fragment): existing `claude` tools switch to the `claude-code` strategy automatically. `agent = "generic"` restores today's behaviour for a tool.
- **Tests:** the fake agent learns `FAKE_FAIL: quota|network|unfinished|protocol`, printing the observed literal texts, and accepts `--session-id` and `--resume`. Strategy tests are table-driven with the observed texts.
- **Out of scope** (part 2, a separate change that depends on this one):
  - several tools per role;
  - the codex strategy and its template command (`beads-orch-32o`);
  - opencode;
  - `throttled` and `auth` classes, until their messages are observed;
  - usage reporting (`beads-orch-8m8`) and run journals (`beads-orch-igz`), which build on the session id.
