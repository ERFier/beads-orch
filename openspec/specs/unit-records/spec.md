# unit-records Specification

## Purpose
TBD - created by archiving change unit-records-tickets. Update Purpose after archive.

## Requirements

### Requirement: Ticket and review records are typed
REQ-587: orch SHALL read the state of a ticket or review unit as a frozen `TicketRecord` or `ReviewRecord` with a typed field for every field it uses, and keep every other stored field in `extra`. A stored field of the wrong type SHALL be read as its default and logged once as `state: <key> <field> malformed (<type>); read as default`.

#### Scenario: Known fields typed
- **WHEN** the entry `db:t` has `"attempts": 2` and `"branch": "feature/t-x"`
- **THEN** the record of `t` has `attempts == 2` and `branch == "feature/t-x"`, and setting a field on it raises

#### Scenario: Unknown field kept
- **WHEN** the entry `db:t` has a field `future` that orch does not know and the record is written back
- **THEN** the written entry still has `future` with the same value

#### Scenario: Malformed field
- **WHEN** the entry `db:t` has `"attempts": "3"`
- **THEN** the record has `attempts == 0`, the log has `state: db:t attempts malformed (str); read as default` once, and the pass goes on

### Requirement: One repository reads and writes ticket and review records
REQ-588: orch SHALL read and write ticket and review records only through the repository over the pass's state. Reading a ticket with `ticket` SHALL create the default entry and its `index` entry when they are missing, as today; `get` SHALL read without creating. The Beads orch record SHALL still be written after the state save and read back under the checks of ADR-0081.

#### Scenario: Missing ticket created
- **WHEN** `ticket(db, t)` is called on a state without `db:t`
- **THEN** `tickets["db:t"]` holds the default entry (counters 0, empty history, no findings, no branch) and `index["t"] == "db"`

#### Scenario: Read without creating
- **WHEN** `get(db, t)` is called on a state without `db:t`
- **THEN** it returns nothing and the state is unchanged

#### Scenario: Attempt recorded in Beads
- **WHEN** orch counts an attempt on ticket `t` through the repository and saves the state
- **THEN** `bd show t --json` has `metadata.orch` with `"v": 1` and the new `attempts`

### Requirement: A record's version grows by one with every write
REQ-589: Each write of a record SHALL store `version` one more than the record it replaces, and a write based on an older version SHALL be refused with `StaleRecord`. When a state save finds that the saving copy and the disk both moved a record's version, it SHALL store the disk version plus the copy's own advances.

#### Scenario: Write advances the version
- **WHEN** a record at version 4 is changed with `evolve` and written
- **THEN** the stored entry has `version` 5

#### Scenario: Stale write refused
- **WHEN** two writes are both based on the record at version 4
- **THEN** the first stores version 5 and the second raises `StaleRecord` and changes nothing

#### Scenario: Parallel saves count both writes
- **WHEN** two copies loaded at version 4 write the ticket once each, with different fields, and both save
- **THEN** `state.json` has `version` 6 and the changed fields of both copies

### Requirement: Records keep today's storage
REQ-590: The store SHALL keep the sections `tickets`, `reviews`, `pending_reviews` and `index` of `state.json` with their keys and fields, and SHALL add only `version` and `schema` to a written ticket entry. An entry without them SHALL read as version 1 and schema 1. The Beads orch record SHALL keep `"v": 1` and its fields.

#### Scenario: State of an older orch
- **WHEN** orch starts on a `state.json` written by the previous release, with tickets, reviews and a pending review
- **THEN** every record reads with its stored fields at version 1, and the first save changes no field except those the pass wrote, `version` and `schema`

#### Scenario: Beads record unchanged
- **WHEN** the state of ticket `t` is saved after a write through the repository
- **THEN** `metadata.orch` of `t` has the same keys as before the change, and no `version` or `schema`

### Requirement: Review records and pending review requests go through the repository
REQ-591: orch SHALL link a review to its ticket, find it and unlink it, and record and clear a pending review request, only through the repository. A review without a local mapping SHALL use the Beads fallback of REQ-412 and then be linked. Crash recovery SHALL adopt a pending review with today's matching rules and order of saves.

#### Scenario: Review linked
- **WHEN** orch creates review `t.2` for ticket `t`
- **THEN** `review(db, t.2)` has `review_of == "t"`, the review has its own entry, and the pending request of `t` is cleared after `awaiting-review` is written

#### Scenario: Mapping from Beads
- **WHEN** review `t.3` has no local mapping and its Beads record has `"review_of": "t"`, which orch would have requested
- **THEN** orch links `t.3` to `t` through the repository and processes the review for `t`

#### Scenario: Interrupted review adopted
- **WHEN** a run was killed after `bd create` of review `t.2` and before its mapping was saved
- **THEN** the next start links `t.2` to `t`, writes `awaiting-review`, clears the pending request and logs `recovered interrupted run: t, adopted review t.2`

### Requirement: No module reads or writes ticket state by key
REQ-592: `state.tstate` SHALL not exist, and no module of `src/beads_orch` other than `state.py`, `shared.py` and `store/tickets.py` SHALL read or write the state sections `tickets`, `reviews`, `pending_reviews` or `index` by key. A test in the gate SHALL check this for every module.

#### Scenario: Raw access found
- **WHEN** a module outside the three contains `s["reviews"][k] = tid` or `state.get("tickets")`
- **THEN** the boundary test fails and names the module and line

#### Scenario: Change record member map allowed
- **WHEN** a module reads `rec.get("tickets")` from a change record
- **THEN** the boundary test does not flag it

#### Scenario: No tstate
- **WHEN** any module of `src/beads_orch` defines, imports or calls `tstate`
- **THEN** the boundary test fails

### Requirement: Change-level records are typed
REQ-608: orch SHALL read each entry of the `specs` state section as a frozen `ChangeRecord`, `MiniChangeRecord` or `BugBatchRecord`, chosen by its key form and `format`, with typed fields, its Archive and Resolution as typed sub-records, and every other stored field in `extra`. A field of the wrong type SHALL be read as its default and logged once; a non-bool `done` SHALL be read as its truth value.

#### Scenario: Kind from key and format
- **WHEN** `specs` holds `db:openspec/changes/x` (format `openspec`), `db:bug-batch/b` (format `bugs`) and `db:replan/t` (format `replan`)
- **THEN** the records are a `ChangeRecord`, a `BugBatchRecord` and a `MiniChangeRecord`, and setting a field on any of them raises

#### Scenario: Unknown field kept
- **WHEN** the entry `db:openspec/changes/x` has a field `future` that orch does not know and the record is written back
- **THEN** the written entry still has `future` with the same value

#### Scenario: Malformed field
- **WHEN** the entry `db:openspec/changes/x` has `"integration_branch": 7` and `"done": 1`
- **THEN** the record has no integration branch and is done, the log has `state: db:openspec/changes/x integration_branch malformed (int); read as default` once, and the pass goes on

### Requirement: Change-level units have explicit states
REQ-609: A change-level record's unit state SHALL be its stored flow node (REQ-687). Its condition SHALL still be derived from its fields: `done`, then `merged`, `conflict`, `blocked`, `merge-pending`, `waiting-slot` and `open`. A Resolution SHALL be `open`, `resolving` or `handed-back`. Named transitions SHALL set the same stored fields as today's code. Only the flow engine's effects SHALL finish, file the archive of, start the merge of or reopen a record (REQ-688).

#### Scenario: State from stored fields
- **WHEN** a record has `"change_merge": "pending"` and `"conflict": ["a.py"]` without `conflict_ticket`
- **THEN** its condition is `conflict` and its Resolution is `open`

#### Scenario: Fallback to the human
- **WHEN** the resolution ticket of a change closes without a merge
- **THEN** the stored `conflict_ticket` is `""`, the Resolution is `handed-back`, and the epic gets `needs-human` as today

#### Scenario: Change merge finished
- **WHEN** the change merge of `db:openspec/changes/x` succeeds
- **THEN** the stored record has `"change_merge": "merged"`, `"done": true` and `"node": "done"`, and its condition is `done`

#### Scenario: Bug batch waits for a slot
- **WHEN** a bug batch is recorded while every change slot is taken
- **THEN** it is stored with `"slot": "waiting"` and `slot_since`, its condition is `waiting-slot`, and the slot grant removes both fields

### Requirement: One repository reads and writes change-level records
REQ-610: orch SHALL read and write change-level records only through the change repository over the pass's state. `get` SHALL read without creating, `changes` SHALL yield records in key order, and `put` SHALL store `version` one more than the held record, or 1 for a new entry, and refuse any other version with `StaleRecord`. A state save SHALL merge the `version` of a record by advances.

#### Scenario: Write advances the version
- **WHEN** a change record at version 3 is moved to `merge-pending` and written
- **THEN** the stored entry has `"change_merge": "pending"` and `version` 4

#### Scenario: Stale write refused
- **WHEN** two writes are both based on the record at version 3
- **THEN** the first stores version 4 and the second raises `StaleRecord` and changes nothing

#### Scenario: Parallel saves count both writes
- **WHEN** two copies loaded at version 3 each write the record once, one with a new member ticket and one with `archive_ticket`, and both save
- **THEN** `state.json` has `version` 5, both member tickets and the `archive_ticket`

### Requirement: Change records keep today's storage
REQ-611: The store SHALL keep the key forms and fields of the `specs` section and SHALL add only `version`, `schema` and `node` (also in the archive part) to a written entry; it SHALL store no `state` field. An entry without `version` and `schema` SHALL read as version 1 and schema 1. A written entry SHALL keep the stored form of every field the write did not change, and `integration_branch` SHALL stay write-once in the merge.

#### Scenario: State of an older orch
- **WHEN** orch starts on a `state.json` written by the previous release, with a change in conflict, a bug batch waiting for a slot and an open mini change
- **THEN** every record reads with its stored fields at version 1 and a derived node, and the first save changes no field except those the pass wrote, `version`, `schema` and `node`

#### Scenario: Integration branch never dropped
- **WHEN** one copy writes a record without having seen the `integration_branch` that another copy stored
- **THEN** the saved entry keeps the stored `integration_branch`

### Requirement: Integration branch guards read the current record
REQ-612: `gitops.movable` and the check that allows the base merge into an integration branch SHALL read the current record through the change repository, and SHALL allow a branch other than the base branch only when it is the `integration_branch` of a record that is not `done`.

#### Scenario: Done change not movable
- **WHEN** the record of a change is `done` and its integration branch still exists
- **THEN** `movable` refuses that branch and no base merge moves it

#### Scenario: Write seen by the guard
- **WHEN** the record is written as `done` in the same pass before a base merge into its branch is published
- **THEN** the publish is refused and the branch keeps its tip

### Requirement: No module reads or writes change state by key
REQ-613: No module of `src/beads_orch` other than `state.py` and `store/changes.py` SHALL read or write the `specs` state section by key, and no function SHALL take a change record dict. The boundary test of REQ-592 SHALL check the section access for every module.

#### Scenario: Raw access found
- **WHEN** a module outside the two contains `s["specs"][k]["done"] = True` or `ctx.s.get("specs")`
- **THEN** the boundary test fails and names the module and line

#### Scenario: Folder names allowed
- **WHEN** a module builds the path `folder / "specs"` or lists `"specs"` among test directories
- **THEN** the boundary test does not flag it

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

### Requirement: Question and work package records are typed
REQ-632: orch SHALL read a question file as a frozen `QuestionRecord` and a `wps` entry as a frozen `WorkPackageRecord`, with a typed field for every field it uses and every other stored field kept in `extra`. A question field of the wrong type SHALL be read as its default and logged once as `state: question:<db>:<id> <field> malformed (<type>); read as default`.

#### Scenario: Known fields typed
- **WHEN** the file `db__q1.json` has `"blocks": "t"`, `"answerer": "human"` and `"options": {"A": "keep"}`
- **THEN** the record has `blocks == "t"`, `answerer == "human"` and option `A` with text `keep`, and setting a field on it raises

#### Scenario: Unknown field kept
- **WHEN** a question file has a field `future` that orch does not know and the record is written back
- **THEN** the written file still has `future` with the same value

#### Scenario: Malformed field
- **WHEN** the file `db__q1.json` has `"options": "A=keep"`
- **THEN** the record has no options, the log has `state: question:db:q1 options malformed (str); read as default` once, and the pass goes on

#### Scenario: Work package typed
- **WHEN** `wps` has `"sys-1": {"db": "app", "epic": "app-7"}`
- **THEN** the record of `sys-1` has `target == "app"`, `epic == "app-7"` and the ref `work-package:<system>:sys-1`

### Requirement: Questions have explicit states
REQ-633: orch SHALL derive a question's state from its stored fields: `answered` when `answer` is set, else `deferred` when `notify_deferred` is true, else `asked`. Its named transitions SHALL set the same fields as today's code and refuse nothing. A work package record SHALL exist exactly while the package is delegated.

#### Scenario: Question states
- **WHEN** three files hold a question without answer, one without answer and with `notify_deferred` true, and one with an answer
- **THEN** their states are `asked`, `deferred` and `answered`

#### Scenario: Triage transition
- **WHEN** an `asked` question for the human is triaged to `answer-opus`
- **THEN** the record has answerer `opus`, `triage_role` `answer-opus`, `notify_deferred` false and `asked_for` still `human`

#### Scenario: Work package finished
- **WHEN** no open ticket remains below the epic of work package `sys-1`
- **THEN** the epic and `sys-1` are closed and `wps` no longer has `sys-1`, as today

### Requirement: One repository reads and writes questions
REQ-634: orch SHALL read and write question files only through the question repository. Each write SHALL take the state lock, store `version` one more than the file on disk and replace the file atomically. `put` with another version SHALL raise `StaleRecord` and write nothing. `update` SHALL apply a change to the file as read under the lock, and a deferred notification SHALL be claimed only by one caller.

#### Scenario: Write advances the version
- **WHEN** a question at version 2 is answered through `update`
- **THEN** the file has `version` 3 and the answer

#### Scenario: Stale write refused
- **WHEN** two `put` calls are both based on the question at version 2
- **THEN** the first stores version 3 and the second raises `StaleRecord` and leaves the file unchanged

#### Scenario: Concurrent field kept
- **WHEN** the loop answers a question from a copy read before `orch-agent ask` stored its mirror
- **THEN** the file has both the answer and the mirror

#### Scenario: Claim once
- **WHEN** the loop and `orch-agent ask` both claim the deferred notification of one unanswered question
- **THEN** exactly one of them gets the record and exactly one notification is sent

### Requirement: One repository reads and writes work packages
REQ-635: orch SHALL read and write the `wps` section only through the work package repository over the pass's state. `delegate` SHALL write a new entry, keep an existing entry with the same target and epic, and raise `StaleRecord` for an existing entry with other values. `finish` SHALL remove the entry. A non-dict entry SHALL be skipped.

#### Scenario: Delegation recorded
- **WHEN** a system work package `sys-1` with label `repo:app` is delegated and its epic is `app-7`
- **THEN** `wps["sys-1"]` is `{"db": "app", "epic": "app-7"}` and the hook `delegated` gets `db`, `ticket`, `target` and `epic` as today

#### Scenario: Conflicting delegation refused
- **WHEN** `delegate` is called for `sys-1` with epic `app-9` while `wps["sys-1"]` names epic `app-7`
- **THEN** it raises `StaleRecord` and the entry is unchanged

#### Scenario: Broken entry skipped
- **WHEN** `wps` has `"sys-2": "app"`
- **THEN** `packages()` yields no record for `sys-2`, and `orch status` and `orch graph` show the other packages as today

### Requirement: Question and work package records keep today's storage
REQ-636: The question store SHALL keep `<data>/questions/<db>__<id>.json` with every field and add only `version` and `schema` to a written file; a file without them SHALL read as version 1 and schema 1. A file that is not a JSON object SHALL be skipped as today and logged once as `questions: <file> unreadable; skipped`. `wps` entries SHALL keep their keys and fields and gain none.

#### Scenario: Files of an older orch
- **WHEN** orch starts on a question folder written by the previous release, with an open, a deferred, a triaged and an answered question
- **THEN** each record reads with its stored fields at version 1, and `orch questions --all` and `orch questions --triaged` print the same text as the previous release

#### Scenario: Unreadable file
- **WHEN** the folder has a file `db__q9.json` that is cut off in the middle
- **THEN** the other questions are read, `q9` is skipped, and the log has `questions: db__q9.json unreadable; skipped` once per process

#### Scenario: Work packages unchanged
- **WHEN** orch delegates and later finishes a work package
- **THEN** the `wps` entry written in between has exactly the keys `db` and `epic`

### Requirement: One service routes questions with today's rules
REQ-637: Every question SHALL be asked, released, triaged, routed to a replan, escalated and answered by the question-routing service, which reaches `bd`, notifications and ticket counters only through ports. Its rules SHALL be today's: replays, repeats, triage, deferral, replan routing, limit-stop triage and answer recording. `orch-agent ask` SHALL keep its stdin JSON, printed lines and exit codes.

#### Scenario: Ask prints the same line
- **WHEN** an agent runs `orch-agent ask` with a question for `opus`
- **THEN** a question ticket with `role:answer-opus` blocks the ticket, the question file is written, and the agent sees `Question <id> created. Stop working now.` and exit code 0, as before

#### Scenario: Replayed ask
- **WHEN** the same `orch-agent ask` runs again after the first was cut off after writing the file
- **THEN** no second question is created, the block link and mirror are completed, and the same line is printed

#### Scenario: Rules unchanged
- **WHEN** the existing tests of question triage, repeated answers, needs-human triage, replan routing and deferred notifications run against the service
- **THEN** they pass with every assertion kept, with the same labels, answers, log lines and notifications

#### Scenario: Service imports
- **WHEN** the import boundary test checks `services/questions.py`
- **THEN** it imports only `core`, `ports` and `services`

### Requirement: No module reads or writes questions or work packages by key
REQ-638: No module outside `store/questions.py` SHALL use the question folder, and no module outside `state.py` and `store/work_packages.py` SHALL read or write the `wps` section by key. The old helpers (`q_save`, `q_all`, `q_file`, `q_open_for`, `q_by_ticket`, `q_by_any_id`, `record_answer`, `triage_question`, `claim_deferred` and the others) SHALL NOT exist. A boundary test SHALL enforce this.

#### Scenario: Tree has no raw access
- **WHEN** the boundary test runs over `src/beads_orch`
- **THEN** it finds no `wps` access by key outside `state.py` and `store/work_packages.py`, no `.qdir` outside `config.py` and `store/questions.py`, and no definition or call of an old helper

#### Scenario: Raw access found
- **WHEN** a module outside the stores has `s["wps"][tid] = {}` or `C.qdir.glob("*.json")`
- **THEN** the boundary test fails and names the module and line

#### Scenario: Store write under the state lock
- **WHEN** a module calls the question store's `update` inside `with state_lock():`
- **THEN** the boundary test fails and names the module and line

#### Scenario: Other uses of the names allowed
- **WHEN** a module uses `"questions"` as a CLI command, `question=` as a hook keyword or `"question"` as a label or notification event
- **THEN** the boundary test passes
