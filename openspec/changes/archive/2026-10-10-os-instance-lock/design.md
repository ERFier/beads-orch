# Design

## Context

- `loop._acquire_lock(path)` (from `loop-safeguards`, ADR-0006 Decision 5):
  - creates `orch.lock` with `O_CREAT | O_EXCL` and writes `{pid, host, start}`;
  - treats an existing file as held unless its PID is dead on this host (`_pid_alive`);
  - takes over a stale file by `os.replace` to `orch.lock.<pid>.tmp`, re-validates it, and restores it fail-closed on mismatch;
  - registers an `atexit` hook that deletes the file.
- **Found 2026-10-08** (the investigation notes are on epic `beads-orch-xgb`):
  - concurrent `os.replace` of the same source can report success to both callers on Windows, which leads to an empty `orch.lock` and a crash;
  - the retry after a failed rename is unbounded;
  - `test_concurrent_stale_takeover` reads racer output without timeouts and is skipped on `develop`.
- `loop.run` calls `_acquire_lock(C.data / "orch.lock")` once and calls the returned release callable in `finally`.

See proposal.md for the motivation.

## Goals / Non-Goals

**Goals:**
- One holder per workspace, decided by the kernel.
- No state that can be left behind and block a start.
- A message naming the holder.
- Tests that cannot hang.

**Non-Goals:**
- The `state.lock` used by state saves.
- Locking across hosts or on network shares.
- Changing `loop.run`'s interface to the lock.
- Running-marker recovery (still `loop-safeguards`).

## Decisions

### 1. Lock primitive per platform

- **Open the file:** `os.open(path, O_RDWR | O_CREAT, 0o644)`, plus `O_BINARY` where the platform has it. The descriptor stays open for the life of the run.
- **Windows:** `os.lseek(fd, LOCK_OFFSET, 0)`, then `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)`, with `LOCK_OFFSET = 1 << 20`. `LK_NBLCK` returns immediately: `OSError` with `errno.EACCES` or `EDEADLK` means held.
  - Windows byte-range locks are mandatory. Locking a byte far beyond the content leaves the JSON at offset 0 readable for the second process's message.
  - Verified on Windows 11: content readable while locked, and the second lock is refused with errno 13.
- **POSIX:** `fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)`. `BlockingIOError` means held. `flock` is advisory and per file, so reading the content is unaffected.
- **After acquiring:** truncate the file (`os.ftruncate(fd, 0)`, `lseek` to 0) and write `{pid, host, start}` as JSON. If the file had readable content naming another PID before truncating, log `previous run (PID …, started …) ended without cleanup`.
- **Release:** close the descriptor. On POSIX that releases `flock`. On Windows, unlock the byte explicitly first (`msvcrt.locking(fd, LK_UNLCK, 1)`), then close. Process death releases both in any case. The release callable is idempotent and does **not** delete the file.

Alternatives considered:
- **Keep the presence lock and harden the takeover further.** That was three rounds of fixes, and each one revealed a new interleaving. Rejected.
- **A lock directory (`mkdir` is atomic).** Still a presence lock, with the same stale-detection problem. Rejected.
- **A named mutex or semaphore via `ctypes`.** Windows-only, and it would need a second POSIX path anyway. Rejected.

### 2. Second start: read, report, exit

When the lock attempt fails, the process reads the file content from offset 0 (best effort: empty or unparsable content gives "unknown"), logs `orch already running: PID …, host …, started …`, and raises `SystemExit(2)`. There is no retry and no wait, so a start never blocks.

### 3. No deletion, no `atexit` unlink

Deleting the file on exit is unsafe with OS locks. Suppose B has opened the old file and waits to lock it, A deletes the file, and C creates a new one: B and C would both hold a lock. So the file is kept. The current `atexit` deletion and `test_lock_removed_on_exit` go away; the new test asserts that the file exists and is unlocked.

### 4. Removed code

- The stale takeover, the rename-aside and the restore.
- The `continue` retry.
- `_pid_alive`, if no other caller uses it. The running-marker recovery of `loop-safeguards` may keep its own liveness check. Holding the instance lock already proves that no other run is alive, so recovery can rely on that.

### 5. Tests that cannot hang

`tests/test_lock.py` is rewritten. Every subprocess is started with `subprocess.run(..., timeout=...)` or `communicate(timeout=...)`. Racers report on stdout and exit by themselves after a short hold (a sleep of about 1 s), without waiting on stdin. The test then counts exit codes: 0 means it acquired, 2 means it was refused.

Cases:
- the second start names the holder;
- a killed holder (`proc.kill()`) followed by a new start that succeeds;
- an empty, a garbled and an old-format leftover file followed by a start that succeeds and logs the leftover;
- four concurrent cold starts repeated 20 times: exactly one 0 per round;
- the file exists and can be locked again after a normal exit.

The skip marker and the old takeover and restore tests are removed.

## Risks / Trade-offs

- **[Network shares: `flock` on NFS or SMB may be emulated or unsupported, so two hosts could both hold the lock.]** → Documented assumption: the data directory is local (threat model R-4 becomes this assumption).
- **[`msvcrt.locking` offset semantics differ between files opened in different modes.]** → One fixed open mode and offset in both the holder and the checker; covered by the Windows tests.
- **[A process that forks children which inherit the descriptor (POSIX) keeps the `flock` alive after the parent dies.]** → Open with `O_CLOEXEC` (Python's default for `os.open` since 3.4: non-inheritable). Agents and gates are not forked with that descriptor.
- **[The old presence-lock file from an earlier orch version is still on disk.]** → It's just an unlocked file and does not block (spec scenario).

## Migration Plan

- No action for workspaces. An existing `orch.lock` is treated as a leftover.
- Rollback: revert. The old version deletes or takes over leftover files as before.
