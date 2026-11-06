## ADDED Requirements

### Requirement: Run-level records are typed
REQ-625: orch SHALL read each entry of `pipeline` and `release_pipeline` as a frozen `PipelineRunRecord` or `ReleaseRunRecord`, the `candidates` entry as a `RankingRecord`, proposals as `ProposalRecord`, and requests and triggers as `RunRequest` and `ReleaseTrigger` values, with typed fields and every other stored field in `extra`. A field of the wrong type SHALL be read as its default and logged once; an entry whose `v` is not 1 SHALL be ignored as today.

#### Scenario: Kinds from sections
- **WHEN** the state holds `pipeline["db"]`, `release_pipeline["db"]`, a `candidates` entry, a `pipeline_requests` entry and a `release_triggers` entry
- **THEN** they read as a `PipelineRunRecord`, a `ReleaseRunRecord`, a `RankingRecord`, a `RunRequest` and a `ReleaseTrigger`, and setting a field on any of them raises

#### Scenario: Unknown field kept
- **WHEN** the entry `pipeline["db"]` has a field `future` that orch does not know and the record is written back
- **THEN** the written entry still has `future` with the same value

#### Scenario: Malformed field
- **WHEN** the entry `pipeline["db"]` has `"paused": "yes"`
- **THEN** the record is not paused, the log has `state: pipeline:db paused malformed (str); read as default` once, and the pass goes on

#### Scenario: Entry of another schema ignored
- **WHEN** the entry `pipeline["db"]` has `"v": 2`
- **THEN** the record is the default record, and the log has `pipeline: entry of db of version 2 ignored` once, as today

### Requirement: Run-level units have explicit states
REQ-626: A run record SHALL give its `RunState` (`running`, `waiting`, `held`, `done`) from the stored `state`, and a malformed `state`, `steps` or `index` SHALL read as `held` with the reason `state entry malformed: <field>`. A proposal SHALL be `open`, `parked` or `proposed`, and a ranking `empty`, `ranking` or `ranked`. Named transitions SHALL set the same stored fields as today's code and refuse none.

#### Scenario: Malformed steps hold the run
- **WHEN** the entry `pipeline["db"]` has `"state": "running"` and `"steps": "propose"`
- **THEN** the record's state is `held` and its hold reason is `state entry malformed: steps`

#### Scenario: Proposal states
- **WHEN** a run has a current proposal for change `a`, a parked proposal for `b` and a history entry for `c`
- **THEN** the run's proposals are `a` `open`, `b` `parked` and `c` `proposed`

#### Scenario: Ranking states
- **WHEN** the `candidates` entry has a stored ranking and an open rank ticket
- **THEN** the ranking's state is `ranking`, and after the rank ticket closes it is `ranked`

### Requirement: One repository reads and writes run records, requests and triggers
REQ-627: orch SHALL read and write pipeline and release run records, requests and release triggers only through the run repository over the pass's state. `run` SHALL never raise and SHALL give the default record for a missing entry; `put` SHALL store a record version one more than the held record, or 1 for a new entry, and refuse any other with `StaleRecord`. A trigger written with `once` SHALL be written at most once per source.

#### Scenario: Write advances the version
- **WHEN** a pipeline run record at version 3 moves to its next step and is written
- **THEN** the stored entry has the new `index` and `"record_version": 4`

#### Scenario: Stale write refused
- **WHEN** two writes are both based on the run record at version 3
- **THEN** the first stores version 4 and the second raises `StaleRecord` and changes nothing

#### Scenario: Request consumed
- **WHEN** `orch pipeline pause` wrote a request for `db` and the next pass applies it
- **THEN** the run record is paused, the request is gone, and the log has the same `request pause applied` line as today

#### Scenario: Trigger at most once
- **WHEN** the release trigger of source `db:x` was written with `once` and taken into a release run, and the same source asks again
- **THEN** no new trigger is written

### Requirement: One repository reads and writes the ranking
REQ-628: orch SHALL read and write the `candidates` entry only through the ranking repository. `ranking` SHALL never raise, SHALL drop a repo outside the configured databases from `db`, `where` and `bug_where` as today, and `put` SHALL write only the changed keys with the version rule of REQ-627.

#### Scenario: Ranking stored
- **WHEN** a valid ranking of rank ticket `t` is stored through the repository over a stored ranking
- **THEN** the `candidates` entry has the new batches, `previous` holds the old batches, `record_version` grew by one, and the log lines match today's

#### Scenario: Pins merged
- **WHEN** one copy pins candidate `x` and another copy stores a new ranking, and both save
- **THEN** `state.json` has the new ranking, the pin of `x` and `record_version` two more than before

### Requirement: Run records keep today's storage
REQ-629: The stores SHALL keep the keys and fields of `pipeline`, `release_pipeline`, `pipeline_requests`, `release_requests`, `release_triggers`, `release_requested` and `candidates`, keep `v` as the schema and the release version in `version`, and add only `record_version`. An entry without it SHALL read as version 1. A save that keeps the saver's whole run entry SHALL store `record_version` as the disk version plus the saver's own advances.

#### Scenario: State of an older orch
- **WHEN** orch starts on a `state.json` written by the previous release, with a held change run, a release run with pending triggers, a request and a stored ranking
- **THEN** every record reads with its stored fields at version 1, and the first save changes no field except those the pass wrote and `record_version`

#### Scenario: Release version kept
- **WHEN** a release run with `"version": "1.4.0"` and `"tag": "v1.4.0"` is written
- **THEN** the stored entry keeps `"version": "1.4.0"`, and `{version}` in a step command still renders as `1.4.0`

#### Scenario: Whole-entry merge counts both writes
- **WHEN** two copies loaded at `record_version` 3 each write `pipeline["db"]` once, and both save
- **THEN** the saver's entry wins as today, the WARNING line is logged, and `record_version` is 5

### Requirement: Plugin step context stays compatible
REQ-630: A plugin step kind SHALL get `StepContext` with the fields of today; `entry` SHALL be a dict of the run's stored entry, and orch SHALL store what the step wrote into `data` through the run repository. `StepContext.record` SHALL give the run record.

#### Scenario: Plugin data kept
- **WHEN** a plugin step kind writes `ctx.data["n"] = 1` and returns done
- **THEN** the stored entry has `data["<step>"]["n"] == 1` and its `record_version` grew

#### Scenario: Plugin reads the entry
- **WHEN** a plugin step kind reads `ctx.entry["run"]` and `ctx.entry["version"]`
- **THEN** it gets the run id and the release version as today

### Requirement: No module reads or writes run state by key
REQ-631: No module of `src/beads_orch` other than `state.py`, `store/runs.py` and `store/ranking.py` SHALL read or write the seven run sections of `state.json` by key, and no function SHALL take a run or ranking entry dict. `pipeline.entry`, `candidates.entry`, `Kind.section`, `Kind.requests` and `state.write_release_trigger` SHALL not exist. The boundary test of REQ-592 SHALL check this for every module.

#### Scenario: Raw access found
- **WHEN** a module outside the three contains `s["pipeline"][db]["paused"] = True` or `ctx.s.get("release_triggers")`
- **THEN** the boundary test fails and names the module and line

#### Scenario: Other uses of the names allowed
- **WHEN** a module uses `"pipeline"` as a job kind or a CLI command, or reads `b["candidates"]` of a batch
- **THEN** the boundary test does not flag it

#### Scenario: Old readers removed
- **WHEN** any module of `src/beads_orch` defines or calls `pipeline.entry`, `candidates.entry` or `write_release_trigger`
- **THEN** the boundary test fails
