# ADR-0136: Typed question and work package records behind two repositories; one question-routing service with today's rules

Status: Accepted · Date: 2026-11-06 · Candidate `beads-orch-491p` · Spec `openspec/changes/unit-records-questions` · Capability `unit-records` (REQ-632 to REQ-638) · Implements [ADR-0119](0119-target-architecture.md) Decisions 5 and 7 (step Q1) for the Question and WorkPackage units · Builds on [ADR-0124](0124-unit-records-tickets.md) (C1: records, `StaleRecord`, the malformed-field rule), [ADR-0131](0131-unit-records-changes.md) (C2: `store/_fields.py`, unchecked transitions, the boundary groups), [ADR-0133](0133-merge-service.md) (the first service, its effects port and its wiring in `app/`) and ADR-0135 (C3: run-level records)

## Context

This is step Q1 of the architecture rework. The user approved the rework on 2026-11-05 (ADR-0119). C1 (ADR-0124), C2 (ADR-0131) and C3 (ADR-0135) put the ticket, change and run units behind repositories in `store/`. ADR-0119 Decision 7 makes Question and WorkPackage units like the others (`UnitKind.QUESTION`, `UnitKind.WORK_PACKAGE`) and asks for one question-routing service with today's rules, while the agent channel stays a contract.

The user's note on the candidate (2026-11-05): questions and answers are one of orch's first features, so that a question never ends up in scrolling output or a semi-structured Markdown file, and they are how agents with different scopes talk to each other. This step therefore changes how questions are stored and routed inside orch, never what an agent or a human sees.

Facts on `develop`, 2026-11-06:

- **Untyped question files without a version.** A question is an untyped dict in its own file `<data>/questions/<db>__<id>.json` (`C.qdir`), with about 20 fields: `db`, `id`, `blocks`, `question`, `context`, `options`, `suggest`, `answerer`, `asked_for`, `asked_at`, `answer`, `answered_by`, `answered_at`, `general`, `mirror`, `triage_role`, `notify_deferred`, `stop`, `reused_from`, `opus_note`. It has no record version.
- **Non-atomic writes, silent loss.** `state.q_save` writes the file with `write_text`, not with `util.atomic_write`. `state.q_all` reads every file of the folder on each call and skips a file it cannot parse without a log line, so a file cut off by a crash makes its question vanish silently.
- **Wide helper use.** The question helpers of `state.py` (`q_save`, `q_all`, `q_file`, `q_open_for`, `q_by_ticket`, `q_by_any_id`, `question_total`, `questions_since_replan`, `reusable_answer`, `triage_question`, `record_answer`) have 37 call sites outside `state.py`, in six modules: `kinds.py` 18, `cli.py` 14, `agents.py` 2, `gitops.py` 1, `graph.py` 1 and `loop.py` 1. `kinds.claim_deferred` reads a question file directly with `json.loads`.
- **Work packages by key.** A work package is an untyped entry `{db, epic}` in the `wps` section of `state.json`, keyed by the system ticket. It is read or written by key in five modules: `kinds.py` (1), `loop.py` (2), `cli.py` (1), `graph.py` (2) and `state.py` (2).
- **Routing spread over three modules.** `cli.cmd_ask` (replay, repeat, triage, deferral, labels, notification), `kinds` (`triage_stop`, `complete_ask`, `set_notify_deferred`, `claim_deferred`, `notify_deferred`, `route_questions`, the escalation in `process_answer`) and `state` (`triage_question`, `reusable_answer`, `record_answer`, `question_total`).
- **Tests.** 38 test files touch the question helpers or the question folder, 16 the `wps` section.

Today's storage:

| Unit | Where | Key | Written by |
|---|---|---|---|
| Question | one file `<data>/questions/<db>__<id>.json` (`C.qdir`) | the question ticket id | `state.q_save` (`write_text`), from `cli.cmd_ask`, `kinds`, `state.triage_question`, `state.record_answer` |
| WorkPackage | `state.json`, section `wps`, merged per entry | the system ticket id | `kinds` (delegation), `loop.sync_work_packages` (removal) |

Today's routing, in the order an ask runs (the service keeps every step):

1. `cli.cmd_ask`: a replayed ask (same text, options, suggestion and answerer on an open question of the ticket) finishes the cut-off steps (`kinds.complete_ask`) and prints the same line.
2. On a ticket whose role sets `question_triage`, a literal repeat of an answered question is answered from it (`reusable_answer`, `_reuse_answer`), and the agent is told to continue.
3. The label follows the answerer: `role:answer-system` or `role:answer-opus` for `opus` (and `system` asked in the system repo), `answer:human`, `answer:system`.
4. A human question on a `work` ticket whose next question would be the third since the last replan is deferred (`notify_deferred: true`): the loop decides after the run (`kinds.route_questions`) whether to route the ticket to a replan or release the question.
5. Otherwise a human question from a triage role goes to the triage role (`triage_role`, answerer `opus`, ADR-0037), and any other human question notifies the human once (`claim_deferred` under the state lock).
6. The loop's `notify_human_tasks` releases deferred questions whose ask was cut off (`notify_deferred`). A deferred question with a triage role is triaged (`state.triage_question`), any other notifies once.
7. `kinds.triage_stop` asks the triage role before a limit stop (ADR-0048), once per ticket and cause.
8. `kinds.process_answer` runs the answer role; an answer is recorded (`record_answer`: ticket closed, mirror closed, a general answer becomes a pending decision, hook `answered`), an escalation or failed run hands the question to the human with the run's reason and notifies once.

**No saving is claimed.** The change adds no process start, no `bd` call and no git call. Each written question file gains two short fields (`version`, `schema`). The Workflow follow-up compares the output of `orch questions` and `orch status` before and after.

## Decision

### Decision 1: One question record per file, one work package record per entry

`core/units.py` gets:

- `QuestionRecord` (frozen, kind `question`): `db`, `id`, `blocks`, `question`, `context`, `options` (a read-only mapping of option keys to texts), `suggest`, `answerer`, `asked_for`, `asked_at`, `answer`, `answered_by`, `answered_at`, `general`, `mirror` (`QuestionMirror(db, id)` or `None`), `triage_role`, `notify_deferred`, `stop`, `reused_from`, `opus_note`, plus `version: int`, `schema: int` and `extra` (a read-only mapping of every other stored field). The ref is `question:<db>:<id>`. `stored()` returns a fresh dict of the stored form: the shape `q_display`, the prompts and the `answered` hook get today.
- `QuestionMirror` (frozen value): `db`, `id`.
- `WorkPackageRecord` (frozen, kind `work-package`): `db` (the system database), `key` (the system ticket), `target` (stored as `db`), `epic`, and `extra`. The ref is `work-package:<system>:<ticket>`.

Both records have `evolve(**fields)` (an unknown field raises `TypeError`) and `to_unit() -> UnitRecord`, as in ADR-0124 and ADR-0131. A question is created only after its ticket exists, as today: the record needs its id.

Rejected: one section in `state.json` for questions. The folder is read by every `orch-agent ask`, and an older orch would not find questions moved into `state.json`. A record per file keeps the files and their names.

### Decision 2: Question states follow from the stored fields

`QuestionState` (a `StrEnum` in `core/units.py`), the `state` property of `QuestionRecord`:

| State | Rule |
|---|---|
| `answered` | `answer` is set |
| `deferred` | `answer` is not set and `notify_deferred` is `true` |
| `asked` | otherwise |

Who answers is not a state: it is the `answerer` field (`opus`, `system`, `human`), as today. No `state` field is stored. The transitions are named methods that return the next version and set exactly the fields today's code sets:

| Transition | Sets | Today in |
|---|---|---|
| `triaged(role)` | `answerer` `opus`, `triage_role`, `notify_deferred` false | `state.triage_question` |
| `deferred()` | `notify_deferred` true | `kinds.set_notify_deferred` |
| `released()` | `notify_deferred` false | `kinds.claim_deferred` |
| `escalated(note)` | `answerer` `human`, `opus_note` | `kinds.process_answer` |
| `mirrored(db, id)` | `mirror` | `kinds.complete_ask` |
| `reused(earlier)` | `reused_from` | `cli._reuse_answer` |
| `answered(text, by, at, general)` | `answer`, `answered_by`, `answered_at`, `general` | `state.record_answer` |

A transition does not check the state it starts from (as in ADR-0131 Decision 3). `released()` is the one place a rule applies, and it lives in the store, not the record: `claim` applies it only to a deferred, unanswered question (Decision 3).

A work package has no state enum. Its record exists while the package is delegated; finishing removes the entry, as `sync_work_packages` does today.

Rejected:
- An `applied` state (the answer reached the asker's next prompt). Nothing records it today; adding it is new behaviour, which the flow engine (F1–F3) can bring.
- A `finished` work package state that keeps the entry. An older orch reads every `wps` entry as delegated and would close its tickets again.

### Decision 3: Two repositories; question writes take the state lock

`ports/units.py` gets two Protocols:

```python
class QuestionRepository(Protocol):
    def get(self, db: str, qid: str) -> QuestionRecord | None: ...
    def find(self, any_id: str) -> QuestionRecord | None: ...  # also matches the mirror id
    def of_ticket(self, db: str, tid: str) -> QuestionRecord | None: ...  # id or mirror in that db
    def questions(
        self, db: str | None = None, blocks: str | None = None
    ) -> Iterator[QuestionRecord]: ...
    def put(self, record: QuestionRecord) -> QuestionRecord: ...  # raises StaleRecord
    def update(
        self, db: str, qid: str, change: Callable[[QuestionRecord | None], QuestionRecord | None]
    ) -> QuestionRecord | None: ...
    def claim(self, db: str, qid: str) -> QuestionRecord | None: ...


class WorkPackageRepository(Protocol):
    def get(self, sys_tid: str) -> WorkPackageRecord | None: ...
    def packages(self) -> Iterator[WorkPackageRecord]: ...  # key order
    def delegate(self, record: WorkPackageRecord) -> WorkPackageRecord: ...  # raises StaleRecord
    def finish(self, sys_tid: str) -> None: ...
```

`FileQuestions()` in `store/questions.py` (new) implements `QuestionRepository` over `C.qdir`:

- `get`, `find` (today `q_by_any_id`) and `of_ticket` (today `q_by_ticket`) read without creating.
- `questions` yields the records in file-name order, as `q_all` does. A file that is not a JSON object is skipped, as today, and logged once per file and process: `questions: <file> unreadable; skipped`.
- `put(record)` writes the whole file. Under the state lock it reads the version on disk (0 for no file) and writes only when the record is at that version plus one; otherwise it raises `StaleRecord` and writes nothing.
- `update(db, qid, change)` reads the file under the state lock, calls `change(record_or_None)`, and writes the returned record at the disk version plus one. `None` writes nothing. Every write in the loop and the CLI uses `update`, so a field another process wrote meanwhile (a mirror, an answer) is kept.
- `claim(db, qid)` is `update` with the claim rule of `kinds.claim_deferred`: only a question that is still deferred and unanswered is released, and only the claimer gets the record back (the others get `None`).
- Every write goes through `util.atomic_write`, so a crash leaves the old file or the new one.
- The store never calls `save_state`, and no caller calls the store while it holds the state lock, which is not re-entrant (ADR-0046 PD5).

`StateWorkPackages(s)` in `store/work_packages.py` (new) implements `WorkPackageRepository` over the pass's state dict:

- `delegate` writes a new entry. An existing entry with the same target and epic is kept as it is; one with other values raises `StaleRecord`.
- `finish` removes the entry; a missing section reads as empty.
- A non-dict entry is skipped, as `graph` does today; an entry without a string `db` or `epic` is skipped with the malformed log line.

Neither store keeps a cache. Module-level imports are only `core`, `ports`, `config` and `util`, as in `store/changes.py`; `state.state_lock` is imported inside the writing function. Field reading uses the typed reader of `store/_fields.py` (ADR-0131 Decision 6): a field of the wrong type reads as its default and logs `state: <key> <field> malformed (<type>); read as default` once per key and field per process, with `<key>` `question:<db>:<id>`.

Rejected:
- Versioning work package entries. Each one is written once and removed, like C1's `PendingReview` and C3's requests; a version would add a field for no check.
- Last write wins for questions, as today. The claim already needs a read under the lock, and `cmd_answer`, the loop and `orch-agent ask` write the same file from different processes. A read-apply-write under the lock is the same rule for every write.

### Decision 4: `version` and `schema` in the question file

A written question file gains `version` and `schema` (1). A file without them reads as version 1 and schema 1. No question field is named `version` today. `wps` entries gain nothing (Decision 3).

Rejected: a version kept beside the files (an index file). It would be a second file to keep in step with the first.

### Decision 5: One routing service over ports

`services/questions.py` (new) gets `QuestionRouter`. It imports only `core`, `ports` and `services` and receives:

- `questions: QuestionRepository`;
- `trackers: Callable[[str], Tracker]` (one Tracker per database) for labels, the block dependency and closing;
- `effects: QuestionEffects` (`ports/questions.py`, new) for the steps the generic ports do not carry:
  - `ensure_ticket(...)` with orch's idempotency key;
  - `set_role(db, tid, role)`;
  - `notify(question: QuestionRecord) -> None` (today's `notify_event("question", q_display(...))` with the subject `key(db, blocks)`);
  - `answered(question: QuestionRecord, by: str) -> None` (the pending decision of a general answer and the hook `answered` with `question.stored()`);
  - `log(line: str) -> None`;
- the settings it reads: the triage role per role, `max_replans`, the system database, `QUESTION_ROUTE_AT` and `STOP_CAUSES`.

Its methods hold the rules of the Context list, unchanged:

| Method | Steps | Replaces |
|---|---|---|
| `ask(request, blocked) -> str` | 1–5; returns the line `orch-agent ask` prints today (`Question <id> created. Stop working now.` or the reuse line) | `cli.cmd_ask`, `cli._reuse_answer`, `cli._defer_notification`, `kinds.complete_ask`, `state.reusable_answer`, `kinds.set_notify_deferred`, `kinds.claim_deferred` |
| `ask_stop(db, tid, cause, why, context)` | 7 | `kinds.triage_stop`, `kinds._earlier_stop` |
| `release(questions)` | 6 | `kinds.notify_deferred`, `state.triage_question` |
| `route(db, tid, role, ticket, replan_role)` | 4 after the run; returns whether the ticket was routed and the next `TicketRecord` (`attempts`, `review_rounds`, `questions_at_replan`, history line) | `kinds._route_questions`, `state.question_total`, `state.questions_since_replan` |
| `escalate(question, reason)`, `answer(question, text, by, note, general)` | 8 | the escalation of `kinds.process_answer`, `state.record_answer` |

`kinds` stores the `TicketRecord` returned by `route` in its `_work` scope, as today. The answer run itself (the agent, its prompt and `depends_on`) stays in `kinds.process_answer`; the service gets only its outcome.

`app/questions.py` (new) builds the router with `BeadsTracker`, `FileQuestions` and effects over `beads`, `kinds`, `notify`, `decisions` and `hooks`, calling those modules through the module attribute at call time, so the tests' monkeypatches keep working (ADR-0133 Decision 3). `cli.cmd_ask`, `cli.cmd_answer`, `kinds` (`triage_stop`, `route_questions`, `process_answer`) and `loop.notify_human_tasks` call the router.

Rejected:
- Keeping the rules in `cli`, `kinds` and `state` and only typing the records. ADR-0119 Decision 7 asks for one service, and the rules depend on each other (deferral, triage, replan routing).
- The `Notifier` port for the human notification. It takes a title and body per event, and today's text comes from `q_display` with the subject `key(db, blocks)`. The effects port keeps that text byte for byte.

### Decision 6: The agent channel and the hook payloads stay

- `orch-agent ask` keeps its stdin JSON, its checks in `agentcli`, its printed lines and its exit codes. `agentcli` and `cli.cmd_ask` build the request as today and call `ask`.
- `orch-agent backlog`, `ids` and `result` are not touched.
- The `answered` hook gets `question` as a fresh dict of the stored form and `by`; `delegated` gets `db`, `ticket`, `target` and `epic`. A plugin that changes the dict changes nothing stored, as before (the stored file was already written).
- The prompts read the question through `q_format`, `q_clean` and `q_display`, which stay in `state.py` and take the stored form; `normalise_question`, `QUESTION_ROUTE_AT` and `STOP_CAUSES` stay there too.

### Decision 7: Removing the old path

`tests/unit/test_ticket_store_boundary.py` gets a group `QUESTIONS_GROUP`, beside the C1, C2 and C3 groups, which keep their exemptions and checks:

- the section `wps` may be read or written by key only in `state.py` and `store/work_packages.py`;
- `.qdir` may be used only in `config.py` (its definition) and `store/questions.py`;
- `q_save`, `q_all`, `q_file`, `q_open_for`, `q_by_ticket`, `q_by_any_id`, `question_total`, `questions_since_replan`, `reusable_answer`, `triage_question`, `record_answer`, `set_notify_deferred`, `claim_deferred` and `notify_deferred` are neither defined nor called anywhere in `src/beads_orch`;
- no call of `put`, `update` or `claim` of the question store sits inside a `with state_lock():` block (`journal.py` keeps its own lock use).

These stay allowed: `"questions"` as a CLI command or feature name, `question=` as a hook keyword, and `"question"` as a label, notification event or graph node type.

Test fixtures that write question files or seed `wps` in today's layout stay as they are. That layout is the compatibility contract (REQ-636).

Rejected: rewriting every fixture through the repositories. It would hide whether the stored layout is still read.

## Requirements

| Id | Requirement | Capability |
|----|-------------|------------|
| REQ-632 | Question and work package records are typed | unit-records |
| REQ-633 | Questions have explicit states | unit-records |
| REQ-634 | One repository reads and writes questions | unit-records |
| REQ-635 | One repository reads and writes work packages | unit-records |
| REQ-636 | Question and work package records keep today's storage | unit-records |
| REQ-637 | One service routes questions with today's rules | unit-records |
| REQ-638 | No module reads or writes questions or work packages by key | unit-records |

`question-triage`, `escalation`, `notifications` and `agent-result` keep their requirements; their behaviour now goes through the records and the service. The security index lines for REQ-632 to REQ-638 are owned by the security ticket of this change.

## Invariants

- **No push; branch moves only through `merge_into`:** untouched. No question or work package path moves a branch.
- **A plugin hook never stops the loop:** untouched. `answered` and `delegated` are still emitted through `hooks.emit` with the same payloads (Decision 6). `StaleRecord` from `put` is a programming error raised in tests; production writes use `update`, which cannot be stale.
- **Agent output is untrusted:** a question's text, context, options and suggestion are stored as data and printed only through `q_display`'s cleaning. No record field becomes code or arguments. The answer run's result keeps its fields (`option`, `answer`, `general`, `escalate`, `reason`, `depends_on`) and their checks.
- **Compatibility:** `orch.toml`, the result file, the `orch-agent` commands, the Beads labels, the CLI output (`orch ask`, `orch answer`, `orch questions`, `orch status`) and the hook payloads are unchanged. The question files keep their names and fields and gain `version` and `schema`; an older orch keeps them as unknown keys when it rewrites a file.
- **No runtime dependency** (ADR-0004): `core`, `ports`, `store`, `services` and `app` use the standard library only.

## Rejected alternatives

Each decision lists its own. In short: questions as a section of `state.json`, an `applied` question state, a kept `finished` work package entry, versioned work package entries, last write wins for questions, a version index beside the files, typing the records but keeping the rules in `cli`/`kinds`/`state`, the `Notifier` port for the human notification, and rewriting every fixture through the repositories.

## Consequences and risks

- **Writes take the state lock, which is not re-entrant.** The store never calls `save_state`, and removing `set_notify_deferred` and `claim_deferred` removes the two places that held the lock around a question write. The boundary test (Decision 7) fails on a call of the question store's `put`, `update` or `claim` inside a `with state_lock():` block.
- **`update` keeps fields another process wrote**, where today's whole-file write dropped them. This only keeps more data (a mirror, an answer); the answer itself still wins as today, because `answered` sets it on the fresh record.
- **More log lines.** Logging unreadable or malformed question files adds lines where today's reader was silent: once per file or field per process, as in C1–C3.
- **An fsync per question write** through `util.atomic_write`, accepted by the project decision of 2026-11-03 (`beads-orch-2lov`); question writes are a few per ask.
- **Import cycles.** `app/questions.py` reaches `kinds`, which calls the router: `kinds` imports `app.questions` inside its functions, and the effects call `kinds` through the module attribute, as `app/merge.py` does with `gitops`.
- **Caller churn.** 37 call sites in six modules and 38 test files; the tasks move the asking and answering paths first, then the work packages, and the boundary test comes last.
- **Security:** no new risk. The records hold only data orch already stores, question text is still printed only through `q_display`'s cleaning, and the agent channel is unchanged.

## Implementation guidance

Order (one ticket each, from `openspec/changes/unit-records-questions/tasks.md`):

1. Record types and states in `core/units.py` (Decisions 1, 2); tests in `tests/unit/test_core_vocabulary.py`. Each transition is compared with today's function on the same input dict; `stored()` of a record read from a dict gives that dict back.
2. `ports/units.py` (`QuestionRepository`, `WorkPackageRepository`), `store/questions.py`, `store/work_packages.py` (Decisions 3, 4); tests in new `tests/unit/test_question_store.py` (temporary `C.qdir`) and `tests/unit/test_work_package_store.py` (in-memory state dict). The concurrency tests use two repository instances on the same folder, one after the other, never nested in the lock.
3. `ports/questions.py` (`QuestionEffects`), `services/questions.py` (`QuestionRouter`), `app/questions.py` (Decision 5); tests in new `tests/unit/test_question_router.py` against in-memory fakes of the ports. Nothing calls the router yet.
4. Move the asking, routing and answering callers (`cli.py`, `kinds.py`, `loop.py`, `agents.py`, `gitops.py`, `graph.py`; remove the helpers from `state.py`), keeping every assertion of the existing tests; e2e `tests/e2e/test_flow.py` and `tests/e2e/test_flow_change_integration.py` pass unchanged.
5. Move the work packages (`kinds.py` delegation through `delegate`, `loop.sync_work_packages` through `packages()`/`finish`, `cli.py` and `graph.py` readers; `load_state` stops creating `wps`, which stays in `_DICT_SECTIONS`).
6. Extend `tests/unit/test_ticket_store_boundary.py` with `QUESTIONS_GROUP` (Decision 7).
7. Docs: `docs/architecture.md` (module map with the five new modules, the `cli`/`kinds`/`state` rows, the state table, the Repeated questions section), `docs/architecture-target.md` (Q1 done), `docs/extending.md` (`answered` and `delegated` payloads unchanged), fragment `changelog.d/+beads-orch-491p.changed.md`.

Error paths:
- a stale `put` raises `StaleRecord` and writes nothing;
- `update` with a change that returns `None` writes nothing;
- `claim` of a question that is answered or no longer deferred returns `None` and writes nothing;
- a conflicting `delegate` raises `StaleRecord` and changes nothing;
- a question file that is not a JSON object is skipped and logged once per file and process;
- a malformed field reads as its default and is logged once per key and field per process;
- a non-dict `wps` entry is skipped; one without a string `db` or `epic` is skipped and logged;
- an unknown `evolve` field raises `TypeError`.

New log lines: `state: question:<db>:<id> <field> malformed (<type>); read as default` and `questions: <file> unreadable; skipped`. No new `orch.toml` key, CLI command, `orch-agent` command or field, hook event, Beads label, metadata key, result-file field or dependency.

## Migration

No `orch.toml` change and no action for workspaces. The first write of each question file adds `version` and `schema`. Rollback: an older orch reads the files as today, keeps the two fields as unknown keys and does not advance `version`; the next write of a newer orch stores the disk version plus one.

Out of scope: an `applied` question state and checked transitions (flow engine F1–F3); moving `orch-agent backlog`, `ids` or `result`; the event version of question events (B1–B3); new storage backends (`beads-orch-8qeq`, `beads-orch-iefq`, `beads-orch-7y42`); the change, run and pipeline units (C2, C3) and the other `state.json` sections.
