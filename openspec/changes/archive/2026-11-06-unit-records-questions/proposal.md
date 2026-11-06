# Proposal

## Why

- **Step Q1 of the approved rework.** The user approved the architecture rework on 2026-11-05 (ADR-0119). C1 (ADR-0124), C2 (ADR-0131) and C3 (`beads-orch-yb73`, proposed as ADR-0135) put the ticket, change and run units behind repositories in `store/`. ADR-0119 Decision 7 makes Question and WorkPackage units like the others (`UnitKind.QUESTION`, `UnitKind.WORK_PACKAGE`) and asks for one question-routing service with today's rules. The user's note on the candidate (2026-11-05): questions and answers are one of orch's first features, so that a question never ends up in scrolling output or a semi-structured Markdown file, and they are how agents with different scopes talk to each other.
- **Code facts (develop, 2026-11-06).**
  - A question is an untyped dict in its own file `<data>/questions/<db>__<id>.json`, with about 20 fields (`db`, `id`, `blocks`, `question`, `context`, `options`, `suggest`, `answerer`, `asked_for`, `asked_at`, `answer`, `answered_by`, `answered_at`, `general`, `mirror`, `triage_role`, `notify_deferred`, `stop`, `reused_from`, `opus_note`). It has no record version.
  - `state.q_save` writes the file with `write_text`, not with `util.atomic_write`. `state.q_all` reads every file of the folder on each call and skips a file it cannot parse without a log line, so a file cut off by a crash makes its question vanish silently.
  - The question helpers of `state.py` (`q_save`, `q_all`, `q_file`, `q_open_for`, `q_by_ticket`, `q_by_any_id`, `question_total`, `questions_since_replan`, `reusable_answer`, `triage_question`, `record_answer`) have 37 call sites outside `state.py`, in six modules: `kinds.py` 18, `cli.py` 14, `agents.py` 2, `gitops.py` 1, `graph.py` 1 and `loop.py` 1. `kinds.claim_deferred` reads a question file directly with `json.loads`.
  - A work package is an untyped entry `{db, epic}` in the `wps` section of `state.json`, keyed by the system ticket. It is read or written by key in `kinds.py` (1), `loop.py` (2), `cli.py` (1), `graph.py` (2) and `state.py` (2).
  - The routing rules are spread over three modules: `cli.cmd_ask` (replay, repeat, triage, deferral, labels, notification), `kinds` (`triage_stop`, `complete_ask`, `set_notify_deferred`, `claim_deferred`, `notify_deferred`, `route_questions`, the escalation in `process_answer`) and `state` (`triage_question`, `reusable_answer`, `record_answer`, `question_total`).
  - 38 test files touch the question helpers or the question folder, 16 the `wps` section.

**No saving is claimed.** The change adds no process start, no `bd` call and no git call. Each written question file gains two short fields (`version`, `schema`). The Workflow follow-up compares the output of `orch questions` and `orch status` before and after.

Candidates: beads-orch-491p

Coverage: beads-orch-491p full

## What Changes

- **Typed records (REQ-632).** `core/units.py` gets the frozen record `QuestionRecord` (kind `question`, key the question ticket id; typed fields for every field above, `extra` for the rest), the value `QuestionMirror` (`db`, `id`), and the record `WorkPackageRecord` (kind `work-package`, key the system ticket; `target` stored as `db`, `epic`). Reading keeps today's rules, and a field of the wrong type is read as its default and logged once (ADR-0124).
- **Explicit states (REQ-633).** `QuestionState` (`asked`, `deferred`, `answered`) follows from the stored fields. Named transitions (`triaged`, `deferred`, `released`, `escalated`, `mirrored`, `answered`) set the same fields as today's code and refuse nothing. A work package record exists while the package is delegated; finishing it removes the entry, as today.
- **Two repositories (REQ-634, REQ-635).** `ports/units.py` gets the Protocols `QuestionRepository` and `WorkPackageRepository`.
  - `store/questions.py` (`FileQuestions`) reads and writes the question files. Every write takes the state lock, stores `version` one more than the file on disk, refuses a stale `put` with `StaleRecord`, and replaces the file with `util.atomic_write`. `update` applies a transition to the fresh file under the lock; the two paths that race across processes today (the deferred-notification claim and an answer) use it.
  - `store/work_packages.py` (`StateWorkPackages`) reads and writes the `wps` section. An entry is written once and removed when the package is done, so it carries no version.
- **Compatible storage (REQ-636).** The question folder, the file names and every field stay. A written question file gains only `version` and `schema`; a file without them reads as version 1. A file that cannot be parsed is still skipped, and is now logged once. The `wps` entries keep their keys and fields and gain nothing.
- **One routing service (REQ-637).** `services/questions.py` (`QuestionRouter`) holds today's rules, unchanged: the asker names the answerer, a replayed ask is not created twice, a literal repeat on a triage ticket is answered from the earlier answer, a question for the human from a triage role goes to the answer role first (ADR-0037), a limit stop is triaged once per ticket and cause (ADR-0048), a deferred question is released once, a ticket that piles up human questions is routed to a replan, and an answer run answers or escalates. It reaches `bd`, notifications and the ticket counters only through ports passed to it. `app/questions.py` wires it. `cli.cmd_ask`, `cli.cmd_answer`, `kinds` and `loop` call it.
- **The agent channel stays a contract.** `orch-agent ask`, `backlog`, `ids` and `result`, their stdin JSON, their printed lines and exit codes, and the result file are unchanged. Everything an agent sends stays untrusted data: question text is stored and shown only through the cleaning of `state.q_display`, and no field becomes code or arguments.
- **The old path is removed (REQ-638).** No module outside `store/questions.py` reads the question folder, and no module outside `state.py` and `store/work_packages.py` reads or writes the `wps` section. The helpers listed above, `kinds.set_notify_deferred`, `kinds.claim_deferred` and `kinds.notify_deferred` are gone or moved into the service. The boundary test of REQ-592/REQ-613 gets a question and work package group.
- **Docs.** ADR-0136, `docs/architecture.md` (module map, state table, the question folder), `docs/architecture-target.md` (Q1 done), `docs/extending.md` (the `answered` and `delegated` payloads are unchanged) and a `changed` fragment.

New:
- question file: the fields `version` and `schema`;
- core: `QuestionRecord`, `QuestionMirror`, `WorkPackageRecord` and `QuestionState`;
- ports: `QuestionRepository`, `WorkPackageRepository` (`ports/units.py`), `QuestionEffects` (`ports/questions.py`);
- store: `FileQuestions` (`store/questions.py`), `StateWorkPackages` (`store/work_packages.py`);
- service: `QuestionRouter` (`services/questions.py`), wired in `app/questions.py`;
- log lines: `state: <key> <field> malformed (<type>); read as default` (ADR-0124) for question fields, with `<key>` `question:<db>:<id>`, and `questions: <file> unreadable; skipped` once per file and process.

No new `orch.toml` key, CLI command, `orch-agent` command or field, hook event, Beads label, metadata key, result-file field or dependency. `orch ask`, `orch answer`, `orch questions` and `orch status` print the same lines. No user-visible mechanism is added, so no guide page or feature registration changes (proposer rule 7); the `questions` feature of `kinds.py` keeps its commands.

Out of scope:
- An `applied` question state (an answer that reached the asking agent's next prompt). Today nothing records it; the flow engine (F1–F3) can add it.
- Checked transitions: the flow engine brings them. Until then no transition that today's code makes is refused.
- The `backlog`, `ids` and `result` paths of `orch-agent`: they keep their code. Only `ask` moves onto the service.
- The event version of question events (B1–B3), and new storage backends (`beads-orch-8qeq`, `beads-orch-iefq`, `beads-orch-7y42`).
- The change, run and pipeline units (C2, C3) and the other `state.json` sections.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `unit-records` (new requirements, none of C1's, C2's or C3's changed):
  - Question and work package records are typed (REQ-632).
  - Questions have explicit states (REQ-633).
  - One repository reads and writes questions (REQ-634).
  - One repository reads and writes work packages (REQ-635).
  - Question and work package records keep today's storage (REQ-636).
  - One service routes questions with today's rules (REQ-637).
  - No module reads or writes questions or work packages by key (REQ-638).

`question-triage`, `escalation`, `notifications` and `agent-result` keep their requirements. Their behaviour is unchanged and now goes through the records and the service.

## Impact

- **Code:**
  - `core/units.py`: the records, `QuestionMirror` and `QuestionState`.
  - `ports/units.py`: `QuestionRepository`, `WorkPackageRepository`; `ports/questions.py` (new): `QuestionEffects`.
  - `store/questions.py` and `store/work_packages.py` (new), on the typed reader of `store/_fields.py`.
  - `services/questions.py` and `app/questions.py` (new).
  - `state.py`: the question helpers move out; `normalise_question`, `q_format`, `q_clean` and `q_display` stay and take the stored form of a record; `wps` stays in the merge sections.
  - Callers move: `cli.py`, `kinds.py`, `loop.py`, `agents.py`, `gitops.py` and `graph.py`.
- **Tests:**
  - `tests/unit`: the record types and states, both stores (the question store on a temporary folder), the service against in-memory fakes of its ports, and the extended boundary test.
  - Fixtures that write question files or seed `wps` in today's layout stay as they are, because that layout is the compatibility contract.
  - No new e2e test: no loop behaviour changes. The existing question, triage, replan and work package tests pass.
- **Invariants:** no push, tag or branch move is touched. Hooks keep their contract: `answered` still gets the question as a dict and `delegated` its four fields. Agent output stays untrusted (design "Invariants").
