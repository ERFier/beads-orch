# Proposal

## Why

- **Step C3 of the approved rework.** The user approved the architecture rework on 2026-11-05 (ADR-0119). C1 (`beads-orch-td2a`, ADR-0124) put ticket and review state behind `store/tickets.py`. C2 (`beads-orch-xnby`, ADR-0131) did the same for changes, mini changes and bug batches in `store/changes.py`. C3 does it for the run-level units: pipeline runs, release runs, rankings and proposals. ADR-0119 Decision 5 puts their records behind a repository in `store/`, over today's storage.
- **Code facts (develop, 2026-11-06).** The run-level units live in seven untyped dict sections of `state.json`:
  - `pipeline` and `release_pipeline`: one entry per repo with about 40 fields. The entry holds the current run (`run`, `steps`, `index`, `state`, `hold`, `proposal`, `batch`, release `version`, `tag`, per-step `data` and more) and the repo's queue around it (`seen`, `queue`, `proposed`, `parked`, `in_flight`, `slot_wait`, `paused`);
  - `pipeline_requests` and `release_requests`: requests of `orch pipeline` and `orch release`, keyed `<db>:<time>:<uuid>`;
  - `release_triggers` and `release_requested`: release triggers keyed `<db>:<source>`, and every source that ever wrote one;
  - `candidates`: one entry for the whole workspace with the stored ranking, the previous ranking, the pins, the open rank ticket, the shown order, the bug-step cache and the lists `asked`, `applied` and `done_seen`.
- **Wide raw access.** The C2 boundary checker, run over these seven sections, finds 76 literal accesses in 10 modules: `candidates.py` 25, `pipeline.py` 16, `cli.py` 14, `loop.py` 8, `kinds.py` 5, `gitops.py` 2, `slots.py` 2, `state.py` 2, `flow.py` 1 and `graph.py` 1. `pipeline.py` and `cli.py` add 7 more through `Kind.section` and `Kind.requests`, which the checker cannot see. `pipeline.entry`, `candidates.entry` and `state.write_release_trigger` have 44 call sites in 6 modules; the first two return normalised dicts, and `pipeline.py` alone indexes an entry dict (`e["..."]`) 222 times. Five places in `pipeline.py` build a state view with an unsaved entry (`_view` and the `fresh` copies) so that a reader sees the entry. Tests touch the sections in 60 files.
- **No record version, a name taken.** No entry has a record version. In a pipeline entry the name `version` already holds the release version (`{version}` in step commands), so the C1/C2 field name cannot be used there. A save that finds a pipeline entry changed on disk keeps the saver's whole entry, so its contents may step back.
- **States exist but are read loosely.** A run already stores its `state` (`running`, `waiting`, `held`, `done`). A proposal's state is spread over three places: the run's `proposal`, the `parked` list and the `proposed` history. A ranking's state follows from `open` and `at`.

**No saving is claimed.** The change adds no process start, no `bd` call and no git call. Each written entry gains one short field. The Workflow follow-up measures how much `state.json` grows.

Candidates: beads-orch-yb73

Coverage: beads-orch-yb73 full

## What Changes

- **Typed records (REQ-625).** `core/units.py` gets the frozen records `PipelineRunRecord` and `ReleaseRunRecord` (one per repo, typed fields for every field the code uses, `extra` for the rest), the sub-record `ProposalRecord`, the value types `RunHold`, `CloseCheck`, `InFlightChange`, `ParkedProposal` and `SlotWait`, the record `RankingRecord` for the `candidates` section, and the values `RunRequest` and `ReleaseTrigger`. Reading keeps today's rules: an entry whose `v` is not 1 is ignored, and a malformed `state`, `steps` or `index` holds the run with `state entry malformed: <field>`.
- **Explicit states (REQ-626).** `RunState` (`running`, `waiting`, `held`, `done`) from the stored `state`. `ProposalState` (`open`, `parked`, `proposed`) from where the proposal sits. `RankingState` (`empty`, `ranking`, `ranked`) from `open` and `at`. Named transitions set the same fields as today's code and refuse nothing.
- **Two repositories (REQ-627, REQ-628).** `ports/units.py` gets the Protocols `RunRepository` and `RankingRepository`. `store/runs.py` (`StateRuns`) holds the run records of both kinds, the requests and the triggers. `store/ranking.py` (`StateRanking`) holds the ranking record. Each write stores the record version one more than the held record and refuses a stale write with `StaleRecord`. Requests and triggers are created once and dropped, so they carry no version.
- **Compatible storage (REQ-629).** The seven sections keep their keys and fields. A written run entry and the ranking entry gain only `record_version`. `v` stays the schema field. The release version stays in `version`. Unknown fields are kept in `extra`, where today's normalised write drops them. A save keeps the saver's whole run entry as today, but stores `record_version` as the disk version plus the saver's own advances. In `candidates`, `record_version` merges the same way, and `pins` keeps its list merge.
- **Plugin step context unchanged (REQ-630).** `StepContext.entry` stays a dict of the stored entry for plugins, and `StepContext.data` stays the dict a plugin writes. orch stores `data` back through the repository. Built-in step kinds get the record as the new field `StepContext.record` and write through the repository.
- **The old path is removed (REQ-631).** No module outside `state.py`, `store/runs.py` and `store/ranking.py` reads or writes the seven sections. `Kind.section`, `Kind.requests`, `pipeline.entry`, `pipeline._put`, `pipeline._view`, `candidates.entry` and `state.write_release_trigger` are gone, and no function takes an entry dict. The boundary test of REQ-592/REQ-613 gets a third section group.
- **Docs.** ADR-0135, `docs/architecture.md` (module map, state table), `docs/architecture-target.md` (C3 done), `docs/extending.md` (`StepContext.record`) and a `changed` fragment.

New:
- state: the field `record_version` of every written entry of `pipeline` and `release_pipeline`, and the key `record_version` of the `candidates` section;
- core: `PipelineRunRecord`, `ReleaseRunRecord`, `ProposalRecord`, `RankingRecord`, `RunHold`, `CloseCheck`, `InFlightChange`, `ParkedProposal`, `SlotWait`, `RunRequest`, `ReleaseTrigger`, and the states `RunState`, `ProposalState` and `RankingState`;
- ports: `RunRepository`, `RankingRepository` (`ports/units.py`); store: `StateRuns` (`store/runs.py`), `StateRanking` (`store/ranking.py`);
- plugin API: the read-only field `StepContext.record` (built-in step kinds use it; plugins may read it);
- log line: the existing `state: <key> <field> malformed (<type>); read as default` (ADR-0124), now also for run and ranking fields that today's readers drop silently.

No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field or dependency. `orch pipeline`, `orch release`, `orch candidates` and `orch status` print the same lines. No user-visible mechanism is added, so no guide page or feature registration changes (proposer rule 7).

Out of scope:
- The `follow_ups`, `approvals`, `runs` (jobs), `paused`, `wps`, `ids`, `decisions` and `outbox` sections. `follow_ups` belongs to the follow-up records of ADR-0129, `wps` to Q1 (`beads-orch-491p`).
- Checked transitions: the flow engine (F1–F3) brings them. Until then no transition that today's code makes is refused.
- The event version. Run events keep the outbox's version rule (ADR-0124 Decision 6); the merge service steps (B1–B3) switch it.
- A field-merged `pipeline` section. The whole-entry merge and its WARNING line stay; only `record_version` merges by advances.
- `trigger-release` writing `release_requested`: the step keeps writing only the trigger, as today.
- New storage backends (`beads-orch-8qeq`, `beads-orch-iefq`, `beads-orch-7y42`).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `unit-records` (new requirements, none of C1's or C2's changed):
  - Run-level records are typed (REQ-625).
  - Run-level units have explicit states (REQ-626).
  - One repository reads and writes run records, requests and triggers (REQ-627).
  - One repository reads and writes the ranking (REQ-628).
  - Run records keep today's storage (REQ-629).
  - Plugin step context stays compatible (REQ-630).
  - No module reads or writes run state by key (REQ-631).

`change-pipeline`, `release-pipeline`, `candidate-ranking` and `change-slots` keep their requirements. Their behaviour is unchanged and now goes through the records.

## Impact

- **Code:**
  - `core/units.py`: the record and value types and three state enums.
  - `ports/units.py`: `RunRepository`, `RankingRepository`.
  - `store/runs.py` and `store/ranking.py` (new), on the typed reader of `store/_fields.py`.
  - `state.py`: the `record_version` merge for `pipeline`, `release_pipeline` and `candidates`; `write_release_trigger` moves to `store/runs.py`.
  - Callers move to the repositories: `pipeline.py`, `candidates.py`, `cli.py`, `loop.py`, `kinds.py`, `gitops.py`, `slots.py`, `flow.py`, `graph.py` and `app/reactions.py`.
- **Tests:**
  - `tests/unit`: the record types and states, both stores on an in-memory state, the `record_version` merge, and the extended boundary test.
  - Fixtures that seed the seven sections in today's layout stay as they are, because that layout is the compatibility contract. Tests that call `pipeline.entry` or `candidates.entry` read the record instead and still check the same thing.
  - No new e2e test: no loop behaviour changes. The existing pipeline, release-pipeline, ranking and restart e2e tests pass.
- **Invariants:** no push, tag or branch move is added. The `release` step keeps its moves through `merge_into` and its tag rules. Hooks and plugin step kinds keep their contract. No record field becomes code or arguments: `{version}`, `{tag}` and `{change}` keep their checks in `pipeline.render` (design "Invariants").
