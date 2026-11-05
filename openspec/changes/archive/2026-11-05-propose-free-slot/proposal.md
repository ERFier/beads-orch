# Proposal

## Why

- **A proposal waited almost 21 h for a slot that did not exist.** On 2026-11-04 at 02:10 UTC an early run (`propose_early = true`, 3 of 3 changes in flight) chose batch `flaky-debt` from ranking `ghs6`. Its proposal merged at 02:22. Its `plan` step waited for a change slot from 02:23 until 23:13 and then took the slot ahead of the candidates the user had pinned during the day (`xt11`, `rbf5`, `axhm`, `h743`). A pin only affects the next choice, and only an expedited batch parks a waiting plan (ADR-0111). The candidate set and `develop` moved under the waiting proposal all day (`beads-orch-rfya`).
- **`propose_early = false` alone does not stop the chain** (finding of 2026-11-05 00:25 UTC). A run that a change merge starts runs every step, `propose` included, without checking for a slot; only `plan` waits. When the waiting plan of an earlier run takes the slot that the merge freed, the merge's run proposes at `max_changes` in flight, and its own plan waits for the next slot:
  - 23:13 `gate-runtime` merged; the waiting plan of `flaky-debt` took the slot (23:13:16); run `6a1be73a2db1` chose `bd-maintenance` at 23:34 with 3 of 3 in flight; its plan waited from 23:45.
  - 23:57 `expedite-ranking` merged; the plan of `bd-maintenance` took the slot (23:57:05); run `ce32e176e50b` chose `work-limits` at 00:03 with 3 of 3 in flight; its proposal merged at about 00:25, and its plan waited.
  So one change always sat proposed ahead of a slot, chosen from the ranking of the previous merge.
- **The user decided** on 2026-11-05 at about 00:15 UTC that `propose_early` has become useless with several changes in flight and that choosing batches that early is pointless. beads-orch has `propose_early = false` since 2026-11-05 00:07 (`develop` `32c9779b`).
- **Release in a run no change merge started** (`beads-orch-rz8u`). ADR-0075 says `release` (with its merge-back and tag) stays in a change merge's run, but `config.py` accepts `release` after `propose`, and a run that starts at `propose` (an early run, the run after a park, a run of `orch pipeline start`) then releases.
- **Code facts** (`develop` `59d4b744`): `pipeline._early_start` starts a run at `propose` when `1 ≤ n < max_changes`, or `n = max_changes` with `propose_early`; `_plan` calls `_slot_wait` only for runs with `change` or `early`; `_park_for_expedited` parks a waiting plan and begins an early run; `config._check_pipeline_table` knows `propose_early` and refuses unknown keys.

**No saving is claimed.** The change decides when a batch is chosen. It claims no saving of time, agent runs or slots. The Workflow follow-up checks after the release that no proposal waits at `plan` and how long a free slot stays empty.

Candidates: beads-orch-rfya, beads-orch-rz8u

## What Changes

- **Propose only into a free slot (REQ-577).** A run that a change merge started, or that orch started for a free slot, reaches `propose` only when fewer than `max_changes` changes are in flight, or when the batch `propose` would take holds an expedited candidate. Otherwise it skips `propose`, `approve-proposal` and `plan` with the log line `run <run> skips propose: <n> of <max> changes in flight`, runs its remaining steps and ends. The batch is chosen when the slot is free, from the newest ranking (with `on_change_merged = true`, the one that change merge requested). A run of `orch pipeline start` is not limited, as before.
- **Runs for a free slot (REQ-368, renamed).** "Early runs propose while a change is in flight" becomes "orch starts a run for a free change slot": at autonomy 3, orch starts a run at `propose` when `n < max_changes` and either `n ≥ 1` or the last run skipped `propose`. The start at `n = max_changes` goes away. The log line becomes `run <run> started for a free change slot: <n> of <max> changes in flight`, and `orch pipeline` shows `run <run> for a free slot`.
- **`propose_early` is removed and ignored (REQ-578).** For at least one release, a `[repos.<db>.pipeline]` table that sets it still loads; the load warns once per process and `orch doctor` warns `[repos.<db>.pipeline] propose_early is removed and ignored`. A later release refuses it as an unknown key. A non-boolean value no longer fails the load.
- **`release` after `propose` (REQ-579, REQ-580).** A change pipeline that lists `release` after `propose` loads with a warning (once per process and in `orch doctor`) for at least one release; a later release refuses it. Meanwhile a run that no change merge started skips `release` with `run <run> skips release: no change merge in this run`.
- **Parking stays (ADR-0111).** After this change a `plan` step waits only when another unit took the slot between `propose` and `plan` (a bug batch or mini change, work-limits REQ-571), or in a run that an older orch began. While such a plan waits, it holds the repo's only run, so parking is still the only way an expedited batch gets proposed. `orch pipeline start` needs no part of it. Only the wording of REQ-554 and REQ-555 changes.
- **Modified requirements** (change-pipeline): "Early runs propose while a change is in flight" (renamed, REQ-368), "Parallel changes need integration branches and a plan step" (REQ-369), "orch pipeline shows and controls the pipeline", "A waiting plan yields to an expedited batch" (REQ-554), "A parked proposal is planned later" (REQ-555).
- **Docs.** ADR-0118 amends ADR-0075 Decisions 1, 4 and 6 and ADR-0111 Decisions 4 and 7; `docs/extending.md` (keys, errors, migration note), `docs/architecture.md`, `docs/guide/how/change-pipeline.md`, the security index, a `removed` fragment (`propose_early`) and `changed` fragments.

New:
- state: the optional boolean `skipped_propose` of a pipeline entry (default `false`; an older orch ignores it);
- log lines: `skips propose`, `skips release`, `started for a free change slot`.

Removed:
- `orch.toml`: `[repos.<db>.pipeline] propose_early` (ignored with a warning for at least one release).

Kept for compatibility: the state field `early` and the `orch pipeline --json` key `early`. They now mean "orch started this run at `propose` for a free slot". `_plan` needs this marker to tell such a run from a run of `orch pipeline start`, and dropping a `--json` key or a state field would be a breaking change. Its texts no longer say "early".

No new `orch.toml` key, CLI command, hook event, Beads label, result-file field or dependency.

**Dependency.** This change builds on `work-limits` (ADR-0117, REQ-571 and REQ-575), which is in flight. Its delta modifies the text that `work-limits` gives "orch pipeline shows and controls the pipeline" and REQ-554. Its tasks use `slots.count` for the number in flight.

Out of scope:
- A new limit or order for change slots (`work-limits`, `beads-orch-rbf5`).
- Starting a run for an expedited batch while all slots are full and no plan waits.
- Refusing `propose_early` and `release` after `propose` at load. That is a candidate the Workflow follow-up files after the release.
- Release steps in the change pipeline in general (deprecated, REQ-519).
- Several active runs per repo (ADR-0075 Decision 1 stays).

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `change-pipeline`: the ADDED requirements REQ-577 to REQ-580; the renamed and modified REQ-368; the modified REQ-369, REQ-554, REQ-555 and "orch pipeline shows and controls the pipeline".

## Impact

- **Code:** `pipeline.py` (`_early_start`, the propose gate, `_begin` texts, `_start_condition`, the release skip, `_entry` field `skipped_propose`, the feature check); `config.py` (`propose_early` accepted and ignored, the two warnings, the messages of REQ-369); `confkeys.py` (`propose_early` marked removed); `cli.py` (`orch pipeline` text); `orch.toml` of this repo (drop `propose_early` after the release, Workflow follow-up).
- **Tests:** `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_config_pipeline.py`, `tests/unit/test_pipeline_state.py`, `tests/integration/test_pipeline_cli.py`, `tests/e2e/test_pipeline_parallel.py`.
- **Invariants:** no push, no tag and no branch move is added; `release` runs less often, never more. Merges still go only through `merge_into`. No hook event is added. The new decisions read only orch's state, the configuration, the stored ranking and expedite marks; no ticket text becomes a command.
