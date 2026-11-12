# ADR-0021: Dispatch order, WIP limit and expedite

Status: Accepted · Date: 2026-10-17 · Builds on ADR-0006 (loop safeguards), ADR-0012 (change label and ticket hierarchy), ADR-0018 (send-back counting in `st["sendbacks"]`), ADR-0019 (integration branches and the change merge) · Amended by [ADR-0110](0110-dispatch-hold.md) (Decision 3: running new work counts; new work starts only below the limit) and [ADR-0111](0111-expedite-ranking.md) (Decision 3: a ticket of a `rank` role is never held or counted by the WIP limit) and [ADR-0117](0117-work-limits.md) (Decision 3: the ticket being merged does not count; the hold line splits review, queued and merging)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0046](0046-parallel-dispatch.md) (D6): running marker no longer written; merging read from runs entries; [ADR-0110](0110-dispatch-hold.md) (D3): running new work counts; new work starts only below the limit; [ADR-0111](0111-expedite-ranking.md) (D3): rank-role ticket never held or counted by WIP; [ADR-0117](0117-work-limits.md) (D3): ticket being merged does not count; hold line splits review/queued/merging; [ADR-0138](0138-admission-manager.md) (D3): WIP moved to admission manager; in-place amendment of ADR-0138: stage-3 held.

## Context

orch starts new work while finished work waits (`openspec/changes/flow-order/proposal.md`, "Why"). `loop.next_ticket` returns the first row of `bd ready` that passes its filters, and Beads sorts `bd ready` by priority, then age. A review ticket inherits its implementation ticket's priority (`kinds.py`) but is created later, so it sits behind every older open ticket of that priority. The same holds for a ticket sent back by a review or a merge.

- **2026-10-09:** when the weekly limit hit at 03:00, nine implementation tickets of the loop-safeguards epic were waiting in `awaiting-review`, some for two hours, while orch kept starting new implementation tickets. 782.43 and 782.12 were then sent back for merge conflicts after their reviews. The longer finished work waits, the more merges land in between, and the more rework follows.
- **Integration branches (ADR-0019) raise the stakes:** a change reaches the base only when every member is merged into its branch. A change converges only when its reviews, rework and merges run before new work.
- **Business priority has no lever:** on 2026-10-07 the user raised one ticket to P0 and deferred nine others by hand to run one change first. Tickets the planner creates later get the planner's priorities and fall behind again.
- **The pipeline is invisible:** `orch status` shows neither tickets in review nor those waiting for an answer or a repo. On 2026-10-07 a ticket in `awaiting-review` looked stuck. On 2026-10-16 the console's last line named a finished review while orch ran the merge gate of its parent.

This ADR records Decisions 1–7 of `openspec/changes/flow-order/design.md` (delta specs `dispatch-order` and `status-report`, both new capabilities) and settles what the design leaves open: the module of the pure functions, the change-name rules, how `orch expedite` finds the database, and the exact status lines.

**Contract changes:** one new optional configuration key (`[general] wip_limit`), one new optional state field (`expedited`), two optional fields of the running marker, two new commands (`orch expedite`, `orch unexpedite`) and new `orch status` sections. No new result-file field, event, kind or prompt placeholder; no new fake-agent marker.

## Decision

### 1. Filter first, then order

- `next_ticket` keeps every filter unchanged (status `open`, no `HOLD_LABELS`, a configured role at the repo's level, a tool not paused, no open sub-tickets, no change hold) and their log-once memos (`_WAITING`, `_HELD`, `_CHANGE_HELD`) where they are.
- Instead of returning the first passing row, it collects every passing row of a database as a `flow.Candidate` and returns the first of `flow.order(...)`.
- `order` sorts by `(expedite_rank, stage, index_in_ready)`. `index_in_ready` is the row's position in that database's `bd ready` list, so priority, then age, stays the tie-break inside a stage.
- Databases are still walked in `all_dbs()` order: the first database with a non-empty ordered list wins (see Non-goals).
- **The pure functions live in a new module `src/beads_orch/flow.py`.** It imports only the standard library and `config` (`root_of`, `key`). It must not import `beads`, `gitops`, `kinds`, `loop` or `cli`, and it starts no process, so it is tested in `tests/unit`. `loop` and `cli` import it. The architecture table gains a row for it.

### 2. Stage from state, not from labels

`flow.stage(c, s, open_rows) -> int` for a candidate `c` of database `db`:

1. **Review:** the role's `kind` is `review`.
2. **Rework:** `s["tickets"][key(db, tid)]` exists and has `attempts`, `review_rounds` or `sendbacks` greater than 0.
3. **In flight:** another open ticket of the same tree has a state entry with a `branch` (it has started and is not closed). Trees of a ticket (`flow.trees(db, tid, s) -> set[str]`):
   - `"root:" + (root_of(tid) or tid)`, the hierarchy of ADR-0012;
   - `"change:" + k` for every record `k` of `s["specs"]` with `k.startswith(db + ":")`, not `done`, where `tid` is in `rec["tickets"]` or `tid` starts with `rec["epic"] + "."`. Integration and non-integration records count alike.

   `o` is in flight for `c` when `o["id"] != tid`, `trees(db, o["id"], s) & trees(db, tid, s)` is not empty, and `s["tickets"].get(key(db, o["id"]), {}).get("branch")` is truthy. `open_rows` is that database's `open_issues` list.
4. **New:** everything else (new work, plans, questions, archives).

The pure functions read state with `.get()` only and never call `state.tstate`, which would create entries.

### 3. WIP count from one read per pass

*Amendment 2026-11-05:* amended by [ADR-0117](0117-work-limits.md) Decisions 8 and 9: a `ready-to-merge` ticket that a running merge job names in its `merging` field does not count toward `wip_limit`; the log line becomes `new work waits: <a> in review, <q> queued for merge (+<m> merging, not counted), <k> new running, wip_limit <n>`.

- **Waiting set:** `flow.waiting(open_by_db, has) -> list[str]` returns the sorted `"<db>:<tid>"` of open tickets in every database that carry `awaiting-review` or `ready-to-merge`. `has` is injected (the loop and status pass `beads.has_label`), so the function stays pure.
- **When it is read:** at most once per pass, and only when the first row of some database's ordered list is a stage-4 row outside every expedited tree and `wip_limit > 0`. It is a lazy callable handed to `order`. Because `order` sorts expedited rows first and stage 4 last, a held stage-4 row means every later row of that database is held too.
- **Hold:** with `len(waiting) > wip_limit`, `order` drops the non-expedited stage-4 rows, and `next_ticket` moves on to the next database (stage 1–3 rows there still run).
- **Log line:** `new work waits for <n> tickets in review or merge`, once per change of the waiting set. The module-level memo `loop._WIP: tuple[str, ...] | None` holds the last logged set and is reset to `None` in any pass where the limit does not hold, so a later hold logs again.

Amended by [ADR-0110](0110-dispatch-hold.md) (2026-11-03): the count also includes running ticket jobs whose `runs` entry has `"new": true` (stage 4 at dispatch) and whose ticket carries neither label, and a non-expedited stage-4 ticket starts only while that count is **below** `wip_limit`; the free places are spent within a pass, and the log line becomes `new work waits: <w> in review or merge, <n> new running, wip_limit <l>`.

Amended by [ADR-0111](0111-expedite-ranking.md) (2026-11-04): a ticket whose role has kind `rank` (the ranking ticket) is never held by the WIP limit and never counted as new work, like review and answer tickets; its stage and priority keep their place in the order.

### 4. Expedite in state

- **Data:** `s["expedited"]` is a list, in marking order, of `{"db": str, "kind": "ticket" | "change", "id": str, "since": str}`. For a ticket mark, `id` is the ticket id. For a change mark, `id` is the change name (the folder name under `openspec/changes/`). `since` is `datetime.now(UTC).isoformat(timespec="seconds")`. It is a top-level list that `save_state` merges per entry against the saver's base (see Consequences).
- **Rank:** `flow.expedite_rank(c, expedited, s) -> int` is the index of the first mark whose tree contains `c`, else `len(expedited)`. A candidate is in a mark's tree when the mark's `db` equals the candidate's db and:
  - **ticket mark:** `tid == id` or `tid.startswith(id + ".")` (descendant via parent);
  - **change mark:** the record `s["specs"][f"{db}:openspec/changes/{id}"]` exists and `tid` is in its `tickets`, or `tid` starts with its `epic + "."`; or the candidate's `spec_key` (the key of the row's `Spec:` line, set by the loop with `specs.spec_ref`) equals that record key. The last rule expedites the plan, replan and archive tickets of the change, including the plan ticket created before the record exists.

  Tickets created after the mark are covered, because the rank is computed per pass from current state.
- **Pruning:** at the start of a pass, right after `check_changes`, `flow.prune(expedited, open_by_db, specs, folder_exists) -> (kept, removed)` removes:
  - ticket marks whose root is not among the open rows of its database (closed or gone);
  - change marks whose record is `done`, or that have no record and whose folder no longer exists (archived).

  The loop logs one line per removed mark (`expedite: <id> finished, mark removed`). It reads `open_issues` only for databases that hold a ticket mark, and keeps that read in the per-pass cache (Implementation guidance).
- **Commands:**

  ```
  orch expedite <ticket> [--repo NAME]
  orch expedite --change NAME [--repo NAME]
  orch unexpedite <ticket> [--repo NAME]
  orch unexpedite --change NAME [--repo NAME]
  ```

  - The ticket id and `--change` are mutually exclusive; exactly one is required (argparse exits 2 otherwise).
  - Each command does `load_state()`, changes `s["expedited"]` and calls `save_state(s)`, which takes the state lock. They never write to Beads.
- **Finding the database of a ticket:**
  - With `--repo`, it must be a configured repo (else `Unknown repo 'X'.`, exit 1), and `bd show <id>` runs in that database only.
  - Without `--repo`, it is `beads.find_db(tid, s)` (the state index, then `bd show` per database in `all_dbs()` order, as `orch approve` does).
  - No database found → `Unknown ticket <id>.`, exit 1, nothing stored.
  - A closed ticket → `<id> is closed; nothing to expedite.`, exit 1, nothing stored.
  - The id reaches `bd` only as one list argument (`bd show <id>`, no shell).
- **Finding the database of a change:**
  - With `--repo`, it is that repo.
  - Without `--repo`, it is every configured repo in `all_dbs()` order whose `repo_path(db) / "openspec" / "changes" / NAME` is a directory.
  - None → `Unknown change NAME.`, exit 1. More than one → `Change NAME exists in A, B; give --repo.`, exit 1.
- **Change-name rules:** `flow.check_change_name(name) -> str` raises `ValueError("invalid change name: <repr>")` unless all of these hold:
  - `name` matches `^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$`: one path component, no `/` or `\`, no leading `-` or `.`, no whitespace or control characters, at most 100 characters;
  - it does not contain `..`;
  - it is not `archive` (OpenSpec's folder of archived changes).

  For `expedite`, the folder must also be a directory whose `resolve()` has `(repo_path(db) / "openspec" / "changes").resolve()` as its parent, so a symlink cannot point outside. The rules apply to `expedite` and `unexpedite`. `orch plan --change` keeps its current `specs.check_path` check in this change.
- **Idempotence:** marking twice keeps one entry. The match is on `(db, kind, id)`; the first `since` and the position stay, and the command prints `<id> is already expedited.` with exit 0. `unexpedite` removes the matching entry: no `bd show`, and no folder check, because the root may already be closed or archived; without a matching entry it prints `<id> is not expedited.` with exit 0. Success prints `Expedited <id> (<db>).` / `Unexpedited <id> (<db>).`
- **Expedite only reorders:** filters still apply to expedited rows, so a blocked or held expedited ticket never stops other work. The WIP hold does not apply to expedited rows.

### 5. Status from the same functions

`orch status` uses `flow.stage`, `flow.order`, `flow.waiting` and `flow.expedite_rank`, and the loop's filter in a quiet form (Implementation guidance), so its numbers match what `orch run` would pick. All sections are left out when empty. The new lines:

```
== <db>: … (existing line)
   In review:
     6rs.1 → review 6rs.12
   Ready to merge: 6rs.3, 6rs.4
   Waiting for an answer:
     6rs.5: q-7 (human) <first line of the question, ≤ 80 characters>
   Waiting for a repo:
     wp-3 → other-repo
Pipeline: review 2 (oldest 1h05m), rework 0, in flight 1 (oldest 12m), new 3 (oldest 2d4h)
3/2 in review or merge, new work held
Expedited: x (4 open), beads-orch-6rs (2 open)
Running: <tid> (<db>) since <started>
Running: <review> merging <ticket> (<db>) since <started>
```

- **Sources:**
  - review pairs come from `s["reviews"]` (`<db>:<review>` → `<tid>`) whose review ticket is open;
  - question waits come from `state.q_all()` entries with `blocks` set and no `answer` (`id`, `answerer`, `question`);
  - `awaiting-repo` comes from `s["wps"]` (`<tid>` → `{"db", "epic"}`), printed for the work package's own database;
  - the running lines come from `s["running"]`.
- **Pipeline line:** counts of each stage with the age of its oldest row. The age is `now - updated_at` of the bd row, formatted by `flow.age_text(ts, now)` as `<m>m`, `<h>h<mm>m` or `<d>d<h>h`. A missing or unparseable `updated_at` prints `?`. `now` is a parameter, so tests use a fixed clock.
- **WIP line:**
  - `<n>/<limit> in review or merge`, plus `, new work held` when `n > limit` and a ready stage-4 row exists;
  - with `wip_limit = 0`: `<n> in review or merge (no limit)`.
- **Expedited line:** the marks in rank order, each with the count of open tickets in its tree.
- **Agent-written text** (question text, ticket titles) goes through `flow.one_line(text, n=80)`: the first line only, characters that are not `str.isprintable()` replaced by `?`, cut to `n` characters. This stops escape sequences from agents reaching the operator's terminal.

### 6. The running marker names the merge

- **Before the merge:** in `kinds.process_review`, on `approved`, right before `merge_or_hold(db, impl, s)`, the processor sets `s["running"]["step"] = "merge"` and `s["running"]["merging"] = tid` (only when `s.get("running")` is a dict) and calls `save_state(s)`.
- **After the merge:** a `finally` pops both keys and saves again.
- Startup recovery keeps reading only `db` and `tid`. Readers use `.get()`, so an older marker without the fields, or a marker from an older orch, reads without error.
- Merges by `_merge_pending_ready` and `orch approve` run outside a dispatched ticket and get no marker (unchanged).

### 7. Config key

- `[general] wip_limit` is an optional non-negative integer, default 2. `0` switches the limit off.
- `config._check_general` validates it like `max_sendbacks`: `isinstance(value, int) and not isinstance(value, bool) and value >= 0`. Otherwise it raises `ConfigError("orch.toml: [general] wip_limit must be an integer >= 0, got <repr>")`, so `orch` exits 2 before any `bd` write, and a reload logs `config reload failed` and keeps the previous configuration.
- Readers use `C.general.get("wip_limit", 2)`.

### Non-goals

- **Ordering across repos by stage.** The order applies inside each repo's ready list; repos are still walked in `all_dbs()` order, so a stage-4 row of the first repo goes before a review in the second. A global order needs one merged list and is left to parallel dispatch (`beads-orch-dxl`). Single-repo workspaces, the common case, are fully ordered.
- Changing priorities or any other field in Beads.
- Expedite pausing other work.
- The gate-start log line of `beads-orch-b9z` (only its status part is covered here); ETA estimates (`beads-orch-esx`); a graph view (`beads-orch-fep`).

## Rejected alternatives

- **Sort the raw `bd ready` rows before filtering.** The stage needs the role kind, and the hold labels and open sub-tickets are already resolved by the filters; sorting first would repeat that work or sort rows that can never run (Decision 1).
- **A `stage:` label.** Labels are writable by agents and drift from orch's own record of attempts, review rounds, send-backs and branches; the state is the single source (Decision 2).
- **Raising priorities in Beads** (what the user did by hand on 2026-10-07). Later tickets and the planner's priorities undo it, and it destroys the original priorities; expedite lives in orch state instead (Decision 4).

## Consequences and risks

- **Stage 3 makes a big in-flight change starve a new one.** That is the intent (finish before starting). Expedite overrides it, and the WIP limit only holds stage 4.
- **The WIP limit stalls new work when reviews cannot run**, for example while the review provider is paused. Stage-4 work waits only while tickets are in review or merge; the hold is logged once and visible in `orch status`; `wip_limit = 0` turns it off. Tickets in `ready-to-merge` waiting for a human `orch approve` also count, so a human who does not approve holds new work. That is intended back-pressure, and the status line names it.
- **Per-repo ordering is not global.** Documented as a non-goal.
- **More reads per pass.** The stage function reads in-memory state. The new `bd` reads are at most one `open_issues` per database: for the WIP count, only when a stage-4 row would be picked; for pruning, only for databases holding a ticket mark. All go through the per-pass cache that `next_ticket` already fills for its sub-ticket filter.
- **Concurrent expedite and pruning.** `save_state` merges `expedited` per entry against the state the saver read (base-aware), so an `orch expedite` that lands while the loop prunes survives the loop's save, and a mark the loop pruned stays removed. Every concurrent change logs a line naming the saver and the effect; a change that is lost anyway is logged as a `WARNING`.
- **Behaviour change for running workspaces:** after the upgrade, new work waits while more than 2 tickets are in review or merge. The changelog fragment of the implementation names it and `wip_limit = 0`.
- **Security surfaces** (the threat model is owned by the security-arch ticket of this epic):
  - **operator input to `orch expedite`:** a ticket id goes to `bd show` as one argument, never through a shell; a change name becomes a path under `openspec/changes/` only after `check_change_name` and the parent check after `resolve()`;
  - **`state["expedited"]`** steers dispatch order but never which tickets may run: filters, roles and approvals are unchanged. Only the operator's commands and the loop's pruning write it; agents have no path to it;
  - **`wip_limit`** is validated at load;
  - **`orch status`** shows agent-written question text and titles only through `one_line`.

  The marker fields hold orch's own ids. No subprocess runs with `shell=True`, and no agent output becomes an argument.
- **No new runtime dependency** (ADR-0004).

## Implementation guidance

Work packages map to `openspec/changes/flow-order/tasks.md` (2.1–6.1). Tickets that touch `cli.py` expedite parsing, the state field or `loop.next_ticket` are `security-sensitive` (they parse operator input into paths and bd arguments, or steer dispatch). The config, pure-function and docs tickets are not.

**`src/beads_orch/flow.py` (new; stdlib plus `config`):**

```python
class Candidate(NamedTuple):
    db: str
    issue: dict  # the full row (loop._full)
    role: str
    kind: str  # C.roles[role].get("kind", "")
    index: int  # position in this db's bd ready list
    spec_key: str | None  # specs.spec_ref(issue, db).key, or None


STAGES = ("review", "rework", "in flight", "new")  # stage n is STAGES[n - 1]


def trees(db: str, tid: str, s: dict) -> set[str]: ...
def stage(c: Candidate, s: dict, open_rows: list[dict]) -> int: ...  # 1..4
def in_tree(c: Candidate, mark: dict, s: dict) -> bool: ...
def expedite_rank(c: Candidate, expedited: list[dict], s: dict) -> int: ...
def order(
    rows: list[Candidate],
    s: dict,
    open_rows: list[dict],
    expedited: list[dict],
    wip: Callable[[], bool],
) -> list[Candidate]: ...
def waiting(
    open_by_db: dict[str, list[dict]], has: Callable[[str, dict, str], bool]
) -> list[str]: ...
def prune(
    expedited: list[dict],
    open_by_db: dict[str, list[dict]],
    specs: dict,
    folder_exists: Callable[[str, str], bool],
) -> tuple[list[dict], list[dict]]: ...
def check_change_name(name: str) -> str: ...  # ValueError
def age_text(ts: str | None, now: datetime) -> str: ...
def one_line(text: str, n: int = 80) -> str: ...
```

- `order` calls `wip()` at most once, and only when a non-expedited stage-4 row exists; `wip()` returning `True` drops those rows.
- `prune` returns new lists and never mutates its input.

**`loop.py`:**

- **Per-pass cache:** a dict `open_by_db: dict[str, list[dict]]` filled by a local `_open(db)` helper that calls `open_issues(db)` on first use. `next_ticket` gains the keyword `open_by_db: dict | None = None`; `None` keeps today's local behaviour for existing callers.
- **The filter:** move into `dispatchable(db, rows, paused, paused_until, s, opened, *, quiet=False) -> list[Candidate]`. With `quiet=True` it neither logs nor touches the memos (for `orch status`).
- **`next_ticket`:** for each db, `cands = dispatchable(...)`, then `ordered = flow.order(cands, s, _open(db), s.get("expedited") or [], wip)`, and returns the first as `(db, issue, role)` (the return shape is unchanged).
- **`wip`:** a closure that computes `flow.waiting` over `_open` of all databases once per pass, compares with `C.general.get("wip_limit", 2)`, and logs via `_WIP`.
- **`run`:** after `check_changes(s)`, prune the marks; when any were removed, log each and `save_state(s)`.

**`cli.py`:**

- `cmd_expedite(a)` and `cmd_unexpedite(a)` per Decision 4, registered as subparsers `expedite` and `unexpedite` with the positional `ticket` (`nargs="?"`), `--change` and `--repo`.
- `cmd_status` adds the sections of Decision 5. A helper `_pipeline_lines(s, now) -> list[str]` and the per-db helper `_inflight_lines(db, items, s) -> list[str]` keep `cmd_status` readable.
- `cli` imports `flow` and `loop.dispatchable`; `flow` never imports `cli`.

**`config.py`:** add the `wip_limit` check to `_check_general` (Decision 7).

**`state.py`:** no new code is needed (`expedited` is a top-level key and `load_state` leaves it absent). Readers use `s.get("expedited") or []`. Add `"expedited"` to the state description in `docs/architecture.md`.

**`kinds.py`:** the marker update around `merge_or_hold` in `process_review` (Decision 6).

**Templates:** `src/beads_orch/templates/orch.toml` and `orch-workspace.toml` get, in `[general]` below `max_sendbacks`:

```
# wip_limit            = 2    # new work waits while more tickets are in review or merge; 0 = off
```

**Docs:**

- `docs/extending.md`: the `wip_limit` key with default, range and error.
- `docs/architecture.md`: the module row for `flow.py`, step 3 of "One loop iteration" rewritten to "filter, then order by expedite rank, stage, `bd ready` position; WIP hold for stage 4", the `expedited` state field and the marker fields.
- README: `orch expedite` / `orch unexpedite` and the new `orch status` sections.

**No change to:** the bundled prompts, `tests/fakes/agent` (no new marker), hooks/events, kinds, prompt placeholders, result-file fields.

**Proving tests (per tier, ADR-0020):**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_flow.py` | each scenario of "Dispatch by stage, then priority" via `order`; stage 3 through a root and through a change record; `bd ready` order kept for ties; WIP held / not held / `wip` not called without stage-4 rows / expedited row not held; `expedite_rank` for a ticket mark, a change mark (recorded ticket, epic descendant, `spec_key`, ticket added after the mark), two marks in marking order; `prune` for a closed root, a `done` record, an archived folder; `check_change_name` accepts `flow-order` and rejects `""`, `a/b`, `a\b`, `..`, `x..y`, `-x`, `.x`, `archive`, 101 characters; `age_text` with a fixed `now`; `one_line` with `\x1b[2J` |
| unit | `tests/unit/test_config.py` (existing or split) | `wip_limit` absent → 2; `0` accepted; `-1`, `1.5`, `"2"`, `true` raise `ConfigError` naming `wip_limit` |
| unit | `tests/unit/test_state.py` | a state file without `expedited` loads; two marks keep their order across `save_state`/`load_state`; a marker without `step` reads |
| integration | `tests/integration/test_expedite.py` | with the fake `bd`: unknown ticket/change exit 1 and store nothing; `a/b` and `..` rejected; marking twice keeps one entry; `unexpedite` removes it; `--repo` and the ambiguous-change message; the fake `bd` log shows no write |
| integration | `tests/integration/test_status_pipeline.py` | every scenario of the `status-report` delta spec on prepared state with the fake `bd` and a fixed clock, including `<review> merging <ticket>` and an older marker |
| e2e | `tests/e2e/test_flow.py` | the existing loop tests pass unchanged; one ready new ticket and one ready review of equal priority → review dispatched first; three tickets in `awaiting-review` keep a new ticket waiting for an `orch run --once` pass, with exactly one log line over two passes; an expedited change's P3 ticket before an unrelated P0; `orch run` with `wip_limit = -1` exits 2 before any `bd` write |

**Error paths:**

- `ConfigError` → exit 2.
- Expedite exits 1 for an unknown repo, an unknown ticket, a closed ticket, an unknown change, an ambiguous change or an invalid name, and stores nothing.
- `TimeoutError` from the state lock propagates (exit 1), as in other commands.
- A malformed `expedited` value in `state.json` (not a list, or entries without the four string fields) is ignored entry by entry by `expedite_rank` and `prune` (a non-dict or incomplete entry has no tree and is removed by the next prune with the log line `expedite: dropped invalid mark`).

## Migration

1. No config or state migration: `wip_limit` and `expedited` are optional, and older `orch.toml` and `state.json` files load unchanged.
2. Behaviour change for running workspaces: new work waits while more than 2 tickets are in review or merge. To switch it off, set `[general] wip_limit = 0`. The `changed` fragment of the implementation says so.
3. Other workspaces: nothing to do; the template comment documents the key.
4. Rollback: revert the change. Older versions ignore `expedited` and the marker fields `step` and `merging`.
5. Not BREAKING for `orch.toml` or result files.
