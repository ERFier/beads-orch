# ADR-0135: Typed, versioned run-level records behind two repositories in `store/`

Status: Accepted · Date: 2026-11-06 · Candidate `beads-orch-yb73` · Spec `openspec/changes/unit-records-runs` · Capability `unit-records` (REQ-625 to REQ-631) · Implements [ADR-0119](0119-target-architecture.md) Decision 5 for the PipelineRun, ReleaseRun, Ranking and Proposal units · Builds on [ADR-0124](0124-unit-records-tickets.md) (C1: ticket and review records, `StaleRecord`, the version merge) and [ADR-0131](0131-unit-records-changes.md) (C2: change-level records, `store/_fields.py`, the boundary test groups)

## Context

This is step C3 of the architecture rework the user approved on 2026-11-05 (ADR-0119). C1 (`beads-orch-td2a`, ADR-0124) put ticket and review state behind `store/tickets.py`. C2 (`beads-orch-xnby`, ADR-0131) did the same for changes, mini changes and bug batches in `store/changes.py`. Both added frozen records with `extra`, a version that grows by one per write, `StaleRecord`, a Protocol in `ports/units.py`, a store module, and a boundary test group. The typed field reader with its log-once set lives in `store/_fields.py`. ADR-0119 Decision 5 puts the run-level units (pipeline runs, release runs, rankings and proposals) behind a repository in `store/` too, over today's storage.

Facts on `develop`, 2026-11-06:

- **Seven untyped sections.** The run-level units live in seven dict sections of `state.json`:

  | Section | Key | Value | Written by |
  |---|---|---|---|
  | `pipeline` | `<db>` | the change pipeline entry of the repo | `pipeline._put` |
  | `release_pipeline` | `<db>` | the release pipeline entry of the repo | `pipeline._put` |
  | `pipeline_requests` | `<db>:<time>:<uuid>` | `db`, `action`, `at`, `batch` or `step` | `cli`, consumed by `pipeline._apply_requests` |
  | `release_requests` | `<db>:<time>:<uuid>` | `db`, `action`, `at`, `step` | `cli`, consumed by `pipeline._apply_requests` |
  | `release_triggers` | `<db>:<source>` | `db`, `source`, `after`, `at` | `state.write_release_trigger`, the step `trigger-release`; consumed by `pipeline._collect_triggers` |
  | `release_requested` | `<db>:<source>` | `at`: every source that ever wrote a trigger | `state.write_release_trigger` |
  | `candidates` | field names | one workspace entry: the stored ranking, the previous ranking, the pins, the open rank ticket, the shown order, the bug-step cache and the lists `asked`, `applied` and `done_seen` | `candidates`, `kinds`, `loop`, `cli` |

- **About 40 fields per pipeline entry** (`pipeline._change_defaults`), in groups:
  - schema: `v` (1; another value makes the entry ignored, with one log line);
  - the repo's queue: `seen`, `queue`, `paused`, `ticked`, `early`, `skipped_propose`, `slot_wait`, `proposed` (history, at most `PROPOSED_MAX`), `parked` (at most `PARKED_MAX`), `in_flight` (at most `IN_FLIGHT_MAX`), `unreleased` (legacy, emptied by the follow-up migration);
  - the current run: `run`, `change`, `name`, `commit`, `started`, `steps`, `index`, `state`, `since`, `message`, `ticket`, `hold`, `close_check`, `batch`, `change_ticket`, `proposal`, `plan`, `version` (the release version), `tag`, `release`, `nothing_released`, `installed`, `restart`, `data` (per step);
  - release only: `pending`, `by`, `last`.
- **Wide raw access.** The C2 boundary checker, run over these seven sections, finds 76 literal accesses in 10 modules: `candidates.py` 25, `pipeline.py` 16, `cli.py` 14, `loop.py` 8, `kinds.py` 5, `gitops.py` 2, `slots.py` 2, `state.py` 2, `flow.py` 1 and `graph.py` 1. `pipeline.py` and `cli.py` add 7 more through `Kind.section` and `Kind.requests`, which the checker cannot see. `pipeline.entry`, `candidates.entry` and `state.write_release_trigger` have 44 call sites in 6 modules; the first two return normalised dicts, and `pipeline.py` alone indexes an entry dict (`e["..."]`) 222 times. Five places in `pipeline.py` build a state view with an unsaved entry (`_view` and the `fresh` copies) so that a reader sees the entry. Tests touch the sections in 60 files.
- **No record version, and the name `version` is taken.** No entry has a record version. In a pipeline entry the name `version` already holds the release version (`{version}` in step commands), so the C1/C2 field name cannot be used there. A save that finds a pipeline entry changed on disk keeps the saver's whole entry (with the line `state: WARNING pipeline['<db>'] changed on disk ...`), so its contents may step back.
- **States exist but are read loosely.** A run already stores its `state` (`running`, `waiting`, `held`, `done`). A proposal's state is spread over three places: the run's `proposal`, the `parked` list and the `proposed` history. A ranking's state follows from `open` and `at`.
- **Reading and writing today.** `pipeline.entry` reads a normalised copy and never raises (REQ-160); a malformed `state`, `steps` or `index` turns the run into `held` with the reason `state entry malformed: <field>`. `_put` stores the normalised dict whole, so a write drops unknown fields. The `candidates` section is merged per key by `save_state` (`_DICT_SECTIONS`), with a list merge for `pins`; the `pipeline` sections are merged per repo entry, whole.

**No saving is claimed.** The change adds no process start, no `bd` call and no git call. Each written entry gains one short field; the Workflow follow-up of the change measures how much `state.json` grows.

## Decision

### Decision 1: One run record per repo and kind, the proposal as a sub-record

`core/units.py` gets a frozen base `_PipelineRecord` with every field of the change pipeline entry, typed. `PipelineRunRecord` (kind `pipeline-run`) uses it as is. `ReleaseRunRecord` (kind `release-run`) adds `pending`, `by` and `last`. Each record has:

- `db` and `kind`;
- `version: int` (the record version, stored as `record_version`) and `schema: int` (stored as `v`);
- `release_version: str | None` for the stored field `version`;
- `extra` (a read-only mapping of every unknown stored field).

The record's `ref` is `<kind>:<db>:<run>`, the reference the run events use today. Before the first run of a repo, `run` is `None`, so `ref` and `to_unit()` give `None`. The repository addresses a record by `(kind, db)`. Each record has `evolve(**fields)` (the next version; an unknown field raises `TypeError`) and `to_unit() -> UnitRecord | None`.

The nested parts become frozen values: `RunHold`, `CloseCheck`, `SlotWait`, `InFlightChange` and `ParkedProposal`. `data` stays a read-only mapping of step names to JSON objects, because plugins own its contents.

`ProposalRecord` (kind `proposal`, key the change name) holds `change`, `ticket`, `folder`, `candidates`, `change_ticket` and, for history entries, `batch` and `at`. It appears in three places: the run's `proposal`, each `ParkedProposal`, and the `proposed` history. It has no version of its own: it is written with its run.

`RankingRecord` (kind `ranking`) holds the fields of the `candidates` entry: the stored ranking and its time `at`, the previous ranking, `pins`, the open rank ticket `open`, the shown order, the bug-step cache, `asked`, `applied`, `done_seen`, `db`, `where`, `bug_where`, `version` (stored as `record_version`), `schema` (stored as `v`) and `extra`.

`RunRequest` (`key`, `db`, `action`, `at`, `batch`, `step`) and `ReleaseTrigger` (`key`, `db`, `source`, `after`, `at`) are frozen values without a version.

Rejected:
- A record per run id. The section is keyed by repo and holds the repo's queue beside the current run. A record per run would need a new section, which an older orch would not read.
- Splitting the entry into a repo record and a run record. Both live in one stored entry, and every write writes both.

### Decision 2: Explicit states

`core/units.py` gets three `StrEnum`s:

- `RunState`: `running`, `waiting`, `held`, `done`, read from the stored `state` with today's rules. A malformed `state`, `steps` or `index` reads as `held` with the reason `state entry malformed: <field>`, as `pipeline._entry` does today.
- `ProposalState`: `open` for the run's `proposal`, `parked` for a `ParkedProposal`, `proposed` for a history entry. The run record's `proposals()` yields each one with its state.
- `RankingState`: `ranking` while `open` is set, else `ranked` while a ranking is stored (`at`), else `empty`.

The transitions are named methods. Each returns the next version and sets exactly the fields today's code sets at that point:

- run records: `begun(...)` (today `_begin`), `step_done`, `waiting(message)`, `held(hold)`, `hold_cleared`, `finished`, `paused`, `resumed`, `skipped`, `proposed(proposal)`, `proposal_noted` (today `_note_proposed`), `parked(...)`, `resumed_parked(ticket)`, `in_flight_added`, `in_flight_pruned`, `slot_waiting`, `slot_cleared`, `restart_requested`, `restart_cleared`, and for a release run `triggers_collected(sources, at)`;
- the ranking: `stored(...)` (today `candidates.store`), `rank_opened`, `rank_closed`, `pins_set`, `pins_dropped`, `applied_noted`, `asked_noted`, `done_seen_noted`, `shown_set` and `bug_step_kept`.

A transition does not check the state it starts from (as in ADR-0131 Decision 3); checked transitions come with the flow engine (F1–F3).

Rejected: deriving the run state at each call site, as for the change records of C2. The run state is stored today, and reading it once in the store is the parity choice.

### Decision 3: Two repositories

```python
# ports/units.py
class RunRepository(Protocol):
    def run(
        self, kind: RunKind, db: str
    ) -> PipelineRunRecord | ReleaseRunRecord: ...  # never raises
    def put(self, record: RunRecord) -> RunRecord: ...  # raises StaleRecord
    def requests(self, kind: RunKind, db: str) -> Iterator[RunRequest]: ...  # key order
    def add_request(self, kind: RunKind, request: RunRequest) -> str: ...  # returns the new key
    def drop_request(self, kind: RunKind, key: str) -> None: ...
    def triggers(self, db: str) -> Iterator[ReleaseTrigger]: ...  # key order
    def add_trigger(
        self, trigger: ReleaseTrigger, once: bool = True
    ) -> bool: ...  # False when refused
    def drop_trigger(self, key: str) -> None: ...


class RankingRepository(Protocol):
    def ranking(self) -> RankingRecord: ...  # never raises
    def put(self, record: RankingRecord) -> RankingRecord: ...  # raises StaleRecord
```

`RunKind` is the pair `pipeline` / `release` that today's `pipeline.Kind` names; `RunRecord = PipelineRunRecord | ReleaseRunRecord`.

`StateRuns(s)` in `store/runs.py` (new) implements `RunRepository`:

- `run(kind, db)` returns the record and never raises. A missing, non-dict or ignored entry gives the default record at version 1, which is what `pipeline.entry` gives today.
- `put(record)` writes the whole entry and returns it. For an absent entry the record must be at version 1, otherwise at the held version plus one. Any other version raises `StaleRecord` and changes nothing.
- `requests` yields `RunRequest` values in key order; `add_request` stores one under a new key `<db>:<time>:<uuid>`; `drop_request` removes one.
- `triggers` yields `ReleaseTrigger` values in key order. `add_trigger(trigger, once=True)` writes `<db>:<source>`; with `once` it also writes `release_requested` and refuses a source it has seen, which is `state.write_release_trigger` today. `trigger-release` calls it with `once=False`, as today. `drop_trigger(key)` removes one.

`StateRanking(s)` in `store/ranking.py` (new) implements `RankingRepository`:

- `ranking()` returns the record and never raises. It applies the rules of `candidates.entry` today: an entry whose `v` is not 1 reads as empty, with one log line, and a repo outside the configured databases is dropped from `db`, `where` and `bug_where`.
- `put(record)` writes only the changed keys, with the same version rule.

Neither store keeps a cache: both are thin views over the pass's state dict, like `StateChanges`. `runs(s)` and `ranking(s)` build them. Module-level imports are only `core`, `ports`, `config` and `util`, the same set as `store/changes.py`.

The readers that today need a state view with an unsaved entry (`next_batch`, `next_choice`, `expedited_batch`, `slots.count` and `slots.units`) take the run record as an argument instead. `_view` and the `fresh` copies are removed.

Rejected:
- One repository for the seven sections. The ranking is one workspace entry merged per field, and the runs are per-repo entries merged whole. One Protocol would mix the two merge rules.
- Versioned requests and triggers. Each one is written once and then dropped, and a version would add a field to every entry for no check. C1's `PendingReview` follows the same rule.

### Decision 4: `record_version`, and `v` stays the schema

A pipeline entry already uses `version` for the release version, and `{version}` reaches step commands. The record version is therefore stored as `record_version` in the run entries and as the key `record_version` of the `candidates` section. The existing `v` is the schema field: a written entry keeps `"v": 1`, and no `schema` field is added. An entry without `record_version` reads as version 1.

`state.save_state` gets two narrow rules. Both reuse `_merge_version`:

- In `pipeline` and `release_pipeline`, when the saver's whole entry wins over a changed disk entry, the stored `record_version` is the disk version plus the saver's own advances. The rest of the entry stays the saver's, with today's WARNING line.
- In `candidates`, the key `record_version` merges by advances when both sides changed it. Every other key keeps today's merge, and `pins` keeps its list merge.

Rejected:
- The name `version` with the release version renamed in storage. `{version}` and `orch pipeline` read the stored field, and an older orch would lose the release version of a running release.
- A field-merged `pipeline` section. It would change which writes survive a race, so it is not a parity step.

### Decision 5: Unknown fields are kept, malformed fields are logged

Both stores use `store/_fields.py`. A field of the wrong type is read as its default and logged once per key and field per process as `state: <key> <field> malformed (<type>); read as default`, where `<key>` is `<section>:<db>` for a run entry (`pipeline:<db>`, `release_pipeline:<db>`) and `candidates` for the ranking. Today's readers drop such a value silently. The rules that keep a run safe stay as they are:

- `paused`, `installed`, `early`, `skipped_propose` and `nothing_released` are true only when they are `true`;
- an id field that fails the id check reads as `None`;
- `message` is cleaned and cut at `MESSAGE_MAX`;
- the length caps of `proposed`, `parked`, `in_flight`, `unreleased` and `asked` stay.

Fields orch does not know go to `extra` and are written back unchanged. Today's `_put` drops them. Keeping them is the C1/C2 rule, and it lets a newer orch's fields survive an older orch's pass.

Rejected: keeping today's drop of unknown fields. Each store would then follow a different rule, and a downgrade would lose data.

### Decision 6: The plugin step contract is kept

`StepContext` is a documented plugin API (`docs/extending.md`). Its fields stay:

- `entry` becomes a fresh dict of the record's stored form, built for each step. The docs already say a plugin must not write it. A write to it is no longer stored.
- `data` stays the dict of this step. After the step, orch stores it into `data[step]` of the next record through `put`, so a plugin's write is kept as today.

A new read-only field, `record`, gives the run record. Built-in step kinds read `ctx.record` and return or `put` the next record; they no longer change `ctx.entry`. While the callers move (tasks 3.1 and 3.2), the step runner converts a built-in step's changed `entry` back into a record. Task 3.2 removes that bridge, and the boundary test of task 4.1 checks that it is gone.

Rejected: a read-only mapping as `entry`. A plugin that writes it despite the docs would then raise inside the step. A copy keeps it running.

### Decision 7: Removing the old path

No module other than `state.py`, `store/runs.py` and `store/ranking.py` reads or writes the seven sections by key, and no function takes an entry dict. `tests/unit/test_ticket_store_boundary.py` gets a third group (`RUNS_GROUP`) with these sections and these exemptions. Because the checker is syntactic:

- `Kind.section` and `Kind.requests` are removed, so no section name is reached through an attribute;
- the section names exist only as literals in the three exempt modules;
- the test also fails when a module outside them defines or calls `entry`, `_put` or `_view` of `pipeline`, `candidates.entry`, or `write_release_trigger`.

These are not state accesses and stay allowed:

- `"pipeline"` as a job kind, schedule hold, journal type, flowdef name or CLI command;
- `"candidates"` as a config table, a ranker result field or a batch field (`b["candidates"]`);
- `ctx.entry` in a plugin.

The follow-up migration in `pipeline.follow_ups` rewrites the raw document (`_rewrite_state`) and empties `unreleased`. It moves into `store/runs.py` as `migrate_unreleased(doc)`, with its log lines unchanged.

Test fixtures that seed the sections in today's layout stay as they are. That layout is the compatibility contract (REQ-629).

Rejected: rewriting every fixture through the repositories. It would hide whether the stored layout is still read, and it would touch 60 files for no added check.

## Requirements

| Id | Requirement | Capability |
|----|-------------|------------|
| REQ-625 | Run-level records are typed | unit-records |
| REQ-626 | Run-level units have explicit states | unit-records |
| REQ-627 | One repository reads and writes run records, requests and triggers | unit-records |
| REQ-628 | One repository reads and writes the ranking | unit-records |
| REQ-629 | Run records keep today's storage | unit-records |
| REQ-630 | Plugin step context stays compatible | unit-records |
| REQ-631 | No module reads or writes run state by key | unit-records |

## Invariants

- **No push; branch moves only through `merge_into`:** untouched. The `release` step keeps its release commit, its moves of the release branch and the merge-back through `adapters.git.GitVcs.merge_into`, and its new annotated tag `v<version>`. It reads `release_version` and `tag` from the record, and `pipeline.render` keeps its checks of `{version}`, `{tag}` and `{change}`.
- **A plugin hook never stops the loop:** untouched. Plugin step kinds keep their contract (Decision 6), and a failing step still becomes an `Outcome` as today. `StaleRecord` is a programming error raised in tests, never caught to hide a write.
- **Agent output is untrusted:** no record field becomes code or arguments. Proposal and ranking fields still pass the id and name checks of today (`_id_or_none`, `check_change_name`, `NAME_RE`) before they are stored or shown. Requests still come only from `orch pipeline` and `orch release`.
- **Compatibility:** `orch.toml`, the result file, the Beads orch record, the CLI output and the plugin API are unchanged, except that `StepContext` gains `record`. The seven sections keep their keys and fields and gain `record_version`. An older orch keeps it as an unknown field in `candidates`, and its own whole-entry write of a pipeline entry drops it, which reads as version 1 again.
- **No runtime dependency** (ADR-0004): `core`, `ports` and `store` use the standard library only.

## Rejected alternatives

Each decision lists its own. In short: a record per run id, separate repo and run records, per-call-site state derivation, one repository for all seven sections, versioned requests and triggers, the field name `version` with the release version renamed, a field-merged `pipeline` section, dropping unknown fields, a read-only `entry` mapping, and rewriting every fixture through the repositories.

## Consequences and risks

- **The callers in `pipeline.py` are wide** (3,900 lines and 222 entry indexes). Task 3.1 moves the run core and keeps built-in steps on a bridge; task 3.2 moves the step kinds and removes the bridge. Each task keeps the existing tests of its modules passing.
- **An older orch's pass drops `record_version` of a pipeline entry.** That entry reads as version 1 again and the next write stores 2. No check depends on the absolute number before the event version switches (B1–B3).
- **Logging malformed fields adds lines** where today's readers were silent: once per key and field per process, as in C1 and C2.
- **A plugin that wrote `ctx.entry` against the docs loses that write.** `docs/extending.md` already says "read it, do not write it"; the changelog fragment says so.
- **`state.json` grows** by one short field per written entry. The Workflow follow-up measures it.
- **Import cycles:** `store/runs.py` and `store/ranking.py` import only `core`, `ports`, `config` and `util` at module level. They import the id and name checks they need (`flow.check_change_name`, `candidates.NAME_RE`, `candidates.id_ok`, `candidates.KEY_RE`, the id pattern of `slots`) inside the reading function, which the layer table allows for `store` and which keeps the checks in one place.
- **Two version notions for a while.** Run events keep the outbox's version rule (ADR-0124 Decision 6); the merge service steps (B1–B3) switch it.
- **Security:** no new risk. The records hold only data orch already stores, the placeholder checks of `pipeline.render` stay, and the `release` step keeps its moves. The security index lines for REQ-625 to REQ-631 are owned by the security-architect ticket of this change.

## Implementation guidance

Order (one ticket each, from `openspec/changes/unit-records-runs/tasks.md`):

1. Record and value types and the three state enums in `core/units.py` (Decisions 1, 2); tests in `tests/unit/test_core_vocabulary.py`, comparing each transition with today's `_begin`, `_note_proposed`, `_park_for_expedited`, `_resume_parked` and `candidates.store` on the same input.
2. `ports/units.py` (`RunRepository`, `RankingRepository`), `store/runs.py` (with `migrate_unreleased`), `store/ranking.py`, and the `record_version` merge in `state.save_state` (Decisions 3, 4, 5); tests in new `tests/unit/test_run_store.py` and `tests/unit/test_ranking_store.py` and in `tests/unit/test_state.py`, plus a parametrized parity check against the fixtures of `test_pipeline_state.py`, `test_release_pipeline_state.py` and `test_candidates_state.py`.
3. Move the callers, in order:
   1. the run core of `pipeline.py` and the callers of `pipeline.entry` in `cli.py`, `loop.py`, `kinds.py`, `app/reactions.py`, `slots.py`, `gitops.py`, `flow.py` and `graph.py`, with the step-runner bridge of Decision 6;
   2. the built-in step kinds and proposals of `pipeline.py`, removing the bridge;
   3. the ranking in `candidates.py`, `kinds.py`, `loop.py`, `cli.py` and `pipeline.py`.

   Output and log lines stay byte for byte the same; the existing pipeline, release-pipeline, ranking and restart e2e tests pass unchanged.
4. Extend `tests/unit/test_ticket_store_boundary.py` with `RUNS_GROUP` and the old-reader check (Decision 7).
5. Docs: `docs/architecture.md` (module map, state table), `docs/architecture-target.md` (C3 done), `docs/extending.md` (`StepContext.record`), fragment `changelog.d/+beads-orch-yb73.changed.md`.

Error paths: a stale `put` raises `StaleRecord` and changes nothing; a missing, non-dict or other-schema entry reads as the default record (version 1) and never raises; a malformed field reads as its default and logs once per key and field per process; a malformed `state`, `steps` or `index` holds the run with `state entry malformed: <field>`; `add_trigger(..., once=True)` for a seen source writes nothing and returns `False`; an unknown `evolve` field raises `TypeError`.

## Migration

No `orch.toml` change and no action for workspaces. The first write of each entry adds `record_version`. Rollback: an older orch reads the entries as today. It keeps `record_version` in `candidates` as an unknown key, and it drops it from a pipeline entry it writes.

Out of scope: the `follow_ups` (ADR-0129), `approvals`, `runs` (jobs), `paused`, `wps` (Q1, `beads-orch-491p`), `ids`, `decisions` and `outbox` sections; checked transitions (F1–F3); the event version (B1–B3); a field-merged `pipeline` section; `trigger-release` writing `release_requested`; new storage backends (`beads-orch-8qeq`, `beads-orch-iefq`, `beads-orch-7y42`).
