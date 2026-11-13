# ADR-0129: The release trigger, merge and run notifications, pipeline journal lines and the Workflow follow-up are subscribers of domain events

Status: Accepted · Date: 2026-11-06 · Candidate `beads-orch-s7a3` · Spec `openspec/changes/event-reactions` (capability `event-reactions`, REQ-599 to REQ-607; modified REQ-585, REQ-586, REQ-515; removed REQ-513, REQ-520) · Implements [ADR-0119](0119-target-architecture.md) Decision 2 (step A2) for the release trigger, the merge and run notifications, the pipeline journal lines and the Workflow follow-up · Amends [ADR-0122](0122-events-outbox.md) (event fields; Decision 6's list), [ADR-0103](0103-release-pipeline.md) Decision 6 (one writer of the trigger, after the close) and [ADR-0062](0062-workflow-followups.md) (the follow-up is filed by the pass at the change merge, not by the step) · Builds on [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency) and [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (merges only through `merge_into`)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0145](0145-flag-propagation.md) (D1): subscriber flag-propagation added as row 6.

## Context

This is step A2 of the architecture rework. The user approved the rework on 2026-11-05 (~08:20 UTC, ADR-0119). ADR-0119 Decision 2 says the release trigger, notifications, journal lines and plugin hooks become subscribers of the domain events, and their inline call sites are removed. A1 (`beads-orch-2c40`, ADR-0122) built the outbox and moved only the plugin hooks `merged` and `closed_unchanged`. ADR-0122 Decision 6 leaves the rest to this step, the candidate `beads-orch-s7a3`.

What A1 built: `core/events.py` (six event types, `row`, the record form), `services/events.py` (`SubscriberRegistry`, `EventBus`), `store/outbox.py` (`StateOutbox` over the `outbox` section of `state.json`) and `app/events.py` (the process-wide bus with one subscriber, `plugin-hooks`). Events are published today only by `gitops._publish_merged` (`UnitMerged`, `UnitClosed` outcome `merged`, `ChangeArchived`) and by `kinds` for a no-change close (`UnitClosed` outcome `unchanged`). `publish` stores the entries and drains at once, so a subscriber runs inside the publishing call unless the store fails or the dispatcher stops first.

Facts behind this decision (proposal "Why"):

- **The release trigger was missing on one merge path.** On 2026-11-05 the flagged change `prompt-budget` (epic `beads-orch-w3re`) merged into `develop` at 02:10:41 UTC (`59d4b744`) through its integration branch, and no release ran (bug `beads-orch-lrgb`). The fix put the write into `gitops._after_merge`. On develop, 2026-11-06 (`grep`), `state.write_release_trigger` is still called at **3 sites in 2 modules**: 2 in `gitops._after_merge`, 1 in `specs._finish` (a change closed without a change merge).
- **Reactions are called inline.** `notify.event` is called at **22 sites in 6 modules**, one of them `pipeline._info`, which 8 more sites call. `journal.append_pipeline` is called at **2 sites** in `pipeline.py`: `_journal` (called at 4 places, one of them `_journal_now`, called at 5) and `_journal_command` (called at 2). There is no journal line for a merge; the only merge-related line, `gate_discarded`, records a gate result, not a merge.
- **Follow-ups wait for the pipeline** (scope notes of the user on the candidate, 2026-11-05). The `follow-up` step files a change's Workflow follow-up only when the change pipeline's run reaches it, in order behind `propose` and `plan`. With four changes merged during a pause, the follow-ups of `work-limits` (v0.52.0), `flaky-debt` and `propose-free-slot` (v0.53.0) waited hours; a paused pipeline holds them completely.
- **The follow-up is keyed to the wrong commit.** The run takes the base head at its own start as `commit`, not the change merge commit. On taizo, `work-limits` merged at `e1ada9c2` (v0.52.0), but its run recorded `f5689420` at 15:55, so the follow-up was filed `(unreleased)` and the next release would version it with the wrong tag.

Today's reactions, in code:

- **Release trigger.** `state.write_release_trigger(s, db, source, after)` writes `release_triggers[<db>:<source>]` and remembers the source in `release_requested`, so each source writes at most once. It is called in `gitops._after_merge` before `bd_close` (target = base: `after` None; a merge into an integration branch: `after` = the change key) and in `specs._finish` for a change ticket closed without a change merge. All merge kinds that close a ticket (ticket into base, ticket into a change branch, change merge, mini change, bug batch, resolution) run `_after_merge`, from `do_merge`, `_finish_change_merge` or the crash recovery `finish_merged`.
- **Notifications.** `_after_merge(notify=("change-merged", msg))` for a change merge; `pipeline._info` for `pipeline-started` (4 sites), `pipeline-step`, `pipeline-finished`, `released`, `batch-chosen`; 17 other direct calls.
- **Journal.** `pipeline._journal` and `_journal_command` call `journal.append_pipeline` with type `pipeline` or `release-pipeline`, repo, run, change, step, outcome (`done`, `fail`, `resume`, `skip`, `restart`), command, exit, start, end and duration.
- **Follow-up.** The step `follow-up` (`pipeline._follow_up`) reads `## Workflow follow-up` of the archived `tasks.md` at the run's `commit`, files one `human-task` ticket, records an `(unreleased)` one in the pipeline entry's `unreleased` list, and in a run with a tag first versions the recorded tickets (`_follow_up_version`). A failure holds the run.

**No saving is claimed.** The change adds work: each published event writes `state.json` once to store it, once per subscriber mark and once to prune (ADR-0122 Decision 2). A pipeline step that wrote one journal line and sent one notification now also writes these outbox entries. The Workflow follow-up of the change measures it (median pass time, `state.json` size, outbox entries per day).

**Coverage of the candidate.** `beads-orch-s7a3` is covered **partially**. The notifications that report no domain event keep their inline calls until the step that gives them an event (Q1, F2 and later): `question`, `human-task`, `needs-human`, `ready-to-merge`, `merge-blocked`, `merge-blocked-env`, `approval-void`, `provider-paused`, `provider-resumed`, `message`, `restarted`, `ranking`, `batch-chosen`, `release-started`, `pipeline-close-check`, `gate-flaky`, `flaky-debt`.

Goals: the release trigger, the merge and run notifications, the pipeline journal lines and the Workflow follow-up react to domain events through subscribers; their inline call sites are removed; each merge kind writes exactly one trigger through one subscriber; the follow-up is keyed to the change merge commit and filed independent of the pipeline run.

Non-goals: notifications without a domain event; journal lines that are not unit transitions (agent, gate, `gate_discarded`, `bd-gc`, `bd-calls`; gate lines move with the `GateRunner` port); new event types; removing the `follow-up` step name or its order rule; the release merges and the merge-back (B3, `beads-orch-un4i`: they publish no `UnitMerged` yet, the parity matrix row stays an xfail); run records (C3, `beads-orch-yb73`: run events use the provisional version rule of ADR-0122 Decision 4).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/event-reactions`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/event-reactions). The ADDED requirements have the reserved ids REQ-599 to REQ-607 of the new capability `event-reactions`. Their index lines in the security requirements are a follow-up of the security architect.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-599 | The release trigger is written by one subscriber | event-reactions | ADDED |
| REQ-600 | Pipeline and release runs publish events | event-reactions | ADDED |
| REQ-601 | Merge and run notifications are sent by a subscriber | event-reactions | ADDED |
| REQ-602 | Pipeline journal lines are written by a subscriber | event-reactions | ADDED |
| REQ-603 | A change merge requests its Workflow follow-up | event-reactions | ADDED |
| REQ-604 | Requested follow-ups are filed each pass | event-reactions | ADDED |
| REQ-605 | A release versions the follow-ups it contains (modified by the change `event-reactions` of 2026-11-09 (`beads-orch-sum9m`)) | event-reactions | ADDED |
| REQ-606 | Follow-up state migrates once and the step stays valid (modified by the change `event-reactions` of 2026-11-09 (`beads-orch-sum9m`)) | event-reactions | ADDED |
| REQ-607 | No reaction is called inline | event-reactions | ADDED |
| REQ-585 | Merges, no-change closes and archives emit domain events (`UnitMerged.change`, `ChangeArchived` target and commit, `UnitClosed` outcome `finished`) | domain-events | MODIFIED |
| REQ-586 | The outbox keeps only recent and pending entries (a delivered entry also drops `data`) | domain-events | MODIFIED |
| REQ-515 | A flagged merge requests a release once (after the close, through `release-trigger`) | release-pipeline | MODIFIED |
| REQ-513 | A release run versions the unreleased follow-ups (replaced by REQ-605) | release-pipeline | REMOVED |
| REQ-520 | A follow-up names the release that already contains its change (kept by REQ-604 with the change merge commit) | change-pipeline | REMOVED |

The change pipeline also removes the unnumbered requirements "The follow-up step creates the Workflow follow-up after the release" (replaced by REQ-603 and REQ-604) and "A release versions the unreleased follow-ups" (replaced by REQ-605); their migration is REQ-606.

## Decision

### Decision 1: Reactions are subscribers in `app/reactions.py`, registered after `plugin-hooks`

`app/reactions.py` (new) holds `release_trigger`, `notifications`, `journal` and `follow_up`. `app/events.py` registers them after `plugin-hooks`, in this order:

> **Note (2026-11-07):** [ADR-0145](0145-flag-propagation.md) adds row 6, the subscriber `flag-propagation` on `UnitCreated` and `ChangePlanned`, registered after `follow-up`.

| Order | Subscriber | Events |
|---|---|---|
| 1 | `plugin-hooks` (ADR-0122) | `UnitMerged`, `UnitClosed` |
| 2 | `release-trigger` | `UnitMerged`, `UnitClosed` |
| 3 | `notifications` | `UnitMerged`, `UnitTransitioned`, `UnitClosed` |
| 4 | `journal` | `UnitTransitioned` |
| 5 | `follow-up` | `UnitMerged`, `ChangeArchived`, `UnitTransitioned` |

The registration order keeps REQ-584's order: the plugin hook `merged` runs before the merge notification. The subscribers live in `app`, which may import legacy modules (`state`, `notify`, `journal`, `config`); `services` may not.

Rejected: **subscribers in `services/`.** They need `config`, `notify` and `state`, which `services` may not import (ADR-0119 Decision 6); wrapping each in a port first would make this step a port step as well.

### Decision 2: A subscriber writes only durable requests and lines; the work that can fail stays in the pass

A subscriber gets each event at most once (ADR-0122). A subscriber that calls `bd` or runs git and fails would lose its reaction. So:

- `release-trigger` writes the trigger into `state.json` through `state._rewrite_state` (read the disk document, change the two sections, atomic replace), like `StateOutbox`. `release_triggers` and `release_requested` are in `_DICT_SECTIONS`, so the pass's later `save_state` adopts the new disk entries. The release pipeline sees the trigger at the next pass's state load.
- `follow-up` writes a request into the new section `follow_ups`. `pipeline.follow_ups(s)`, called once per pass, does the git reads and `bd` calls and retries a failure at the next pass.
- `notifications` and `journal` call `notify.event` and `journal.append_pipeline`, which already never raise into the caller.

Rejected: **writing the trigger into the pass's in-memory state.** A subscriber delivered after a restart has no pass state, and two code paths for one reaction is what A2 removes.

### Decision 3: The trigger is written after the close, from the event's row

`release-trigger` takes the ticket id from the event's `row` (`id`) and the flag from the row's metadata (`state.flagged`):

- `UnitMerged` with target = the repo's base → `after` None;
- `UnitMerged` into another branch with a non-empty `change` → `after` = `change`;
- `UnitMerged` otherwise → nothing (as today);
- `UnitClosed` with outcome `finished` → `after` None.

`write_release_trigger` keeps its at-most-once rule. Because `_publish_merged` runs after `bd_close`, a merge whose close fails writes no trigger; `finish_merged` closes it later and publishes then. What the release pipeline does with a trigger (`_collect_triggers`, the log `release <db>: flag of <id> ignored: no release pipeline`) is unchanged.

Rejected: **keeping the write before the close in `_after_merge` and only moving `specs._finish`.** It leaves two writers, the cause of `beads-orch-lrgb`.

### Decision 4: Event fields for the reactions

- `Event.data`: a read-only mapping from string to string, integer or null, default empty, stored in the record form beside `row`. `event_from_record` refuses any other value. A fully delivered entry drops `data` with `row` (REQ-586).
- `UnitMerged.change`: the change key `<db>:<folder>` of a merge into an integration branch or of a change merge, empty otherwise; `_publish_merged` sets it from `change_key`.
- `ChangeArchived.target` and `ChangeArchived.commit`: the branch the archive ticket merged into and its tip after the merge.
- `UnitClosed.outcome` gets the value `finished`: a change closed by `specs._finish` (unit `change:<db>:<name>`, row the change ticket) and a run end (unit `pipeline-run:<db>:<run>` or `release-run:<db>:<run>`). `plugin-hooks` keeps acting only on `unchanged`.

An older orch refuses a stored entry with the new fields as `events: skipped stored entry <key>: unknown event field` and never delivers it (REQ-586), which matches a rollback after a crash.

Rejected: **new event types (`StepFinished`, `Released`).** The candidate asks for subscribers of the A1 events; a run step is a transition of the run unit.

### Decision 5: Run events replace `_journal`, `_journal_command` and the run notifications

`pipeline._run_event(db, e, kind, before, after, **data)` publishes `UnitTransitioned` with `before` = step (or empty for a start), `after` = outcome, and `data` = `change`, `command`, `exit`, `start`, `end` (ISO), `message`, and for a sub-command `label`. It is published where `_journal`, `_journal_now`, `_journal_command` and the `pipeline-started`, `pipeline-step` and `released` `_info` calls are today; `_advance` publishes `UnitClosed` (outcome `finished`) for the run end. `released` carries `version`, `tag` and `changes` (the change names the notification lists today). A failed publish is logged as `<prefix> <db>: run event not published: <Type>` and never changes the run.

`journal` writes one line per `UnitTransitioned` of a run unit except `started` and `released`, with today's fields: type from the unit kind, step = `before` (plus `:<label>` for a sub-command). `notifications` builds today's texts from `data`: `pipeline-started` from `message`, `pipeline-step` for outcome `done` of a step (not of a sub-command), `pipeline-finished` from `UnitClosed`, `released` from `version`, `tag` and `changes`, and `change-merged` from a `UnitMerged` of a change unit.

Rejected: **keeping the journal lines inline and moving only the notifications.** The candidate names both, and one event per step feeds both.

### Decision 6: The follow-up is requested at the change merge and filed by the pass

`follow-up` records a request when an archived change reaches the base: a `UnitMerged` of unit `change:<db>:<name>` into the base, or a `ChangeArchived` whose `target` is the base (a repo without an integration branch). The request key is `<db>:<name>@<commit>`, the record `{db, name, change, commit, ticket: null, due: false, at}`, and the log line `follow-up: <change> requested at <commit12>`. It records nothing when the repo's change and release pipelines list no `follow-up` step or the repo keeps Spec Kit features.

`pipeline.follow_ups(s)` runs once per pass for every repo, whatever the state of its runs, and for each record:

- **Without a ticket:** read the section at `commit` as today; none → drop the record with today's log line (`follow-up: no Workflow follow-up in tasks.md`); else title it with the lowest tag that contains `commit` or `(unreleased)`, quote the section as today, create the ticket with `ensure_ticket` (key `follow-up:<name>:<commit>`), link it to the change ticket; a tagged ticket's record is dropped. A failure logs `follow-up: <name> not filed: <why>; retried next pass` and keeps the record.
- **With a ticket and `due`:** version it with today's rules (contained, earlier tag, already versioned, closed) and drop it; an unversioned title takes the earlier tag that contains its commit, while a title that already carries a version is only logged as released earlier; a record the tag does not contain loses `due`; a failure keeps `due` for the next pass.

A `UnitTransitioned` with `after` = `released` sets `due` on every ticketed record of its repo. The `released` notification lists the names of the ticketed records plus the run's own change, as today.

*Note (2026-11-09):* The spec text of REQ-605 (an unversioned title takes the lowest containing tag, a versioned title is only logged) now matches this decision. `beads-orch-x8a6v` put it into the code at `3f876a33`. The change is `event-reactions` of 2026-11-09 (`beads-orch-sum9m`).

Rejected: **filing the ticket inside the subscriber.** A `bd` failure would lose the follow-up for good (at most once), where today it holds and is retried.

### Decision 7: Migration and the `follow-up` step

At dispatcher start, before `app_events.drain()`, when `state.json` has no `follow_ups_migrated`: each pipeline entry's `unreleased` record becomes a ticketed record (a record without a commit counts as contained, REQ-513's rule; a record with a commit is `due`, so the next pass versions it with the lowest tag containing that commit, because a release made before the upgrade ran the old code and never marked it), and each change run that has a change name and has not passed its `follow-up` step gets a request at the run's `commit`. Then `unreleased` is emptied, `follow_ups_migrated` is set, and the log has `follow-up: migrated <n> records`.

The step `follow-up` keeps its name, its order rule and the `follow-up` feature's `configured` check, and is done at once with `follow-up: filed at the change merge`. The listing remains the opt-in.

*Note (2026-11-09):* The spec text of REQ-606 (a migrated record with a commit is due) now matches this decision. `beads-orch-x8a6v` put it into the code at `3f876a33`. The change is `event-reactions` of 2026-11-09 (`beads-orch-sum9m`).

Rejected: **removing the step.** It breaks every `orch.toml` that lists it, which needs an ADR and a `removed` fragment of its own.

### Decision 8: An AST guard for the moved call sites

`tests/unit/test_event_reactions_boundary.py` scans `src/beads_orch` and finds no call of `write_release_trigger` and no call of `append_pipeline` outside `app/reactions.py`, and no `notify.event`/`notify_event` call whose first argument is `change-merged`, `pipeline-started`, `pipeline-step`, `pipeline-finished` or `released` outside it. A finding names the module and line (REQ-607).

Rejected: **relying on review.** The three reaction sites drifted apart before (`beads-orch-lrgb`).

### What this amends

- [ADR-0119](0119-target-architecture.md) Decision 2: implemented for the release trigger, the merge and run notifications, the pipeline journal lines and the Workflow follow-up. The notifications listed under "Coverage" and the journal lines that are not unit transitions stay inline.
- [ADR-0122](0122-events-outbox.md): the event fields of Decision 7 gain `data`, `UnitMerged.change`, `ChangeArchived.target`/`commit` and the `UnitClosed` outcome `finished` (Decision 4 above); of Decision 6's list of reactions left inline, `notify` moves for `change-merged`, `pipeline-started`, `pipeline-step`, `pipeline-finished` and `released`.
- [ADR-0103](0103-release-pipeline.md) Decision 6 (and the writer list of Decision 3): the trigger has one writer, the subscriber `release-trigger`, and is written after the close, not before it; `specs._finish` publishes `UnitClosed` (outcome `finished`) instead of writing. Decision 5's follow-up versioning moves to the pass (REQ-605), with the change merge commit as the containment test.
- [ADR-0062](0062-workflow-followups.md) (and ADR-0073, which amended it): the Workflow follow-up is requested at the change merge, keyed to its commit, and filed by each pass; the `follow-up` step is only the opt-in and is done at once.

## Invariants

- **No push, branch moves only through `merge_into`:** untouched. No subscriber moves a ref or creates a tag; the follow-up worker only reads git (`ls-tree`, `show`, `tag --contains`) as the step does today.
- **A plugin hook never stops the loop:** kept and widened as in ADR-0122 Decision 5: the bus catches each subscriber; `follow_ups(s)` catches each record's failure.
- **Untrusted data:** the follow-up section stays quoted text with `> ` and masked controls; ticket rows and `data` are read only by the comparisons and text building of today. No value of `data` or of the follow-up section becomes a command or an argument.
- **Compatibility:** `orch.toml`, the result file, the hook names and arguments, the notification events and texts, and the journal line types and fields are unchanged. `state.json` gains the section `follow_ups` and the flag `follow_ups_migrated`.

## Consequences and risks

- **More `state.json` writes.** Each run event adds an outbox add, one mark per subscriber and a prune. Mitigation: the entries are small and pruned after 7 days; the Workflow follow-up measures pass time and `state.json` size. No saving is claimed.
- **Trigger seen one pass later.** The release run starts at the next pass instead of possibly the same one. The REQ-515 scenarios already say "at the next pass".
- **A delivery lost between mark and call** (crash) loses a notification or a journal line, as A1 accepted. The trigger and the follow-up request are written by one atomic replace each, right after the mark.
- **A failed follow-up no longer holds the run.** It is logged and retried each pass instead. An operator who relied on the hold sees the `not filed` log line; the Workflow follow-up checks that no such line stays for more than a day.
- **Security.** No new subprocess, git operation, push or plugin-loading path. The new parsed input is orch's own `state.json` (`follow_ups`, the event `data`); a bad stored entry is skipped and logged (ADR-0122 Decision 8). The threat-model and requirement-index lines are the security architect's follow-up; no new risk id is expected because the subscribers write only `state.json`, the journal and Beads tickets.

## Migration plan

No `orch.toml` change and no action for workspaces. The first dispatcher start migrates the follow-up records once (Decision 7).

New contract surface, for `docs/extending.md` and the state table of `docs/architecture.md`:

- state: the top-level section `follow_ups` (request key → record) and the flag `follow_ups_migrated`;
- events: the field `data` of every event, `UnitMerged.change`, `ChangeArchived.target` and `ChangeArchived.commit`; the `UnitClosed` outcome `finished`; the units `pipeline-run:<db>:<run>` and `release-run:<db>:<run>` as event units;
- subscribers: `release-trigger`, `notifications`, `journal`, `follow-up`;
- log lines: `follow-up: <change> requested at <commit12>`, `follow-up: <change> not filed: <why>; retried next pass`, `follow-up: migrated <n> records`, `<prefix> <db>: run event not published: <Type>`.

No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field, journal line type, notification event or dependency.

**Rollback:** an older orch ignores `follow_ups` and `follow_ups_migrated`, skips stored entries with the new fields, and files follow-ups from its step again for the runs that reach it; follow-ups already requested but not filed are then lost, and the operator files them from the archived `tasks.md`.

## Implementation guidance

Tickets follow `openspec/changes/event-reactions/tasks.md` (2.1 to 8.1). Signatures and data:

- `core/events.py`: `Event.data: Mapping[str, str | int | None]` (default empty, read-only, in the record form beside `row`); `UnitMerged.change: str = ""`; `ChangeArchived.target: str = ""`, `ChangeArchived.commit: str = ""`; `UnitClosed.outcome: Literal["merged", "unchanged", "finished"]`. `event_from_record` raises `ValueError` for a `data` value that is not a string, integer or null.
- `store/outbox.py`: a fully delivered entry drops `data` with `row`.
- `app/reactions.py` (new): `release_trigger(event: Event) -> None`, `notifications(event: Event) -> None`, `journal(event: Event) -> None`, `follow_up(event: Event) -> None`. State writes only through `state._rewrite_state`.
- `app/events.py`: registration in the order of Decision 1.
- `gitops.py`: `_after_merge` drops both `write_release_trigger` calls and the `notify` argument; `_publish_merged` sets `UnitMerged.change` and `ChangeArchived.target`/`commit`.
- `specs.py`: `_finish` publishes `UnitClosed(outcome="finished")` for `change:<db>:<name>` with the change ticket's row instead of writing the trigger.
- `pipeline.py`: `_run_event(db: str, e: dict[str, Any], kind: Kind, before: str, after: str, **data: str | int | None) -> None` replaces `_journal`, `_journal_now` and `_journal_command` and the `_info` calls for `pipeline-started`, `pipeline-step` and `released` (`_info` stays for `batch-chosen`); `_advance` publishes the run's `UnitClosed(outcome="finished")`; `follow_ups(s: dict[str, Any]) -> None`; `migrate_follow_ups(s: dict[str, Any]) -> int`; `_follow_up` returns `Outcome("done", "follow-up: filed at the change merge")`; `_released_changes` reads `follow_ups`; `unreleased` is no longer written.
- `state.py`: `follow_ups` joins `_DICT_SECTIONS`. Record: `{"db": str, "name": str, "change": str, "commit": str, "ticket": str | None, "due": bool, "at": str}` under key `<db>:<name>@<commit>`.
- `loop.py`: `pipeline.migrate_follow_ups(s)` before `app_events.drain()` at start; `pipeline.follow_ups(s)` once per pass.
- Error paths: a failed run-event publish logs `<prefix> <db>: run event not published: <Type>` and leaves the run unchanged; a failed follow-up filing or versioning logs and keeps the record (or its `due`) for the next pass; a subscriber's exception is caught by the bus (ADR-0122 Decision 5).
- Docs in the same changes: `docs/architecture.md` (module map row for `app/reactions.py`, the `follow_ups` state section), `docs/architecture-target.md` (A2 done), `docs/extending.md` (subscribers and their order), the guide pages `change-pipeline.md`, `notifications.md` and `run-journal.md`, the `follow-up` feature summary and a `changed` fragment.
- Tests: unit tests for the event fields and each subscriber with an in-memory outbox (`tests/unit/test_event_reactions.py`); integration tests with the fake `bd` and temporary git repos for each merge kind's trigger, the run events and journal lines, the follow-up flow and the migration, named `test_req<n>_…`; the AST guard `tests/unit/test_event_reactions_boundary.py`. `tests/e2e/test_pipeline_flow.py` and `tests/e2e/test_release_pipeline_flow.py` pass unchanged; a moved test keeps its assertion.
