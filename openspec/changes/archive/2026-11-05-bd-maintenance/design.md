# Design

## Context

This design fits the following code facts (develop at de8d91c9):
- `beads.bd(db, *args, js, check)` is orch's only path to `bd`. It holds `_db_lock(db)` around one subprocess (`util.sh`), so orch makes one `bd` call at a time per database (ADR-0046 Decisions 2, 11 and 12: the `bd` lock is innermost). The env carries `BEADS_DIR=<repo>/.beads`.
- `loop.run` runs passes in the main thread. A pass reads `read_ready()` (one `bd ready` per database), dispatches, merges and offers pipeline ticks. Jobs (agents, gates, merges, pipeline steps) run in `pool` worker threads and call `beads` functions there too.
- The read helpers are `issue` (`bd show <id>`), `open_issues` and `all_issues` (`bd list`), `closed_with_labels` (`bd list --all --label-any`) and `ready` (`bd ready`). `has_label`, `open_blockers`, `depends_transitively` and `find_db` call `issue` per row.
- `claim` writes and then reads back (`claimed`, `_holds`). `read_back_metadata` checks a metadata write. `find_keyed_row` guards `ensure_ticket` against a duplicate.
- `bd gc` (Beads 1.3.1) runs decay, compact and the Dolt GC. `--skip-decay` skips the deletion of closed issues, and `--force` skips the confirmation prompt. The compact phase squashes old Dolt commits and prunes remote-tracking refs, which the next fetch or push re-creates.
- The fake `bd` (`tests/fakes/bd`) logs every argv to `FAKE_BD_LOG` and answers an unknown subcommand with `ok`.
- The journal (`journal.append`) is local and append-only. `orch metrics` reads only the kinds it knows.
- `state.load_state` sets defaults for the known top-level fields.

Security contracts touched: the security model of `docs/architecture.md` (no `shell=True`; ticket text never becomes arguments) and the invariants of AGENTS.md (no push; hooks never stop the loop).

## Goals / Non-Goals

Goals:
- A repo can let orch keep its Beads store small, on a schedule, without a person stopping orch.
- orch does not start `bd` again for a read whose answer it already holds from the same pass.
- The effect is measurable: store sizes per collection, and orch's own `bd` calls per hour.

Non-goals:
- Deleting issues, changing Beads' backup or server settings, or reducing the `bd` calls agents make.
- A saving claim for the pass cache before it is measured.

## Decisions

### Decision 1: The collection is opt-in per repo

`[repos.<db>.bd_gc] every_h` is an integer from 1 to 720, class `policy`. Without the table, orch never runs `bd gc`. Any other value, or an unknown key in the table, is a configuration error naming the repo and the key: exit 2 at start, and a reload keeps the previous configuration.

Rejected:
- On by default. The compact phase rewrites the store's old history and prunes its remote-tracking refs. That changes the user's data beyond what orch writes today, so the operator decides it per repo.
- One workspace key. Each repo has its own store, its own size and its own sync.

### Decision 2: A fixed argv without decay

orch runs exactly `bd gc --skip-decay --force` in the repo, with the `bd` env of `beads.bd_env`. Nothing from tickets or from the configuration enters the argv.

Rejected:
- `bd gc` with decay. It deletes closed issues, and orch reads closed tickets (`find_keyed` with `closed_ok`, `closed_with_labels`, `all_issues`).
- `bd flatten`. It drops the whole history.
- `--full`. The measured run (proposal, Why) used the default generational GC. `--full` is slower on large stores, and nothing has measured that it is needed.
- A configurable argv. That would be a new key of class `exec` for one command whose options Decision 2 already fixes.

### Decision 3: Due after `every_h`, at a pass start, idle preferred

The state field `bd_gc.<db>` holds `at` (UTC, Z form) and `ok` of the last collection. A collection is due when `at` is missing or at least `every_h` hours old.
- orch checks at the start of a loop pass, in the main thread, before it dispatches.
- A due collection runs when no job of the repo runs (`pool` jobs with that `db`: agent, gate, merge, pipeline).
- If a job of the repo runs, orch waits for a later pass, until the collection is overdue by another `every_h` (`at` older than 2 × `every_h`). Then it runs anyway.
- It never runs once a stop was requested.

Rejected:
- A separate job in the pool. The collection holds the store's lock anyway, so concurrency gains nothing. A job slot would take a ticket's place, and "no job of the repo" would count itself.
- Waiting for an idle repo without a limit. Under parallel dispatch a busy repo may never be idle.
- A wall-clock window (for example nightly). That would need a new schedule key. Schedule profiles already cover the times of day, and a later candidate can add a window if the `bd-gc` data asks for it.

### Decision 4: Under the `bd` lock, with a timeout, never fatal

`beads.gc(db)` runs the argv through the same lock as `beads.bd`, so no other `bd` call of orch overlaps it. Agents' `bd` calls wait on the store's own lock, as they do today for any long call. The timeout is 3 600 s, and the process group is killed on timeout as `util.sh` does for other children.
- orch sets `bd_gc.<db>` to the start time and the outcome after every attempt, success or not. A failure therefore waits a full interval before the next try and never loops.
- A failure or a timeout logs one line, `bd gc <db> failed: <reason>`, cut to one line.
- Every exception is caught in the loop. A collection never stops the loop.

Rejected:
- Retrying a failure in the next pass. A store that `bd gc` cannot handle would then be locked again and again.
- No timeout. A hung `bd gc` would block the main loop for good.

### Decision 5: A journal line per collection

`journal.append_bd_gc(repo, ok, duration_s, store_before, store_after, reason)` writes kind `bd-gc`. The reason is present only when `ok` is false, cut to 200 characters. `store_*` is the sum of file sizes under `<repo>/.beads`, without `.beads/backup`. Symlinks are not followed, and an unreadable file counts as 0.

Rejected: parsing `bd gc`'s output. The output is untrusted, version-dependent text, and orch can measure the sizes itself.

### Decision 6: A pass cache for `show`, `list` and `ready`

`beads.pass_cache()` is a context manager that `loop.run` wraps around each pass. While it is active, and only in the thread that entered it:
- A `bd` call whose first argument is `show`, `list` or `ready` is keyed by `(db, argv)`. A hit returns the stored `stdout` and return code without starting `bd`.
- The stored output is parsed again on every hit, so callers never share mutable objects.
- Any other subcommand through `beads.bd` for a db clears that db's entries before it runs.
- Leaving the context clears everything.
- Calls from other threads, and calls with `fresh=True`, bypass the cache and leave it unchanged.

Agents and people can write to the store during a pass. A cached read is therefore at most one pass old. That is the same staleness `read_ready` has today.

Rejected:
- A cache across passes, or one with a TTL. It would hide writes by agents and people for longer than one pass.
- A cache for worker threads. Jobs run long and interleave with writes from other jobs, and their reads decide claims and merges.
- Batch reads (`bd show` of several ids) or Dolt server mode. Both change how orch talks to Beads. They are separate candidates if the `bd-calls` data asks for them.

### Decision 7: Fresh reads where a write is checked

`claim`, `claimed`, `_holds`, `read_back_metadata` and `find_keyed_row` call `bd` with `fresh=True`. They check a write, by orch or by another orch instance, so they must see the store as it is now. A write by orch clears the cache anyway (Decision 6). `fresh=True` also covers writes by other processes in the same pass.

Rejected: no exception. A claim check that reads a stale row could take a ticket that another instance holds.

### Decision 8: orch counts its own `bd` calls

`beads` keeps counters per db: calls per subcommand, cache hits, the seconds in `bd` and the seconds spent waiting for `_db_lock`. Once per hour of the loop, and when the loop stops, `journal.append_bd_calls` writes one line of kind `bd-calls` per db that had calls, and resets the counters. With the journal off, nothing is written and nothing is kept.

Rejected:
- One journal line per call. That is 71 485 lines in 40 h.
- Counting agents' calls. They run outside orch, so the supervisor's wrapper log remains the source for them.

### Decision 9: Doctor check `bd-store`; feature `bd-maintenance`

`bd-store` (category `repo`) reports per repo `store <size>, backup <size>`, both with the store-size rule of Decision 5. `backup` is the size of `.beads/backup` alone.
- It warns when the store is over 1 GiB (2^30 bytes) and the repo has no `bd_gc` table. The hint names `repos.<db>.bd_gc.every_h` and `docs/guide/how/bd-maintenance.md`.
- Otherwise it reports `ok`.
- A repo without `.beads` is skipped, because the `repos` check reports it.

`beads.py` registers the opt-in feature `bd-maintenance`: `since` is the release version, `keys` is `("repos.*.bd_gc.every_h",)`, `docs` starts with `docs/guide/how/bd-maintenance.md`, and there is no command and no prompt. Its `applies` is false, so `config-coverage` never warns about it. The size-based warning of `bd-store` says it only when it matters.

Rejected:
- A key for the 1 GiB threshold. Nothing has measured another value, and the check only warns.
- A `config-coverage` warning for every repo without `bd_gc`. A small store does not need the collection.

## Invariants

- **No push, tag or branch move.** `bd gc` is a local store operation. Its compact phase prunes remote-tracking refs of the Dolt store, not git refs, and orch pushes nothing.
- **Hooks never stop the loop.** No hook event is added, and a failing collection is caught (Decision 4).
- **No `shell=True`, no ticket text in argv.** The argv is fixed (Decision 2).
- **Lock order (ADR-0046).** The collection holds only the repo's `bd` lock, which stays innermost. The pass cache takes no lock of its own beyond the thread-local check.

## Risks / Trade-offs

R-211: a collection rewrites the store's old history and holds the store for its duration. An interrupted or failed collection could leave the store slower or unusable, and a Dolt remote sync would see rewritten history. Mitigations:
- opt-in per repo (Decision 1);
- no decay and no flatten (Decision 2);
- the idle preference (Decision 3);
- the timeout and the one-try-per-interval rule (Decision 4);
- the `bd-gc` journal line with store sizes (Decision 5);
- the guide page, which says to take a `bd backup` before the first collection and how to run `bd gc` by hand while orch is stopped.

Trade-off of the pass cache: a read can be up to one pass old for writes by other processes. The fresh reads of Decision 7 cover every check of a write.

## Migration

None. Without `[repos.<db>.bd_gc]`, orch runs no collection. The pass cache changes no output. A `state.json` without `bd_gc` loads with an empty object.
