# instance-lock Specification

## Purpose
Defines how `orch run` ensures that only one dispatcher loop runs per workspace, using an operating-system lock that the kernel releases when the holding process ends.

## Requirements

### Requirement: The instance lock is an OS lock held for the whole run
`orch run` SHALL take a non-blocking exclusive operating-system lock on `<data>/orch.lock` before dispatching anything, and SHALL hold it until the process exits. The lock SHALL be released by the operating system when the process ends for any reason, including a crash or a kill. Only standard-library facilities SHALL be used (`msvcrt` on Windows, `fcntl` on POSIX).

#### Scenario: Normal run
- **WHEN** `orch run --once` starts in a workspace where no other `orch run` is running
- **THEN** it acquires the lock, dispatches, and exits with the lock released

#### Scenario: Killed holder
- **WHEN** an `orch run` holding the lock is killed without any cleanup
- **THEN** the next `orch run` acquires the lock without manual intervention

### Requirement: A second start reports the holder and exits
When the lock is held by another process, `orch run` SHALL exit with status 2 without dispatching. It SHALL name the holder's PID, host and start time as recorded in the lock file, or say that they are unknown when the file has no readable content.

#### Scenario: Second loop
- **WHEN** `orch run` is started while another `orch run` of the same workspace holds the lock
- **THEN** it exits with status 2 and the message names the holder's PID, host and start time

#### Scenario: Holder has not written its details yet
- **WHEN** the lock is held but the file is still empty
- **THEN** the second start exits with status 2 and says the holder's details are unknown

### Requirement: Leftover lock files never block a start
A lock file whose lock is not held SHALL NOT prevent `orch run` from starting, whatever its content (valid, empty, malformed, or written by an older orch version). When the leftover file names a previous holder, orch SHALL log that the previous run ended without cleanup.

#### Scenario: Empty file
- **WHEN** `<data>/orch.lock` exists and is empty, and no process holds its lock
- **THEN** `orch run` starts normally

#### Scenario: Leftover from a crash
- **WHEN** `<data>/orch.lock` names a PID from a previous run and no process holds its lock
- **THEN** `orch run` starts, logs that the previous run ended without cleanup, and records its own details

### Requirement: Exactly one winner among concurrent starts
When several `orch run` processes of the same workspace start at the same time, exactly one SHALL acquire the lock. All others SHALL exit with status 2. No start SHALL wait without bound for the lock.

#### Scenario: Four concurrent starts
- **WHEN** four processes try to acquire the lock at the same moment, repeated 20 times
- **THEN** in every repetition exactly one acquires and three exit with status 2, each within a few seconds

### Requirement: The lock file is kept, not deleted
`orch run` SHALL NOT delete `<data>/orch.lock` on exit. It SHALL release the lock by closing the file or ending the process. Deleting a lock file that another process may have opened would allow two holders.

#### Scenario: After a normal run
- **WHEN** `orch run --once` returns
- **THEN** `<data>/orch.lock` still exists and its lock is free

### Requirement: The data directory is local
The documentation SHALL state that the workspace's data directory must be on a local filesystem, because file locks on network shares are not reliable.

#### Scenario: Documented assumption
- **WHEN** a reader looks up where `orch.lock` lives in `docs/architecture.md`
- **THEN** the text says the data directory must be local and why
