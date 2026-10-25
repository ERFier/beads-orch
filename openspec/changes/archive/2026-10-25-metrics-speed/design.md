# Design

## Context

- **Grouping today.** `specs.change_group(repo, tid, cache, s)` returns `root_of(tid)` for a dotted id. For any other id it returns `tid` unless `repo` is a configured repo and `tid` fullmatches `gitops._ID_OK` without a leading `-` (REQ-117 (a)). Then it runs `issue(repo, tid)` (`bd show <tid> --json`) once per `(repo, tid)` and caches the parent in `cache[(repo, tid)]`. A parent that fails the same id check, a missing parent and a `bd` failure (`OSError`, `ValueError`, `SubprocessError`) map the ticket to itself.
- **Callers.** `cli.cmd_metrics` builds one `cache` per invocation and uses it for the change table and for `_metrics_tests` (`--tests`). `candidates._metrics(s)` builds its own `cache` each time `build_input` runs, which happens before every ranking agent. `change_display` adds the folder name from the state and makes no `bd` call.
- **One list call.** `beads.all_issues(db)` runs `bd list --all --limit 0 --json`, accepts a list or `{"issues": [...]}`, and raises `RuntimeError` on no output or rows of an unexpected shape. The real `bd` puts `parent` on each row that has one. `candidates._rows_of` already calls it for every repo in `build_input`.
- **Fakes.** `tests/fakes/bd` keeps no `parent` field. The metrics tests put `_parent_bd` (in `tests/integration/test_logs_metrics.py`) ahead of it on `PATH`; it logs its argv and answers only `show` today.

## Goals / Non-Goals

**Goals:**
- At most one `bd` call per repo for change grouping in one `orch metrics` invocation, with or without `--since` and `--tests`.
- No extra `bd` call for grouping in the rank input.
- The same groups as today for the same journal and the same tickets.

**Non-Goals:**
- A persistent ticket → parent map, cache or process pool.
- Making the remaining single call faster, or running it in the background.
- Changing what `orch metrics` prints.

## Decisions

### 1. One parent map per repo, built lazily in the caller's cache

`change_group` keeps its signature. When it needs the parent of an undotted, checked id of a configured repo and `cache` has no map for that repo yet, it calls `all_issues(repo)` once and stores `cache[repo] = parents_of(rows)`. The lookup is then `cache[repo].get(tid, tid)`. So a repo is listed only when at least one of its journal lines needs it, and at most once per cache.

`parents_of(rows)` is one helper in `specs`. It keeps a row only if it is a dict whose `id` is a string and whose `parent` is a string that fullmatches `gitops._ID_OK` and does not start with `-`. Every other row is skipped, so an unusable parent maps its ticket to itself, as today.

*Rejected:* a separate pre-pass in `cmd_metrics` that collects the repos first. It would duplicate the id checks of `change_group` and would need the same code a second time in the rank input.

### 2. A failing list maps the whole repo to itself, once

If `all_issues` raises (`RuntimeError`, `OSError`, `ValueError`, `SubprocessError`), `cache[repo]` becomes an empty map. Every ticket of that repo then maps to itself, which is today's fallback, and the call is not retried in the same invocation. Today a failure costs one `bd` call per ticket; a retry per ticket would bring that back.

### 3. The rank input reuses its rows

`build_input` already holds the `bd list --all` rows of every repo from `_rows_of`. It passes them on to `_changes` and `_metrics`, which start their cache with `parents_of` of each repo's rows. Grouping then makes no `bd` call. If `_rows_of` fails, `build_input` already raises `CandidatesError` before any grouping, so nothing changes there. A repo that `_rows_of` did not list (not in `all_dbs()`) would get the lazy call of Decision 1; in practice `all_dbs()` covers every configured repo.

### 4. Nothing is stored beyond one invocation

The map lives in the `cache` dict of one `cmd_metrics` call or one `build_input` call. No `state.json` entry, no file next to the journal and no `parent` field in journal lines. Parents change when tickets are re-parented or created. A stored map would get out of sync, and a stale group would silently move cost between changes. (User decision, 2026-10-24.)

*Rejected:* a persisted map, a parent recorded at journal time, a long-lived `bd` process.

### 5. No journal id reaches `bd`

The list call has fixed arguments. Journal ids are only looked up in the map. REQ-117 (a) still holds (an unconfigured repo or an unchecked id gets no call and maps to itself), and the threat-model row RJ17 gets simpler: the risk "a journal id becomes a `bd` option" no longer has a path. The id check stays, because it also decides which ids are looked up and keeps the behaviour equal to today.

### 6. The time saving is measured after the release

What was measured is the cost of the `bd show` calls (11.26 s of 11 s idle, 5–28 s per call under load). The time of one `bd list --all` on this repo was not measured. The requirements therefore count `bd` calls. The wall time of `orch metrics` and the stall before a ranking run are measured after the release (Workflow follow-up), on the real journal, by the supervisor or the human, because that needs the real `bd`.

## Risks / Trade-offs

- **One large call instead of many small ones.** On a repo with many tickets `bd list --all` returns more data than the handful of `bd show` calls a small journal needs. With today's numbers (1959 tickets, 123–128 undotted journal tickets) the single call is expected to be cheaper; the follow-up measurement checks this.
- **A ticket the list does not return.** If `bd list --all` leaves out a ticket that `bd show` would find (for example a deleted one), that ticket now maps to itself. Today a deleted ticket's `bd show` fails and maps it to itself too. The follow-up compares the change table before and after on the real journal.
- **Memory.** The map holds one entry per ticket with a parent of the repos that are listed, for the length of one invocation.

## Migration Plan

None. No stored data, no config, no output change. Rolling back restores the per-ticket `bd show`.
