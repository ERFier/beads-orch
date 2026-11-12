# ADR-0075: Parallel changes through a plan slot limit and early runs

Status: Accepted · Date: 2026-10-30 · Ticket `beads-orch-qe0f` · Spec `openspec/changes/parallel-changes` · Amends ADR-0026 ("one run at a time per repo" stays; the `plan` step gets a slot limit; early runs) · Builds on ADR-0019 (integration branches, `merge_into`), ADR-0038 (`integration_conflict_role`) · Amended by [ADR-0111](0111-expedite-ranking.md) (Decision 4: a waiting plan of a non-expedited batch parks for an expedited batch; parked proposals go before the rest of the ranking) and [ADR-0117](0117-work-limits.md) (Decisions 2 and 3: the change count holds bug batches and mini changes; slots are granted by priority; expedited batches do not wait) · Amended by [ADR-0118](0118-propose-free-slot.md) (Decisions 1, 4 and 6: `propose` only into a free slot, runs for a free slot replace early runs, `propose_early` removed and ignored)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0111](0111-expedite-ranking.md) (D4): waiting plan of a non-expedited batch parks for an expedited one; [ADR-0117](0117-work-limits.md) (D2, D3): change count holds bug batches and mini changes; slots granted by priority; [ADR-0118](0118-propose-free-slot.md) (D1, D4, D6): propose only into a free slot; early runs and propose_early removed; [ADR-0151](0151-refuse-propose-early.md) (D6): propose_early refused at load instead of ignored.

## Context

- **Agents mostly run one at a time.** The journal of 2026-10-29 (`max_parallel 2` since 2026-10-28) shows an average agent concurrency of 1.10: 5.8 h of agent time in 5.3 h of wall time with an agent running. Eight changes were merged that day, about one every 2 h.
- **One change at a time per repo.** The change pipeline proposes the next change only after the current change has merged: the `propose` and `plan` steps sit in the run that a change merge starts (ADR-0026, `pipeline._start_condition`; docs/extending.md "One run at a time per repo"). Inside a change, the planner builds dependent tickets, so mostly one or two are ready. After each change merge, orch spent 10–15 min on proposal and plan (more with a release), with only the proposal agent working.
- **The groundwork exists.** There are per-change integration branches and spec records (ADR-0019). The merge queue puts merges into the base one after another. `integration_conflict_role` resolves base conflicts (ADR-0038; it ran 5 times on 2026-10-29). `orch-agent ids` prevents REQ and ADR id clashes. `next_batch` already skips a batch whose candidates have an open Beads `blocks` dependency. Every stored ranking batch has `blocked_by` ids, but selection does not read them yet.
- **No saving is claimed.** Two changes in flight should give more ready tickets, and an early proposal should run alongside the current change's last tickets. Neither has been measured. Both new keys default to today's behaviour. The Workflow follow-up of the change measures agent concurrency (baseline 1.10) and the time from a change merge until the next change's plan ticket exists (baseline 10–15 min) after this repo opts in.
- **The user's decision of 2026-10-29** (notes of `beads-orch-qe0f`): the second change is chosen only by recorded dependencies (`blocked_by` and Beads dependencies). The ranker gives no file-overlap hint, and real overlaps are handled as base conflicts when they happen.
- **Code facts the decisions rely on** (`src/beads_orch/pipeline.py`, `specs.py`, `config.py`, `candidates.py`, `cli.py`; ADR-0019, ADR-0026, ADR-0041, ADR-0050, ADR-0073):
  - *One entry, one run per repo.* `s["pipeline"][db]` holds one run: `run`, `change`, `name`, `steps`, `index`, `state` and the run's step fields. It also holds the long-lived fields `seen`, `queue`, `paused`, `proposed` and `unreleased`, which `_begin` keeps. `_entry` loads every field after a shape check.
  - *What starts a run.* `_start_condition` queues each spec record of the repo that turned `done` and starts a run for the first queued change only when the entry is `done`. `orch pipeline start <batch>` (`_apply_one`) starts a run at the first `propose` step when none is active (`_begin(e, db, None, pidx, now)`). Otherwise it sets the batch of an active run that is not past `propose` and has no proposal.
  - *What a run does.* For a repo with `steps = [..., "propose", "approve-proposal", "plan"]`, the run of change A closes A's candidates, releases, proposes batch B and plans B. Then the run is `done` and B's tickets are worked. B's change merge starts the next run, so nothing is proposed while B is in flight.
  - *When a change finishes.* `specs.plan_change` creates the spec record `s["specs"]["<db>:<folder>"]` with `open_plan` when the `plan` step runs. `sync_specs` sets `done` after every ticket, the archive ticket and, with integration branches, the change merge. `_finish` closes the epic (the change ticket) at that moment.
  - *The batch choice.* `next_batch` walks the stored ranking (pins and expedited roots first). `_batch_skip` skips a batch with candidates in another repo, a batch already proposed whose candidates are open, and, live, a batch whose candidates are all closed or that has a candidate with an open Beads `blocks` dependency. A ranked batch also carries `blocked_by` (ticket ids, `candidates._blocked_by`), which no code reads for the choice.
  - *Integration branches.* With `[repos.<db>] integration_branches = true`, the tickets of a planned change merge into its own branch and reach the base once, at the change merge (ADR-0019). Without the key, each ticket merges into the base.
  - *The `orch pipeline` view.* `cli._pl_table` and `cli._pl_json` show the run, its steps, the next batch, the queue and the requests. `orch status` shows a pipeline step only as an activity line.

This ADR takes the candidate `beads-orch-qe0f`, following the user's decisions in its notes.

Goals: up to `max_changes` changes planned by a repo's pipeline are in flight at once; with `propose_early`, the next proposal runs while the current changes are still worked; defaults give today's behaviour, a merge still gets its own run, and releases still run one at a time. Non-goals: several active runs per repo; file-overlap prediction; early runs below autonomy 3; new conflict handling; changing this repo's `orch.toml` before the release that ships the change (Workflow follow-up of the change's `tasks.md`).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirements have the reserved ids REQ-367 to REQ-370 (class `spec`). The MODIFIED requirements keep their names, so their mapping rows (REQ-155, REQ-156, REQ-159, REQ-243) and test names stay valid.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| — | Which batch comes next | change-pipeline | MODIFIED |
| — | orch pipeline shows and controls the pipeline | change-pipeline | MODIFIED |
| REQ-367 | The plan step waits for a change slot | change-pipeline | ADDED |
| REQ-368 | Early runs propose while a change is in flight | change-pipeline | ADDED |
| REQ-369 | Parallel changes need integration branches and a plan step | change-pipeline | ADDED |
| REQ-370 | Changes in flight are shown | status-report | ADDED |

## Decision

### Decision 1: One run slot per repo; parallelism comes from the plan limit and early runs

> **Amended by [ADR-0118](0118-propose-free-slot.md) (2026-11-05).** `propose_early` is removed and ignored, and a run reaches `propose` only when fewer than `max_changes` changes are in flight (or its batch is expedited); otherwise it skips `propose` through `plan`. The worked example below, where B's run proposes D while C still holds the slot, no longer happens.

ADR-0026's "one run at a time per repo" stays. The entry keeps one run. Two mechanisms put more changes in flight:

- the `plan` step waits while the slots are taken (Decision 3);
- an early run proposes and plans while changes are in flight (Decision 4).

A change merge that arrives while a run is active is queued, as today, and gets its own run. So `close-candidates`, `release` and `follow-up` still run once per change merge, and at most one release runs at a time, because only one run is active.

Example with `max_changes = 1`, `propose_early = true` and steps `["close-candidates", "propose", "plan"]`:

1. A's run proposes and plans B.
2. An early run proposes C while B is worked. C's plan waits.
3. B merges. C's plan takes the free slot and C is planned. The early run ends.
4. B's run closes B's candidates and proposes D. D's plan waits until C merges.

From then on, each change merge's run proposes the change after next. No run waits on anything except a change merge or a human, and change merges do not need the run slot, so this cannot deadlock.

Rejected:

- **One entry per change in flight** (the candidate's "each with its own run state"). It touches every reader of `s["pipeline"][db]`: requests, holds, `skip`, `restart-self`, `note_start`, `orch pipeline` and the journal. It also needs a new rule for which run may release. The plan limit plus early runs give the same parallelism with the existing state machine.
- **Starting the proposal of the next change inside the running change's tickets** ("when fewer than `max_parallel` of its tickets are ready"). This reads the dispatch queue from the pipeline and changes with every pass. A change in flight is a stable condition.

### Decision 2: The pipeline records its own changes in flight

*Amendment 2026-11-05:* amended by [ADR-0117](0117-work-limits.md) Decision 1 and Decision 10: in a repo with a pipeline, the change count also holds open bug batch records that do not wait and open mini change records; a change planned by hand with `orch plan` still holds none, and the `in_flight` validator moves to `slots.py`.

The entry gets the long-lived field `in_flight`, a list of entries of this form:

```
{"name": <change name>, "key": "<db>:<folder>", "change_ticket": <id or null>, "plan": <id>, "run": <run id>}
```

- `_plan` appends an entry after `plan_change` returns.
- `_entry` loads only dicts with these values: `name` passes `check_change_name`, `key` starts with `<db>:`, `plan` passes `_id_or_none`, `change_ticket` is an id or null, and `run` is 12 hex digits. Anything else is dropped. The list is cut to the last 20 (`IN_FLIGHT_MAX`).
- `_begin` keeps the field.

**Pruning.** At every tick, an entry whose spec record is `done` or missing leaves the list, with the log line `pipeline <db>: change <name> no longer in flight`. Only when the slot rule or the early-start rule is evaluated, an entry whose change ticket `bd show` reports `closed` also leaves. A `bd` failure keeps the entry.

Only changes planned by this pipeline count. A folder planned by hand with `orch plan` is not in the list.

Rejected:

- **Counting every open spec record of the repo.** A change planned by hand would then make the pipeline's `plan` wait with the default `max_changes = 1`, which today it does not. That breaks "default = today".
- **Reading the change ticket on every tick.** It adds one `bd show` per change in flight to every pass. The spec record already gives the normal end.

### Decision 3: The `plan` step waits for a slot (REQ-367)

*Amendment 2026-11-05:* amended by [ADR-0117](0117-work-limits.md) Decisions 3 and 6: the `plan` step waits while the count of all units (`slots.count`) is at or over `max_changes` or a waiting unit ranks before it by priority and wait start; a batch with an expedited candidate or change mark plans at once, also over the limit.

Before `plan_change`, `_plan` prunes `in_flight` and compares its length `n` with the key `max_changes` (default 1):

- If `n >= max_changes`, the step is `wait` with `waiting for a change slot: <n> of <max> in flight (<name>, ...)`. Names are cut to 100 characters each. Like every waiting step, it logs once per message.
- Otherwise it plans as today and records the change.

A run started by `orch pipeline start` (no change and not early) does not wait. A human chose it, as today.

With the defaults, a change merge's run never waits. The change merge that started it made its record `done`, so `n` is 0. That is today's behaviour.

Rejected:

- **Waiting before `propose`.** Proposal time could then not overlap a change in flight. Proposing early is the point of the change.
- **Holding instead of waiting.** A full slot is a normal state, not a failure.

### Decision 4: Early runs (REQ-368)

> **Amended by [ADR-0118](0118-propose-free-slot.md) (2026-11-05).** Early runs become runs for a free change slot (REQ-368 renamed "orch starts a run for a free change slot"): orch starts one when `n < max_changes` and either `n ≥ 1` or the last run skipped `propose`; the start at `n = max_changes` with `propose_early` goes away. The state field and `--json` key `early` stay; the texts say "for a free slot".

> **Amended by [ADR-0111](0111-expedite-ranking.md) (2026-11-04).** When the `plan` step of a run started by a change merge or early would wait for a change slot, its batch holds no expedited candidate, and `propose` would take a batch with an expedited candidate, the run parks: its merged proposal goes to `pipeline.<db>.parked`, the run ends and an early run starts at `propose` in the same tick. `propose` then takes an expedited batch or parked proposal first, then the oldest parked proposal, then the rest of the ranking; an early run also starts for a parked proposal.

At each tick, after `_start_condition` and `_check_hold`, orch starts an early run with `_begin(e, db, None, pidx, now)` and `e["early"] = True` when all of these hold:

- the entry is `done`, the queue is empty and the pipeline is not paused;
- `[candidates] autonomy = 3`;
- `steps` lists `propose` and `plan`;
- after pruning, `n >= 1`, and either `n < max_changes`, or `n == max_changes` with `propose_early = true`;
- `next_batch(s, db, live=False)` returns a batch.

The log line is `pipeline <db>: run <run> started early: <n> of <max> changes in flight`, and the notification is `pipeline-started`, as for every run.

The early run runs the steps from `propose` on: the proposal, `approve-proposal` when listed, `plan` with the slot rule, and the steps after `plan`.

**Ending.** An early run that has no proposal (`e["proposal"]` is null) and is `running` or `waiting` ends when `_start_condition` finds a queued change. Its state becomes `done`, with the log line `pipeline <db>: early run <run> ended: change <name> finished first`, and the queued change's run starts in the same tick. An early run that has a proposal goes on. Its `plan` gets the slot the merge freed, so the queued run starts at the next tick after it.

`_begin` resets `early` to `false`. `orch pipeline start <batch>` on an active early run sets its batch, as for any run, and the run stays early.

With the defaults, `n < 1` never holds and `propose_early` is false, so no early run starts.

Rejected:

- **Early runs at every autonomy level.** Below level 3, `propose` waits for `orch pipeline start <batch>`. An early run would then wait there and hold the slot against change merges. Below level 3, the human starts the same run with `orch pipeline start`.
- **Starting an early run with nothing in flight.** That is a new trigger for a pipeline that is idle today. It belongs with the ranking triggers, not this change.
- **Starting without the `next_batch` pre-check.** The run would start, notify and wait at `propose` whenever the ranking is empty.
- **Ending early runs that already have a proposal.** That would throw away a proposal ticket that an agent is working on or that already merged.

### Decision 5: `blocked_by` counts in the batch choice ("Which batch comes next")

`_batch_skip` (live) also reads each id of the batch's `blocked_by`. While `bd show` reports one of them as open (any status but `closed`), the batch is skipped with `<id> named in blocked_by is open`. An id that `bd show` does not find in this repo does not block. A `bd` failure is handled as for the existing checks.

The candidates of a change in flight stay open until its `close-candidates`. So a batch that waits for one of them, through `blocked_by` or a Beads `blocks` dependency, is not chosen. A batch that shares candidates with it is skipped as "already proposed". This applies to every run, because the ranker meant `blocked_by` as a dependency. Following the user's decision of 2026-10-29, these recorded dependencies are the only rule that chooses the second change; there is no overlap hint.

`src/beads_orch/prompts/ranker.md` gets one sentence: orch does not propose a batch while a ticket in its `blocked_by` is open, so list only the ids it really waits for. Its first line is unchanged.

Rejected:

- **An overlap hint from the ranker** (the user's decision of 2026-10-29). The files a change touches are known only after propose and plan.
- **Reading `blocked_by` only in early runs.** One choice rule for all runs is easier to explain. In a sequential pipeline the blocking candidates are usually closed already.
- **Treating a non-empty `blocked_by` as blocked.** A blocker that is already closed would then block forever.

### Decision 6: The keys and their check (REQ-369)

> **Amended by [ADR-0118](0118-propose-free-slot.md) (2026-11-05).** `propose_early` is removed: for at least one release it is accepted with any value, ignored and warned about (REQ-578), and later refused. The REQ-369 rule and its messages name only `max_changes` (`max_changes needs a plan step`, `max_changes needs integration_branches = true in [repos.<db>]`).

`[repos.<db>.pipeline]` gets two optional keys:

| Key | Type | Default |
|---|---|---|
| `max_changes` | integer ≥ 1, not a boolean | 1 |
| `propose_early` | boolean | `false` |

`config._check_pipeline_table` adds these messages (`<w>` is `orch.toml: [repos.<db>.pipeline]`):

- `<w> max_changes must be an integer >= 1, got <v!r>`
- `<w> propose_early must be a boolean, got <v!r>`
- with `max_changes` > 1 or `propose_early = true`, but no `plan` step: `<w> max_changes and propose_early need a plan step`
- with `max_changes` > 1 or `propose_early = true`, but `integration_branches` of `[repos.<db>]` not `true`: `<w> max_changes and propose_early need integration_branches = true in [repos.<db>]`

The unknown-key message lists both keys. `PIPELINE_DEFAULTS` gets `max_changes: 1` and `propose_early: False`.

The keys are read when the slot rule or the early-start rule runs, so a reload acts at the next tick. Lowering `max_changes` stops nothing in flight. The next `plan` waits until enough changes have merged.

Rejected:

- **Allowing parallel changes without integration branches.** Each ticket of the second change would merge into the base and ship with the first change's release.
- **Requiring `integration_conflict_role`.** Without it, a base conflict on an integration branch still holds for a human, as today. The docs recommend the key.
- **One key, with `max_changes = 1` meaning "propose early".** Then the default would no longer be today's behaviour.
- **A doctor feature for the keys.** They are tuning keys of an existing feature (`change-pipeline`), not a new opt-in.

### Decision 7: Showing the changes in flight (REQ-370, "orch pipeline shows and controls the pipeline")

**`orch pipeline`:**

- The head line of an early run says `run <run> early, started <time>` instead of `for orch pipeline start`.
- A line `In flight (<n> of <max>): <name> (plan <id>), ...` follows the steps when the list is not empty.
- `--json` adds `early`, `max_changes` and `in_flight` (the loaded entries) per repo.

The view does not prune and reads no ticket. It shows the stored list.

**`orch status`:** prints, after the `Pipeline:` stage line, one line `Changes in flight: <db> <n>/<max> (<name>, ...)` per configured repo with a non-empty list.

All text goes through the existing `_pl_text` cleaning.

### Invariants

- **No push, tag or branch move beyond today's steps.** Early runs run only `propose`, `approve-proposal`, `plan` and the steps after `plan`. Release, merge-back and tag stay in the change merge's run.
- **Branches move only through `merge_into`.** Untouched. Change merges of parallel changes go through the merge queue one after another.
- **At most one release at a time per repo.** Only one run is active.
- **Hooks never stop the loop.** Untouched. Starting and ending early runs happens inside `tick_repo`, which never raises.
- **Untrusted text.** `in_flight` holds only checked change names, ticket ids, spec keys and run ids. `blocked_by` ids are already checked ids (`candidates._blocked_by`) and reach only `bd show` as one argument.

## Implementation guidance

- `src/beads_orch/pipeline.py`:
  - `IN_FLIGHT_MAX = 20` next to `PROPOSED_MAX`. `_entry` loads `in_flight` as a list of `dict[str, str | None]` with the keys `name`, `key`, `change_ticket`, `plan`, `run`, checked as in Decision 2, malformed items dropped, cut to the last 20; `_entry` loads `early` as a `bool` (anything else reads as `False`). `_begin` keeps `in_flight` and resets `early` to `False`.
  - Pruning at every tick by spec record (Decision 2); pruning by change ticket only where the slot rule or the early-start rule is evaluated.
  - `_plan`: the slot wait before `plan_change` (Decision 3), skipped for a run with no change that is not early; append the `in_flight` entry after `plan_change` returns.
  - `_tick_repo` and `_start_condition`: start an early run after `_start_condition` and `_check_hold` (Decision 4); end an early run without a proposal when a change is queued, and start the queued run in the same tick.
  - `_batch_skip` (live): the `blocked_by` check with the skip reason `<id> named in blocked_by is open` (Decision 5).
- `src/beads_orch/config.py`: `max_changes` and `propose_early` in `_check_pipeline_table` (the four messages of Decision 6, the unknown-key list) and in `PIPELINE_DEFAULTS`.
- `src/beads_orch/cli.py`: `_pl_table` and `_pl_json` (early head line, `In flight` line, `--json` fields `early`, `max_changes`, `in_flight`) and `orch status` (`Changes in flight:` line), all text through `_pl_text`.
- `src/beads_orch/prompts/ranker.md`: one sentence on `blocked_by`; the first line is unchanged, so the fake agent still recognises the role.
- Tests, offline: `tests/unit` (entry fields, config check, batch choice, slot rule, early-start rule); `tests/integration` (`orch pipeline` and `orch status` output, the run sequence with the fake `bd` in a temporary git repo); one e2e test in `tests/e2e/test_flow.py` that drives two changes in flight through the loop with the fakes, merged in the opposite order of planning, with one release. No existing expectation changes, except the batch choice for a `blocked_by` that names an open ticket, which no existing test covers.
- Docs: `docs/extending.md` (keys, errors, when a run starts, early runs, `orch pipeline`), the state table in `docs/architecture.md`, a row amendment in `docs/security/threat-model.md`, the index lines of REQ-367 to REQ-370 in `docs/security/security-requirements.md`, one `added` and one `changed` fragment.

## Consequences

- New: two optional `orch.toml` keys, `[repos.<db>.pipeline] max_changes` and `propose_early`, whose defaults give today's behaviour, and two state fields, `in_flight` and `early` in the pipeline entry `s["pipeline"][<db>]` (older versions ignore them). No new step name, result-file field, journal field, hook event, kind, label, CLI command or option, environment variable, module of `beads_orch` or dependency. **Not BREAKING:** every configuration that loads today still loads and keeps its behaviour. The one change for every workspace is that a batch whose `blocked_by` names an open ticket is no longer proposed (`changed` fragment).
- ADR-0026 is amended: "one run at a time per repo" stays; the `plan` step gets a slot limit; early runs start a run at `propose` without a change merge.
- **Security.** REQ-367, REQ-368, REQ-369 and REQ-370 (added) and the two modified requirements cover the change; the security architect updates the threat model row and the index lines in a separate ticket. The only new subprocess use is `bd show` with one checked ticket id as an argument (pruning by change ticket, the `blocked_by` check). No push, tag or branch move is added. No new `R-` id.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | **Two changes edit the same file** (`docs/decisions.md`, the threat model). | The base conflict reaches the integration-branch conflict path (ADR-0019, ADR-0038), as today for any change behind a moved base. The docs recommend `integration_conflict_role`. |
  | **An early run waits for `orch approve` at `approve-proposal` while a change merge is queued.** | The queued run, with its `close-candidates` and `release`, waits for that approval, as it waits today behind a merge run at `approve-proposal`. `orch pipeline` shows the queue. A repo that wants no such wait drops `approve-proposal` or keeps `propose_early = false`. |
  | **An abandoned change stays in flight.** | It leaves `in_flight` when its change ticket is closed. `orch pipeline` lists it with its plan ticket. |
  | **A batch is never proposed because its `blocked_by` names a ticket that stays open.** | The skip is logged once per run with the id, and `orch pipeline` shows the next batch. Closing or re-ranking frees it. The `changed` fragment names the rule. |
  | **More gate and agent load.** | `max_parallel`, `max_gates` and the CPU targets (ADR-0046, ADR-0072) still limit starts. The default is today's. |
  | **A crash between `plan_change` and the state save.** | As today, the spec record has `open_plan`, and a repeated `plan` fails with `already has an open planning ticket`, so the pipeline holds and the human resumes or skips. The change is then not in `in_flight` and takes no slot until a later `plan`. |

## Migration

None. Every configuration that loads today still loads, with today's behaviour, except that the batch choice now reads `blocked_by`. Old state has no `in_flight` or `early` field and reads as an empty list and `false`. Rollback reverts the change merge. Before a downgrade, remove `max_changes` and `propose_early` from `orch.toml`, because an older orch refuses unknown pipeline keys at load (exit 2). An older orch ignores the two state fields. An early run in progress then continues as a run started by `orch pipeline start`.

To opt in, a workspace sets `integration_branches = true` in `[repos.<db>]` (if not set yet), keeps a `plan` step, and sets `propose_early = true` and/or `max_changes` > 1 in `[repos.<db>.pipeline]`; `integration_conflict_role` is recommended. Early runs also need `[candidates] autonomy = 3`.
