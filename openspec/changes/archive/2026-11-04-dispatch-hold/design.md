# Design

## Context

This design fits these code facts (develop at `ddd4b7b7`):
- WIP hold:
  - `loop.dispatch_order` builds `wip()`. It counts `flow.waiting` (open tickets with `awaiting-review` or `ready-to-merge` in every database) once per call and returns `len(waiting) > wip_limit`.
  - `flow.order` drops non-expedited stage-4 rows when `wip()` holds.
  - The scheduler calls `next_ticket` once per start while slots are free, and `open_by_db` is read once per pass. So a pass that starts with the count at the limit starts new tickets until the slots run out.
- Stages:
  - `flow.stage` classifies a ticket as 1 (review or answer), 2 (attempts, review rounds or send-backs recorded), 3 (in-flight tree or active proposal) or 4.
  - A work start raises `attempts` (`kinds.process_work`). So a running ticket is stage 2 once it started, and its stage at start cannot be read back later.
- Runs entries:
  - Every job writes a `runs` entry in `state.json` when it starts and removes it when it ends (`state.add_run`/`remove_run`, ADR-0046 Decision 2).
  - `orch status` and `orch queue` read `state.json`.
  - A ticket job ends after its gate and review step, when the ticket carries `awaiting-review`, has failed back to open, or needs a human.
- Estimates:
  - `pool.estimate(lines, work, repo, tool, profile)` means the last ten journal lines of the key that have `peak_rss_mb`, `cpu_s` and a positive `duration_s`, with the margin 1.25. For gates, it falls back from the active profile to any profile (ADR-0049).
  - `Admission._reason` returns `no estimate yet, waits until nothing else runs` when the need has no memory or CPU estimate, something else runs, and a check (memory reserve, `cpu_target` or gate share) applies.
  - `gitops.pool_need` builds the `Need`.

## Decisions

### 1. Running new work counts against the limit

The WIP count is:
- the open tickets with `awaiting-review` or `ready-to-merge` in every database (today's `flow.waiting`);
- plus the running ticket jobs whose `runs` entry has `"new": true` and whose ticket carries neither label.

A ticket that carries a label is counted once, as waiting.

A non-expedited stage-4 ticket starts only while the count is below `wip_limit`. This follows the candidate's expected rule: at most limit minus waiting minus running new work new tickets start.

Rejected: **admitting one new ticket per freed place, with the threshold left at "more than the limit".** It still lets the queue grow by the number of new tickets that were running when a merge freed a place. That is the burst observed on 2026-11-02.

### 2. The stage at start is recorded in the job's `runs` entry

`_run_ticket_job` writes `"new": true` when the ticket's stage at dispatch was 4, and no field otherwise. The entry goes away when the job ends. So the mark lives exactly as long as the running job, and it survives a restart only as a stale entry, which recovery already removes. Readers accept a missing or non-bool `new` as not new.

Rejected: **a `new_work` field in the ticket's state entry.** It outlives the job, so it must be cleared at every later start and on every end path, or rework is counted as new. The `runs` entry already has the right lifetime.

### 3. The budget is spent within a pass

`dispatch_order` gets the number of new starts that the current pass already made and subtracts it from the free places. `flow.order` takes the free places instead of the `wip` boolean and keeps at most that many non-expedited stage-4 rows. Today's single-row shortcut keeps its exemptions (review, answer, epic) and asks for the budget only when the row could be held. The log line is written once per change of the counted set: `new work waits: <w> in review or merge, <n> new running, wip_limit <l>`.

Rejected: **re-reading the open tickets after every start.** That adds `bd` calls to every start. The pass already knows what it started.

### 4. Exemptions stay as they are

Review and answer tickets (stage 1), rework (stage 2) and in-flight trees (stage 3) are never held and never marked `new`. An expedited stage-4 ticket is never held, but it is marked `new`, because it will reach review like any other new work. `orch status` adds `expedite reorders only; other work still starts` when marks exist, so "new work held" is not read as an expedite stop.

Rejected: **counting answer tickets.** An answer finishes a question of work that is already in flight and creates no review. The 2026-11-02 burst came from new bugs, not answers.

### 5. An unknown need falls back to wider history

`pool.estimate` walks a fixed chain and returns the first hit with its source:
1. the start's own key (today's rule, including the gate profile fallback);
2. the same work in the repo with any tool, for agent runs only (gates have no tool);
3. the same type in the repo (all agent lines, or all gate lines) with any work and any tool.

Each level uses the last ten measured lines of that set, their mean and the margin 1.25 (ADR-0046 Decision 5). The source is `""` for the own key, `work` for level 2 and `type` for level 3.

Rejected: **a fallback by tool tier or family.** The memory of a run depends on the tool's CLI and on the work, not on the tier. Tier keys are exactly the sparse ones after `n1oj`. The same work with any tool is the densest set that is still the same kind of work.

### 6. Only a repo without any measured line of the type keeps the old rule

If the chain finds nothing, the need stays unknown, and today's rule applies: the start runs only when nothing else of orch runs. This happens only for the first agent run or the first gate of a repo. That run then measures a line.

Rejected: **built-in default numbers, or an `orch.toml` default need per kind.** Fixed numbers are guesses without a measurement, and a new key adds a setting that every workspace must tune. Every measured line of the same repo is a better default than a constant.

### 7. A fallback is named where it matters

`Need.source` carries the level. `_reason` appends `(estimate from <work> runs of any tool)` or `(estimate from <type> runs)` to a memory or CPU reason. So the waiting line (logged once per reason, REQ-268) and the `orch status` waiting row name the source. An admitted start logs nothing new.

Rejected: **a journal field for the source.** The journal records what a run used, not how orch guessed. The waiting line is where a user asks why a start waits.

## Invariants

- No push, tag, branch move or merge is added. Branches still move only through `merge_into`.
- No hook event is added, so "hooks never stop the loop" is untouched.
- `orch queue` stays read-only: it reads `runs` from `state.json` and writes nothing.
- `new` is written by orch only and never comes from ticket or agent text. A non-bool value counts as not new.

## Risks

- **R-208: the stricter count holds new work for longer than a workspace expects.** `wip_limit = 2` with two tickets in review now holds new work where it used to start one ticket. Mitigation:
  - the `changed` fragment and the docs say to raise `wip_limit` by one for the old headroom;
  - `orch status` shows both parts of the count;
  - rework and in-flight trees still run.
- **A fallback estimate is too low for the new key.** A new tool can need more memory than the other tools of the same work. Mitigation:
  - the memory check still subtracts the headroom of running starts;
  - the swap-growth check refuses further starts;
  - after one run, the own key has a line and replaces the fallback.

## Migration

None. `orch.toml` keys are unchanged. `runs` entries without `new` count as not new. Journal lines are read as before.
