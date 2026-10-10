# Proposal

## Why

The instance lock from `loop-safeguards` (`<data>/orch.lock`) is a presence lock. A file created with `O_CREAT | O_EXCL` means "running"; a stale file is detected by checking the recorded PID and taken over by renaming it aside. Every fix of that takeover found the next race:

- recreate-clobber: beads-orch-pbw, fixed in 8z9;
- restore-clobber: beads-orch-6xn, epic beads-orch-xgb.

An investigation on 2026-10-08 found a further defect on Windows. Two concurrent `os.replace` calls on the same lock can both report success. The racer left without the file creates an **empty** `orch.lock` and crashes (9 of 40 isolated races). From then on every `orch run` exits silently with status 2 until someone deletes the file. The retry after a failed rename (`continue`) has no limit and no pause. The race test reads its racers' output without timeouts, which is why an agent's test run hung for an hour.

An OS file lock held for the lifetime of the process removes the whole class of problems. The kernel decides which process holds the lock and releases it when that process dies. No stale detection, PID check, rename or restore is needed.

## What Changes

- **The lock becomes an OS lock.** `orch run` opens `<data>/orch.lock`, takes a non-blocking exclusive lock on it, and holds it until it exits:
  - `msvcrt.locking` on Windows, on one byte at a fixed offset beyond the content, so other processes can still read the file;
  - `fcntl.flock` on Linux and macOS.

  It then writes its PID, host and start time into the file, for messages only.
- **A second `orch run`** whose lock attempt fails reads that content and exits with status 2 naming the holder, as before.
- **Leftover files never block.** A file left by a crashed or killed run, including an empty or garbled one, does not block a start, because its lock was released with the process. orch logs that the previous run ended without cleanup.
- **The lock file is no longer deleted on exit.** Deleting it while another process may open it would reintroduce a race. The lock is released by closing the file, or by the process ending.
- **Removed:**
  - the stale takeover;
  - the PID liveness check for the lock;
  - the rename and restore paths;
  - the unbounded retry loop.
- **The race tests are rewritten** with hard per-process timeouts, so a failure can never hang the suite.
- **Stated as an assumption:** the data directory must be on a local filesystem. File locks on network shares are not reliable.
- **Docs:**
  - REQ-7 in the threat model is replaced by the shorter OS-lock requirement; R-7 (same-host takeover race) is closed by construction; R-4 (cross-host) becomes the local data-directory assumption;
  - `docs/adr/0006-loop-safeguards.md` Decision 5 is amended;
  - `docs/architecture.md` is updated.

## Capabilities

### New Capabilities

- `instance-lock`: how `orch run` makes sure only one loop runs per workspace, how a leftover lock is treated, and what a second start reports.

### Modified Capabilities

None as main specs. The in-flight change `loop-safeguards` describes the behaviour of the lock in its `dispatcher-lifecycle` requirement "One running loop per workspace"; its scenarios stay true with an OS lock. This change specifies the mechanism and the guarantees that requirement relies on.

## Impact

- **Code:**
  - `src/beads_orch/loop.py`: `_acquire_lock` is rewritten; `_pid_alive` is removed if nothing else uses it.
  - `loop.run` keeps calling `_acquire_lock` unchanged.
- **Tests:** `tests/test_lock.py` is rewritten.
  - Removed: the stale-takeover, mismatch-restore and racer tests.
  - New: second start, killed holder, leftover/empty/garbled file, concurrent cold starts with timeouts, and the file kept but unlocked after exit.
  - The skipped `test_concurrent_stale_takeover` goes away.
- **Docs:** threat model (REQ-7, R-4, R-7), ADR-0006 Decision 5, architecture. A `fixed` changelog fragment: an empty lock file no longer blocks `orch run`.
- **Compatibility:** an old lock file left by the presence-lock version is just a file and does not block. No configuration key or result field changes.
- **Replaces** the open tickets of epic `beads-orch-xgb` (xgb.1, xgb.2, xgb.3, xgb.2.6).
- **Out of scope:** the `state.lock` presence lock for state saves (`loop-safeguards` Decision 6). It is short-lived and separate, and `state-in-beads` (beads-orch-1t6) will replace it.
