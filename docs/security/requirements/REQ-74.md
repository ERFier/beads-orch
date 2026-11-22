# REQ-74: (session ids never cross runs — *agent-strategies*, ADR-0015 D2, D3)

- Class: security
- Risks: R-45
- Blocks release: yes

## Requirement

`run_agent` MUST create a fresh `uuid.uuid4()` per call, pass it as one argv element after
`--session-id`, and pass `--resume <that id>` only for that call's free rerun (without
`--session-id`). `st["session"]` MUST be write-only: no code path may read it, or any other stored
id, to choose a session. A `generic` tool MUST get no session flag. (e) *Was REQ-86 (a switch is a
fresh run):* When the chosen tool differs from the ticket's `st["session"]["tool"]`, the processor
MUST log `<tid>: switching <old> → <new>` once and call `run_agent` with the chosen tool only. The
run MUST start fresh: a new `uuid4` after `--session-id` and no `--resume` for `claude-code`, and no
session flag for `codex`/`generic`. It MUST use the same worktree and a prompt built as for any run
(`ticket_context`), with nothing from the previous tool's output or session store. It MUST count no
attempt. The free rerun of one `run_agent` call MUST use that call's tool. (f) *Was REQ-90 (the
codex strategy never resumes and never reads its output; amended by ADR-0100):* `Codex` MUST have
`sessions = False`, `env() == {}` and a `classify` that returns `Failure(quota)` only when the last
meaningful line of stdout, or separately of stderr, equals a constant literal from the fixed codex
table `CODEX_QUOTA_LITERALS` with `==`. Per stream, after removing a trailing CR per line, the walk
back from the end skips empty lines, full hook-trace lines of the form `hook: <Event>` or
`hook: <Event> Completed`, and codex's footer only in the exact shape of a line `tokens used`
followed (after optional empty lines) by one line that fully matches `[0-9][0-9,]*`; nothing before
that line is read. The table currently holds one entry:
`ERROR: Your workspace is out of credits. Ask your workspace owner to refill in order to continue.`
Every other input returns `None`. `command` MUST return the configured `cmd` with only `{prompt}`
filled in, whatever session id or resume flag it is given: never `resume`, `--last`, a session id or
`--json`. Continuation and repair MUST be fresh runs (REQ-70). No code may read a session id from
codex output; doing so later needs its own REQ-6 rule (anchored, header line only, UUID `fullmatch`,
same call only) and an ADR. `config._strategy_name` MUST map a program base name `codex` or
`codex.exe` (case-insensitive `.exe`) to `codex`, and nothing else.

Offline flow with an argv-recording `claude-code` test tool:

Yes

## Security test cases

- (a) a work run, a second work run of the same ticket and its review run → three distinct UUID4s
      after `--session-id`, no `--resume`;
- (b) `state.json` seeded with `st["session"] = {"tool": t, "id": U0}` → no argv contains `U0`;
- (c) `FAKE_FAIL: unfinished` → the second argv contains `--resume <first id>` and no
      `--session-id`;
- (d) the same tool with `agent = "generic"` → no argv contains `--session-id` or `--resume`.
- (e) *Was REQ-86:* Offline flow with an argv-recording fake under `t-claude`
      (`agent = "claude-code"`, provider `anthropic`) and `t-codex` (`agent = "codex"`, provider
      `openai`), role `tools = ["t-claude", "t-codex"]`: (a) `FAKE_FAIL: quota` on `t-claude` → the
      next run is `t-codex`, its argv has no `--resume`, `--session-id`, `resume` or `--last`, its
      cwd equals the first run's worktree, `attempts == 0`, the log has
      `switching t-claude → t-codex`; (b) `FAKE_FAIL: unfinished` once under `t-codex` → the second
      start is `t-codex` again and its prompt ends with the `## Previous run` section; (c) list
      order reversed, `openai` paused, `st["session"] = {"tool": "t-codex", "id": None}` → the
      `t-claude` argv has a `--session-id` uuid that differs from every uuid in `state.json`, and no
      `--resume`.
- (f) *Was REQ-90:* Offline, `tests/test_strategies.py` + `tests/test_flow.py`: (a)
      `Codex().command(["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"], "P", session="U", resume=True)`
      → exactly that list with `P`; `env() == {}`; (b) `classify` of `session id: 0f8c…`, the four
      observed Claude literals and `ERROR: You've hit your usage limit` as the sole line → `None`;
      the codex out-of-credits literal as the last meaningful line (copies above it, hook-trace
      lines, and the exact `tokens used` footer aside), in stdout or stderr → `Failure(quota)`,
      including a banner and prompt echo before it and exec output before it (the trimmed review-run
      stderr shape); with another non-hook line after it, a `tokens used` line with a non-numeric
      count, a count line without `tokens used`, a usage-limit line after it, leading-only text,
      another case, or a Claude literal → `None` (ADR-0100); (c) flow with a codex test tool that
      prints `session id: <uuid of another run>` first and then follows `FAKE_FAIL: unfinished` →
      the second argv contains no uuid from stdout, no `resume` and no `--last`, its prompt ends
      with `## Previous run`, and `st["session"]["id"] is None`; (d) `codex`, `/usr/bin/codex` and
      `C:\x\codex.EXE` → `codex`/`openai`/`gpt`; `C:\x\CODEX.EXE`, `Codex`, `codex-wrapper` and
      `codexx` → `generic`.
