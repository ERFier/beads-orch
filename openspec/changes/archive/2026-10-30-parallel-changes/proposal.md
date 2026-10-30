# Proposal

## Why

- **Agents mostly run one at a time.** The journal of 2026-10-29 (`max_parallel 2` since 2026-10-28) shows an average agent concurrency of 1.10: 5.8 h of agent time in 5.3 h of wall time with an agent running. Eight changes were merged that day, about one every 2 h.
- **One change at a time per repo.** The change pipeline proposes the next change only after the current change has merged: the `propose` and `plan` steps sit in the run that a change merge starts (ADR-0026, `pipeline._start_condition`; docs/extending.md "One run at a time per repo"). Inside a change, the planner builds dependent tickets, so mostly one or two are ready. After each change merge, orch spent 10–15 min on proposal and plan (more with a release), with only the proposal agent working.
- **The groundwork exists.** There are per-change integration branches and spec records (ADR-0019). The merge queue puts merges into the base one after another. `integration_conflict_role` resolves base conflicts (ADR-0038; it ran 5 times on 2026-10-29). `orch-agent ids` prevents REQ and ADR id clashes. `next_batch` already skips a batch whose candidates have an open Beads `blocks` dependency. Every stored ranking batch has `blocked_by` ids, but selection does not read them yet.
- **No saving is claimed.** Two changes in flight should give more ready tickets, and an early proposal should run alongside the current change's last tickets. Neither has been measured. Both new keys default to today's behaviour. The Workflow follow-up measures agent concurrency and the time between change merges after this repo opts in.

This change takes the candidate `beads-orch-qe0f`, following the user's decisions in its notes. The second change is chosen only by recorded dependencies (`blocked_by` and Beads dependencies). The ranker gives no file-overlap hint, and real overlaps are handled as base conflicts when they happen.

Candidates: beads-orch-qe0f

## What Changes

- **New pipeline key `max_changes`** (integer ≥ 1, default 1). The `plan` step plans a change only while fewer than `max_changes` changes planned by this pipeline are in flight. Otherwise it waits with `waiting for a change slot: <n> of <max> in flight (<names>)`. A change is in flight from its `plan` step until its spec record is `done` or its change ticket is closed. The pipeline records these changes in the new entry field `in_flight`. A run started by `orch pipeline start` plans at once, as today.
- **New pipeline key `propose_early`** (boolean, default `false`). With it, the pipeline may also propose a change when all `max_changes` slots are taken. Its plan then waits for a slot.
- **Early runs.** This needs `[candidates] autonomy = 3`, a run that is `done`, no queued change merge, and at least one change in flight. When fewer than `max_changes` changes are in flight, or exactly `max_changes` with `propose_early`, orch starts a run at the `propose` step without a change merge, but only if the ranking has a batch. This is an *early run*, marked by the new entry field `early`. An early run that has created no proposal yet ends when a change merge is queued. The change merge's run (close-candidates, release, follow-up) then starts at once.
- **Still one run at a time per repo.** Change merges are queued as today. `close-candidates`, `release` and `follow-up` still run once per change merge, so at most one release runs at a time.
- **`blocked_by` counts.** `next_batch` skips a batch with `<id> named in blocked_by is open` while a ticket in its `blocked_by` is open. Together with the existing Beads-dependency and "already proposed" checks, a batch that waits for a change in flight is not chosen. This applies to every run. The ranker prompt says so in one sentence.
- **Config check.** `max_changes` > 1 or `propose_early = true` needs `[repos.<db>] integration_branches = true` and a `plan` step. Otherwise the configuration does not load. Without integration branches, the tickets of a second change would reach the base during the first change's release.
- **Shown.** `orch pipeline` marks an early run and lists the changes in flight (`--json`: `early`, `in_flight`, `max_changes`). `orch status` prints `Changes in flight:` per repo that has one.
- **Docs:** a new ADR amending ADR-0026; `docs/extending.md` (keys, errors, when a run starts, early runs, `orch pipeline`); the state table in `docs/architecture.md`; a row amendment in `docs/security/threat-model.md`; the index lines in `docs/security/security-requirements.md`; the ranker prompt `src/beads_orch/prompts/ranker.md`; an `added` and a `changed` fragment.

New `orch.toml` keys: `[repos.<db>.pipeline] max_changes` and `propose_early`, both optional. Their defaults give today's behaviour. New state fields: `in_flight` and `early` in the pipeline entry `s["pipeline"][<db>]`; older versions ignore them. No new step name, result-file field, journal field, hook event, kind, label, CLI command or option, environment variable, module of `beads_orch` or dependency. Not BREAKING: every configuration that loads today still loads and keeps its behaviour. The one change for every workspace is that a batch whose `blocked_by` names an open ticket is no longer proposed (`changed` fragment).

Out of scope:
- More than one active run per repo. Change merges stay queued, and an early run waits for the human at `approve-proposal` as any run does.
- An overlap hint or file guess from the rank role (the user's decision of 2026-10-29).
- Early runs below autonomy 3. There, `orch pipeline start <batch>` stays the way to propose while a change is in flight.
- New conflict handling. Base conflicts between parallel changes go to the existing integration-branch conflict path (ADR-0019, ADR-0038).
- Changing this repo's `orch.toml` before the release that ships the change (the Workflow follow-up of `tasks.md`).

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `change-pipeline`: the `plan` step waits for a change slot (REQ-367, added); early runs propose while a change is in flight (REQ-368, added); the new keys need integration branches and a plan step (REQ-369, added); `blocked_by` counts in the batch choice ("Which batch comes next", modified); `orch pipeline` shows early runs and the changes in flight ("orch pipeline shows and controls the pipeline", modified).
- `status-report`: `orch status` shows the changes in flight (REQ-370, added).

## Impact

- **Code:**
  - `pipeline.py`: the entry fields `in_flight` and `early` (loaded field by field; `in_flight` is kept by `_begin`, `early` is reset); pruning of `in_flight`; the slot wait in `_plan`; starting and ending early runs in `_tick_repo` and `_start_condition`; the `blocked_by` check in `_batch_skip`.
  - `config.py`: the keys `max_changes` and `propose_early` in `_check_pipeline_table` and `PIPELINE_DEFAULTS`.
  - `cli.py`: `orch pipeline` (table and `--json`) and `orch status`.
  - `prompts/ranker.md`: one sentence on `blocked_by`. The first line is unchanged, so the fake agent still recognises the role.
- **Tests:** offline. `tests/unit` covers the entry fields, the config check, the batch choice, the slot rule and the early-start rule. `tests/integration` covers `orch pipeline` and `orch status` output and the pipeline run sequence with the fake `bd` in a temporary git repo. One e2e test drives two changes in flight through the loop with the fakes, merged in the opposite order of planning, with one release. No existing expectation changes, except the batch choice for a `blocked_by` that names an open ticket, which no existing test covers.
- **Docs:** the new ADR, the ADR-0026 status line, `docs/extending.md`, `docs/architecture.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `changelog.d/+parallel-changes.added.md`, `changelog.d/+parallel-changes.changed.md`.
- **Invariants:** no push, tag or branch move beyond today's steps. Merges into the base still go only through `merge_into` and the merge queue. Releases still run one at a time, inside the single run of a repo. Hooks never stopping the loop is untouched. Candidate and ticket text never becomes a command: the new fields hold only checked change names, ticket ids, spec keys and run ids.
