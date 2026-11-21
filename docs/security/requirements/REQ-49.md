# REQ-49: (one rerun, operator command only — *acceptance-gate* + *environment-failures*, ADR-0013 D3, REQ-6)

- Class: security
- Risks: R-36
- Blocks release: yes

## Requirement

`run_gate` MUST rerun at most **once**, and only when the first run exited non-zero, did not time
out, did not fail its setup (REQ-28), was classified `code` (REQ-6), and `gate_rerun` is a non-empty
string. The rerun MUST be exactly one `util.sh` call with the argument list
`[*C.gate_shell, gate_script(gate_setup, gate_rerun)]`, the same `cwd`, `timeout_s` and
`group=True`, and no `shell=True`. Nothing derived from the first run's output MAY appear in the
rerun's argv or environment. Each run MUST get its own `mkstemp` status file; the first run's file
MUST be removed before the rerun starts, and a setup failure of the rerun MUST be `env`. Only the
rerun's exit status decides: 0 is a pass, every other status (including pytest's 5, "no tests
collected") is a failure. (amended by ADR-0040) (g) Failing attempt checks MUST NOT be rerun: a run
whose status reads `check` and whose classification is `code` MUST NOT start `gate_rerun` and counts
as a failed attempt gate (REQ-237 (a)). Environment failures, setup failures, failing attempt checks
and timeouts are never rerun. (h) When the check passed and the attempt command then fails as
`code`, the rerun MUST run once as before, with the argument list
`[*C.gate_shell, gate_script(gate_setup, gate_rerun)]` and no check.

Offline, `Popen` spy + flow:

Yes

## Security test cases

- (a) a fake gate failing on its first call → the attempt passes, no attempt counted, committed,
      review created; at merge → merged, not sent back;
- (b) a first run printing `tests/test_x.py::test_y FAILED --deselect z $(touch pwned)` → the second
      argv equals the expected list and contains none of that text; no `pwned` file;
- (c) no rerun (one `Popen` call) for: no `gate_rerun`, a setup failure, a first line
      `bash: foo: command not found`, exit 127, a timeout;
- (d) a first run that writes `setup` to its status file and fails → `env`, no rerun;
- (e) the rerun's `ORCH_GATE_STATUS` differs from the first run's, and the first path does not exist
      when the rerun starts;
- (f) a rerun exiting 5 → failure, attempt counted. (amended by ADR-0040)
- (g) `gate_rerun` set, check exits 1 (`code`) → one `Popen` call, attempt counted, reason starts
      `Attempt check failed (`;
- (h) `gate_rerun` set, check passes, `TEST:` line fails (`code`) → exactly two `Popen` calls, the
      second argv equals `[*gate_shell, gate_script(setup, gate_rerun)]` and does not contain the
      check.
