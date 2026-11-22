# REQ-27: (status file location and lifetime — *acceptance-gate*, ADR-0011 D2)

- Class: security
- Risks: R-25
- Blocks release: yes

## Requirement

Only when `gate_setup` is non-empty, `run_gate` MUST create the status file with
`tempfile.mkstemp(prefix="orch-gate-status-")` in `tempfile.gettempdir()` (random name, `O_EXCL`,
mode `0600`), never under the worktree, close the descriptor, pass the absolute path as
`ORCH_GATE_STATUS` through `extra_env`, and remove the file in a `finally` on pass, failure, timeout
and exception. Without `gate_setup`, no file MUST be created and `ORCH_GATE_STATUS` MUST NOT be in
the gate's environment. An `OSError` from `mkstemp` MUST propagate as a loop error; the gate MUST
NOT run and MUST NOT be reported as passed. (amended by ADR-0040) "Only when `gate_setup` is
non-empty" reads "only when `gate_setup` or the run's attempt check is non-empty"; every other rule
is unchanged. Without both, no file and no `ORCH_GATE_STATUS`. (amended by ADR-0042) "in
`tempfile.gettempdir()`" reads "in the run's own directory below `[workspace] temp_root` (REQ-251)",
which is removed with the file; every other rule is unchanged. (g) *Was REQ-28 (status content
rule):* `run_gate` MUST read the status file **only** when the gate shell exited non-zero, MUST read
at most 64 bytes, and MUST treat the run as a setup failure **only** when the content decoded with
`errors="replace"` and stripped equals exactly `setup`. Any other content (empty, other case, extra
text) MUST leave today's classification unchanged. The content MUST NOT be logged, put into the
cause or history, or echoed. A zero exit status MUST pass the gate whatever the file holds. (h) *Was
REQ-29 (status read is safe against what the gate left):* Reading and removing the status file MUST
neither block nor raise into the loop, whatever the gate left at the path. On POSIX the read MUST
open with `O_NONBLOCK` and read only when `fstat` shows a regular file. A missing path, a
non-regular file and every `OSError` MUST mean "no setup failure". A failed removal MUST be logged,
not raised. Removing a symlink MUST NOT change its target.

Offline, `tempfile.tempdir` monkeypatched to a fresh temp dir:

Yes; case (h): No (recommended; robustness under R-25, no extra ticket — part of task 3.2)

## Security test cases

- (a) a command that writes `"$ORCH_GATE_STATUS"` into a marker → the path's parent is the temp dir,
      not under the worktree, and the committed tree contains no `orch-gate-status-*`;
- (b) *POSIX only*: a command printing `oct(os.stat(p).st_mode & 0o777)` for `p = $ORCH_GATE_STATUS`
      → `0o600`;
- (c) after a passing gate, a setup failure, a command failure, and a timeout (`timeout_s = 1`,
      command `sleep 30`) → no `orch-gate-status-*` left in the temp dir;
- (d) no `gate_setup` and command `test -z "${ORCH_GATE_STATUS+x}"` → passes, and a `mkstemp` spy
      was not called;
- (e) `mkstemp` monkeypatched to raise `OSError` → the error reaches the loop's error handling, the
      shell was not started, the ticket is not marked passed. (amended by ADR-0040)
- (f) no `gate_setup`, `attempt_check_command = "test -n \"$ORCH_GATE_STATUS\""` → passes, the file
      was in the temp dir and is gone after the run; (d) still holds for a run with neither.
- (g) *Was REQ-28:* Offline flow, `gate_setup = "true"`: (a) the command writes each of `""`,
      `SETUP`, `setupx`, `set up`, `setup\nsetup` into `"$ORCH_GATE_STATUS"` and exits 1 → `code`,
      attempt counted; (b) it writes `setup` (and `setup\n`) and exits 1 → `env` hold (the accepted
      effect of R-25: a human looks, the gate never passes); (c) it writes `setup` and exits 0 → the
      gate passes and a spy on the read shows no read; (d) it writes `zz-status-marker-zz` (not to
      stdout) and exits 1 → neither the log nor the history contains the marker.
- (h) *Was REQ-29:* Offline flow, `gate_setup = "true"`, command then `exit 1`: (a)
      `rm -f "$ORCH_GATE_STATUS"` → `code`, no exception, the loop goes on to the next ticket; (b)
      *POSIX only*: `rm "$ORCH_GATE_STATUS" && mkfifo "$ORCH_GATE_STATUS"` → `run_gate` returns
      within 5 s with `code` and the FIFO is gone; (c) `rm` then `mkdir` at the path → `code`, no
      exception, a log line names the failed removal; (d) *POSIX only*: replaced by a symlink to a
      temp file `t` holding `keep` → after the run `t` still exists and still holds `keep`.
