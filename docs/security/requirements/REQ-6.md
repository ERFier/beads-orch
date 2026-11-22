# REQ-6: (failure classifier — *environment-failures*)

- Class: security
- Risks: R-2, R-210
- Blocks release: yes

## Requirement

`classify_gate`/`classify_agent` MUST treat gate/agent output as **untrusted** and decide only from
(i) exit status (`126`/`127` → `env`; an anchored stderr usage-error pattern with no result file and
`seconds < 60` → `tool`) and (ii) the **first non-empty output line** against a fixed anchored regex
— never a scan of the whole output for a bash-style line. An `env`/`tool` verdict MUST route to
`needs_human` (status back to `open`; role, attempts and findings unchanged): a human looks. It MUST
NEVER be a silent accept and MUST NEVER count an attempt, escalate or reopen. When the signal is
ambiguous the classifier MUST answer `code`/`agent` (today's behaviour). (e) *Was REQ-34 (classifier
names the configured shell literally):* `classify_gate(returncode, output, shell=…)` MUST build its
first-line pattern from the basename of the configured `gate_shell[0]` passed through `re.escape`,
with a trailing `.exe` stripped case-insensitively and re-allowed as `(\.exe)?`; the pattern MUST
stay anchored at both ends and MUST be applied to the first non-empty output line only (REQ-6). The
default `shell="bash"` MUST classify exactly as today.

Offline:

Yes

## Security test cases

- (a) a gate whose tests fail while its **first** line is a bash-style
      `… : No such file or directory` → `code` (attempt counted), because the exit status is not
      126/127 and the pattern line is not the gate's own first line;
- (b) exit 127 / "command not found" first → `env`, needs-human, `attempts == 0`;
- (c) an `OSError` starting the tool, and `error: unexpected argument` with no result file under 60
      s → `tool` → needs-human naming the tool, no escalation; the same text after 120 s → `agent`
      (counted);
- (d) empty/ambiguous output → `code`.
- (e) *Was REQ-34:* Offline, `tests/test_failures.py`: (a)
      `classify_gate(1, "zsh: line 1: x: command not found", shell="/usr/bin/zsh") == "env"`; (b)
      the same text as the second non-empty line after `ok` → `code`; (c)
      `shell="C:\\Git\\bin\\bash.exe"` (on Windows) / `shell="bash.exe"` →
      `bash.exe: x: No such file or directory` is `env`; (d) `shell="/opt/b.sh"` →
      `bxsh: x: command not found` is `code` and `b.sh: x: command not found` is `env`; (e)
      `shell="/opt/.*"` → `anything: x: command not found` is `code`;
- (f) every existing REQ-6 case passes unchanged with the default.
