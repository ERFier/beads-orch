# Design

## Context

ADR-0119 Decision 5 puts the unit records behind repositories in `store/`, over today's storage. Decision 7 makes questions and work packages units and asks for one question-routing service with today's rules, while the agent channel (`orch-agent ask`, `backlog`, `ids`, `result`, their stdin JSON and the result file) stays a contract. C1 (ADR-0124), C2 (ADR-0131) and C3 (ADR-0135) built the pattern: frozen records with `extra`, a version that grows by one per write, `StaleRecord`, a Protocol in `ports/units.py`, a store module on the typed reader of `store/_fields.py`, and a group in the boundary test. ADR-0133 built the first service (`services/merge.py`) with an effects port for what the generic ports do not carry, wired in `app/merge.py`.

Today's storage of the two units:

| Unit | Where | Key | Written by |
|---|---|---|---|
| Question | one file `<data>/questions/<db>__<id>.json` (`C.qdir`) | the question ticket id | `state.q_save` (`write_text`), from `cli.cmd_ask`, `kinds`, `state.triage_question`, `state.record_answer` |
| WorkPackage | `state.json`, section `wps`, merged per entry | the system ticket id | `kinds` (delegation), `loop.sync_work_packages` (removal) |

Today's routing, in the order an ask runs:
1. `cli.cmd_ask`: a replayed ask (same text, options, suggestion and answerer on an open question of the ticket) finishes the cut-off steps (`kinds.complete_ask`) and prints the same line.
2. On a ticket whose role sets `question_triage`, a literal repeat of an answered question is answered from it (`reusable_answer`, `_reuse_answer`), and the agent is told to continue.
3. The label follows the answerer: `role:answer-system` or `role:answer-opus` for `opus` (and `system` asked in the system repo), `answer:human`, `answer:system`.
4. A human question on a `work` ticket whose next question would be the third since the last replan is deferred (`notify_deferred: true`): the loop decides after the run (`kinds.route_questions`) whether to route the ticket to a replan or release the question.
5. Otherwise a human question from a triage role goes to the triage role (`triage_role`, answerer `opus`), and any other human question notifies the human once (`claim_deferred` under the state lock).
6. The loop's `notify_human_tasks` releases deferred questions whose ask was cut off (`notify_deferred`). A deferred question with a triage role is triaged (`state.triage_question`), any other notifies once.
7. `kinds.triage_stop` asks the triage role before a limit stop (ADR-0048), once per ticket and cause.
8. `kinds.process_answer` runs the answer role; an answer is recorded (`record_answer`: ticket closed, mirror closed, a general answer becomes a pending decision, hook `answered`), an escalation or failed run hands the question to the human with the run's reason and notifies once.

## Goals / Non-Goals

**Goals:**
- typed, versioned question records and typed work package records;
- explicit question states;
- one repository per unit that every caller uses;
- one service that holds every routing rule, reaching the outside only through ports;
- removal of every raw access to the question folder and the `wps` section outside the stores;
- the agent channel and the hook payloads unchanged.

All of this with feature parity and compatible storage.

**Non-Goals:**
- an `applied` question state;
- checked transitions (F1–F3);
- moving `orch-agent backlog`, `ids` or `result`;
- the event version of question events;
- new storage backends.

## Decisions

### Decision 1: One question record per file, one work package record per entry

`core/units.py` gets:
- `QuestionRecord` (kind `question`): `db`, `id`, `blocks`, `question`, `context`, `options` (a read-only mapping of option keys to texts), `suggest`, `answerer`, `asked_for`, `asked_at`, `answer`, `answered_by`, `answered_at`, `general`, `mirror` (`QuestionMirror(db, id)` or `None`), `triage_role`, `notify_deferred`, `stop`, `reused_from`, `opus_note`, plus `version`, `schema` and `extra`. The ref is `question:<db>:<id>`. `stored()` gives the dict of the stored form, the shape `q_display`, the prompts and the `answered` hook get today.
- `WorkPackageRecord` (kind `work-package`): `db` (the system database), `key` (the system ticket), `target` (stored as `db`), `epic`, and `extra`. The ref is `work-package:<system>:<ticket>`.

A question is created only after its ticket exists, as today: the record needs its id.

Rejected: one section in `state.json` for questions. The folder is read by every `orch-agent ask`, and an older orch would not find questions moved into `state.json`. A record per file keeps the files and their names.

### Decision 2: Question states follow from the stored fields

`QuestionState`:
- `answered` when `answer` is set;
- `deferred` when it is not and `notify_deferred` is `true`;
- `asked` otherwise.

Who answers is not a state: it is the `answerer` field (`opus`, `system`, `human`), as today. The transitions are named methods that return the next version and set the fields today's code sets:
- `triaged(role)`: `answerer` `opus`, `triage_role`, `notify_deferred` false (`state.triage_question`);
- `deferred()` and `released()`: `notify_deferred` true or false (`set_notify_deferred`, `claim_deferred`);
- `escalated(note)`: `answerer` `human`, `opus_note` (`process_answer`);
- `mirrored(db, id)`: `mirror` (`complete_ask`);
- `reused(earlier)`: `reused_from`;
- `answered(text, by, at, general)`: `answer`, `answered_by`, `answered_at`, `general` (`record_answer`).

A transition does not check the state it starts from (as in ADR-0131 Decision 3). `released()` is the one exception the claim needs today: the store applies it only to a deferred, unanswered question (Decision 3).

A work package has no state enum. Its record exists while the package is delegated; finishing removes the entry, as `sync_work_packages` does today.

Rejected: an `applied` state. Nothing records today when an answer reached the asker's next prompt; adding it is new behaviour, which the flow engine can bring.

Also rejected: a `finished` work package state that keeps the entry. An older orch reads every `wps` entry as delegated and would close its tickets again.

### Decision 3: Two repositories; question writes take the state lock

`ports/units.py` gets two Protocols.

`QuestionRepository`, implemented by `FileQuestions()` in `store/questions.py` over `C.qdir`:
- `get(db, qid)` returns the record or `None`; `find(any_id)` also matches the mirror id (today `q_by_any_id`); `of_ticket(db, tid)` matches the question id or its mirror in that database (today `q_by_ticket`).
- `questions(db=None, blocks=None)` yields the records in file-name order, as `q_all` does. A file that is not a JSON object is skipped, as today, and logged once per file and process.
- `put(record)` writes the whole file. Under the state lock it reads the version on disk (0 for no file) and writes only when the record is at that version plus one; otherwise it raises `StaleRecord` and writes nothing.
- `update(db, qid, change)` reads the file under the state lock, calls `change(record_or_None)`, and writes the returned record at the disk version plus one. `None` writes nothing. Every write in the loop and the CLI uses `update`, so a field another process wrote meanwhile (a mirror, an answer) is kept.
- `claim(db, qid)` is `update` with the claim rule of `kinds.claim_deferred`: only a question that is still deferred and unanswered is released, and only the claimer gets the record back.

Every write goes through `util.atomic_write`, so a crash leaves the old file or the new one. The store never calls `save_state`, and no caller calls the store while it holds the state lock, which is not re-entrant (ADR-0046 PD5).

`WorkPackageRepository`, implemented by `StateWorkPackages(s)` in `store/work_packages.py` over the pass's state dict:
- `get(sys_tid)`, `packages()` in key order, `delegate(record)` and `finish(sys_tid)`.
- `delegate` writes a new entry. An existing entry with the same target and epic is kept as it is; one with other values raises `StaleRecord`.
- A non-dict entry is skipped, as `graph` does today; an entry without a string `db` or `epic` is skipped with the malformed log line.

Neither store keeps a cache. Module-level imports are only `core`, `ports`, `config` and `util`, as in `store/changes.py`; `state.state_lock` is imported inside the writing function.

Rejected: versioning work package entries. Each one is written once and removed, like C1's `PendingReview` and C3's requests; a version would add a field for no check.

Also rejected: last write wins for questions, as today. The claim already needs a read under the lock, and `cmd_answer`, the loop and `orch-agent ask` write the same file from different processes. A read-apply-write under the lock is the same rule for every write.

### Decision 4: `version` and `schema` in the question file

A written question file gains `version` and `schema` (1). A file without them reads as version 1 and schema 1. No question field is named `version` today. `wps` entries gain nothing (Decision 3).

Rejected: a version kept beside the files (an index file). It would be a second file to keep in step with the first.

### Decision 5: One routing service over ports

`services/questions.py` gets `QuestionRouter`. It imports only `core`, `ports` and `services` and receives:
- `questions: QuestionRepository`;
- `trackers: Callable[[str], Tracker]` (one Tracker per database) for labels, the block dependency and closing;
- `effects: QuestionEffects` (`ports/questions.py`) for the steps the generic ports do not carry: `ensure_ticket` with orch's idempotency key, `set_role`, `notify(question)` (today's `notify_event("question", q_display(...))`), `answered(question, by)` (the pending decision of a general answer and the hook `answered` with the stored dict), and `log`;
- the settings it reads: the triage role per role, `max_replans`, the system database, `QUESTION_ROUTE_AT` and `STOP_CAUSES`.

Its methods hold the rules of the Context list, unchanged:
- `ask(request, blocked)`: steps 1–5; it returns the line `orch-agent ask` prints today (`Question <id> created. Stop working now.` or the reuse line);
- `ask_stop(db, tid, cause, why, context)`: step 7;
- `release(questions)`: step 6;
- `route(db, tid, role, ticket, replan_role)`: step 4 after the run. It returns whether the ticket was routed and the next `TicketRecord` (`attempts`, `review_rounds`, `questions_at_replan`, history line); `kinds` stores it in its `_work` scope as today;
- `escalate(question, reason)` and `answer(question, text, by, note, general)`: step 8.

`app/questions.py` builds the router with `BeadsTracker`, `FileQuestions` and effects over `beads`, `kinds` and `notify`, calling those modules through the module attribute at call time, so the tests' monkeypatches keep working (ADR-0133 Decision 3). `cli.cmd_ask`, `cli.cmd_answer`, `kinds` (`triage_stop`, `route_questions`, `process_answer`) and `loop.notify_human_tasks` call the router.

The answer run itself (the agent, its prompt and `depends_on`) stays in `kinds.process_answer`. The service gets only its outcome.

Rejected: keeping the rules in `cli`, `kinds` and `state` and only typing the records. ADR-0119 Decision 7 asks for one service, and the rules depend on each other (deferral, triage, replan routing).

Also rejected: the `Notifier` port for the human notification. It takes a title and body per event, and today's text comes from `q_display` with the subject `key(db, blocks)`. The effects port keeps that text byte for byte.

### Decision 6: The agent channel and the hook payloads stay

- `orch-agent ask` keeps its stdin JSON, its checks in `agentcli`, its printed lines and its exit codes. `agentcli` and `cli.cmd_ask` build the request as today and call `ask`.
- `orch-agent backlog`, `ids` and `result` are not touched.
- The `answered` hook gets `question` as a fresh dict of the stored form and `by`; `delegated` gets `db`, `ticket`, `target` and `epic`. A plugin that changes the dict changes nothing stored, as before (the stored file was already written).
- The prompts read the question through `q_format`, `q_clean` and `q_display`, which stay in `state.py` and take the stored form.

### Decision 7: Removing the old path

`tests/unit/test_ticket_store_boundary.py` gets a group `QUESTIONS_GROUP`:
- the section `wps` may be read or written by key only in `state.py` and `store/work_packages.py`;
- `.qdir` may be used only in `config.py` (its definition) and `store/questions.py`;
- `q_save`, `q_all`, `q_file`, `q_open_for`, `q_by_ticket`, `q_by_any_id`, `question_total`, `questions_since_replan`, `reusable_answer`, `triage_question`, `record_answer`, `set_notify_deferred`, `claim_deferred` and `notify_deferred` are neither defined nor called anywhere in `src/beads_orch`.

The group also fails on a call of `put`, `update` or `claim` of the question store inside a `with state_lock():` block (Risks).

These stay allowed: `"questions"` as a CLI command or feature name, `question=` as a hook keyword, and `"question"` as a label, notification event or graph node type.

Test fixtures that write question files or seed `wps` in today's layout stay as they are. That layout is the compatibility contract (REQ-636).

Rejected: rewriting every fixture through the repositories. It would hide whether the stored layout is still read.

## Invariants

- **No push; branch moves only through `merge_into`:** untouched. No question or work package path moves a branch.
- **A plugin hook never stops the loop:** untouched. `answered` and `delegated` are still emitted through `hooks.emit` with the same payloads (Decision 6). `StaleRecord` from `put` is a programming error raised in tests; production writes use `update`, which cannot be stale.
- **Agent output is untrusted:** a question's text, context, options and suggestion are stored as data and printed only through `q_display`'s cleaning. No record field becomes code or arguments. The answer run's result keeps its fields (`option`, `answer`, `general`, `escalate`, `reason`, `depends_on`) and their checks.
- **Compatibility:** `orch.toml`, the result file, the `orch-agent` commands, the Beads labels, the CLI output and the hook payloads are unchanged. The question files keep their names and fields and gain `version` and `schema`; an older orch keeps them as unknown keys when it rewrites a file.

## Risks / Trade-offs

- [Writes take the state lock, which is not re-entrant] → the store never calls `save_state`, and removing `set_notify_deferred` and `claim_deferred` removes the two places that held the lock around a question write. The boundary test of Decision 7 also fails on a call of the question store's `put`, `update` or `claim` inside a `with state_lock():` block (`journal.py` keeps its own lock use).
- [`update` keeps fields another process wrote, where today's whole-file write dropped them] → this only keeps more data (a mirror, an answer); the answer itself still wins as today, because `answered` sets it on the fresh record.
- [Logging unreadable or malformed question files adds lines where today's reader was silent] → once per file or field per process, as in C1–C3.
- [`atomic_write` adds an fsync per question write] → accepted by the project decision of 2026-11-03 (`beads-orch-2lov`); question writes are a few per ask.
- [Import cycles: `app/questions.py` reaches `kinds`, which calls the router] → `kinds` imports `app.questions` inside its functions, and the effects call `kinds` through the module attribute, as `app/merge.py` does with `gitops`.

## Migration Plan

No `orch.toml` change and no action for workspaces. The first write of each question file adds `version` and `schema`. Rollback: an older orch reads the files as today, keeps the two fields as unknown keys and does not advance `version`; the next write of a newer orch stores the disk version plus one.
