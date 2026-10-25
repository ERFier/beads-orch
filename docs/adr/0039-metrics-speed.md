# ADR-0039: One `bd list` per repo for change grouping in `orch metrics` and the ranking input

Status: Accepted · Date: 2026-10-25 · Builds on ADR-0004 (stdlib-only runtime package), ADR-0022 (run journal, Decision 6: `orch metrics` groups by change through `bd show`, REQ-117), ADR-0025 (ranking input, `candidates.build_input`)

## Context

**`orch metrics` spends almost all its time in `bd show`.** It groups each journal line by change or epic with `specs.change_group`. A dotted id such as `x-1a2b.3` resolves locally through `root_of`. Every other ticket costs one sequential `bd show <id> --json` (`beads.issue`), once per distinct ticket. The change takes one candidate: `beads-orch-698j` ("orch metrics is slow: one bd show per undotted journal ticket"; `openspec/changes/metrics-speed/proposal.md`).

**Measured on 2026-10-23/24** with this repo's journal `.orchestra/runs.jsonl` (1787 lines, 768 distinct tickets, 123–128 of them undotted):

- Idle (orch stopped): 11 s wall time. The 128 `bd show` calls take 11.26 s, which is 97 % of the run at 88 ms each. Reading the journal, summing and loading the state take about 0.3 s together.
- Under load (a tester running `pytest -n auto` on this 4 GB / 12 CPU devcontainer): one `bd show` took 5–28 s, so `orch metrics` takes 10–60 min.
- The calls also run for `--tests` and `--since`.

**The same path stalls the loop.** `candidates.build_input` runs before every ranking agent (from `kinds.py`, so after each finished change). It sums the journal through `candidates._metrics`, which calls `specs.change_group` too. The loop is single-threaded, so it stalls without a log line:

- about 5 min before the ranking run for `pz2q` (22:43:44 → 22:48:59);
- about 5 min before the ranking run for `gjk7` (08:38:33 → 08:43:30).

Under load it could block orch for 10–60 min. A stalled loop dispatches nothing, so this time is lost for every ticket.

**One call is enough.** `bd list --all --limit 0 --json` returns every ticket of a repo with its `parent` field when it has one. Checked on 2026-10-24: 1959 tickets, 1583 with a parent, in one call. The time of one `bd list --all` call on this repo was not measured.

**The code today** (develop at d200291):

- `specs.change_group(repo, tid, cache, s)` returns `root_of(tid)` for a dotted id. It returns `tid` for a repo that is not in `C.repos`, or an id that does not fullmatch `gitops._ID_OK` or starts with `-` (REQ-117 (a)). Otherwise it runs `issue(repo, tid)` once per `(repo, tid)` and stores the parent in `cache[(repo, tid)]`. A parent that fails the same id check, a missing parent and a `bd` failure (`OSError`, `ValueError`, `SubprocessError`) map the ticket to itself.
- `cli.cmd_metrics` builds one `cache` per invocation and uses it for the change table and for `_metrics_tests` (`--tests`).
- `candidates._metrics(s)` builds its own `cache` each time `build_input` runs. `candidates._rows_of` already calls `beads.all_issues` for every repo of `all_dbs()` in the same `build_input`.
- `beads.all_issues(db)` runs `bd list --all --limit 0 --json`, accepts a list or `{"issues": [...]}`, and raises `RuntimeError` on no output or rows of an unexpected shape.
- `tests/fakes/bd` keeps no `parent` field. The metrics tests put `_parent_bd` (`tests/integration/test_logs_metrics.py`) ahead of it on `PATH`; it logs its argv and answers only `show` today.

This ADR records Decisions 1–6 of `openspec/changes/metrics-speed/design.md`, their rejected alternatives, the invariants and the risks. The delta specs add two requirements:

- **REQ-234** "Change grouping makes at most one bd call per repo" (`specs/run-metrics`);
- **REQ-235** "The ranking input groups runs without extra bd calls" (`specs/candidate-ranking`).

The numbers follow ADR-0037 (REQ-212..REQ-219) and the parallel change integration-conflicts, which reserves ADR-0038 and REQ-220..REQ-233. `tasks.md` 1.1 of the change still names ADR-0037, REQ-212 and REQ-213; this ADR's numbers replace them.

**Contract changes:** none.

- No persistent map, cache or process pool.
- No new `orch.toml` key, state field, result field, journal field, hook event, kind, prompt placeholder, label, CLI command or dependency.
- The output of `orch metrics` and the rank input stay unchanged for the same journal and the same tickets.
- `tests/fakes/` is unchanged.
- Not BREAKING for `orch.toml` or result files.
- One `fixed` changelog fragment ships.
- REQ-117 (b) changes from "at most one call per distinct `(repo, tid)`" to "at most one call per repo". The threat-model update (RJ17, REQ-117 text) is a separate ticket.

## Decision

### 1. One parent map per repo, built lazily in the caller's cache (design Decision 1; REQ-234)

`change_group` keeps its signature `change_group(repo: str, tid: str, cache: dict, s: dict) -> str`. The dotted-id path and the id checks of REQ-117 (a) stay as they are. When it needs the parent of an undotted, checked id of a configured repo and `cache` has no map for that repo yet, it calls `all_issues(repo)` once and stores `cache[repo] = parents_of(rows)`. The lookup is then `cache[repo].get(tid, tid)`.

So a repo is listed only when at least one of its journal lines needs it, and at most once per cache. A repo whose journal lines have only dotted ids, unusable ids or no lines at all gets no `bd` call. `change_group` no longer calls `beads.issue`.

`parents_of(rows)` is one new helper in `specs`. It keeps a row only if:

- the row is a dict;
- its `id` is a string;
- its `parent` is a string that fullmatches `gitops._ID_OK` and does not start with `-`.

Every other row is skipped, so an unusable parent maps its ticket to itself, as today. A ticket the list does not contain also maps to itself.

*Rejected:* a separate pre-pass in `cmd_metrics` that collects the repos first and lists them before grouping. It would duplicate the id checks of `change_group`, and the rank input would need the same code a second time.

### 2. A failing list maps the whole repo to itself, once (design Decision 2; REQ-234)

If `all_issues` raises `RuntimeError`, `OSError`, `ValueError` (which includes `json.JSONDecodeError`) or `subprocess.SubprocessError`, `cache[repo]` becomes an empty map. Every ticket of that repo then maps to itself, which is today's fallback for a failing `bd show`. The call is not retried in the same invocation: today a failure costs one `bd` call per ticket, and a retry per ticket would bring that back. `orch metrics` still exits 0.

*Rejected:* retrying the list per ticket or per journal line. It restores the per-ticket cost on exactly the slow, failing `bd` this change is about.

### 3. The rank input reuses its rows (design Decision 3; REQ-235)

`build_input` already holds the `bd list --all` rows of every repo from `_rows_of`. It passes them on to `_changes` and `_metrics`. `_metrics` starts its cache with `cache[db] = parents_of(rows of db)` for each listed repo, so grouping makes no `bd` call. The per-change figures (`runs`, `agent_s`, `gate_s`, `cost_usd`) stay the same.

If `_rows_of` fails, `build_input` already raises `CandidatesError` before any grouping, so nothing changes there. A repo that `_rows_of` did not list (not in `all_dbs()`) would get the lazy call of Decision 1; in practice `all_dbs()` covers every configured repo.

*Rejected:* letting `_metrics` call `change_group` with an empty cache, so that it lists every repo a second time. It doubles the slowest call of `build_input` for no gain.

### 4. Nothing is stored beyond one invocation (design Decision 4)

The map lives in the `cache` dict of one `cmd_metrics` call or one `build_input` call. There is no `state.json` entry, no file next to the journal and no `parent` field in journal lines. Parents change when tickets are re-parented or created. A stored map would get out of sync, and a stale group would silently move cost between changes. (User decision, 2026-10-24.)

*Rejected:*

- (a) A persisted ticket → parent map (in `state.json` or a file next to the journal). It gets out of sync with Beads and needs invalidation that orch cannot do reliably.
- (b) The parent recorded in each journal line at journal time. It is a new journal field, it is wrong after a re-parent, and old lines lack it, so the `bd` path stays anyway.
- (c) A long-lived `bd` process or a process pool. It adds process management to a stdlib-only CLI for a cost that one list call already removes.

### 5. No journal id reaches `bd` (design Decision 5; REQ-234)

The list call has fixed arguments (`list --all --limit 0 --json`). Journal ids are only looked up in the map. REQ-117 (a) still holds: an unconfigured repo or an unchecked id gets no call and maps to itself. The risk "a journal id becomes a `bd` option" (threat-model row RJ17) no longer has a path. The id check stays, because it also decides which ids are looked up and when a repo is listed, and keeps the behaviour equal to today.

### 6. The time saving is measured after the release, not required (design Decision 6)

What was measured is the cost of the `bd show` calls (11.26 s of 11 s idle, 5–28 s per call under load). The time of one `bd list --all` on this repo was not measured. The wall-time saving of `orch metrics` and of the ranking input is therefore a hypothesis, not a requirement. REQ-234 and REQ-235 count `bd` calls, which the offline tests can count.

The wall time of `orch metrics` and the stall before a ranking run are measured after the release on the real journal, by the supervisor or the human, because that needs the real `bd`. This is a Workflow follow-up in `openspec/changes/metrics-speed/tasks.md`, not code. The same follow-up compares the change table before and after.

### Non-goals

- A persistent ticket → parent map, cache or process pool.
- Making the remaining single call faster, or running it in the background.
- Changing what `orch metrics` prints, or skipping the change table when only other tables are wanted.
- The test-budget record at change merge (`gitops._test_budget`) and the gate-debt check (`loop._gate_debt_one`). Both read journal lines only and make no `bd show` per ticket.

## Invariants touched

- No push, no branch moves, and hooks never stopping the loop: not touched.
- Journal lines never drive a decision (REQ-112 (b)): unchanged. Grouping only feeds `orch metrics` output and the rank input's `changes` figures, as today.
- Journal fields never become a `bd` argument. This gets stronger: the only `bd` call of grouping has fixed arguments, so no journal id reaches `bd` at all.
- `orch.toml`, state, result-file and journal fields are unchanged. No event, kind, placeholder, label, command or dependency is added. Not BREAKING.

## Consequences and risks

- **One large call instead of many small ones.** On a repo with many tickets, `bd list --all` returns more data than the handful of `bd show` calls a small journal needs. With today's numbers (1959 tickets, 123–128 undotted journal tickets) the single call is expected to be cheaper. Decision 6's follow-up checks this.
- **A ticket the list does not return.** If `bd list --all` leaves out a ticket that `bd show` would find (for example a deleted one), that ticket now maps to itself. Today a deleted ticket's `bd show` fails and maps it to itself too. The follow-up compares the change table before and after on the real journal.
- **A failing list affects the whole repo.** Every undotted ticket of that repo maps to itself for that invocation, where today only the tickets whose `bd show` failed did. The output is the same fallback that a failing `bd` gives today, and the next invocation lists again.
- **Memory.** The map holds one entry per ticket with a parent, for the repos that are listed, for the length of one invocation (about 1600 entries in this repo today).
- **The loop still makes one `bd list` per repo before a ranking run.** That call was already there (`_rows_of`); this change adds none. The ranking stall caused by grouping goes away.
- **Security.** RJ17 gets simpler and REQ-117 (b) changes wording (at most one call per repo). The threat-model update is a separate ticket; no new risk is added.

## Implementation guidance

Work packages map to `openspec/changes/metrics-speed/tasks.md`.

- **`specs.parents_of`** (REQ-234): `def parents_of(rows: Iterable[object]) -> dict[str, str]` in `src/beads_orch/specs.py`. It returns `{row["id"]: row["parent"]}` for the rows that pass the checks of Decision 1 and skips all others. Test: a unit test in `tests/unit/test_specs.py` with rows whose parent is a good id, `-x`, `--help`, `5`, missing, and a non-dict row and a row without a string `id`, which asserts that only the good row is kept.
- **`specs.change_group`** (REQ-234, Decisions 1, 2 and 5): keep the signature and the dotted-id and id-check paths. Replace the `issue(repo, tid)` block by:

  ```python
  if repo not in cache:
      try:
          cache[repo] = parents_of(all_issues(repo))
      except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
          cache[repo] = {}  # a failed list maps the repo's tickets to themselves
  return cache[repo].get(tid, tid)
  ```

  Add `all_issues` to the `.beads` imports; `issue` stays imported because other functions of `specs` use it. The cache now has string keys (repo names) holding dicts; no caller reads the cache. Test: the unit tests of `change_group` in `tests/unit/test_specs.py` fake `all_issues` instead of `issue`: three undotted ids of one repo → one `all_issues` call; only dotted ids → none; an unconfigured repo or an id starting with `-` → none and maps to itself; `all_issues` raises → every id maps to itself and a second id makes no second call.
- **`orch metrics`** (REQ-234): `cli.cmd_metrics` is unchanged; it already shares one `cache` between the change table and `_metrics_tests`. Test: the integration tests in `tests/integration/test_logs_metrics.py` and `tests/integration/test_req_metrics.py` count `bd` calls with `_parent_bd`. The helper learns to answer `list --all --limit 0 --json` with rows built from its `parents` argument and keeps logging argv. The scenarios of REQ-234 become tests: many undotted tickets → exactly one `list` call per repo and no `show` call, with the change rows `p-9` and `p-3`; `--since` and `--tests` → at most one call per repo; only dotted ids → no call; a failing list → one call, exit 0, rows `p-1` and `p-2`; unusable ids and the parent `--help` → no journal id in any logged argv and `--help` nowhere in the output. The existing REQ-117 (a)/(b) tests are updated from `show` counts to `list` counts.
- **Rank input** (REQ-235, Decision 3): in `src/beads_orch/candidates.py`, `build_input` passes its `rows` (the `list[tuple[str, dict]]` from `_rows_of`) to `_changes(s, rows)`, which passes them to `_metrics(s, rows)`. `_metrics` groups the rows by `db`, starts `cache = {db: specs.parents_of(rs) for db, rs in grouped.items()}` and then calls `change_group` as today. Its exception handling stays. Test: one unit test in `tests/unit/test_candidates_input.py` that builds the input for two repos whose journal lines name undotted tickets with parents, with `all_issues` faked to count calls and `issue` faked to fail: exactly one `all_issues` call per repo, no `issue` call, and each change's `runs` counts its child tickets; plus a row with parent `-x` or a non-string parent, whose runs count under the ticket itself.
- **Docs:** this ADR and its line in `docs/decisions.md`. The threat-model update (RJ17, REQ-117 (b) text, REQ-234/REQ-235 rows) is the next ticket.
- **Changelog:** one `fixed` fragment: `orch metrics` and the ranking input list each repo once instead of running one `bd show` per ticket.
- The `specs.change_group` and `candidates` tickets are `security-sensitive`: they change which `bd` subprocess runs and parse its output.

## Migration

None. No stored data, no config, no output change. Rolling back restores the per-ticket `bd show`.
