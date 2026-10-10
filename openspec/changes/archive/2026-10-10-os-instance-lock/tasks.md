# Tasks

## 1. OS lock

- [ ] 1.1 Rewrite `loop._acquire_lock` as an OS lock per design Decisions 1–4. That means `msvcrt.locking` on one byte at `1 << 20` on Windows, `fcntl.flock(LOCK_EX | LOCK_NB)` on POSIX, then truncate and write `{pid, host, start}`; on refusal, read the content and exit 2 naming the holder (or "unknown"); log a leftover previous holder; an idempotent release that unlocks and closes but never deletes the file. Remove the takeover, rename, restore and retry code, and remove `_pid_alive` if nothing else uses it. `loop.run` stays unchanged. Verify with `ruff check .`, and with a manual check: two `python -c "from beads_orch.loop import _acquire_lock; ..."` processes against one temp path; the second exits 2 naming the first.
- [ ] 1.2 Add a `fixed` changelog fragment saying an empty or leftover `orch.lock` no longer blocks `orch run`. Verify: `towncrier build --draft --version 0.0.0` lists it.

## 2. Tests

- [ ] 2.1 Rewrite `tests/test_lock.py` per design Decision 5, with a hard timeout on every subprocess call and racers that exit by themselves.
  - Keep: the second start names PID, host and start.
  - Add:
    - a killed holder followed by a new start that succeeds;
    - empty, garbled and old-format leftover files followed by a start that succeeds (and logs the leftover where content names a PID);
    - four concurrent cold starts × 20 rounds with exactly one exit 0 per round;
    - the file still exists and is lockable after `orch run --once` returns.
  - Remove: the skip marker, the stale-takeover tests, the mismatch-restore tests and `test_lock_removed_on_exit`.

  Verify: `PYTHONPATH="$PWD/src" python -m pytest -q tests/test_lock.py` passes 5 times in a row, each in under 60 s, on Windows. The full gate is green.

## 3. Docs

- [ ] 3.1 Update the docs to the OS lock:
  - `docs/security/threat-model.md`: replace REQ-7 with the shorter OS-lock requirement and its test cases (Decision 5); mark R-7 resolved by construction; turn R-4 into the local data-directory assumption, rated under the scope rules;
  - `docs/adr/0006-loop-safeguards.md`: amend Decision 5, naming this change;
  - `docs/architecture.md`: where `orch.lock` lives, that it is an OS lock, that it is never deleted, and that the data directory must be local.

  Verify: no remaining mention of "takeover", "restore" or "construction (ii)" for `orch.lock` in `docs/`. The spec scenario "Documented assumption" holds.

## Workflow follow-up

- Plan with `orch plan --change os-instance-lock`. It replaces epic `beads-orch-xgb` (close xgb.1, xgb.2, xgb.3 and xgb.2.6 as superseded).
- Archive after merge. This creates the main spec `instance-lock`; archive it after `loop-safeguards`, whose `dispatcher-lifecycle` requirement it backs.
