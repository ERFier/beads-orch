# Design

## Context

ADR-0119 Decision 5 puts the unit records behind repositories in `store/`, over today's storage. C1 (ADR-0124) did it for tickets and reviews, C2 (ADR-0131) for changes, mini changes and bug batches. Both added frozen records with `extra`, a version that grows by one per write, `StaleRecord`, a Protocol in `ports/units.py`, a store module, and a boundary test group. The typed field reader with its log-once set lives in `store/_fields.py`.

C3 covers seven sections of `state.json`:

| Section | Key | Value | Written by |
|---|---|---|---|
| `pipeline` | `<db>` | the change pipeline entry of the repo | `pipeline._put` |
| `release_pipeline` | `<db>` | the release pipeline entry of the repo | `pipeline._put` |
| `pipeline_requests` | `<db>:<time>:<uuid>` | `db`, `action`, `at`, `batch` or `step` | `cli`, consumed by `pipeline._apply_requests` |
| `release_requests` | `<db>:<time>:<uuid>` | `db`, `action`, `at`, `step` | `cli`, consumed by `pipeline._apply_requests` |
| `release_triggers` | `<db>:<source>` | `db`, `source`, `after`, `at` | `state.write_release_trigger`, the step `trigger-release`; consumed by `pipeline._collect_triggers` |
| `release_requested` | `<db>:<source>` | `at` | `state.write_release_trigger` |
| `candidates` | field names | one workspace entry: the ranking and its bookkeeping | `candidates`, `kinds`, `loop`, `cli` |

A pipeline entry (`pipeline._change_defaults`) has these field groups:
- schema: `v` (1; another value makes the entry ignored, with one log line);
- the repo's queue: `seen`, `queue`, `paused`, `ticked`, `early`, `skipped_propose`, `slot_wait`, `proposed` (history, at most `PROPOSED_MAX`), `parked` (at most `PARKED_MAX`), `in_flight` (at most `IN_FLIGHT_MAX`), `unreleased` (legacy, emptied by the follow-up migration);
- the current run: `run`, `change`, `name`, `commit`, `started`, `steps`, `index`, `state`, `since`, `message`, `ticket`, `hold`, `close_check`, `batch`, `change_ticket`, `proposal`, `plan`, `version` (the release version), `tag`, `release`, `nothing_released`, `installed`, `restart`, `data` (per step);
- release only: `pending`, `by`, `last`.

`pipeline.entry` reads a normalised copy and never raises (REQ-160). A malformed `state`, `steps` or `index` turns the run into `held` with the reason `state entry malformed: <field>`. `_put` stores the normalised dict whole, so a write drops unknown fields. The `candidates` section is one entry whose fields are merged per key by `save_state` (`_DICT_SECTIONS`), with a list merge for `pins`. The `pipeline` sections are merged per repo entry: when disk and saver both changed an entry, the saver's entry wins whole and the line `state: WARNING pipeline['<db>'] changed on disk ...` is logged.

## Goals / Non-Goals

**Goals:**
- typed, versioned records for PipelineRun, ReleaseRun and Ranking, with Proposal as a typed sub-record;
- typed values for requests and triggers;
- explicit unit states;
- one repository per record family that every caller uses;
- removal of every raw access to the seven sections outside the store;
- the plugin step contract unchanged.

All of this with feature parity and compatible storage.

**Non-Goals:**
- the `follow_ups` records and the other sections listed in the proposal;
- checked transitions (F1–F3);
- the event version;
- a field-merged `pipeline` section;
- new storage backends.

## Decisions

### Decision 1: One run record per repo and kind, the proposal as a sub-record

`core/units.py` gets a frozen base `_PipelineRecord` with every field of the change pipeline entry, typed. `PipelineRunRecord` (kind `pipeline-run`) uses it as is. `ReleaseRunRecord` (kind `release-run`) adds `pending`, `by` and `last`. Each record has:
- `db` and `kind`;
- `version` (the record version) and `schema` (stored as `v`);
- `release_version` for the stored field `version`;
- `extra` for unknown fields.

The record's `ref` is `<kind>:<db>:<run>`, the reference the run events use today. Before the first run of a repo, `run` is `None`, so `ref` and `to_unit()` give `None`. The repository addresses a record by `(kind, db)`.

The nested parts become values: `RunHold`, `CloseCheck`, `SlotWait`, `InFlightChange`, `ParkedProposal`. `data` stays a mapping of step names to JSON objects, because plugins own its contents.

`ProposalRecord` (kind `proposal`, key the change name) holds `change`, `ticket`, `folder`, `candidates`, `change_ticket` and, for history entries, `batch` and `at`. It appears in three places: the run's `proposal`, each `ParkedProposal`, and the `proposed` history. It has no version of its own: it is written with its run.

Rejected: a record per run id. The section is keyed by repo and holds the repo's queue beside the current run. A record per run would need a new section, which an older orch would not read.

Also rejected: splitting the entry into a repo record and a run record. Both live in one stored entry, and every write writes both.

### Decision 2: Explicit states

- `RunState`: `running`, `waiting`, `held`, `done`, read from the stored `state` with today's rules. A malformed `state`, `steps` or `index` reads as `held` with the reason `state entry malformed: <field>`, as `pipeline._entry` does today.
- `ProposalState`: `open` for the run's `proposal`, `parked` for a `ParkedProposal`, `proposed` for a history entry. The record's `proposals()` yields each one with its state.
- `RankingState`: `ranking` while `open` is set, else `ranked` while a ranking is stored (`at`), else `empty`.

The transitions are named methods. Each returns the next version and sets the fields today's code sets at that point: `begun(...)` (today `_begin`), `step_done`, `waiting(message)`, `held(hold)`, `hold_cleared`, `finished`, `paused`, `resumed`, `skipped`, `proposed(proposal)`, `proposal_noted` (today `_note_proposed`), `parked(...)`, `resumed_parked(ticket)`, `in_flight_added`, `in_flight_pruned`, `slot_waiting`, `slot_cleared`, `restart_requested`, `restart_cleared`, `triggers_collected(sources, at)` for a release run, and for the ranking `stored(...)` (today `candidates.store`), `rank_opened`, `rank_closed`, `pins_set`, `pins_dropped`, `applied_noted`, `asked_noted`, `done_seen_noted`, `shown_set` and `bug_step_kept`. A transition does not check the state it starts from (as in ADR-0131 Decision 3).

Rejected: deriving the run state at each call site, as for the change records of C2. The run state is stored today, and reading it once in the store is the parity choice.

### Decision 3: Two repositories

`ports/units.py` gets two Protocols.

`RunRepository`, implemented by `StateRuns(s)` in `store/runs.py`:
- `run(kind, db)` returns the record and never raises. A missing, non-dict or ignored entry gives the default record at version 1, which is what `pipeline.entry` gives today.
- `put(record)` writes the whole entry and returns it. For an absent entry the record must be at version 1, otherwise at the held version plus one. Any other version raises `StaleRecord`.
- `requests(kind, db)` yields `RunRequest` values in key order. `add_request(kind, request)` stores one under a new key. `drop_request(kind, key)` removes one.
- `triggers(db)` yields `ReleaseTrigger` values in key order. `add_trigger(trigger, once=True)` writes `<db>:<source>`. With `once` it also writes `release_requested` and refuses a source it has seen, which is `state.write_release_trigger` today. `trigger-release` calls it with `once=False`, as today. `drop_trigger(key)` removes one.

`RankingRepository`, implemented by `StateRanking(s)` in `store/ranking.py`:
- `ranking()` returns the record and never raises. It applies the rules of `candidates.entry` today: an entry whose `v` is not 1 reads as empty, with one log line, and a repo outside the configured databases is dropped from `db`, `where` and `bug_where`.
- `put(record)` writes the changed fields with the same version rule.

Neither store keeps a cache: both are thin views over the pass's state dict, like `StateChanges`. Module-level imports are only `core`, `ports`, `config` and `util`, the same set as `store/changes.py`.

`runs(s)` and `ranking(s)` build the stores. The readers that today need a state view with an unsaved entry (`next_batch`, `next_choice`, `expedited_batch`, `slots.count` and `slots.units`) take the run record as an argument instead. `_view` and the `fresh` copies are removed.

Rejected: one repository for the seven sections. The ranking is one workspace entry merged per field, and the runs are per-repo entries merged whole. One Protocol would mix the two merge rules.

Also rejected: versioned requests and triggers. Each one is written once and then dropped, and a version would add a field to every entry for no check. C1's `PendingReview` follows the same rule.

### Decision 4: `record_version`, and `v` stays the schema

A pipeline entry already uses `version` for the release version, and `{version}` reaches step commands. The record version is therefore stored as `record_version` in the run entries and as the key `record_version` of the `candidates` section. The existing `v` is the schema field: a written entry keeps `"v": 1`, and no `schema` field is added. An entry without `record_version` reads as version 1.

`state.save_state` gets two narrow rules. Both reuse `_merge_version`:
- In `pipeline` and `release_pipeline`, when the saver's whole entry wins over a changed disk entry, the stored `record_version` is the disk version plus the saver's own advances. The rest of the entry stays the saver's, with today's WARNING line.
- In `candidates`, the key `record_version` merges by advances when both sides changed it. Every other key keeps today's merge, and `pins` keeps its list merge.

Rejected: the name `version` with the release version renamed in storage. `{version}` and `orch pipeline` read the stored field, and an older orch would lose the release version of a running release.

Also rejected: a field-merged `pipeline` section. It would change which writes survive a race, so it is not a parity step.

### Decision 5: Unknown fields are kept, malformed fields are logged

Both stores use `store/_fields.py`. A field of the wrong type is read as its default and logged once as `state: <key> <field> malformed (<type>); read as default`, where `<key>` is `<section>:<db>` for a run entry (`pipeline:db`, `release_pipeline:db`) and `candidates` for the ranking. Today's readers drop such a value silently. The rules that keep a run safe stay as they are:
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

A new field, `record`, gives the run record. Built-in step kinds read `ctx.record` and return or `put` the next record. They no longer change `ctx.entry`. While the callers move (tasks 3.1 and 3.2), the step runner converts a built-in step's changed `entry` back into a record. Task 3.2 removes that bridge, and the boundary test of task 4.1 checks that it is gone.

Rejected: a read-only mapping as `entry`. A plugin that writes it despite the docs would then raise inside the step. A copy keeps it running.

### Decision 7: Removing the old path

No module other than `state.py`, `store/runs.py` and `store/ranking.py` reads or writes the seven sections by key. `tests/unit/test_ticket_store_boundary.py` gets a third group (`RUNS_GROUP`) with these sections and these exemptions. Because the checker is syntactic:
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

## Invariants

- **No push; branch moves only through `merge_into`:** untouched. The `release` step keeps its release commit, its moves of the release branch and the merge-back through `adapters.git.GitVcs.merge_into`, and its new annotated tag `v<version>`. It reads `release_version` and `tag` from the record, and `pipeline.render` keeps its checks of `{version}`, `{tag}` and `{change}`.
- **A plugin hook never stops the loop:** untouched. Plugin step kinds keep their contract (Decision 6), and a failing step still becomes an `Outcome` as today. `StaleRecord` is a programming error raised in tests, never caught to hide a write.
- **Agent output is untrusted:** no record field becomes code or arguments. Proposal and ranking fields still pass the id and name checks of today (`_id_or_none`, `check_change_name`, `NAME_RE`) before they are stored or shown. Requests still come only from `orch pipeline` and `orch release`.
- **Compatibility:** `orch.toml`, the result file, the Beads orch record, the CLI output and the plugin API are unchanged, except that `StepContext` gains `record`. The seven sections keep their keys and fields and gain `record_version`. An older orch keeps it as an unknown field in `candidates`, and its own whole-entry write of a pipeline entry drops it, which reads as version 1 again.

## Risks / Trade-offs

- [The callers in `pipeline.py` are wide: 3,900 lines and 222 entry indexes] → task 3.1 moves the run core and keeps built-in steps on a bridge; task 3.2 moves the step kinds and removes the bridge. Each task keeps the existing tests of its modules passing.
- [An older orch's pass drops `record_version` of a pipeline entry] → that entry reads as version 1 again and the next write stores 2. No check depends on the absolute number before the event version switches (B1–B3).
- [Logging malformed fields adds lines where today's readers were silent] → once per key and field per process, as in C1 and C2.
- [A plugin that wrote `ctx.entry` against the docs loses that write] → `docs/extending.md` already says "read it, do not write it". The changelog fragment says so.
- [`state.json` grows] → one short field per written entry. The Workflow follow-up measures it.
- [Import cycles] → `store/runs.py` and `store/ranking.py` import only `core`, `ports`, `config` and `util` at module level. They import the id and name checks they need (`flow.check_change_name`, `candidates.NAME_RE`, `candidates.id_ok`, `candidates.KEY_RE`, the id pattern of `slots`) inside the reading function, which the layer table allows for `store` and which keeps the checks in one place.

## Migration Plan

No `orch.toml` change and no action for workspaces. The first write of each entry adds `record_version`. Rollback: an older orch reads the entries as today. It keeps `record_version` in `candidates` as an unknown key, and it drops it from a pipeline entry it writes.
