# Proposal

## Why

- **The WIP hold leaks in bursts (`beads-orch-7zwk`).** Observed on 2026-11-02 with `wip_limit = 2` and `max_parallel = 4`. The hold counts only tickets that already carry `awaiting-review` or `ready-to-merge` (`loop.dispatch_order` `wip()`, `flow.waiting`). New work that is already running and will reach review soon does not count. At 18:07:25 `r90z.6` merged, so the count fell to 2, which is not more than 2. The next passes started three new standalone P1 bugs within 80 s (`9iu2` 18:07:58, `xcpp` 18:08:34, `29is` 18:09:17). By 18:19, 5 tickets waited in review or merge, and at 19:40 the count was 6 against a limit of 2. The same thing happened earlier that day: `5qco` 16:10, `33af` 16:23, `kt6r` 16:31, `l8yf` 18:29 and `et3l` 19:08 each started right after a merge. Merges into `develop` run one at a time (about 13 min each), so finished work waited longer. Meanwhile `orch status` said "new work held". The user, 2026-11-02 about 19:45: "Obviously also new work (bug tickets) start while in theory there is a new work stop."
- **A start without an estimate starves under load (`beads-orch-bhyi`).** Observed on 2026-11-02: `beads-orch-m6ll.4.1: agent run waits: no estimate yet, waits until nothing else runs` (11:00:44), and the same for `beads-orch-59df.4` (10:58:31). The pipeline gate waited the same way at 02:32, 05:22 and 10:18. ADR-0046 Decision 6 admits a start without an estimate only when nothing else of orch runs. Estimates are keyed by work, repo and tool. Since the model-tiers follow-up (`n1oj`, develop `319a82ea`), a review can run on `codex-terra`, a key with no journal line. With three job slots, two gates and busy merge queues, "nothing else runs" practically never happened that day. The user, 2026-11-02 about 11:15: a start without an estimate should start with a reasonable default need instead of waiting until it runs alone.

What this change claims: new work is held from the moment the running new work would fill the limit, not only after it reached review. A start whose own key has no history is admitted against an estimate from wider history. The change claims no saving of time, merges or admissions. The Workflow follow-up measures the review queue and the waits after the release.

Candidates: beads-orch-7zwk, beads-orch-bhyi

This change takes the candidates `beads-orch-7zwk` and `beads-orch-bhyi`.

## What Changes

- **Running new work counts against the limit (REQ-548, modified "Limit on unfinished work").** When a ticket job starts a stage-4 ticket, orch records `"new": true` in that job's `runs` entry. The WIP count is the tickets that carry `awaiting-review` or `ready-to-merge`, plus the running ticket jobs with `new` whose ticket carries neither label. A stage-4 ticket that is not expedited starts only while this count is below `wip_limit`. So one pass starts at most `wip_limit` minus the count new tickets. Each start in the pass raises the count by one. Stages 1 to 3 and expedited tickets still start. An expedited stage-4 start still counts. `0` still turns the hold off, and the default stays 2.
- **Answer and review tickets stay exempt.** They finish work that is already in flight (stage 1) and are never marked `new`.
- **`orch status` and `orch queue` show the same count (REQ-549, modified "Stage counts and ages" and "Expedited roots are shown").** `orch status` prints `in review or merge 3, new running 1, limit 2: new work held`. With expedite marks, it adds that expedite only reorders and does not stop other work. In `orch queue --all`, the WIP-limit reason names the same numbers.
- **An unknown need falls back to wider history (REQ-550, modified "Resource needs are estimated from the journal" and "Admission control keeps the machine inside its limits").** If the start's own key has no measured line, orch takes the estimate from the last ten measured lines of the same work in the repo with any tool. If there is none, it takes the last ten measured lines of the same type (agent run or gate) in the repo. The mean and the 1.25 margin are the same as for the start's own key. Only a repo with no measured line of that type keeps today's rule: the start runs only when nothing else runs.
- **A fallback estimate is named (REQ-551).** A start that waits with a fallback estimate says where the estimate came from in its waiting line and in `orch status`, for example `memory: need 900 MB (estimate from review runs of any tool), …`.
- **Docs.** ADR-0110 amends ADR-0021 (the WIP count) and ADR-0046 Decisions 5 and 6 (the fallback). It updates `docs/architecture.md` (dispatch step 4, admission), `docs/extending.md` (`wip_limit` row and text), the guide pages `docs/guide/how/dispatch-order.md` and `docs/guide/how/dispatch.md`, the security docs (REQ-548 to REQ-551, R-208), and adds a `changed` and a `fixed` fragment.

New: the optional field `new` of a ticket job's `runs` entry in `state.json`, and the optional field `source` of `pool.Need`. No new `orch.toml` key, CLI command or option, hook event, Beads label, journal field or dependency. The features `expedite` (tunes `general.wip_limit`) and `parallel-dispatch` keep their registrations, and their docs pages are updated.

Changed meaning, not breaking: `wip_limit` keeps its key, type, default and `0`. What it counts gets stricter. Before, new work started while the waiting tickets were at most the limit. Now it starts only while the waiting tickets plus the running new work are below the limit. A workspace that wants today's headroom raises `wip_limit` by one. The `changed` fragment says so. A `runs` entry without `new` counts as not new, so older state files load unchanged.

Out of scope:
- A job that waits in admission keeps or parks its slot as today (ADR-0098; `beads-orch-nmxu` and `beads-orch-3ufu`, pool-admission batch).
- Estimates by tool tier or family (design Decision 5 rejects them).
- A configured default need per kind (design Decision 6 rejects it).
- Holding new work while rework (stage 2) or in-flight trees (stage 3) run.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `dispatch-order`:
  - modified: "Limit on unfinished work";
  - new: running new work is recorded and counted (REQ-548).
- `dispatch-queue`:
  - new: the WIP-limit reason names the count (REQ-549).
- `status-report`:
  - modified: "Stage counts and ages" and "Expedited roots are shown".
- `parallel-dispatch`:
  - modified: "Resource needs are estimated from the journal" and "Admission control keeps the machine inside its limits";
  - new: an unknown need falls back to wider history (REQ-550);
  - new: a fallback estimate is named (REQ-551).

## Impact

- **Code:**
  - `flow.py`:
    - `wip_count(open_by_db, runs, has)` returns the waiting keys and the running new keys;
    - `order` takes a budget of free places instead of the `wip` boolean and drops non-expedited stage-4 rows beyond it.
  - `loop.py`:
    - `dispatch_order` computes the free places once per call, minus the new starts already made in the pass;
    - the scheduler counts its new starts per pass;
    - `_run_ticket_job` writes `new` into the `runs` entry;
    - the log line reads "new work waits: …".
  - `state.py`: `runs` accepts the optional bool `new`.
  - `cli.py`: `cmd_status` and `cmd_queue` show the count and the expedite note.
  - `pool.py`:
    - `estimate` returns its source and walks the fallback chain;
    - `Need.source`;
    - `_reason` names a fallback source.
  - `gitops.pool_need` passes the source through.
- **Tests:**
  - `tests/unit`:
    - `flow.wip_count`, the budget in `flow.order`, and `dispatch_order` with stubbed open tickets and `runs`;
    - the fallback chain of `pool.estimate`;
    - `_reason` with a fallback source and with no line of the type.
  - `tests/integration`: the status and queue lines in the existing CLI tests (`test_status_pipeline.py`, `test_queue_cli.py`) and the WIP hold test (`test_wip_hold.py`).
  - `tests/e2e`: `test_req_wip_limit.py`: the scheduler starts at most the free places of new work in one pass with `max_parallel = 4` and the fake agent. No lower tier shows the starts of one pass with real jobs.
- **Invariants:**
  - No push, tag or branch move is added, and nothing moves a branch outside `merge_into`.
  - No hook event is added, so "hooks never stop the loop" is untouched.
  - `orch queue` stays read-only: it reads `runs` and writes nothing.
  - Ticket and journal text stay data. `new` is written by orch only, and a non-bool value counts as not new.
