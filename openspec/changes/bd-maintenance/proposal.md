# Proposal

## Why

- **Every `bd` call is slow, and under load it waits minutes.** On 2026-11-04 the user reported that Beads "is very slow ... makes commands sometimes unusable and will hit hard with a GUI or TUI" (candidate `beads-orch-xt11`). The supervisor measured this read-only on a copy of `.beads`. Each `bd` process spends about 2 s of CPU opening the store, even without contention: `show` 1.9–2.0 s, `list` 2.0 s, `ready` 1.4 s. While orch ran, parallel `bd show` calls took 44–48 s. One `bd show` by orch waited about 130 s at 0 % CPU on the store's exclusive `noms/LOCK`.
- **Cause 1: nothing ever garbage-collects the embedded Dolt store.** It holds 32 058 commits from 7 days. Every `bd` process loads the 1.35 GB journal file (1.03 M chunks) and its 30 MB `journal.idx`. The store grows about 190 MB per day, which adds about 0.25 s to each call per day. The data itself is small: 4 788 issues and 360 KB of metadata. Measured on the copy, `bd gc --skip-decay` took 11 s. It shrank the store from 1.9 to 1.3 GB and the journal to 17 MB. Afterwards `show` took 0.16 s, `list` 0.24 s and `ready` 0.20 s (about 12× faster), and 8 parallel `show` calls finished within 2.5 s.
- **Cause 2: orch keeps the single-writer store close to 100 % busy.** The `bd` wrapper log of follow-up `beads-orch-6lrh` holds 71 485 `bd` calls in 40.4 h: about 30 per minute, 46 per minute at p90, peaks of 4 per second. `show` makes up 66 % of them, `list` 12.6 k and `ready` 3.8 k. Writes are about 140 per hour, and each one is a Dolt commit. Agent hooks (`prime`, `memories`) add about 1.8 k. In the code, the main loop reads the same tickets again within one pass: `read_ready` runs once per pass, but `issue()`, `open_issues()` and `has_label()` re-read rows that another step of the same pass has already read (`loop.py`, `kinds.py`, `pipeline.py`, `gitops.py`, `cli.py` and others have about 110 call sites).
- **Not measured yet: how many calls a pass cache saves.** This change claims no call or time saving from the pass cache. It is required only to save where it can, and otherwise orch keeps today's behaviour. The `bd-calls` journal lines this change adds measure the saving after the release (Workflow follow-up). The only measured saving is the garbage collection, on the copy, as above.
- `.beads/backup` holds 908 MB (77 `.darc` files from Beads' auto-backup). That is Beads' own setting, so this change only reports the size (see Out of scope).

Candidates: beads-orch-xt11

This change takes the candidate `beads-orch-xt11`.

## What Changes

- **Opt-in store garbage collection per repo (REQ-563).** `[repos.<db>.bd_gc] every_h` (an integer from 1 to 720) turns on a scheduled Dolt garbage collection of that repo's Beads store. If unset, orch never runs one, as today.
- **When it runs (REQ-564).** A collection is due `every_h` hours after the last one, and at once if the repo has none recorded. orch runs it at the start of a loop pass, in the main thread, preferring a pass in which no job of that repo runs. Once it is overdue by another `every_h`, orch runs it anyway. It never runs while the loop is stopping.
- **How it runs (REQ-565).** The argv is fixed: `bd gc --skip-decay --force`. It never deletes issues. It runs under the repo's `bd` lock, so no other `bd` call of orch overlaps it, with a timeout of 3 600 s. orch records the time and the outcome in the state field `bd_gc`. A failed or timed-out collection logs one line and is tried again only after the next interval. It never stops the loop.
- **A journal line per collection (REQ-566).** The line has kind `bd-gc` and records the repo, `ok`, the duration and the store size in bytes before and after. The store size counts the `.beads` tree without `backup`.
- **Repeated reads are served from a pass cache (REQ-567).** Within one pass of the main loop thread, orch answers a `bd show`, `bd list` or `bd ready` it already ran with the same arguments from the stored output. It does not start `bd` again. Any other `bd` subcommand of orch for that repo clears that repo's cache, and the cache ends with the pass. Worker threads never use it. Every caller gets its own parsed copy.
- **Checks that need fresh data skip the cache (REQ-568).** These checks always start `bd`: the claim checks (`claim`, `claimed`, the holds check), `read_back_metadata` and the keyed lookup that guards against duplicate tickets (`find_keyed_row`).
- **orch counts its own `bd` calls (REQ-569).** Once per hour of the loop, and at its stop, orch writes one journal line `bd-calls` per repo with the counts per subcommand, the cache hits, the seconds spent in `bd` and the seconds spent waiting for the repo's `bd` lock. With the journal off, it writes nothing.
- **Doctor reports the store size (REQ-570).** A new check, `bd-store`, reports the size of each repo's Beads store and of its `backup` directory. It warns when a store is over 1 GiB and the repo has no `bd_gc` table, and the hint names `repos.<db>.bd_gc.every_h`.
- **Feature registration.** The opt-in feature `bd-maintenance` (keys `repos.*.bd_gc.every_h`, command none) has the guide page `docs/guide/how/bd-maintenance.md`. The `config-coverage` check never warns about it. The `bd-store` check does that, based on the store size.
- **Docs.** ADR-0115; `docs/architecture.md` (the `bd` wrapper: lock, pass cache, maintenance); `docs/reference/configuration.md` (generated); the security docs (REQ-563 to REQ-570, R-211); the guide page; `added` and `changed` fragments.

New:
- the `orch.toml` key `[repos.<db>.bd_gc] every_h`;
- the state field `bd_gc` (an object per repo with `at` and `ok`);
- the journal line kinds `bd-gc` and `bd-calls`;
- the doctor check `bd-store`;
- the feature `bd-maintenance`.

No new CLI command, hook event, Beads label, result-file field or dependency.

Not breaking: the new key is optional, and without it orch never collects garbage. The pass cache changes no output. It only skips a `bd` process whose output orch already holds from the same pass, with no orch write in between. The new state field and journal kinds are optional for readers, and `orch metrics` ignores lines of kinds it does not know.

Out of scope:
- Deleting closed issues (Beads' decay phase). orch reads closed tickets: `find_keyed` with `closed_ok`, `closed_with_labels` and `all_issues`.
- `bd flatten`, a full-generation collection (`--full`) and a configurable `bd gc` argv.
- Beads' auto-backup (`.beads/backup`, `backup.enabled`). That is Beads' setting. orch only reports the size in `bd-store`.
- The `bd` calls of agents and their hooks (`bd prime`, `bd memories`). They run in the agent's process, outside orch's lock and cache.
- Dolt server mode, batch reads (`bd show` of several ids) and a cache that lasts across passes. Each is a separate candidate if the `bd-calls` data asks for it.
- Setting `bd_gc` for this repo. That uses what the change adds, so it is a Workflow follow-up.

## Capabilities

### New Capabilities

- `bd-maintenance`:
  - The store collection is opt-in per repo (REQ-563).
  - When it runs (REQ-564).
  - How it runs, and its state (REQ-565).
  - Its journal line (REQ-566).
  - The pass cache for repeated reads (REQ-567).
  - Fresh reads for checks of a write (REQ-568).
  - The `bd` call counts in the journal (REQ-569).
  - The doctor check `bd-store` (REQ-570).

### Modified Capabilities

- `workspace-doctor`: the requirement "The built-in opt-in features are registered" adds `bd-maintenance`.

## Impact

- **Code:**
  - `beads.py`: `gc(db)`, `store_bytes(db)`, the pass cache (`pass_cache()` context manager, the read set, clearing on a write, the `fresh=True` path for REQ-568) and the call counters.
  - `loop.py`: the due check and the run at the start of a pass, the pass cache around each pass, and the hourly `bd-calls` line.
  - `journal.py`: `append_bd_gc` and `append_bd_calls`.
  - `state.py`: the `bd_gc` default.
  - `confkeys.py` and `config.py`: the key and its range.
  - `doctor.py`: the `bd-store` check.
  - The feature registration in `beads.py`.
- **Tests:**
  - `tests/unit`: the key, the due rule with a stubbed clock and stubbed jobs, the argv and the failure paths with a stubbed `sh`, the journal lines, the cache (hit, clearing on a write, end of pass, worker thread, the copy per caller), the fresh reads, the counters, the doctor check on a temporary tree, the feature registration.
  - `tests/integration`: one loop pass through the fake `bd` with `FAKE_BD_LOG`, showing no repeated read without a write in between, and a due collection that runs `bd gc --skip-decay --force` once.
- **Invariants:** no push, tag or branch move is added, and merges still go only through `merge_into`. No hook event is added, so "hooks never stop the loop" is untouched. A failing collection never stops the loop either. The `bd gc` argv is fixed and takes no ticket text, with no `shell=True`. The `bd` lock order of ADR-0046 is unchanged: the collection holds only the repo's `bd` lock, like any other `bd` call.
