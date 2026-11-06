## ADDED Requirements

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
