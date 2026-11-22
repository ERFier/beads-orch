# REQ-21: (post-run order — *agent-confinement* + *ticket-lifecycle-guard*)

- Class: security
- Risks: R-8
- Blocks release: yes

## Requirement

After every agent run (exit, timeout or interrupt) orch MUST, in this order, end leftovers (REQ-22),
restore the ticket (REQ-20), check the install (REQ-19), and only then read and act on the result.
(b) *Was REQ-72 (per-run hygiene before the rerun):* Each actual run MUST get its own `ORCH_RUN_ID`
and its own log file, and the result file MUST be deleted before it starts. Before the rerun starts,
the first run's leftover scan (REQ-22), ticket restore (REQ-20) and install check (REQ-19) MUST have
finished, in REQ-21 order. An `InstallChanged` from the first run MUST be raised without a rerun.

Yes

## Security test cases

- (a) Offline flow: a fake agent leaves a marked background process that runs `bd close $TICKET`
      after 2 s and writes a valid result → the process is gone before the restore, the ticket ends
      open, and the result is processed after the install check (log order: leftovers, restored,
      result).
- (b) *Was REQ-72:* Offline flow: (a) the first run (`FAKE_FAIL: unfinished`) also runs
      `bd close $TICKET` and leaves a marked `sleep 600` → the fake `bd` log shows the `reopen`
      before the second agent start, and the sleep is gone before it; (b) an env-dumping tool shows
      two different `ORCH_RUN_ID` values and two log files (`…__rerun.log`);
- (c) the install fingerprint monkeypatched to change after the first run → one agent start, the
      REQ-19 (b) outcome.
