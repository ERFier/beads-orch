# ADR-0110: Running new work counts against the WIP limit, and an unknown need falls back to wider history

Status: Accepted · Date: 2026-11-03 · Candidates `beads-orch-7zwk`, `beads-orch-bhyi` · Spec `openspec/changes/dispatch-hold` · Amends [ADR-0021](0021-dispatch-order-wip-limit-and-expedite.md) Decision 3 (the WIP count adds running new work; new work starts only below the limit; the hold budget is spent within a pass) · Amends [ADR-0046](0046-parallel-dispatch.md) Decision 5 (a key without history falls back to the same work with any tool, then the same type in the repo) and Decision 6 (only a repo without a measured line of the type keeps "waits until nothing else runs") · Builds on [ADR-0049](0049-gate-profile-journal.md) (gate profile fallback), [ADR-0098](0098-pool-admission.md) (parked admission) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency) · Amended by [ADR-0117](0117-work-limits.md) (Decision 1: the ticket being merged does not count toward `wip_limit`)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0117](0117-work-limits.md) (D1): the ticket a running merge job merges does not count toward wip_limit.

## Context

Two rules of the dispatcher failed under load on 2026-11-02 (proposal "Why").

- **The WIP hold leaks in bursts (`beads-orch-7zwk`).** The workspace ran with `wip_limit = 2` and `max_parallel = 4`. The hold of ADR-0021 Decision 3 counts only open tickets that already carry `awaiting-review` or `ready-to-merge` (`flow.waiting`, called by `wip()` in `loop.dispatch_order`), and holds while that count is *more than* the limit. New work that already runs, and will reach review soon, does not count. At 18:07:25 `r90z.6` merged, the count fell to 2, which is not more than 2, and the next passes started three new standalone P1 bugs within 80 s: `9iu2` at 18:07:58, `xcpp` at 18:08:34 and `29is` at 18:09:17. By 18:19 five tickets waited in review or merge; at 19:40 the count was **6 against a limit of 2**. The same happened earlier that day (`5qco` 16:10, `33af` 16:23, `kt6r` 16:31, `l8yf` 18:29, `et3l` 19:08, each right after a merge). Merges into `develop` run one at a time, about 13 min each, so finished work waited longer, while `orch status` said "new work held".
- **A start without an estimate starves under load (`beads-orch-bhyi`).** Observed the same day: `beads-orch-m6ll.4.1: agent run waits: no estimate yet, waits until nothing else runs` (11:00:44), and the same for `beads-orch-59df.4` (10:58:31). The pipeline gate waited the same way at 02:32, 05:22 and 10:18. ADR-0046 Decision 6 admits a start without an estimate only when nothing else of orch runs, and Decision 5 keys estimates by work, repo and tool. Since the model-tiers follow-up (`n1oj`, develop `319a82ea`) a review can run on `codex-terra`, a key with no journal line. With three job slots, two gates and busy merge queues, "nothing else runs" practically never happened that day.

**No saving is claimed.** This ADR claims no saving of time, merges or admissions. What it claims: new work is held from the moment the running new work would fill the limit, not only after it reached review; and a start whose own key has no history is admitted against an estimate from wider history. The Workflow follow-up of `openspec/changes/dispatch-hold/tasks.md` measures the review queue and the admission waits after the release.

Code facts this decision fits (design "Context", develop `ddd4b7b7`):

- `loop.dispatch_order` builds `wip()`, which reads `flow.waiting` once per call and returns `len(waiting) > wip_limit`; `flow.order(rows, s, open_rows, expedited, wip)` drops non-expedited stage-4 rows when `wip()` holds. The scheduler calls `next_ticket` once per start while slots are free, and `open_by_db` is read once per pass, so a pass that starts at the limit starts new tickets until the slots run out.
- `flow.stage` returns 1 (review or answer), 2 (attempts, review rounds or send-backs), 3 (in-flight tree or active proposal) or 4. A work start raises `attempts` (`kinds.process_work`), so a running ticket is stage 2 once it started; its stage at start cannot be read back later.
- Every job writes a `runs` entry in `state.json` when it starts and removes it when it ends (`state.add_run`/`remove_run`, ADR-0046 Decision 2). A ticket job ends after its gate and review step, when the ticket carries `awaiting-review`, failed back to open, or needs a human.
- `pool.estimate(lines, work, repo, tool, profile) -> tuple[float | None, float | None]` means the last ten journal lines of the key with `peak_rss_mb`, `cpu_s` and a positive `duration_s`, with the margin 1.25; gates fall back from the active profile to any profile (ADR-0049). `Admission._reason` returns `no estimate yet, waits until nothing else runs` when the need has no memory or CPU estimate, something else runs, and a check applies. `gitops.pool_need` builds the `Need`.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/dispatch-hold`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/dispatch-hold). The ADDED requirements have the reserved ids REQ-548..REQ-551; the modified requirements keep their names and numbers.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-548 | Running new work is recorded and counted | dispatch-order | ADDED |
| REQ-549 | The WIP-limit reason names the count | dispatch-queue | ADDED |
| REQ-550 | An unknown need falls back to wider history | parallel-dispatch | ADDED |
| REQ-551 | A fallback estimate is named | parallel-dispatch | ADDED |
| — | Limit on unfinished work | dispatch-order | MODIFIED |
| — | Stage counts and ages | status-report | MODIFIED |
| — | Expedited roots are shown | status-report | MODIFIED |
| — | Resource needs are estimated from the journal | parallel-dispatch | MODIFIED |
| — | Admission control keeps the machine inside its limits | parallel-dispatch | MODIFIED |

The new risk is R-208 (see "Consequences and risks"). The security-architecture ticket of this change indexes REQ-548..REQ-551, adds R-208 to the risk register and writes the threat-model section `## dispatch hold (ADR-0110)`.

## Decision

### Decision 1: Running new work counts against the limit (REQ-548, modified "Limit on unfinished work")

*Amendment 2026-11-05:* amended by [ADR-0117](0117-work-limits.md) Decision 8 (REQ-576): the WIP count leaves out the `ready-to-merge` ticket that a running merge job is merging (merge gate included); queued merges and human waits still count, and `awaiting-review` still counts.

The WIP count is:
- the open tickets with `awaiting-review` or `ready-to-merge` in every database (today's `flow.waiting`);
- plus the running ticket jobs whose `runs` entry has `"new": true` and whose ticket carries neither label.

A ticket that carries a label is counted once, as waiting. A non-expedited stage-4 ticket starts only while the count is **below** `wip_limit` (before: while the waiting count was at most the limit). So one pass starts at most `wip_limit` minus the count new tickets. `0` still turns the hold off; the default stays 2.

Rejected: **admitting one new ticket per freed place, with the threshold left at "more than the limit".** It still lets the queue grow by the number of new tickets that were running when a merge freed a place, which is the burst observed on 2026-11-02.

### Decision 2: The stage at start is recorded in the job's `runs` entry (REQ-548)

`_run_ticket_job` writes `"new": true` into its `runs` entry when the ticket's stage at dispatch was 4, and no field otherwise. The entry goes away when the job ends, so the mark lives exactly as long as the running job, and survives a restart only as a stale entry, which recovery already removes. Readers accept a missing or non-bool `new` as not new.

Rejected: **a `new_work` field in the ticket's state entry.** It outlives the job, so it must be cleared at every later start and on every end path, or rework is counted as new. The `runs` entry already has the right lifetime.

### Decision 3: The budget is spent within a pass (REQ-548)

`dispatch_order` gets the number of new starts the current pass already made and subtracts it from the free places. `flow.order` takes the free places instead of the `wip` boolean and keeps at most that many non-expedited stage-4 rows. The single-row shortcut keeps its exemptions (review, answer, epic) and asks for the budget only when the row could be held. The log line is written once per change of the counted set:

```
new work waits: <w> in review or merge, <n> new running, wip_limit <l>
```

Rejected: **re-reading the open tickets after every start.** That adds `bd` calls to every start; the pass already knows what it started.

### Decision 4: Exemptions stay as they are (modified "Stage counts and ages", "Expedited roots are shown"; REQ-549)

Review and answer tickets (stage 1), rework (stage 2) and in-flight trees (stage 3) are never held and never marked `new`. An expedited stage-4 ticket is never held, but it is marked `new`, because it reaches review like any other new work. `orch status` prints the count as `in review or merge 3, new running 1, limit 2: new work held` and adds `expedite reorders only; other work still starts` when marks exist, so "new work held" is not read as an expedite stop. In `orch queue --all` the WIP-limit reason names the same numbers.

Rejected: **counting answer tickets.** An answer finishes a question of work already in flight and creates no review. The 2026-11-02 burst came from new bugs, not answers.

### Decision 5: An unknown need falls back to wider history (REQ-550, modified "Resource needs are estimated from the journal")

`pool.estimate` walks a fixed chain and returns the first hit with its source:
1. the start's own key (today's rule, including the gate profile fallback of ADR-0049) — source `""`;
2. the same work in the repo with any tool, for agent runs only (gates have no tool) — source `"work"`;
3. the same type in the repo (all agent lines, or all gate lines) with any work and any tool — source `"type"`.

Each level uses the last ten measured lines of that set, their mean and the margin 1.25 (ADR-0046 Decision 5).

Rejected: **a fallback by tool tier or family.** A run's memory depends on the tool's CLI and on the work, not on the tier. Tier keys are exactly the sparse ones after `n1oj`. The same work with any tool is the densest set that is still the same kind of work.

### Decision 6: Only a repo without any measured line of the type keeps the old rule (modified "Admission control keeps the machine inside its limits")

If the chain finds nothing, the need stays unknown, and today's rule applies: the start runs only when nothing else of orch runs. This happens only for the first agent run or the first gate of a repo, and that run then measures a line.

Rejected: **built-in default numbers, or an `orch.toml` default need per kind.** Fixed numbers are guesses without a measurement, and a new key adds a setting every workspace must tune. Every measured line of the same repo is a better default than a constant.

### Decision 7: A fallback is named where it matters (REQ-551)

`Need.source` carries the level. `Admission._reason` appends `(estimate from <work> runs of any tool)` for `"work"` or `(estimate from <type> runs)` for `"type"` (`<type>` is `agent` or `gate`) to a memory or CPU reason, for example `memory: need 900 MB (estimate from review runs of any tool), …`. So the waiting line (logged once per reason, REQ-268) and the `orch status` waiting row name the source. An admitted start logs nothing new.

Rejected: **a journal field for the source.** The journal records what a run used, not how orch guessed. The waiting line is where a user asks why a start waits.

### Non-goals

- A job that waits in admission keeps or parks its slot as today (ADR-0098; `beads-orch-nmxu` and `beads-orch-3ufu`, pool-admission batch).
- Estimates by tool tier or family (Decision 5), a configured default need per kind (Decision 6).
- Holding new work while rework (stage 2) or in-flight trees (stage 3) run.

## Invariants

- **No push, tag, branch move or merge is added.** Branches still move only through `gitops.merge_into`.
- **Hooks never stop the loop.** No hook event is added.
- **`orch queue` stays read-only:** it reads `runs` from `state.json` and writes nothing.
- **`new` is written by orch only** and never comes from ticket or agent text. A non-bool value counts as not new. The fallback estimate is a mean of orch's own journal lines, read with the existing type checks.
- **No runtime dependency** (ADR-0004).

## Consequences and risks

- **New (contract changes, all optional and additive):**
  - the field `new` (bool) of a ticket job's `runs` entry in `state.json`, written by orch only; missing or non-bool counts as not new;
  - the field `source` (str, default `""`) of `pool.Need`, with the values `""`, `"work"`, `"type"`.

  No `orch.toml` key, CLI command or option, hook event, Beads label, journal field or dependency is added. The features `expedite` (tunes `general.wip_limit`) and `parallel-dispatch` keep their registrations.
- **Changed meaning, not breaking: `wip_limit`.** The key keeps its name, type, default (2) and `0` = off. What it counts gets stricter: before, new work started while the waiting tickets were at most the limit; now it starts only while the waiting tickets plus the running new work are below the limit. A workspace that wants the old headroom **raises `wip_limit` by one**. The `changed` fragment (docs ticket) says so.
- **R-208: the stricter count holds new work longer than a workspace expects, or a fallback estimate is too low for a new tool.** `wip_limit = 2` with two tickets in review now holds new work where it used to start one; a new tool can need more memory than the other tools of the same work. Mitigations:
  - the `changed` fragment and the docs say to raise `wip_limit` by one for the old headroom;
  - `orch status` shows both parts of the count;
  - rework and in-flight trees still run;
  - the memory check still subtracts the headroom of running starts, and the swap-growth check refuses further starts;
  - after one run the own key has a line and replaces the fallback.
- **Migration: none.** `orch.toml` keys are unchanged. `runs` entries without `new` count as not new, so older state files load unchanged. Journal lines are read as before. Rollback: an older orch ignores `new` and holds by the old threshold.

## Implementation guidance

The tasks of `openspec/changes/dispatch-hold/tasks.md` cut the work. No new module; `docs/architecture.md` (dispatch step 4, admission) is updated by the docs ticket.

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; ADR-0021, ADR-0046 amendment notes; `docs/security/threat-model.md` (`## dispatch hold (ADR-0110)`), `security-requirements.md` (REQ-548..REQ-551), `risk-register.md` (R-208) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| WIP count | `flow.py`: `wip_count(open_by_db: dict[str, list[dict]], runs: dict, has: Callable[[str, dict, str], bool]) -> tuple[list[str], list[str]]` returns the sorted waiting keys and the sorted running new keys (a key in both counts as waiting only; a `runs` entry counts only when it is a dict with `new is True` and a string `db` and `ticket`) | 1, 2 | `tests/unit/test_flow.py` (`test_req548_…`) |
| Budget | `flow.order(rows, s, open_rows, expedited, budget: Callable[[], int])`: keeps at most `budget()` non-expedited stage-4 rows (calls it at most once, only when such a row exists); `loop.dispatch_order(..., started_new: int = 0)` computes `max(0, limit - len(waiting) - len(new_running) - started_new)` once per call (`limit == 0` → unbounded); the scheduler counts its new starts per pass; log line of Decision 3 with the memo `_WIP` keyed by the counted set | 1, 3, 4 | `tests/unit/test_flow.py`, `tests/unit/test_dispatch_order.py` (new), `tests/integration/test_wip_hold.py`, `tests/e2e/test_req_wip_limit.py` |
| `new` mark | `loop._run_ticket_job` writes `"new": True` into its `runs` entry when the stage at dispatch was 4 (expedited included); `state.py` accepts the optional bool | 2, 4 | `tests/unit/test_state.py`, `tests/unit/test_dispatch_order.py` |
| Status, queue | `cli.cmd_status` (`in review or merge <w>, new running <n>, limit <l>: new work held`; expedite note), `cli.cmd_queue` (the WIP-limit reason with the same numbers) | 4 | `tests/integration/test_status_pipeline.py`, `tests/integration/test_queue_cli.py` (`test_req549_…`) |
| Fallback | `pool.estimate(lines, work, repo, tool, profile=None) -> tuple[float \| None, float \| None, str]` walks the chain of Decision 5; `Estimates.estimate` passes the source through; `Need.source: str = ""`; `gitops.pool_need` sets it | 5, 6 | `tests/unit/test_pool.py` (`test_req550_…`) |
| Reason | `Admission._reason` appends the source text of Decision 7 to memory and CPU reasons; `no estimate yet, waits until nothing else runs` stays for a need without any line of its type | 6, 7 | `tests/unit/test_pool.py` (`test_req551_…`) |
| Docs, changelog | `docs/architecture.md`, `docs/extending.md` (`wip_limit`), `docs/guide/how/dispatch-order.md`, `docs/guide/how/dispatch.md`, template comment of `wip_limit`; `changelog.d/+dispatch-hold.changed.md`, `+dispatch-hold.fixed.md` | all | `tests/unit/test_docs_site.py` |

Error paths:
- a `runs` value that is not a dict, or an entry with a non-bool `new` or without a string ticket key: not counted as new, no error;
- an unreadable journal: no lines, so every level of the chain is empty and Decision 6 applies (as today);
- a journal line with non-numeric or bool `peak_rss_mb`/`cpu_s`, or a non-positive `duration_s`: skipped at every level, as today;
- `wip_limit` validation is unchanged (`ConfigError`, exit 2).

Tickets touching `runs` entries in `state.json` (`new` mark, `wip_count`) and the estimate chain over journal lines are `security-sensitive` only where they parse stored data; neither runs a subprocess or changes git operations.
