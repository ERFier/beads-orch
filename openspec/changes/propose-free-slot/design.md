# Design

## Context

This design fits the following code facts (`develop` `59d4b744`):
- One run is active per repo (ADR-0026, ADR-0075 Decision 1). `pipeline._start_condition` queues every spec record that turned `done` and starts the first queued change's run when the entry is `done`. An early run without a proposal ends when a merge is queued (`early run <run> ended: change <name> finished first`).
- `pipeline._early_start(s, db, e, now)` begins a run at `propose` with `early=True` when the entry is `done`, nothing is queued, the pipeline is not paused, `steps` has `propose` and `plan`, `in_flight` is not empty, autonomy is 3, and `1 ≤ n < max_changes` or `n = max_changes` with `propose_early`. It prunes `in_flight` (reading tickets) and needs a batch from `next_batch` or a live parked proposal.
- `_begin(..., early=True)` logs `run <run> started early: <n> of <max> changes in flight`. `cli._pl_table` shows `run <run> early, started <time>`; `cli._pl_json` has `"early"`.
- `_plan` calls `_slot_wait` only when `e["change"]` or `e["early"]` is set, so a run of `orch pipeline start` never waits. When `_slot_wait` would wait, `_park_for_expedited` may park the run (REQ-554) and begin an early run at `propose`.
- `next_batch` returns `waiting for ranking ticket <id>` while a ranking ticket is open, so `propose` already waits for the ranking that a change merge requested with `on_change_merged`.
- `config._check_pipeline_table` lists `propose_early` among the known keys, refuses a non-boolean, and requires `plan` and `integration_branches = true` when `max_changes > 1 or propose_early`. `_check_step_order` checks the order of `approve-proposal`, `plan`, `follow-up` and `command:install`, but not `release` against `propose`. `config.deprecated_release_text` and `_DEPRECATION_WARNED` warn once per process about `release` in the change pipeline (REQ-519); `pipeline._release_check` repeats it in `orch doctor`.
- The change `work-limits` (in flight, ADR-0117) moves the count of units in flight to `slots.count(s, db)`, counts bug batches and mini changes (REQ-571), and lets an expedited batch plan over the limit (REQ-575). It also modifies "orch pipeline shows and controls the pipeline" and REQ-554.

Security contracts touched: none of the security model's rules. No ticket, candidate or agent text decides whether a run proposes; only orch's state, the configuration, the stored ranking and expedite marks do.

## Goals / Non-Goals

Goals:
- A batch is chosen only when a change slot is free for it, from the newest ranking.
- No proposal waits at `plan` because orch proposed it into a full set of slots.
- `release`, merge-back and tag run only in a change merge's run.
- An `orch.toml` with `propose_early` keeps loading through the upgrade.

Non-goals:
- Several active runs per repo.
- A new slot order or limit (work-limits).
- Refusing old keys or step orders in this release.

## Decisions

### Decision 1: `propose` starts only into a free slot (REQ-577)

Before `propose` runs in a run with `change` or `early` set, orch prunes the changes in flight (reading tickets) and counts them (`slots.count` after work-limits). With `n ≥ max_changes`, and when the batch or parked proposal `propose` would take holds no expedited candidate, the run skips every step from `propose` through `plan` (with `approve-proposal`), logs `run <run> skips propose: <n> of <max> changes in flight (<names>)`, sets `skipped_propose`, and goes on with the steps after `plan`. A run of `orch pipeline start` is not checked, as its `plan` is not.

The check runs when the run reaches `propose`, so the merge's own close-candidates and follow-up run first, and a waiting plan of an earlier run has already taken its slot (the one active run).

Rejected: **`propose` waits for the slot** (the candidate's alternative). The run would hold the repo's only run while it waits, so the next change merge's run, with its `close-candidates`, would queue behind it until a slot frees. Ending the propose part and letting the next merge's run or a free-slot run propose gives the same choice time without the queue.

Rejected: **end the run at once.** Steps after `plan` (a `command:` or `human:` step) would be skipped in a change merge's run, and the deprecated `release` after `plan` too.

### Decision 2: Expedited batches still propose at a full set of slots (REQ-577)

When the batch or parked proposal that `propose` would take holds an expedited candidate, the check of Decision 1 lets it through. After work-limits, its `plan` takes a slot over the limit (REQ-575), so it does not wait either.

Rejected: **expedited batches wait like others.** That would undo REQ-575 and the expedite path of ADR-0111.

### Decision 3: A run for a free slot replaces the early run (REQ-368)

`_early_start` keeps its conditions except the slot rule. It starts a run when `n < max_changes` and either `n ≥ 1` (as today) or `skipped_propose` is `true`. The start at `n = max_changes` goes away with `propose_early`. `skipped_propose` closes a gap: with `max_changes = 1`, a merge run that skipped `propose` because a bug batch or mini change held the slot would otherwise wait for the next change merge, and a mini change ends without one. A run that reaches `propose` (any start) clears `skipped_propose`.

The rule "an early run without a proposal ends when a change merge is queued" stays for these runs, with the log line `run <run> for a free slot ended: change <name> finished first`.

Rejected: **remove runs that orch starts without a change merge.** `max_changes > 1` could then only fill its slots through merges, and a parked proposal would wait for the next merge (REQ-555 "Early run for a parked proposal").

Rejected: **start for `n = 0` always.** At autonomy 3 a workspace with nothing in flight would start proposing at its first poll; today it waits for a change merge or `orch pipeline start`, and the ticket does not ask to change that.

### Decision 4: The marker `early` stays as a field, its texts change

The state field `early` and the `orch pipeline --json` key `early` keep their names and now mean "orch started this run at `propose` for a free slot". `_plan` needs a marker to tell such a run from a run of `orch pipeline start` (which never waits or yields). The log and status texts say "for a free slot" instead of "early": `run <run> started for a free change slot: <n> of <max> changes in flight`, `orch pipeline` `run <run> for a free slot, started <time>`.

Rejected: **rename or drop the field** (the candidate's "remove the 'early' marker"). State written by an older orch and `--json` readers would break, which needs a break ADR, and the run kind would still need some marker.

### Decision 5: `propose_early` is accepted, ignored and warned about for one release (REQ-578)

`_check_pipeline_table` keeps `propose_early` in its known keys, ignores its value (any type), and does not put it into the merged table. The load warns once per process on stderr, and the feature check of `change-pipeline` warns in `orch doctor`: `[repos.<db>.pipeline] propose_early is removed and ignored (ADR-0118)`. REQ-369's rule and messages name only `max_changes`: `max_changes needs a plan step`, `max_changes needs integration_branches = true in [repos.<db>]`. `PIPELINE_DEFAULTS` drops the key; `confkeys` keeps a `Key` for `repos.*.pipeline.propose_early` with the help text `Removed; ignored with a warning (ADR-0118).`, so `orch config show` and the reference page say so. Refusing it as an unknown key is left to a later release (Workflow follow-up).

Rejected: **refuse it at once.** A reload with an error keeps the old configuration, and `restart-self` after an install would exit 2 for every workspace that sets the key, this repo included.

### Decision 6: `release` after `propose` warns now and is skipped outside a change merge's run (REQ-579, REQ-580)

`_check_step_order` (change pipeline only) notes `release` after `propose`. The load warns once per process and `orch doctor` warns: `[repos.<db>.pipeline] steps: release after propose runs only in a change merge's run; move it before propose or to [repos.<db>.release] (ADR-0118)`. When such a run reaches `release` and its `change` is not set, it skips the step with `run <run> skips release: no change merge in this run`. Merge-back and tag are sub-steps of `release` and are skipped with it. A later release refuses the order (Workflow follow-up).

Rejected: **refuse the order at load now** (the candidate's first option). Same reason as Decision 5.

Rejected: **do not start free-slot runs for such configs** (the candidate's second option). A run after a park and a run of `orch pipeline start` also begin at `propose`, so the invariant would still break.

### Decision 7: Parking stays (ADR-0111)

After Decisions 1 to 3, a `plan` step waits only when a unit took the slot between `propose` and `plan` (a bug batch granted a slot or a mini change opened, work-limits REQ-572 and REQ-574) or in a run an older orch began. That waiting plan holds the repo's only run, so parking is still the only way to propose an expedited batch then. `parked`, `next_choice`, `_resume_parked`, `parked_drop_reason`, `_park_for_expedited` and the `orch pipeline` line stay. `_park_for_expedited` begins its run with `early=True`, which is now a run for a free slot; its `propose` passes Decision 1 because the batch is expedited. `orch pipeline start` uses none of it: it never yields and its `batch` comes first in `next_choice`.

Rejected: **remove parking.** An expedited batch would then wait behind a waiting plan of a lower batch, the loss ADR-0111 fixed.

### Decision 8: The delta builds on work-limits

The MODIFIED blocks of "orch pipeline shows and controls the pipeline" and REQ-554 repeat the text `work-limits` gives them, because that change was planned first and merges first. If this change is archived before `work-limits`, its integration task rebases these two blocks on the then current main spec.

Rejected: **write the deltas against the current main spec.** Archiving the second change would drop the other's edits to the same requirements.

## Invariants

- **No push, branch moves only through `merge_into`.** Unchanged. `release` (merge into the release branch, merge-back, tag) runs in fewer runs, never in more.
- **Hooks never stop the loop.** No hook event is added; `pipeline-started` keeps its kind with the new text.
- **One run per repo.** Unchanged; Decision 1 ends the propose part instead of holding the run.
- **Agent output is untrusted.** Unchanged; no new input is read from tickets.

## Risks / Trade-offs

- **A free slot can stay empty longer.** Between a merge and the next run that reaches `propose`, a slot may be free while no run proposes (for example below autonomy 3, or while a ranking runs). Mitigation: the free-slot run of Decision 3 at autonomy 3, and `orch pipeline start`. The Workflow follow-up measures how long a slot stays empty.
- **Skipped `release` after `propose`.** A workspace with that order released in runs without a change merge before; now it does not. The warning names the fix, and the release pipeline (ADR-0103) is the place for releases.
- **Two releases until the old key is refused.** A typo of the removed key is not caught meanwhile; the warning names it.

## Migration

- `propose_early`: remove it from `orch.toml`. Until then orch ignores it and warns. A later release refuses it.
- `release` after `propose` in `[repos.<db>.pipeline] steps`: move `release` before `propose`, or move it to `[repos.<db>.release]` with `trigger-release` (ADR-0103).
- Downgrade: an older orch ignores `skipped_propose`; it reads `early` as before. An older orch refuses no new key, because none is added.
