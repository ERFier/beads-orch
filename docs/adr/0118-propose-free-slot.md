# ADR-0118: A run proposes only into a free change slot, `propose_early` is removed and ignored, and `release` runs only in a change merge's run

Status: Accepted · Date: 2026-11-05 · Candidates `beads-orch-rfya`, `beads-orch-rz8u` · Spec `openspec/changes/propose-free-slot` · Amends [ADR-0075](0075-parallel-changes.md) Decision 1 (the worked example), Decision 4 (early runs become runs for a free slot; no start at `n = max_changes`) and Decision 6 (`propose_early` is removed and ignored; the REQ-369 rule names only `max_changes`) · Amends [ADR-0111](0111-expedite-ranking.md) Decision 4 and Decision 7 (the run that begins after a park, and the run for a parked proposal, is a run for a free slot) · Builds on ADR-0117 (`work-limits`, in flight) (`slots.count`, REQ-571, REQ-575), [ADR-0026](0026-change-pipeline.md) (one run at a time per repo), [ADR-0103](0103-release-pipeline.md) (the release pipeline) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0151](0151-refuse-propose-early.md) (D5, D6): propose_early and release after propose refused at load instead of warned/ignored.

## Context

Observations (proposal "Why" of `openspec/changes/propose-free-slot`, all times UTC):

- **A proposal waited almost 21 h for a slot that did not exist** (`beads-orch-rfya`). On 2026-11-04 at 02:10 an early run (`propose_early = true`, 3 of 3 changes in flight) chose batch `flaky-debt` from ranking `ghs6`. Its proposal merged at 02:22. Its `plan` step waited for a change slot from 02:23 until 23:13 and then took the slot ahead of the candidates the user had pinned during the day (`xt11`, `rbf5`, `axhm`, `h743`). A pin only affects the next choice, and only an expedited batch parks a waiting plan (ADR-0111). The candidate set and `develop` moved under the waiting proposal all day.
- **`propose_early = false` alone does not stop the chain** (finding of 2026-11-05 00:25). A run that a change merge starts runs every step, `propose` included, without checking for a slot; only `plan` waits. When the waiting plan of an earlier run takes the slot that the merge freed, the merge's run proposes at `max_changes` in flight, and its own plan waits for the next slot:
  - 23:13 `gate-runtime` merged; the waiting plan of `flaky-debt` took the slot (23:13:16); run `6a1be73a2db1` chose `bd-maintenance` at 23:34 with 3 of 3 in flight; its plan waited from 23:45.
  - 23:57 `expedite-ranking` merged; the plan of `bd-maintenance` took the slot (23:57:05); run `ce32e176e50b` chose `work-limits` at 00:03 with 3 of 3 in flight; its proposal merged at about 00:25, and its plan waited.

  So one change always sat proposed ahead of a slot, chosen from the ranking of the previous merge.
- **The user decided** on 2026-11-05 at about 00:15 that `propose_early` has become useless with several changes in flight and that choosing batches that early is pointless. beads-orch has `propose_early = false` since 2026-11-05 00:07 (`develop` `32c9779b`).
- **Release in a run that no change merge started** (`beads-orch-rz8u`). ADR-0075 Decision 1 says `release` (with its merge-back and tag) stays in a change merge's run, but `config.py` accepts `release` after `propose`, and a run that starts at `propose` (an early run, the run after a park, a run of `orch pipeline start`) then releases.

**No saving is claimed.** This ADR decides when a batch is chosen. It claims no saving of time, agent runs or slots. The Workflow follow-up of `openspec/changes/propose-free-slot/tasks.md` checks after the release that no proposal waits at `plan` without a bug batch or mini change having taken its slot, and measures how long a free slot stays empty.

Code facts this decision fits (design "Context", `develop` `59d4b744`):

- One run is active per repo (ADR-0026, ADR-0075 Decision 1). `pipeline._start_condition` queues every spec record that turned `done` and starts the first queued change's run when the entry is `done`. An early run without a proposal ends when a merge is queued (`early run <run> ended: change <name> finished first`).
- `pipeline._early_start(s, db, e, now)` begins a run at `propose` with `early=True` when the entry is `done`, nothing is queued, the pipeline is not paused, `steps` has `propose` and `plan`, `in_flight` is not empty, autonomy is 3, and `1 ≤ n < max_changes` or `n = max_changes` with `propose_early`. It prunes `in_flight` (reading tickets) and needs a batch from `next_batch` or a live parked proposal.
- `_begin(..., early=True)` logs `run <run> started early: <n> of <max> changes in flight`. `cli._pl_table` shows `run <run> early, started <time>`; `cli._pl_json` has `"early"`.
- `_plan` calls `_slot_wait` only when `e["change"]` or `e["early"]` is set, so a run of `orch pipeline start` never waits. When `_slot_wait` would wait, `_park_for_expedited` may park the run (REQ-554) and begin an early run at `propose`.
- `next_batch` returns `waiting for ranking ticket <id>` while a ranking ticket is open, so `propose` already waits for the ranking that a change merge requested with `on_change_merged`.
- `config._check_pipeline_table` lists `propose_early` among the known keys, refuses a non-boolean, and requires `plan` and `integration_branches = true` when `max_changes > 1 or propose_early`. `_check_step_order` checks the order of `approve-proposal`, `plan`, `follow-up` and `command:install`, but not `release` against `propose`. `config.deprecated_release_text` and `_DEPRECATION_WARNED` warn once per process about `release` in the change pipeline (REQ-519); `pipeline._release_check` repeats it in `orch doctor`.
- The change `work-limits` (ADR-0117) moves the count of units in flight to `slots.count(s, db)`, counts bug batches and mini changes (REQ-571), and lets an expedited batch plan over the limit (REQ-575). It also modifies "orch pipeline shows and controls the pipeline" and REQ-554.

Goals: a batch is chosen only when a change slot is free for it, from the newest ranking; no proposal waits at `plan` because orch proposed it into a full set of slots; `release`, merge-back and tag run only in a change merge's run; an `orch.toml` with `propose_early` keeps loading through the upgrade. Non-goals: several active runs per repo; a new slot order or limit (work-limits, `beads-orch-rbf5`); refusing old keys or step orders in this release; starting a run for an expedited batch while all slots are full and no plan waits; release steps in the change pipeline in general (deprecated, REQ-519).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/propose-free-slot`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/propose-free-slot). The ADDED requirements have the reserved ids REQ-577 to REQ-580; the renamed requirement keeps REQ-368; the modified requirements keep their names and numbers.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-577 | A run proposes only into a free change slot | change-pipeline | ADDED |
| REQ-578 | propose_early is removed and ignored | change-pipeline | ADDED |
| REQ-579 | release after propose in the change pipeline warns | change-pipeline | ADDED |
| REQ-580 | A run without a change merge skips release | change-pipeline | ADDED |
| REQ-368 | orch starts a run for a free change slot (was "Early runs propose while a change is in flight") | change-pipeline | RENAMED, MODIFIED |
| REQ-369 | Parallel changes need integration branches and a plan step | change-pipeline | MODIFIED |
| REQ-554 | A waiting plan yields to an expedited batch | change-pipeline | MODIFIED |
| REQ-555 | A parked proposal is planned later | change-pipeline | MODIFIED |
| — | orch pipeline shows and controls the pipeline | change-pipeline | MODIFIED |

No new risk id. The security-architecture ticket of this change indexes REQ-577 to REQ-580.

## Decision

### Decision 1: `propose` starts only into a free slot (REQ-577)

Before `propose` runs in a run with `change` or `early` set, orch prunes the changes in flight (reading tickets) and counts them (`slots.count`, ADR-0117). With `n ≥ max_changes`, and when the batch or parked proposal `propose` would take holds no expedited candidate, the run skips every step from `propose` through `plan` (with `approve-proposal`), logs `pipeline <db>: run <run> skips propose: <n> of <max> changes in flight (<names>)`, sets `skipped_propose`, and goes on with the steps after `plan`. A run of `orch pipeline start` is not checked, as its `plan` is not.

The check runs when the run reaches `propose`, so the merge's own `close-candidates` and `follow-up` run first, and a waiting plan of an earlier run has already taken its slot (the one active run). The batch is chosen when a slot is free, from the newest ranking; with `on_change_merged = true`, that is the ranking the change merge requested, because `next_batch` already waits for an open ranking ticket.

Rejected:

- **`propose` waits for the slot** (the candidate's alternative). The run would hold the repo's only run while it waits, so the next change merge's run, with its `close-candidates`, would queue behind it until a slot frees. Ending the propose part and letting the next merge's run or a free-slot run propose gives the same choice time without the queue.
- **End the run at once.** Steps after `plan` (a `command:` or `human:` step) would be skipped in a change merge's run, and the deprecated `release` after `plan` too.

### Decision 2: Expedited batches still propose at a full set of slots (REQ-577)

When the batch or parked proposal that `propose` would take holds an expedited candidate, the check of Decision 1 lets it through. Its `plan` takes a slot over the limit (REQ-575, ADR-0117), so it does not wait either.

Rejected: **expedited batches wait like others.** That would undo REQ-575 and the expedite path of ADR-0111.

### Decision 3: A run for a free slot replaces the early run (REQ-368)

`_early_start` keeps its conditions except the slot rule. It starts a run when `n < max_changes` and either `n ≥ 1` (as today) or `skipped_propose` is `true`. The start at `n = max_changes` goes away with `propose_early`. `skipped_propose` closes a gap: with `max_changes = 1`, a merge run that skipped `propose` because a bug batch or mini change held the slot would otherwise wait for the next change merge, and a mini change ends without one. A run that reaches `propose` (any start) clears `skipped_propose`.

The log line is `pipeline <db>: run <run> started for a free change slot: <n> of <max> changes in flight`, with the notification `pipeline-started` as before. The rule "an early run without a proposal ends when a change merge is queued" stays for these runs, with the log line `pipeline <db>: run <run> for a free slot ended: change <name> finished first`.

Rejected:

- **Remove runs that orch starts without a change merge.** `max_changes > 1` could then only fill its slots through merges, and a parked proposal would wait for the next merge (REQ-555 "Early run for a parked proposal").
- **Start for `n = 0` always.** At autonomy 3 a workspace with nothing in flight would start proposing at its first poll; today it waits for a change merge or `orch pipeline start`, and the candidate does not ask to change that.

### Decision 4: The marker `early` stays as a field, its texts change

The state field `early` and the `orch pipeline --json` key `early` keep their names and now mean "orch started this run at `propose` for a free slot". `_plan` needs a marker to tell such a run from a run of `orch pipeline start` (which never waits or yields). The log and status texts say "for a free slot" instead of "early": `run <run> started for a free change slot: <n> of <max> changes in flight`, and `orch pipeline` shows `run <run> for a free slot, started <time>`.

Rejected: **rename or drop the field** (the candidate's "remove the 'early' marker"). State written by an older orch and `--json` readers would break, which needs a break ADR, and the run kind would still need some marker.

### Decision 5: `propose_early` is accepted, ignored and warned about for one release (REQ-578)

Amended by [ADR-0151](0151-refuse-propose-early.md): refused at load since the next release.

`_check_pipeline_table` keeps `propose_early` in its known keys, ignores its value (any type, so a non-boolean no longer fails the load), and does not put it into the merged table. The load warns once per process on stderr, and the feature check of `change-pipeline` warns in `orch doctor`: `[repos.<db>.pipeline] propose_early is removed and ignored (ADR-0118)`. REQ-369's rule and messages name only `max_changes`: `max_changes needs a plan step`, `max_changes needs integration_branches = true in [repos.<db>]`. `PIPELINE_DEFAULTS` drops the key; `confkeys` keeps a `Key` for `repos.*.pipeline.propose_early` with the help text `Removed; ignored with a warning (ADR-0118).`, so `orch config show` and the reference page say so. Refusing it as an unknown key is left to a later release (Workflow follow-up).

Rejected: **refuse it at once.** A reload with an error keeps the old configuration, and `restart-self` after an install would exit 2 for every workspace that sets the key, this repo included.

### Decision 6: `release` after `propose` warns now and is skipped outside a change merge's run (REQ-579, REQ-580)

Amended by [ADR-0151](0151-refuse-propose-early.md): refused at load since the next release.

`_check_step_order` (change pipeline only) notes `release` after `propose`. The load warns once per process and `orch doctor` warns: `[repos.<db>.pipeline] steps: release after propose runs only in a change merge's run; move it before propose or to [repos.<db>.release] (ADR-0118)`. When such a run reaches `release` and its `change` is not set, it skips the step with `pipeline <db>: run <run> skips release: no change merge in this run`. Merge-back and tag are sub-steps of `release` and are skipped with it. A later release refuses the order (Workflow follow-up).

Rejected:

- **Refuse the order at load now** (the candidate's first option). Same reason as Decision 5.
- **Do not start free-slot runs for such configs** (the candidate's second option). A run after a park and a run of `orch pipeline start` also begin at `propose`, so the invariant would still break.

### Decision 7: Parking stays (ADR-0111)

After Decisions 1 to 3, a `plan` step waits only when a unit took the slot between `propose` and `plan` (a bug batch granted a slot or a mini change opened, ADR-0117, REQ-572 and REQ-574) or in a run that an older orch began. That waiting plan holds the repo's only run, so parking is still the only way to propose an expedited batch then. `parked`, `next_choice`, `_resume_parked`, `parked_drop_reason`, `_park_for_expedited` and the `orch pipeline` line stay. `_park_for_expedited` begins its run with `early=True`, which is now a run for a free slot; its `propose` passes Decision 1 because the batch is expedited. `orch pipeline start` uses none of it: it never yields and its `batch` comes first in `next_choice`. Only the wording of REQ-554 and REQ-555 changes.

Rejected: **remove parking.** An expedited batch would then wait behind a waiting plan of a lower batch, the loss ADR-0111 fixed.

### Decision 8: The delta builds on work-limits

The MODIFIED blocks of "orch pipeline shows and controls the pipeline" and REQ-554 repeat the text `work-limits` (ADR-0117) gives them, because that change was planned first and merges first. If this change is archived before `work-limits`, its integration task rebases these two blocks on the then current main spec.

Rejected: **write the deltas against the current main spec.** Archiving the second change would drop the other's edits to the same requirements.

### Invariants

- **No push, branch moves only through `merge_into`.** Unchanged. `release` (merge into the release branch, merge-back, tag) runs in fewer runs, never in more.
- **Hooks never stop the loop.** No hook event is added; `pipeline-started` keeps its kind with the new text.
- **One run per repo (ADR-0026).** Unchanged; Decision 1 ends the propose part instead of holding the run.
- **Agent output is untrusted.** Unchanged; no new input is read from tickets. Whether a run proposes is decided only by orch's state, the configuration, the stored ranking and expedite marks.

## Rejected alternatives

Each decision names its rejected alternatives. In short:

- `propose` waits for the slot; ending the run at once (Decision 1);
- expedited batches wait like others (Decision 2);
- removing runs that orch starts without a change merge; starting for `n = 0` always (Decision 3);
- renaming or dropping the `early` field (Decision 4);
- refusing `propose_early` at once (Decision 5);
- refusing `release` after `propose` at load now; not starting free-slot runs for such configs (Decision 6);
- removing parking (Decision 7);
- writing the deltas against the current main spec (Decision 8).

## Consequences and risks

- **New:** the optional boolean state field `skipped_propose` of a pipeline entry (default `false`; an older orch ignores it); the log lines `skips propose`, `skips release` and `started for a free change slot`; the warnings of Decisions 5 and 6 at load and in `orch doctor`.
- **Removed:** `orch.toml` `[repos.<db>.pipeline] propose_early` (ignored with a warning for at least one release, then refused). This is a removal of a configuration key, so the docs ticket writes a `removed` fragment (`propose_early`) and `changed` fragments (`propose` only into a free slot, the new texts and REQ-369 messages; `release` after `propose`).
- **Kept for compatibility:** the state field `early` and the `orch pipeline --json` key `early`, with the new meaning of Decision 4.
- No new `orch.toml` key, CLI command or option, hook event, Beads label, result-file field, kind, prompt placeholder, fake-agent marker or dependency. The feature `change-pipeline` keeps its registration.
- **Risk: a free slot can stay empty longer.** Between a merge and the next run that reaches `propose`, a slot may be free while no run proposes (for example below autonomy 3, or while a ranking runs). Mitigation: the free-slot run of Decision 3 at autonomy 3, and `orch pipeline start`. The Workflow follow-up measures how long a slot stays empty.
- **Risk: skipped `release` after `propose`.** A workspace with that order released in runs without a change merge before; now it does not. The warning names the fix, and the release pipeline (ADR-0103) is the place for releases.
- **Risk: two releases until the old key is refused.** A typo of the removed key is not caught meanwhile; the warning names it.
- **Security.** No new subprocess form, no new git operation, no new parsed input. `release` runs less often. The security index lines of REQ-577 to REQ-580 are written by the security-architecture ticket of this change.
- **No new runtime dependency** (ADR-0004).

## Implementation guidance

The tasks of `openspec/changes/propose-free-slot/tasks.md` cut the work. No new module; `docs/architecture.md` (state row, "Start" and "Yield") is updated by the docs ticket.

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; ADR-0075 and ADR-0111 amendment notes; `docs/security/security-requirements.md` (REQ-577 to REQ-580) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Removed key | `config.py`: `PIPELINE_DEFAULTS` drops `propose_early`; `_check_pipeline_table` keeps it in `known`, ignores its value, leaves it out of the merged table and warns once per process with `removed_propose_early_text(db: str) -> str`; the REQ-369 rule reads only `max_changes`. `confkeys.py`: `Key("repos.*.pipeline.propose_early", ...)` with help `Removed; ignored with a warning (ADR-0118).` | 5 | `tests/unit/test_config_pipeline.py` (`test_req578_…`, `test_req369_…`), `tests/unit/test_doctor_config_coverage.py` |
| Release order | `config.py`: `release_after_propose_text(db: str) -> str`; warn once per process when the change pipeline lists `release` after `propose`; REQ-519 warning unchanged | 6 | `tests/unit/test_config_pipeline.py` (`test_req579_…`), `tests/unit/test_config_release.py` |
| Propose gate | `pipeline.py`: before `propose` in a run with `change` or `early`, prune `in_flight`, count with `slots.count`; at or over `max_changes` and no expedited batch or parked proposal in `next_choice`, move `index` past `plan`, log the skip line, set `skipped_propose`; a run that reaches `propose` clears it. `_entry` loads `skipped_propose` only as a `bool` (anything else is `false`); defaults hold `False` | 1, 2 | `tests/unit/test_pipeline_parallel.py` (`test_req577_…`), `tests/unit/test_pipeline_state.py` |
| Free-slot run | `pipeline._early_start`: `n < max_changes` and (`n ≥ 1` or `skipped_propose`); the `propose_early` branch goes. `_begin(..., early=True)` and `_start_condition` texts of Decisions 3 and 4; `_park_for_expedited` keeps `early=True` | 3, 4, 7 | `tests/unit/test_pipeline_parallel.py` (`test_req368_…`, `test_req554_…`, `test_req555_…`), `tests/unit/test_pipeline_batch.py` |
| Release skip | `pipeline.py`: a run with `change` unset that reaches `release` marks the step done with `skipped: no change merge in this run` and the skip log line; no version, release branch, merge, merge-back or tag | 6 | `tests/unit/test_pipeline_parallel.py` (`test_req580_…`), `tests/integration/test_pipeline_release.py` |
| Status and doctor | `cli._pl_table`: `run <run> for a free slot, started <time>`; `cli._pl_json` keeps `"early"`. `pipeline._pipeline_check` adds both warnings from the loaded configuration | 4, 5, 6 | `tests/unit/test_pipeline_parallel.py`, `tests/integration/test_pipeline_cli.py` |
| End to end | `max_changes = 2`, changes in flight plus a mini change over the limit: the merge run skips `propose`, then a free-slot run proposes from the newest ranking; flows that set `propose_early = true` move to the new behaviour | 1, 3 | `tests/e2e/test_pipeline_parallel.py` |
| Docs, changelog | `docs/extending.md`, `docs/architecture.md`, `docs/guide/how/change-pipeline.md`, `docs/reference/configuration.md`, this repo's `orch.toml`; `removed` and `changed` fragments | all | `tests/unit/test_docs_site.py`, `tests/unit/test_docs_reference.py` |

Error paths:

- `propose_early` of any type: ignored with the warning, never an error in this release.
- `skipped_propose` not a boolean in stored state: read as `false`.
- `bd` failing while pruning `in_flight` before `propose`: handled as `_slot_wait` handles it today (the ticket counts as in flight), so a failure never proposes over the limit.
- `release` after `propose` in a run with `change` set: runs as before.

Tickets that touch the propose gate, the release skip and the state reader are `security-sensitive` (they change when git operations of `release` run and parse stored state); none adds a subprocess form.

## Migration

- `propose_early`: remove it from `orch.toml`. Until then orch ignores it and warns. A later release refuses it.
- `release` after `propose` in `[repos.<db>.pipeline] steps`: move `release` before `propose`, or move it to `[repos.<db>.release]` with `trigger-release` (ADR-0103).
- Downgrade: an older orch ignores `skipped_propose`; it reads `early` as before. An older orch refuses no new key, because none is added.
