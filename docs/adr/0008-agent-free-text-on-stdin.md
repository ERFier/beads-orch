# ADR-0008: Free-text fields of `orch-agent ask` and `backlog` on stdin

Status: Accepted · Date: 2026-10-10 · Amends ADR-0007 (Decision 1, subcommand arguments) · Builds on ADR-0004

## Context

ADR-0007 Decision 1 gives agents the generated wrapper `<data_dir>/bin/orch-agent`, and on Windows also `orch-agent.cmd`, whose fixed template is `@"<sys.executable>" -m beads_orch.agentcli %*`. Its subcommands `ask` and `backlog` "take the same arguments as `orch ask` and `orch backlog`". Today those are (`src/beads_orch/cli.py`):

- `ask --blocks ID` (required) `--question TEXT` (required) `--context TEXT` `--option K=TEXT` (repeatable) `--suggest K` `--answerer {opus,human,system}` `--db NAME`
- `backlog --title TEXT` (required) `--details TEXT` `--from ID` `--type {task,bug,feature,chore}` `--db NAME`

On Windows an agent whose shell is `cmd.exe` or PowerShell starts `orch-agent.cmd`. cmd.exe parses the batch file's arguments before Python sees them, and `%*` substitutes them into a command line that cmd.exe parses again. `%VAR%`, `"`, `&`, `|` and `^` in an argument can expand a variable, end the quoted string, or run a second command. The free text an agent puts into `--question`, `--context`, `--option`, `--suggest`, `--title` and `--details` often comes from ticket text, spec text or tool output (the agent-input zone of `docs/security/threat-model.md`). No quoting the agent could apply holds for every input, and the wrapper cannot undo cmd.exe's parsing. This is risk **R-20** (score 6, "Mitigate (recommended)"), and the mitigation is the recommended requirement **REQ-24**:

> `orch-agent ask` and `backlog` SHOULD accept their free-text fields (question, context, title, details) from stdin, and the bundled prompts SHOULD use that form, so untrusted text never passes through cmd.exe argument parsing. Argument forms stay for compatibility.

Standard input reaches the Python process unchanged through a batch file. `orch-agent result` already takes its JSON object from stdin when stdin is not a TTY and no `--status` is given (agent-hardening design Decision 7, REQ-17), and the bundled prompts will call it as `$ORCH result <<'EOF' … EOF` (design Decision 9, task 6.3). This ADR applies the same pattern to `ask` and `backlog`.

ADR-0007 is accepted and therefore immutable. A changed input contract is a decision, not a typo fix, so it gets this ADR. It amends only the "Subcommands" bullet of ADR-0007 Decision 1. Decisions 2–4 of ADR-0007 are unchanged.

Project decision 2026-10-10 (no ADR) applies: every side effect an agent triggers through orch must be idempotent.

The role rule "prefer a hook over a change to the loop" does not apply, because this does not change the loop. The change is limited to argument handling in `agentcli`.

## Decision

### 1. Stdin shape: one JSON object; identifiers and choices stay arguments

`orch-agent ask` and `orch-agent backlog` read **one JSON object from stdin** when both of these hold:

- stdin is not a TTY (`not sys.stdin.isatty()`), and
- the subcommand's required free-text option is absent: `--question` for `ask`, `--title` for `backlog`.

Otherwise they do not read stdin at all, and the argument form works exactly as today. This is the rule `orch-agent result` uses with `--status`. When the required option is given, orch never reads stdin, so an agent harness that leaves stdin as an open pipe cannot block an argument-form call.

**Allowed stdin keys** (exact names, all others are errors):

| Subcommand | Key | JSON type | Required | Same as |
|---|---|---|---|---|
| `ask` | `question` | string, not empty after `strip()` | yes | `--question` |
| `ask` | `context` | string | no (default `""`) | `--context` |
| `ask` | `option` | array of strings, each containing `=` | no (default `[]`) | `--option`, one element per occurrence, same order |
| `ask` | `suggest` | string | no (default `""`) | `--suggest` |
| `backlog` | `title` | string, not empty after `strip()` | yes | `--title` |
| `backlog` | `details` | string | no (default `""`) | `--details` |

**These always stay arguments and are never read from stdin:** `--blocks`, `--answerer` and `--db` for `ask`, and `--from`, `--type` and `--db` for `backlog`. They are identifiers rendered from placeholders (`$TICKET`) or choices that argparse checks, never free text. Keeping them on the command line keeps the prompt line readable: it shows which ticket and which answerer are involved. On stdin these names count as unknown keys (Decision 2).

The key is `option`, not `options`, to match the repeatable `--option`. Each element keeps the `K=text` form, so `cmd_ask` splits it exactly as it splits the argument form.

Worked examples (the forms the bundled prompts use, Decision 3):

```sh
$ORCH ask --blocks $TICKET --answerer opus <<'EOF'
{"question": "One concrete question in one sentence",
 "context": "File/function and why it is unclear",
 "option": ["A=first possibility", "B=second possibility"],
 "suggest": "A"}
EOF

$ORCH backlog --from $TICKET <<'EOF'
{"title": "Short imperative title", "details": "What you noticed and where"}
EOF
```

`orch ask` and `orch backlog`, the human commands in `cli.main`, do not change. They keep `required=True` and never read stdin. On Windows they run through pip's or pipx's `.exe` launcher, which cmd.exe does not reparse, and humans type their own text.

### 2. Validation and errors: exit 2, nothing filed

All checks run in `agentcli` **before** `C.load`, `hooks.load_plugins()` and `cli.cmd_ask`/`cmd_backlog`. A rejected call has therefore called no `bd` command, filed no ticket, written no question to the store and sent no notification. Every error is written to stderr as one line, `orch-agent <sub>: <problem>`, followed by exit status `2`, the argparse convention. Error messages may echo the excerpt (below) and key names, never full field values.

| Case | Message `<problem>` |
|---|---|
| Required option absent and stdin is a TTY | `--question is required, or pipe a JSON object on stdin` (or `--title …` for `backlog`) |
| stdin empty or only whitespace | `stdin is empty; expected a JSON object or --question` (`--title` for `backlog`) |
| stdin is not valid UTF-8 | `stdin is not valid UTF-8 (byte N)` |
| stdin is not valid JSON | `stdin is not valid JSON: <msg> (line L column C): <excerpt>` |
| stdin JSON is not an object | `stdin must be a JSON object, got <array\|string\|number\|boolean\|null>` |
| Unknown key | `unknown key(s) on stdin: <k1>, <k2>; allowed: question, context, option, suggest` (`title, details` for `backlog`); keys sorted, each shown as `repr()` and cut to 40 characters |
| Required key missing or empty | `stdin needs a non-empty "question"` (`"title"` for `backlog`) |
| Wrong type: a string key holds a non-string (including `null`), `option` is not an array, or an `option` element is not a string | `"<key>" must be a string` / `"option" must be an array of strings` |
| An `option` element without `=` | `"option" element N must look like "K=text"` (N counts from 1) |
| A string holds U+0000 or an unpaired surrogate (`s.encode("utf-8")` raises) | `"<key>" contains a character that cannot be passed on` |
| JSON on stdin **and** a free-text option of the same subcommand on the command line (`--context`, `--option`, `--suggest` for `ask`; `--details` for `backlog`) | `free text must come either from stdin or from options, not both: <option names>` |

The last case can only happen when the required option is absent. When it is given, stdin is not read (Decision 1). orch never merges the two sources, and neither source overrides the other.

**Reading and decoding:** `sys.stdin.buffer.read()`, decoded with `"utf-8-sig"`. A leading BOM, which PowerShell may write, is dropped. Strict decoding is used, and `UnicodeDecodeError.start` gives `N`. JSON's `\uXXXX` escapes give agents an ASCII-only way to send any text.

**Parse error shape** (the same as `orch-agent result`, REQ-17): from `json.JSONDecodeError e`, the message is `e.msg`, `e.lineno` and `e.colno`, and the excerpt is `e.doc[max(0, e.pos - 20) : e.pos + 20]` (at most 40 characters) rendered with `repr()`, so control characters show as escapes and the message stays one line. `json.loads` runs in its default strict mode, so a raw control character inside a string is a parse error, exactly as for `result`.

Whitespace and length: valid values pass to `cmd_ask`/`cmd_backlog` unchanged, without stripping, truncating or escaping. These functions already cut titles (`Question: {question[:60]}`, `title[:72]`). Size is bounded by the run's timeout and the disk, as for `result` (R-23, accepted).

**Idempotency unchanged.** Once validated, the stdin values are placed into the same `argparse.Namespace` attributes (`question`, `context`, `option`, `suggest`, `title`, `details`) that the argument form fills, and the same `cli.cmd_ask`/`cmd_backlog` runs. A stdin call and an argument call with the same values are the same input. `backlog`'s reuse of an existing finding (beads-orch-xgb.2.5) applies to both forms and to mixed replays (one form first, the other on the replay). The planned "ask files a question once per ticket" rule (decision 2026-10-10) must key on these Namespace values, not on how they arrived. A rejected call files nothing, so a corrected retry files exactly once.

### 3. Bundled prompts move every free-text field to stdin; argument forms stay

Every `$ORCH ask` and `$ORCH backlog` line in the bundled prompts (`src/beads_orch/prompts/`) changes to the stdin form of Decision 1. **All** free text moves: `--question`, `--context`, every `--option`, `--suggest`, `--title`, `--details`. Only `--blocks $TICKET`, `--answerer …`, `--from $TICKET` and `[--type bug]` stay on the command line. The heredoc delimiter is quoted (`<<'EOF'`), as in the `result` form of design Decision 9, so the agent's shell expands nothing inside the JSON.

Lines that change (as of `develop` at 8594ff3; the implementing ticket re-greps for `$ORCH ask` and `$ORCH backlog` and converts every hit):

| Prompt | Line(s) | Today | After |
|---|---|---|---|
| `worker.md` | 23–28 | `ask --blocks $TICKET --question … --context … --option "A=…" --option "B=…" --suggest A --answerer opus` | `ask --blocks $TICKET --answerer opus <<'EOF'` + object with `question`, `context`, `option`, `suggest` |
| `worker.md` | 32 | `backlog --from $TICKET --title … --details … [--type bug]` | `backlog --from $TICKET [--type bug] <<'EOF'` + object with `title`, `details` |
| `tester.md` | 10 | `backlog --from $TICKET --title … --details …` | stdin form with `title`, `details` |
| `tester.md` | 11 | `ask --blocks $TICKET --question … --answerer opus` | stdin form with `question` |
| `planner.md` | 16 | `ask --blocks $TICKET --question … --answerer system` | stdin form with `question` |
| `replanner.md` | 7 | `ask … --question --context --option ×2 --suggest A --answerer opus\|system` | stdin form, all four keys |
| `architect.md` | 16 | same, `--answerer human\|system` | stdin form, all four keys |
| `system-architect.md` | 15 | same, `--answerer human` | stdin form, all four keys |
| `system-planner.md` | 20 | same, `--answerer human` | stdin form, all four keys |
| `security-architect.md` | 18 | same, `--context "R-ID, score, reasoning"`, `--option "B=accept"` | stdin form, same example texts |
| `system-security-architect.md` | 18 | same, `--option "A=mitigate by ..."` | stdin form, same example texts |

The surrounding prose keeps its meaning. Text that names `--answerer human`/`--answerer system` (for example `worker.md` line 30) stays as it is, because `--answerer` stays an argument. The first line of every prompt and the spec headings (`## Spec Kit input`, `## OpenSpec input`, `## Changes since the last plan`) do not change, so the fake agent still recognises roles.

**The argument forms stay supported.** `orch-agent ask --blocks X --question "…"` and `orch-agent backlog --title "…"` keep working unchanged on every platform, so custom prompts and ADR-0007's promise ("existing `$ORCH ask` and `$ORCH backlog` lines keep working") hold. The argument form is not deprecated. On POSIX shells it is as safe as before. On Windows it is safe only for text without cmd.exe metacharacters, and `docs/extending.md` says so.

## Rejected alternatives

- **Plain text on stdin for one field** (the question or title only). Context, options, suggestion and details would still pass through cmd.exe. Sending several fields as plain text needs a home-made delimiter format, which brings its own escaping rules. JSON is already the format of `result`, and agents already produce it.
- **`--question-file PATH` / `--json-file PATH`.** The agent must first write a temp file. The file can land in the worktree and get committed, needs cleanup after crashes and replays, and adds a second step that can fail between the write and the call. The path is still an agent-chosen string parsed by cmd.exe. Stdin needs no file.
- **An explicit `--stdin` / `--json` switch.** It would be a second convention next to `result`'s implicit rule. With the required option absent nothing is ambiguous, and forgetting the switch would produce a confusing "required" error instead of reading the piped object.
- **Merging stdin with free-text options** (stdin fills gaps, or options override stdin). The precedence would be a hidden rule, and a replay could file different text depending on which source won. Rejected in favour of the "not both" error of Decision 2.
- **Identifiers and choices on stdin too** (`blocks`, `answerer`, `from`, `type`, `db`). Two places for the same field would mean another precedence rule. The argparse `choices` check would have to be duplicated. The prompt line would no longer show the ticket and answerer. These values contain no free text, so cmd.exe parsing is harmless for them.
- **Stdin for the human commands `orch ask`/`orch backlog`.** Their Windows launcher is an `.exe`, not a batch file, and humans type their own text. This would widen a contract with no risk to remove. It can be added later without breaking anything.
- **Stdin as the only form** (dropping the free-text arguments). This breaks every custom prompt and ADR-0007 Decision 1's compatibility promise for a risk that exists only on Windows with a cmd/PowerShell agent shell.
- **Escaping in the `.cmd` wrapper, or a PowerShell `.ps1` wrapper.** By the time the batch file runs, cmd.exe has already parsed `%*`, and no escaping inside the wrapper can recover the original text. A `.ps1` wrapper depends on the execution policy, is not found from cmd.exe, and has its own quoting rules for native commands.

## Consequences

- **No new module, configuration key, result-file field, event, kind or prompt placeholder.** `orch.toml`, the template `src/beads_orch/templates/orch.toml` and the result file are unchanged. `pyproject.toml` keeps `dependencies = []` (ADR-0004: `json`, `sys` and `argparse` are stdlib). `docs/architecture.md` needs no structural change. The implementing ticket may add "free text also from stdin (ADR-0008)" to the `agentcli.py` row.
- **The input contract of `orch-agent` grows.** This is additive: every call that works under ADR-0007 still works and does the same.
- **Security.** On Windows, untrusted free text no longer passes through cmd.exe once the prompts use the stdin form. This mitigates R-20 and satisfies REQ-24 (a) and (b). The NUL and surrogate checks also remove a crash path: today `subprocess` raises `ValueError` on an embedded NUL inside `bd_create`. Residual risks:
  - Custom prompts and agents that keep the argument form on Windows keep R-20. `docs/extending.md` documents this.
  - PowerShell 5.1's default `$OutputEncoding` can replace non-ASCII characters with `?` before they reach stdin. The text then arrives changed but harmless. `docs/extending.md` recommends `\uXXXX` escapes or PowerShell 7.
  - A stdin read with the required option absent waits for EOF. An agent that pipes nothing into an open pipe is stopped by the run timeout, as for `result` (R-23).
  - The security architect owns R-20's re-scoring in the threat model. This ADR does not edit it.
- **`agentcli` validation code is shared.** `ask`, `backlog` and `result` use one stdin reader and one parse-error formatter, so all three report errors the same way.
- **The fake agent changes with the prompts.** `tests/fakes/agent` still recognises roles by first line, but its scripted `ask` and `backlog` calls use the stdin form. One argument-form call stays, so the compatibility path keeps end-to-end coverage.

## Implementation guidance

Two tickets, in this order. Both are **`security-sensitive`** (they parse agent output and run `bd` through subprocesses). Each uses the repo's full gate as its `TEST:` line, appending only test paths after `python -m pytest -q` to narrow it.

### Ticket A: stdin form in `agentcli` (after agent-hardening task 3.1; before or after 6.1)

Files: `src/beads_orch/cli.py`, `src/beads_orch/agentcli.py`, `tests/test_agentcli.py`.

- In `cli.py`, move the argument definitions into two helpers used by both `cli.main` and `agentcli`, so the argument sets cannot drift:

  ```python
  def add_ask_args(x: argparse.ArgumentParser, *, free_text_required: bool = True) -> None: ...
  def add_backlog_args(x: argparse.ArgumentParser, *, free_text_required: bool = True) -> None: ...
  ```

  `cli.main` calls them with the default, which changes nothing for `orch ask`/`orch backlog`. `agentcli` calls them with `free_text_required=False`: `--question`/`--title` get `default=None` instead of `required=True`. The other options keep today's defaults, except that in `agentcli` `--context`, `--suggest` and `--details` default to `None` and `--option` to `None`. The "not both" check can then tell "absent" from "empty". After the check, `None` becomes `""` / `[]`.
- In `agentcli.py`:

  ```python
  ASK_TEXT_KEYS: dict[str, type] = {"question": str, "context": str, "option": list, "suggest": str}
  BACKLOG_TEXT_KEYS: dict[str, type] = {"title": str, "details": str}


  class InputError(Exception):
      """One-line message for stderr; agentcli prints 'orch-agent <sub>: <msg>' and exits 2."""


  def read_stdin_object(sub: str, required_flag: str) -> dict[str, object]:
      """Read sys.stdin.buffer, decode utf-8-sig, json.loads, require a dict. Raises InputError."""


  def json_error(e: json.JSONDecodeError) -> str:
      """'<msg> (line L column C): <repr(excerpt)>', excerpt = e.doc[max(0, e.pos-20):e.pos+20]."""


  def free_text_from_stdin(sub: str, a: argparse.Namespace) -> None:
      """If the required option is absent: read stdin, check keys and types (ADR-0008 Decision 2),
      reject mixing with free-text options, and set the Namespace attributes. Raises InputError."""
  ```

  `result` uses `read_stdin_object` and `json_error` too. Whichever of Ticket A and task 6.1 lands second reuses what the first one added and does not add a second copy.
- Order in `agentcli.main`: parse args → ADR-0007 check of `ORCH_AGENT_CONFIG` → `free_text_from_stdin` (for `ask`/`backlog`) → `C.load(...)`, `hooks.load_plugins()` → `cli.cmd_ask(a)` / `cli.cmd_backlog(a)`.
- Tests in `tests/test_agentcli.py` (offline, fake `bd`, stdin given through `subprocess.run(..., input=…)` or a monkeypatched `sys.stdin` with a `.buffer`):
  1. `ask` with `{"question": "q \"&calc&\" %PATH%", "context": "c", "option": ["A=x", "B=y"], "suggest": "A"}` stores exactly these values (REQ-24 (a)).
  2. `backlog` from stdin, then the same call with the argument form → one ticket (idempotency across forms).
  3. Each row of the Decision 2 table → exit 2, the message substring, and the fake `bd`'s log shows no `create` and the question store is unchanged.
  4. `--question` given with stdin an open pipe that is never closed → returns without reading stdin (test with a timeout).
  5. A UTF-8 BOM before the object is accepted.
  6. *Windows only* (`pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe wrapper")`): the same as (1) through `orch-agent.cmd` started with an argument list → identical stored text, and no second process (REQ-24 (b)).

### Ticket B: prompts, fake agent, docs (after Ticket A and agent-hardening task 6.3)

Files: the prompts listed in Decision 3, `tests/fakes/agent`, `tests/test_prompts.py` (or the prompt test that task 6.3 adds), `docs/extending.md`, `changelog.d/+<ticket>.added.md`.

- Convert every line in the Decision 3 table. Test: for every bundled prompt, the rendered text contains no `--question`, `--context`, `--option`, `--suggest`, `--title` or `--details` after `$ORCH ask`/`$ORCH backlog`/`orch-agent ask`/`orch-agent backlog`, and every prompt that calls `ask`/`backlog` contains `<<'EOF'`. First lines and spec headings stay unchanged (the existing check from 6.3).
- `tests/fakes/agent`: the scripted `ask` (line ~110) and `backlog` (line ~115) send their text as JSON on stdin (`subprocess.run(..., input=json.dumps(obj), text=True)`). One of them is kept in argument form, with a comment saying it covers the compatibility path. `tests/test_flow.py` passes unchanged.
- `docs/extending.md`, in the `orch-agent` section: the stdin form with both examples, the allowed keys, the "not both" rule, a Windows note (prefer stdin with a cmd/PowerShell agent shell; PowerShell: `'<json>' | orch-agent ask --blocks … --answerer …`; use `\uXXXX` for non-ASCII on PowerShell 5.1), and the statement that the argument form stays.
- Changelog fragment, type `added`: "`orch-agent ask` and `orch-agent backlog` accept their free text as a JSON object on stdin; the bundled prompts use it."

## Migration

No `orch.toml`, result-file or stored-data change. Nothing to do on upgrade, and rollback restores today's behaviour.

- **POSIX workspaces:** nothing to do. Custom prompts with the argument form keep working, and the shell passes arguments to Python unchanged.
- **Windows workspaces whose agents run under cmd.exe or PowerShell** (they start `orch-agent.cmd`) and that use **custom prompts** (copied with `orch prompts --copy` or written by hand) should:
  1. find every `$ORCH ask` and `$ORCH backlog` line (and hard-coded `orch-agent ask`/`backlog` lines) in their prompt directory;
  2. move `--question`, `--context`, each `--option`, `--suggest`, `--title` and `--details` into one JSON object on stdin, using the keys of Decision 1, and keep `--blocks`, `--answerer`, `--from`, `--type` and `--db` as arguments;
  3. or simply re-copy the bundled prompts with `orch prompts --copy …` and merge their own edits.

  Prompts that are not migrated keep working, with R-20's residual risk.
- **Windows agents whose shell is bash** (Git Bash, MSYS2) start the POSIX wrapper and are not affected, but the stdin form works for them too.
- **Rollback:** an `orch-agent` from before this change rejects a stdin-form call with argparse's "the following arguments are required: --question" (exit 2, nothing filed). Re-copy the older bundled prompts together with the rollback.
