# Design

## Context

The decisions rely on these code facts (`src/beads_orch/pipeline.py`, `specs.py`, `config.py`, `candidates.py`, `cli.py`; ADR-0019, ADR-0026, ADR-0041, ADR-0050, ADR-0073):

- **One entry, one run per repo.** `s["pipeline"][db]` holds one run: `run`, `change`, `name`, `steps`, `index`, `state` and the run's step fields. It also holds the long-lived fields `seen`, `queue`, `paused`, `proposed` and `unreleased`, which `_begin` keeps. `_entry` loads every field after a shape check.
- **What starts a run.** `_start_condition` queues each spec record of the repo that turned `done` and starts a run for the first queued change only when the entry is `done`. `orch pipeline start <batch>` (`_apply_one`) starts a run at the first `propose` step when none is active (`_begin(e, db, None, pidx, now)`). Otherwise it sets the batch of an active run that is not past `propose` and has no proposal.
- **What a run does.** For a repo with `steps = [..., "propose", "approve-proposal", "plan"]`, the run of change A closes A's candidates, releases, proposes batch B and plans B. Then the run is `done` and B's tickets are worked. B's change merge starts the next run, so nothing is proposed while B is in flight.
- **When a change finishes.** `specs.plan_change` creates the spec record `s["specs"]["<db>:<folder>"]` with `open_plan` when the `plan` step runs. `sync_specs` sets `done` after every ticket, the archive ticket and, with integration branches, the change merge. `_finish` closes the epic (the change ticket) at that moment.
- **The batch choice.** `next_batch` walks the stored ranking (pins and expedited roots first). `_batch_skip` skips a batch with candidates in another repo, a batch already proposed whose candidates are open, and, live, a batch whose candidates are all closed or that has a candidate with an open Beads `blocks` dependency. A ranked batch also carries `blocked_by` (ticket ids, `candidates._blocked_by`), which no code reads for the choice.
- **Integration branches.** With `[repos.<db>] integration_branches = true`, the tickets of a planned change merge into its own branch and reach the base once, at the change merge (ADR-0019). Without the key, each ticket merges into the base.
- **The `orch pipeline` view.** `cli._pl_table` and `cli._pl_json` show the run, its steps, the next batch, the queue and the requests. `orch status` shows a pipeline step only as an activity line.

Goals:
- Up to `max_changes` changes planned by a repo's pipeline are in flight at once.
- With `propose_early`, the next proposal runs while the current changes are still worked.
- Defaults give today's behaviour. A merge still gets its own run, and releases still run one at a time.

Non-goals:
- Several active runs per repo.
- File-overlap prediction.
- Early runs below autonomy 3.
- New conflict handling.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. `orch-agent ids` reserved the ADDED requirement ids REQ-367 to REQ-370 (class `spec`) and the ADR number ADR-0075. The MODIFIED requirements keep their names, so their mapping rows (REQ-155, REQ-156, REQ-159, REQ-243) and test names stay valid.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| — | Which batch comes next | change-pipeline | MODIFIED |
| — | orch pipeline shows and controls the pipeline | change-pipeline | MODIFIED |
| REQ-367 | The plan step waits for a change slot | change-pipeline | ADDED |
| REQ-368 | Early runs propose while a change is in flight | change-pipeline | ADDED |
| REQ-369 | Parallel changes need integration branches and a plan step | change-pipeline | ADDED |
| REQ-370 | Changes in flight are shown | status-report | ADDED |

## Decisions

### Decision 1: One run slot per repo; parallelism comes from the plan limit and early runs

The entry keeps one run. Two mechanisms put more changes in flight:

- the `plan` step waits while the slots are taken (Decision 3);
- an early run proposes and plans while changes are in flight (Decision 4).

A change merge that arrives while a run is active is queued, as today, and gets its own run. So `close-candidates`, `release` and `follow-up` still run once per change merge, and at most one release runs at a time, because only one run is active.

Example with `max_changes = 1`, `propose_early = true` and steps `["close-candidates", "propose", "plan"]`:

1. A's run proposes and plans B.
2. An early run proposes C while B is worked. C's plan waits.
3. B merges. C's plan takes the free slot and C is planned. The early run ends.
4. B's run closes B's candidates and proposes D. D's plan waits until C merges.

From then on, each change merge's run proposes the change after next. No run waits on anything except a change merge or a human, and change merges do not need the run slot, so this cannot deadlock.

*Rejected:*
- **One entry per change in flight** (the candidate's "each with its own run state"). It touches every reader of `s["pipeline"][db]`: requests, holds, `skip`, `restart-self`, `note_start`, `orch pipeline` and the journal. It also needs a new rule for which run may release. The plan limit plus early runs give the same parallelism with the existing state machine.
- **Starting the proposal of the next change inside the running change's tickets** ("when fewer than `max_parallel` of its tickets are ready"). This reads the dispatch queue from the pipeline and changes with every pass. A change in flight is a stable condition.

### Decision 2: The pipeline records its own changes in flight

The entry gets the long-lived field `in_flight`, a list of entries of this form:

```
{"name": <change name>, "key": "<db>:<folder>", "change_ticket": <id or null>, "plan": <id>, "run": <run id>}
```

- `_plan` appends an entry after `plan_change` returns.
- `_entry` loads only dicts with these values: `name` passes `check_change_name`, `key` starts with `<db>:`, `plan` passes `_id_or_none`, `change_ticket` is an id or null, and `run` is 12 hex digits. Anything else is dropped. The list is cut to the last 20 (`IN_FLIGHT_MAX`).
- `_begin` keeps the field.

**Pruning.** At every tick, an entry whose spec record is `done` or missing leaves the list, with the log line `pipeline <db>: change <name> no longer in flight`. Only when the slot rule or the early-start rule is evaluated, an entry whose change ticket `bd show` reports `closed` also leaves. A `bd` failure keeps the entry.

Only changes planned by this pipeline count. A folder planned by hand with `orch plan` is not in the list.

*Rejected:*
- **Counting every open spec record of the repo.** A change planned by hand would then make the pipeline's `plan` wait with the default `max_changes = 1`, which today it does not. That breaks "default = today".
- **Reading the change ticket on every tick.** It adds one `bd show` per change in flight to every pass. The spec record already gives the normal end.

### Decision 3: The `plan` step waits for a slot

Before `plan_change`, `_plan` prunes `in_flight` and compares its length `n` with the key `max_changes` (default 1):

- If `n >= max_changes`, the step is `wait` with `waiting for a change slot: <n> of <max> in flight (<name>, ...)`. Names are cut to 100 characters each. Like every waiting step, it logs once per message.
- Otherwise it plans as today and records the change.

A run started by `orch pipeline start` (no change and not early) does not wait. A human chose it, as today.

With the defaults, a change merge's run never waits. The change merge that started it made its record `done`, so `n` is 0. That is today's behaviour.

*Rejected:*
- **Waiting before `propose`.** Proposal time could then not overlap a change in flight. Proposing early is the point of the change.
- **Holding instead of waiting.** A full slot is a normal state, not a failure.

### Decision 4: Early runs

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

*Rejected:*
- **Early runs at every autonomy level.** Below level 3, `propose` waits for `orch pipeline start <batch>`. An early run would then wait there and hold the slot against change merges. Below level 3, the human starts the same run with `orch pipeline start`.
- **Starting an early run with nothing in flight.** That is a new trigger for a pipeline that is idle today. It belongs with the ranking triggers, not this change.
- **Starting without the `next_batch` pre-check.** The run would start, notify and wait at `propose` whenever the ranking is empty.
- **Ending early runs that already have a proposal.** That would throw away a proposal ticket that an agent is working on or that already merged.

### Decision 5: `blocked_by` counts in the batch choice

`_batch_skip` (live) also reads each id of the batch's `blocked_by`. While `bd show` reports one of them as open (any status but `closed`), the batch is skipped with `<id> named in blocked_by is open`. An id that `bd show` does not find in this repo does not block. A `bd` failure is handled as for the existing checks.

The candidates of a change in flight stay open until its `close-candidates`. So a batch that waits for one of them, through `blocked_by` or a Beads `blocks` dependency, is not chosen. A batch that shares candidates with it is skipped as "already proposed". This applies to every run, because the ranker meant `blocked_by` as a dependency.

`src/beads_orch/prompts/ranker.md` gets one sentence: orch does not propose a batch while a ticket in its `blocked_by` is open, so list only the ids it really waits for. Its first line is unchanged.

*Rejected:*
- **An overlap hint from the ranker** (the user's decision of 2026-10-29). The files a change touches are known only after propose and plan.
- **Reading `blocked_by` only in early runs.** One choice rule for all runs is easier to explain. In a sequential pipeline the blocking candidates are usually closed already.
- **Treating a non-empty `blocked_by` as blocked.** A blocker that is already closed would then block forever.

### Decision 6: The keys and their check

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

*Rejected:*
- **Allowing parallel changes without integration branches.** Each ticket of the second change would merge into the base and ship with the first change's release.
- **Requiring `integration_conflict_role`.** Without it, a base conflict on an integration branch still holds for a human, as today. The docs recommend the key.
- **One key, with `max_changes = 1` meaning "propose early".** Then the default would no longer be today's behaviour.
- **A doctor feature for the keys.** They are tuning keys of an existing feature (`change-pipeline`), not a new opt-in.

### Decision 7: Showing the changes in flight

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

## Risks / Trade-offs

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
