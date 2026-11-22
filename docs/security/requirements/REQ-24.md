# REQ-24: (free text off the Windows command line — *agent-confinement*, adopted by ADR-0008)

- Class: security
- Risks: R-20
- Blocks release: yes

## Requirement

On Windows the `.cmd` wrapper hands its arguments to cmd.exe, which interprets `%`, `"`, `&`, `\|`,
`^` in them before Python runs. `orch-agent ask` and `backlog` MUST read their free text as **one
JSON object on stdin** when stdin is not a TTY and `--question` (`ask`) / `--title` (`backlog`) is
absent, and MUST NOT read stdin otherwise. Allowed keys exactly: `question` (non-empty string),
`context`, `suggest` (strings), `option` (array of strings, each containing `=`) for `ask`; `title`
(non-empty string), `details` (string) for `backlog`. `--blocks`, `--answerer`, `--from`, `--type`,
`--db` stay arguments and are unknown keys on stdin. Input is read as `sys.stdin.buffer`, decoded
strictly as `utf-8-sig`, parsed with strict `json.loads`. Every check (ADR-0008 Decision 2: empty,
non-UTF-8, non-JSON, non-object, unknown key, missing/empty required key, wrong type, `option`
element without `=`, U+0000 or unpaired surrogate, stdin JSON **and** a free-text option
`--context`/`--option`/`--suggest`/`--details`) MUST run before `C.load`, `load_plugins()` and any
`bd` call, and MUST end with one stderr line `orch-agent <sub>: <problem>` (no full field values)
and exit 2, filing nothing. Valid values MUST reach `cmd_ask`/`cmd_backlog` unchanged (no strip,
escape or truncation beyond today's title cut) through the same Namespace attributes as the argument
form, so the idempotency rule (decision 2026-10-10) holds across both forms. Every bundled prompt's
`$ORCH ask`/`$ORCH backlog` line MUST put all free text on stdin with a quoted `<<'EOF'` heredoc.
The argument forms stay.

Offline, fake `bd`, stdin via `subprocess.run(..., input=…)` or a monkeypatched `sys.stdin` with
`.buffer`; let `T = 'x "&calc&" %PATH% ^ \| y'`.

Yes (adopted; R-20)

## Security test cases

- (a) `ask --blocks B --answerer opus` with stdin
      `{"question": T, "context": T, "option": ["A=" + T, "B=y"], "suggest": "A"}` → exit 0; the
      stored question record has `question == T` and `context == T` byte-identically and
      `options["A"] == T` (`T` has no outer whitespace, which `cmd_ask` would strip from option
      values in either form); the fake `bd` `create` call received the title
      `"Question: " + T[:60]`.
- (b) *Windows only* (`skipif(sys.platform != "win32", reason="cmd.exe wrapper")`): the same as (a)
      through `<data>/bin/orch-agent.cmd` started by
      `subprocess.run([...cmd path, "ask", "--blocks", B, "--answerer", "opus"], input=…)` (argument
      list, no `shell=True`), with `T + " & type nul > marker &"` as the question → the stored
      question equals that string byte-identically, no file `marker` exists in the cwd afterwards
      (no second command ran), and the fake `bd` log has only the calls of (a).
- (c) Each of: stdin `[1]`; `"q"`; `{"question": "q", "blocks": "X"}` (unknown key);
      `{"question": 1}`; `{"question": null}`; `{"question": "q", "option": "A=x"}`;
      `{"question": "q", "option": ["Ax"]}`; `{"question": " "}`; `{}`; empty stdin; invalid JSON;
      bytes `b"\xff"`; `{"question": "a\u0000b"}`; stdin `{"question": "q"}` together with
      `--context c` → exit 2, stderr is one line starting `orch-agent ask:` and does not contain the
      full value, the fake `bd` call log has no `create`/`dep` and the question store is
      byte-unchanged. (c′) `--question q` given while stdin is an open pipe that is never written or
      closed → completes within 10 s using `q`, stdin not read (ADR-0008 Decision 1: with
      `--question` present stdin is ignored, **not** an error). (c″) a UTF-8 BOM before a valid
      object → accepted.
- (d) the same `ask` (same `--blocks`, same stdin object) run twice → exactly one question ticket in
      the fake `bd` and one entry in the question store; the same once in stdin form and once in
      argument form → still one (depends on the `ask` idempotency fix, see below).
- (e) `backlog --from T1` with stdin `{"title": T, "details": T}` → one finding whose title is
      `T[:72]` and whose description starts with `T` byte-identically; the same call again, and the
      same values in argument form → no second finding; the (c) cases adapted to `backlog`
      (`{"title": 1}`, unknown key `"type"`, stdin plus `--details d`, …) → exit 2, stderr starts
      `orch-agent backlog:`, nothing filed.
- (f) rendered bundled prompts: no `--question`, `--context`, `--option`, `--suggest`, `--title`,
      `--details` after `orch-agent ask`/`orch-agent backlog`, and each prompt that calls them
      contains `<<'EOF'`.
