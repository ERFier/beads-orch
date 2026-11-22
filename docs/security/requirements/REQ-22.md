# REQ-22: (leftover processes — *agent-confinement*)

- Class: security
- Risks: R-8, R-14, R-15, R-16, R-21, R-37
- Blocks release: yes

## Requirement

`run_agent` MUST put a fresh `uuid.uuid4()` into `ORCH_RUN_ID`. After every run `util.end_leftovers`
MUST kill the agent's process group/tree and, on Linux, read `/proc/<pid>/environ` only of processes
owned by `os.getuid()`, skip entries that vanish or deny access without raising, and match only an
**exact** NUL-delimited `ORCH_RUN_ID=<run_id>` entry. It MUST NEVER match by command line, MUST
NEVER signal `os.getpid()`, and MUST re-check the marker before each signal (SIGTERM, then SIGKILL
after 5 s). Each kill MUST be logged with ticket, PID and `cmdline[:200]` (NUL → space, other
control characters replaced); the history summary MUST list at most 20 processes plus a count.
Environ content MUST NOT be logged. On macOS/Windows only the group/tree kill applies, documented.
The scanner SHOULD take the `/proc` root as a parameter so it is unit-testable.

Offline:

Yes

## Security test cases

- (a) *Linux only* (skip elsewhere with reason): a fake agent starts
      `setsid sleep 600 >/dev/null 2>&1 &` and exits → the process is gone, the log names its PID
      and command;
- (b) a `sleep 600` in the agent's own group → gone on every platform;
- (c) a `sleep 600` the test started outside the run, and a `python -m beads_orch run`-looking
      process started by the test with `ORCH_RUN_ID=<other uuid>` → both still running;
- (d) unit over a fake `/proc` root with a vanished PID, a `PermissionError` environ, an entry
      `ORCH_RUN_ID=<id>x`, a foreign-uid entry and an entry for `os.getpid()` carrying the marker →
      only the exact own-uid non-self match is returned, no exception.
