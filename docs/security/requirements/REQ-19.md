# REQ-19: (install fingerprint — *agent-confinement*)

- Class: security
- Risks: R-8, R-13, R-17, R-18, R-22, R-200
- Blocks release: yes

## Requirement

`agents.install_fingerprint()` MUST read stat data and distribution metadata only, never file
content: version, location, `direct_url.json` content, and for a non-editable install
`(path, size, mtime_ns)` of every package file; metadata only for an editable install; package files
only without a distribution. `run_agent` MUST compute it before and after every run; on a
difference, **or when computing the second fingerprint raises**, it MUST raise `InstallChanged` so
that no result is processed, the ticket is set back to `open` with `attempts` unchanged, its
worktree is kept, `needs_human` names the ticket and the changed part, the log says "installation
changed during run of <ticket>", and the loop stops after that ticket. There is no exemption: the
pipeline's own command step never excuses a run (no agent run overlaps a step, REQ-154 (i)).

Offline:

Yes

## Security test cases

- (a) unit with a fake distribution: changed `direct_url.json` → different fingerprint; touched
      package file → different for non-editable, equal for editable; one call on the repo's own
      package < 50 ms;
- (b) flow with the fingerprint monkeypatched to change after the run → ticket `open`,
      `attempts == 0`, log line present, `needs_human` emitted, `orch run` exits after the ticket,
      result not processed;
- (c) the same with the second call raising `FileNotFoundError` → identical outcome, no traceback
      out of `loop.run`;
- (d) no exemption: `tests/unit/test_loop_ticket_job.py` (an `InstallChanged` with a pipeline step
      that changed the installation → `needs_human` and `install-changed`).
