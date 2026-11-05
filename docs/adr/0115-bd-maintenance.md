# ADR-0115: An opt-in scheduled `bd gc` keeps a repo's Beads store small, and a pass cache spares repeated reads

Status: Accepted · Date: 2026-11-05 · Candidate `beads-orch-xt11` · Spec `openspec/changes/bd-maintenance` · Builds on [ADR-0046](0046-parallel-dispatch.md) (the `bd` lock is innermost, one `bd` call at a time per database), [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency) and [ADR-0086](0086-layered-config.md) (key classes)

## Context

Every `bd` call is slow, and under load it waits minutes (proposal "Why", `openspec/changes/bd-maintenance/proposal.md`):

- **The report.** On 2026-11-04 the user reported that Beads "is very slow ... makes commands sometimes unusable and will hit hard with a GUI or TUI" (candidate `beads-orch-xt11`). The supervisor measured this read-only on a copy of `.beads`.
- **About 2 s per `bd` call.** Each `bd` process spends about 2 s of CPU opening the store, even without contention: `show` 1.9–2.0 s, `list` 2.0 s, `ready` 1.4 s. While orch ran, parallel `bd show` calls took 44–48 s, and one `bd show` by orch waited about 130 s at 0 % CPU on the store's exclusive `noms/LOCK`.
- **Cause 1: nothing garbage-collects the embedded Dolt store.** It holds 32 058 commits from 7 days. Every `bd` process loads the 1.35 GB journal file (1.03 M chunks) and its 30 MB `journal.idx`. The store grows about 190 MB per day, which adds about 0.25 s to each call per day. The data itself is small: 4 788 issues and 360 KB of metadata.
- **The measured collection.** On the copy, `bd gc --skip-decay` took 11 s. It shrank the store from 1.9 to 1.3 GB and the journal to 17 MB. Afterwards `show` took 0.16 s, `list` 0.24 s and `ready` 0.20 s (about 12× faster reads), and 8 parallel `show` calls finished within 2.5 s.
- **Cause 2: orch keeps the single-writer store close to 100 % busy.** The `bd` wrapper log of follow-up `beads-orch-6lrh` holds 71 485 `bd` calls in 40.4 h: about 30 per minute, 46 per minute at p90, peaks of 4 per second. `show` makes up 66 % of them, `list` 12.6 k and `ready` 3.8 k. Writes are about 140 per hour, each one a Dolt commit; agent hooks (`prime`, `memories`) add about 1.8 k. The main loop reads the same tickets again within one pass (`issue()`, `open_issues()`, `has_label()` from about 110 call sites).
- **`.beads/backup`** holds 908 MB (77 `.darc` files of Beads' auto-backup). That is Beads' own setting; this ADR only reports its size.

**No saving is claimed for the pass cache.** The only measured saving is the garbage collection, on the copy, as above. The pass cache is required only to save where it can; otherwise orch keeps today's calls. The `bd-calls` journal lines this ADR adds measure the saving after the release (Workflow follow-up of `openspec/changes/bd-maintenance/tasks.md`); until they do, no call or time saving is claimed for it.

Code facts this decision fits (design "Context", develop `de8d91c9`):

- `beads.bd(db, *args, js, check)` holds `_db_lock(db)` around one subprocess (`util.sh`), so orch makes one `bd` call at a time per database (ADR-0046 Decisions 2, 11 and 12: the `bd` lock is innermost). The env carries `BEADS_DIR=<repo>/.beads` (`beads.bd_env`).
- Some paths of `beads.py` start `bd` without `bd()`: `claim` runs `update --claim` and `bd_close` runs `close` directly under `_db_lock`; `dep_add` runs `dep add` with no lock at all.
- `loop.run` runs passes in the main thread. A pass reads `read_ready()` (one `bd ready` per database), dispatches, merges and offers pipeline ticks. Jobs run in `pool` worker threads and call `beads` functions there too.
- The read helpers are `issue` (`bd show <id>`), `open_issues` and `all_issues` (`bd list`), `closed_with_labels` (`bd list --all --label-any`) and `ready` (`bd ready`). `has_label`, `open_blockers`, `depends_transitively` and `find_db` call `issue` per row.
- `claim` writes and then reads back; `claimed` wraps it; `_holds` is an in-memory set (`_held`). `read_back_metadata` checks a metadata write. `find_keyed_row` guards `ensure_ticket` against a duplicate.
- `bd gc` (Beads 1.3.1) runs decay, compact and the Dolt GC. `--skip-decay` skips the deletion of closed issues, `--force` skips the confirmation prompt. The compact phase squashes old Dolt commits and prunes remote-tracking refs of the Dolt store, which the next fetch or push re-creates.
- `state` imports `beads`, and `journal` imports `state`, so `beads.py` cannot import `journal`.
- The journal is local and append-only; `orch metrics` reads only the kinds it knows. `state.load_state` sets defaults for the known top-level fields.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/bd-maintenance`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/bd-maintenance). The ADDED requirements have the reserved ids REQ-563..REQ-570; the modified requirement keeps its name.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-563 | Store garbage collection is opt-in per repo | bd-maintenance | ADDED |
| REQ-564 | A collection runs when due, preferring an idle repo | bd-maintenance | ADDED |
| REQ-565 | A collection has a fixed argv, a timeout and never stops the loop | bd-maintenance | ADDED |
| REQ-566 | Each collection writes a bd-gc journal line | bd-maintenance | ADDED |
| REQ-567 | Repeated reads within a pass are served from the pass cache | bd-maintenance | ADDED |
| REQ-568 | Checks of a write read fresh | bd-maintenance | ADDED |
| REQ-569 | orch journals its own bd calls per hour | bd-maintenance | ADDED |
| REQ-570 | Doctor reports the Beads store size | bd-maintenance | ADDED |
| — | The built-in opt-in features are registered (adds `bd-maintenance`) | workspace-doctor | MODIFIED |

The new risk is R-211 (see "Consequences and risks"). The security-architecture ticket of this change writes the REQ-563..REQ-570 index lines, the threat-model section and R-211 in the risk register.

## Decision

### Decision 1: The collection is opt-in per repo (REQ-563)

`[repos.<db>.bd_gc] every_h` is an integer from 1 to 720, class `policy`, no default. Without the table, orch never runs `bd gc`. Any other value, or an unknown key in the table, is a configuration error naming the repo and the key: exit 2 at start, and a reload keeps the previous configuration.

Rejected:
- **On by default.** The compact phase rewrites the store's old history and prunes its remote-tracking refs. That changes the user's data beyond what orch writes today, so the operator decides it per repo.
- **One workspace key.** Each repo has its own store, its own size and its own sync.

### Decision 2: A fixed argv without decay (REQ-565)

orch runs exactly `bd gc --skip-decay --force` in the repo, with the env of `beads.bd_env(db)`. Nothing from tickets or from the configuration enters the argv.

Rejected:
- **`bd gc` with decay.** It deletes closed issues, and orch reads closed tickets (`find_keyed` with `closed_ok`, `closed_with_labels`, `all_issues`).
- **`bd flatten`.** It drops the whole history.
- **`--full`.** The measured run used the default generational GC. `--full` is slower on large stores, and nothing has measured that it is needed.
- **A configurable argv.** That would be a new key of class `exec` for one command whose options this decision already fixes.

### Decision 3: Due after `every_h`, at a pass start, idle preferred (REQ-564)

The state field `bd_gc.<db>` holds `at` (UTC, Z form, `util.utc_z`) and `ok` of the last attempt. A collection is due when `at` is missing or at least `every_h` hours old.

- orch checks at the start of a loop pass, in the main thread, before it dispatches.
- A due collection runs when no job of the repo runs (`pool` jobs with that `db`: agent, gate, merge, pipeline).
- If a job of the repo runs, orch waits for a later pass, until the collection is overdue by another `every_h` (`at` older than 2 × `every_h`). Then it runs anyway.
- A missing or unparsable `at` counts as due and overdue (Clarification f).
- It never starts once a stop was requested.

Rejected:
- **A separate job in the pool.** The collection holds the store's lock anyway, so concurrency gains nothing. A job slot would take a ticket's place, and "no job of the repo" would count itself.
- **Waiting for an idle repo without a limit.** Under parallel dispatch a busy repo may never be idle.
- **A wall-clock window (for example nightly).** That would need a new schedule key. Schedule profiles already cover the times of day, and a later candidate can add a window if the `bd-gc` data asks for it.

### Decision 4: Under the `bd` lock, with a timeout, never fatal (REQ-565)

`beads.gc(db)` runs the argv through the same lock as `beads.bd`, so no other `bd` call of orch overlaps it. Agents' `bd` calls wait on the store's own lock, as they do today for any long call. The timeout is 3 600 s, and the process group is killed on timeout as `util.sh` does for other children.

- orch sets `bd_gc.<db>` to the start time and the outcome after every attempt, success or not. A failure therefore waits a full interval before the next try and never loops.
- A failure or a timeout logs one line, `bd gc <db> failed: <reason>`, cut to one line.
- Every exception is caught in the loop. A collection never stops the loop.

Rejected:
- **Retrying a failure in the next pass.** A store that `bd gc` cannot handle would then be locked again and again.
- **No timeout.** A hung `bd gc` would block the main loop for good.

### Decision 5: A journal line per collection (REQ-566)

`journal.append_bd_gc(repo, ok, duration_s, store_before, store_after, reason)` writes kind `bd-gc`. The reason is present only when `ok` is false, cut to 200 characters. `store_*` is the sum of file sizes under `<repo>/.beads`, without `.beads/backup`. Symlinks are not followed, and an unreadable file counts as 0. With the journal off, no line is written.

Rejected: **parsing `bd gc`'s output.** The output is untrusted, version-dependent text, and orch can measure the sizes itself.

### Decision 6: A pass cache for `show`, `list` and `ready` (REQ-567)

`beads.pass_cache()` is a context manager that `loop.run` wraps around each pass. While it is active, and only in the thread that entered it:

- A `bd` call whose first argument is `show`, `list` or `ready` is keyed by `(db, argv)`. A hit returns the stored `stdout` and return code without starting `bd`.
- The stored output is parsed again on every hit, so callers never share mutable objects.
- Any other subcommand for a db clears that db's entries before it runs (Clarifications a and c).
- Leaving the context clears everything.
- Calls from other threads, and calls with `fresh=True`, bypass the cache and leave it unchanged.

Agents and people can write to the store during a pass. A cached read is therefore at most one pass old. That is the same staleness `read_ready` has today.

Rejected:
- **A cache across passes, or one with a TTL.** It would hide writes by agents and people for longer than one pass.
- **A cache for worker threads.** Jobs run long and interleave with writes from other jobs, and their reads decide claims and merges.
- **Batch reads (`bd show` of several ids) or Dolt server mode.** Both change how orch talks to Beads. They are separate candidates if the `bd-calls` data asks for them.

### Decision 7: Fresh reads where a write is checked (REQ-568)

`claim`, `claimed`, `_holds`, `read_back_metadata` and `find_keyed_row` call `bd` with `fresh=True`. They check a write, by orch or by another orch instance, so they must see the store as it is now. A write by orch clears the cache anyway (Decision 6); `fresh=True` also covers writes by other processes in the same pass. `_holds` starts no `bd` (Clarification e).

Rejected: **no exception.** A claim check that reads a stale row could take a ticket that another instance holds.

### Decision 8: orch counts its own `bd` calls (REQ-569)

`beads` keeps counters per db: calls per subcommand, cache hits, the seconds in `bd` and the seconds spent waiting for `_db_lock`. Once per hour of the loop (monotonic clock), and when the loop stops, `journal.append_bd_calls` writes one line of kind `bd-calls` per db that had calls, and the counters reset. With the journal off, nothing is written and nothing is kept (Clarification d).

Rejected:
- **One journal line per call.** That is 71 485 lines in 40 h.
- **Counting agents' calls.** They run outside orch, so the supervisor's wrapper log remains the source for them.

### Decision 9: Doctor check `bd-store`; feature `bd-maintenance` (REQ-570, modified workspace-doctor requirement)

`bd-store` (category `repo`) reports per repo `store <size>, backup <size>`, both with the store-size rule of Decision 5. `backup` is the size of `.beads/backup` alone.

- It warns when the store is over 1 GiB (2^30 bytes) and the repo has no `bd_gc` table. The hint names `repos.<db>.bd_gc.every_h` and `docs/guide/how/bd-maintenance.md`.
- Otherwise it reports `ok`.
- A repo without `.beads` is skipped, because the `repos` check reports it.

`beads.py` registers the opt-in feature `bd-maintenance`: `since` is the release version, `keys` is `("repos.*.bd_gc.every_h",)`, `docs` starts with `docs/guide/how/bd-maintenance.md`, and there is no command and no prompt. Its `applies` is false, so `config-coverage` never warns about it; the size-based warning of `bd-store` says it only when it matters.

Rejected:
- **A key for the 1 GiB threshold.** Nothing has measured another value, and the check only warns.
- **A `config-coverage` warning for every repo without `bd_gc`.** A small store does not need the collection.

### Clarifications

Binding for the implementation tickets of this change:

- **(a)** A write (any subcommand other than `show`/`list`/`ready`, from ANY thread) clears that db's cache entries; reads from other threads and reads with `fresh=True` bypass the cache and leave it unchanged.
- **(b)** Only outputs with return code 0 are stored.
- **(c)** Every `bd` subprocess of `beads.py` goes through one helper that holds `_db_lock(db)`, including the paths that bypass `bd()` today (`claim`'s `update --claim`, `bd_close`'s direct `close`, `dep_add`, which today runs without the lock, and `gc`); each of them clears the db's cache.
- **(d)** `beads.py` cannot import `journal` (`state` imports `beads`), so `loop.py` writes the `bd-gc` and `bd-calls` lines and switches counting with `beads.set_counting(journal.enabled())`.
- **(e)** `_holds` is an in-memory set and starts no `bd`; REQ-568 holds for it trivially and it stays as is.
- **(f)** A repo with no recorded `bd_gc.<db>.at` (missing or unparsable) is due and overdue: its first collection runs at the next pass start even when a job of the repo runs.

### Invariants

- **No push, tag or branch move.** `bd gc` is a local store operation. Its compact phase prunes remote-tracking refs of the Dolt store, not git refs, and orch pushes nothing. Branches still move only through `gitops.merge_into`.
- **Hooks never stop the loop.** No hook event is added, and a failing collection is caught (Decision 4).
- **No `shell=True`, no ticket text in argv.** The `bd gc` argv is fixed (Decision 2); cache keys are the argv orch already builds.
- **Lock order (ADR-0046) unchanged.** The collection holds only the repo's `bd` lock, which stays innermost. The pass cache takes no lock of its own beyond the thread-local owner check.

## Rejected alternatives

Each decision names its rejected alternatives. In short:

- collection on by default, or one workspace key (Decision 1);
- `bd gc` with decay, `bd flatten`, `--full`, a configurable argv (Decision 2);
- a pool job, waiting for idle without a limit, a wall-clock window (Decision 3);
- retrying in the next pass, no timeout (Decision 4);
- parsing `bd gc`'s output (Decision 5);
- a cache across passes or with a TTL, a worker-thread cache, batch reads or Dolt server mode (Decision 6);
- no fresh-read exception (Decision 7);
- one journal line per call, counting agents' calls (Decision 8);
- a threshold key, a `config-coverage` warning for every repo (Decision 9).

## Consequences and risks

- **New (contract changes, all optional):** the `orch.toml` key `[repos.<db>.bd_gc] every_h` (class `policy`); the state field `bd_gc` (an object per repo with `at` and `ok`); the journal kinds `bd-gc` and `bd-calls`; the doctor check `bd-store`; the feature `bd-maintenance`. No new CLI command, hook event, Beads label, result-file field, kind, prompt placeholder, fake-agent marker or dependency.
- **Changed meaning, not breaking.** Within one pass, orch reuses the output of a `bd show`, `bd list` or `bd ready` it already ran in the main thread, until it writes to that database. Its output is unchanged. `dep_add` now takes the `bd` lock like every other call (Clarification c).
- **R-211: a collection rewrites the store's old history and holds the store for its duration.** An interrupted or failed collection could leave the store slower or unusable, and a Dolt remote sync would see rewritten history. Mitigations:
  - opt-in per repo (Decision 1);
  - no decay and no flatten (Decision 2);
  - the idle preference (Decision 3);
  - the timeout and the one-try-per-interval rule (Decision 4);
  - the `bd-gc` journal line with store sizes (Decision 5);
  - the guide page `docs/guide/how/bd-maintenance.md`, which says to take a `bd backup` before the first collection and how to run `bd gc` by hand while orch is stopped.
- **Trade-off of the pass cache.** A read can be up to one pass old for writes by other processes. The fresh reads of Decision 7 cover every check of a write.
- **Security.** One new subprocess form, a fixed argv without ticket text, under the existing lock and timeout handling of `util.sh`. The pass cache never serves a check of a write. The security docs (REQ-563..REQ-570 index lines, R-211, threat-model section `## bd maintenance (ADR-0115)`) are written by the security-architecture ticket of this change.
- **No new runtime dependency** (ADR-0004).

## Implementation guidance

The tasks of `openspec/changes/bd-maintenance/tasks.md` cut the work. No new module; `docs/architecture.md` (the `bd` wrapper: lock, pass cache, maintenance, journal kinds) is updated by the docs ticket.

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; `docs/security/` (REQ-563..REQ-570, R-211, threat model) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Key | `confkeys.py`: `repos.*.bd_gc.every_h`, class `policy`, no default; `config.py`: range 1..720, unknown table key as error naming repo and key, reload keeps the previous config | 1 | `tests/unit/test_bd_gc_config.py`, `tests/unit/test_req_layered_catalog.py` |
| Collection | `beads.py`: `store_bytes(db: str) -> int`, `backup_bytes(db: str) -> int` (Decision 5 rule, `os.walk` without following links, `OSError` per file counts 0); `gc(db: str) -> GcResult` with `GcResult` a frozen dataclass `(ok: bool, duration_s: float, store_before: int, store_after: int, reason: str)`, argv `["bd", "gc", "--skip-decay", "--force"]` through the locked helper of Clarification c, `timeout=3600`, `check=False`; a timeout or `OSError` is `ok=False` with a one-line reason; `journal.append_bd_gc(...)`; `state.load_state` default `bd_gc = {}` | 2, 4, 5 | `tests/unit/test_bd_gc.py`, `tests/unit/test_state.py`, `tests/unit/test_journal.py` |
| Schedule | `loop.py`: `_bd_gc_due(s: dict, db: str, every_h: int, now: datetime, busy: bool) -> bool` (Decision 3, Clarification f); at each pass start before dispatch, per repo with `bd_gc` and no stop requested: run `beads.gc`, set `s["bd_gc"][db] = {"at": <start Z>, "ok": <bool>}`, log `bd gc <db> failed: <reason>` on failure, write the `bd-gc` line; any exception is logged and the pass goes on | 3, 4 | `tests/unit/test_bd_gc_schedule.py` |
| Pass cache | `beads.py`: `pass_cache() -> contextlib.AbstractContextManager[None]` with a thread-local owner; one locked helper `_run(db: str, argv: list[str], *, check: bool, fresh: bool = False, timeout: float \| None = None) -> subprocess.CompletedProcess[str]` used by `bd`, `claim`, `bd_close`, `dep_add`, `gc`; cache `dict[tuple[str, tuple[str, ...]], tuple[int, str]]` storing only return code 0 (Clarification b); `bd(..., fresh=False)`; `issue(db, tid, fresh=False)`; `claim`, `claimed`, `read_back_metadata`, `find_keyed_row` read with `fresh=True`; `loop.run`: `with beads.pass_cache():` around each pass, not around job bodies | 6, 7 | `tests/unit/test_bd_pass_cache.py`, `tests/integration/test_bd_pass_cache.py`, `tests/integration/test_req_claims.py`, `tests/unit/test_beads.py`, `tests/integration/test_beads.py` |
| Counters | `beads.py`: `set_counting(on: bool) -> None`, `take_counts() -> dict[str, BdCounts]` (returns and resets; `BdCounts` holds `calls: dict[str, int]`, `cache_hits: int`, `run_s: float`, `wait_s: float`); `journal.append_bd_calls(repo, calls, cache_hits, run_s, wait_s)`; `loop.py`: `beads.set_counting(journal.enabled())`, one line per db with calls every hour (monotonic) and in the `finally` of `run` | 8 | `tests/unit/test_bd_calls.py`, `tests/integration/test_req_metrics.py` |
| Doctor, feature | `doctor.py`: check `bd-store`, category `repo`, `BD_STORE_WARN = 2**30`; `beads.py`: `register_feature(Feature("bd-maintenance", since=<release>, keys=("repos.*.bd_gc.every_h",), docs="docs/guide/how/bd-maintenance.md, docs/reference/configuration.md", summary=..., applies=lambda c: False))` | 9 | `tests/unit/test_doctor_bd_store.py`, `tests/unit/test_feature_registry.py`, `tests/unit/test_doctor_config_coverage.py`, `tests/unit/test_mechanism_guide.py` |
| Docs, changelog | `docs/guide/how/bd-maintenance.md` (new), `docs/architecture.md`, `docs/reference/configuration.md` (generated), template `orch.toml` (commented `every_h = 24`); `added` and `changed` fragments | all | `tests/unit/test_docs_site.py`, `tests/unit/test_docs_reference.py`, `tests/integration/test_workspace_template.py` |

Error paths:

- `every_h` out of range, not an integer, or an unknown key in `bd_gc`: configuration error naming repo and key; exit 2 at start, previous configuration kept on reload.
- `bd gc` exits non-zero, times out, or cannot start: `ok=False`, one log line, state updated with this attempt's `at`, no retry before the next interval.
- Any other exception in the scheduled step: logged, the pass continues with dispatch.
- `bd_gc` in `state.json` not an object, or an entry without a parsable `at`: treated as no recorded collection (due and overdue, Clarification f).
- An unreadable file under `.beads`: counts as 0 bytes.
- A cached read whose original call failed: never stored (Clarification b), so the next caller starts `bd` and sees the error itself.

Tickets that touch the locked helper, `claim`/`bd_close`/`dep_add`, `gc` (a new subprocess form) or the cache read path are `security-sensitive`.

## Migration

None. Without `[repos.<db>.bd_gc]`, orch runs no collection. The pass cache changes no output. A `state.json` without `bd_gc` loads with an empty object; an older orch ignores the field and the two journal kinds, and `orch metrics` ignores kinds it does not know.
