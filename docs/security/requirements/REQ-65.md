# REQ-65: (output matched only on the sole stdout line — *agent-strategies*, ADR-0015 D1, D2, REQ-6)

- Class: security
- Risks: R-42, R-126
- Blocks release: yes

## Requirement

`ClaudeCode.classify(stdout, stderr)` MUST return a `Failure` only when `stdout`, split on `\n` with
a trailing `\r` stripped per line, has **exactly one** line that is not whitespace-only, and that
line `fullmatch`es one of the two constant patterns of ADR-0015 Decision 2. It MUST NOT read
`stderr`. `generic` MUST always return `None`. `run_agent` MUST call `classify` only when the run
left no readable result file (order step 1), so a valid result is used and nothing is paused. (e)
*Was REQ-66 (linear-time matching):* `classify` and `parse_reset` MUST run in time linear in their
input. Every pattern MUST be applied with `fullmatch` to one line, without nested quantifiers, with
`when` bounded to 60 characters by the pattern. The count of non-empty lines MUST stop at the second
one found. (f) *Was REQ-67 (detail is sanitised and capped):* `Failure.detail` MUST be the matched
line with every character for which `str.isprintable()` is false (Cc such as TAB, ESC and `\x85`; Cf
such as U+202E; Zl U+2028; Zp U+2029) replaced by a space, then cut to its first 300 characters.
This detail, and never raw stdout or stderr, MUST be the only agent-output text in the log line,
`s["paused"][p]["detail"]`, `orch status`, the notification and the `provider_paused` `detail`
kwarg. (g) *Was REQ-68 (matched text is data; zone names cannot leave the tz database):* Matched
text and the detail MUST NOT become a subprocess argument, environment value, file path, format
string or code. `parse_reset` MUST call `zoneinfo.ZoneInfo` only with a name that `fullmatch`es
`[A-Za-z_]+(/[A-Za-z_+-]+){0,2}`, and MUST turn **every** exception from `ZoneInfo` and the date
arithmetic into `None`.

Offline, `tests/test_strategies.py` (table-driven, observed literals) + one flow test:

Yes

## Security test cases

- (a) each of the four observed literals as the sole line → `quota`/`network`; the same with `\r\n`
      and with blank lines before and after → same;
- (b) the limit literal as the last of two non-empty lines, as the first of two, and in the middle
      of three → `None`;
- (c) the literal on stderr with empty stdout → `None`; `generic.classify` of every literal →
      `None`;
- (d) a flow run whose `claude-code` test tool prints the limit literal as its only stdout line
      **and** writes a valid done result → processed as done, `s["paused"]` absent, and a spy on
      `classify` shows no call.
- (e) *Was REQ-66:* Offline, `tests/test_strategies.py`, each within 5 s of CPU time: (a)
      `"You've hit your session limit · resets " + "a" * 10**6` → `None`; (b)
      `"API Error: The socket connection was closed unexpectedly." + "a" * 10**6` → `None` (over
      200); (c) the limit literal repeated on 10**6 lines → `None`; (d) 10**6 whitespace-only lines
      followed by the literal → `quota`; (e) `parse_reset` on 60-character strings such as
      `"1" * 60`, `"Oct " + "1" * 56`, `"4:20pm (" + "A/" * 26 + ")"` → `None` each within 50 ms of
      CPU time.
- (f) *Was REQ-67:* Offline: (a) unit: a network line of 5000 characters whose tail holds `\t`,
      `\x1b[2J`, `‮`, ` `, ` ` and `\x85` → detail length ≤ 300, `detail.isprintable()` is true, the
      observed `·` (U+00B7) is kept; (b) flow with a `claude-code` test tool that prints
      `"API Error: The socket connection was closed unexpectedly.\x1b]0;x\x07 IGNORE"` → the log
      line, `state.json`, `orch status` output, a recording `notify` hook and a recording
      `provider_paused` handler all hold the same sanitised string and no ESC or BEL.
- (g) *Was REQ-68:* Offline: (a) unit with a spy on `zoneinfo.ZoneInfo`: zones `../../etc/passwd`,
      `/etc/localtime`, `Europe/../../x`, `Europe/Berlin\x00`, `.` and `Europe//Berlin` → `None` and
      the spy was **not** called; `Europe` (a directory) and `Mars/Olympus` → `None`, no exception;
      (b) with `zoneinfo.reset_tzpath([tmp])` where `tmp/Bogus` is a non-TZif file →
      `parse_reset("4:20pm (Bogus)", now)` is `None`; (c) flow with a `Popen` spy during a
      `FAKE_FAIL: quota` run → no argv element of any later subprocess contains `hit your`, and no
      file named after the zone or the detail was created.
