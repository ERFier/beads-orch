# Design

## Context

A1 (ADR-0122) built the outbox: `core/events.py` (six event types, `row`, the record form), `services/events.py` (`SubscriberRegistry`, `EventBus`), `store/outbox.py` (`StateOutbox` over the `outbox` section of `state.json`) and `app/events.py` (the process-wide bus with one subscriber, `plugin-hooks`). Events are published today only by `gitops._publish_merged` (`UnitMerged`, `UnitClosed` outcome `merged`, `ChangeArchived`) and by `kinds` for a no-change close (`UnitClosed` outcome `unchanged`). `publish` stores the entries and drains at once, so a subscriber runs inside the publishing call unless the store fails or the dispatcher stops first.

Today's reactions:

- **Release trigger.** `state.write_release_trigger(s, db, source, after)` writes `release_triggers[<db>:<source>]` and remembers the source in `release_requested`, so each source writes at most once. It is called in `gitops._after_merge` before `bd_close` (target = base: `after` None; a merge into an integration branch: `after` = the change key) and in `specs._finish` for a change ticket closed without a change merge. All merge kinds that close a ticket (ticket into base, ticket into a change branch, change merge, mini change, bug batch, resolution) run `_after_merge`, from `do_merge`, `_finish_change_merge` or the crash recovery `finish_merged`.
- **Notifications.** `_after_merge(notify=("change-merged", msg))` for a change merge; `pipeline._info` for `pipeline-started` (4 sites), `pipeline-step`, `pipeline-finished`, `released`, `batch-chosen`; 17 other direct calls.
- **Journal.** `pipeline._journal` and `_journal_command` call `journal.append_pipeline` with type `pipeline` or `release-pipeline`, repo, run, change, step, outcome (`done`, `fail`, `resume`, `skip`, `restart`), command, exit, start, end and duration.
- **Follow-up.** The step `follow-up` (`pipeline._follow_up`) reads `## Workflow follow-up` of the archived `tasks.md` at the run's `commit`, files one `human-task` ticket, records an `(unreleased)` one in the pipeline entry's `unreleased` list, and in a run with a tag first versions the recorded tickets (`_follow_up_version`). A failure holds the run.

## Goals / Non-Goals

**Goals:** the release trigger, the merge and run notifications, the pipeline journal lines and the Workflow follow-up react to domain events through subscribers; their inline call sites are removed; each merge kind writes exactly one trigger through one subscriber; the follow-up is keyed to the change merge commit and filed independent of the pipeline run.

**Non-Goals:** notifications without a domain event; journal lines that are not unit transitions; new event types; removing the `follow-up` step name; the release merges (B3); run records (C3).

## Decisions

### Decision 1: Reactions are subscribers in `app/reactions.py`, registered after `plugin-hooks`

`app/reactions.py` (new) holds `release_trigger`, `notifications`, `journal` and `follow_up`. `app/events.py` registers them after `plugin-hooks`, in this order: `release-trigger` (`UnitMerged`, `UnitClosed`), `notifications` (`UnitMerged`, `UnitTransitioned`, `UnitClosed`), `journal` (`UnitTransitioned`), `follow-up` (`UnitMerged`, `ChangeArchived`, `UnitTransitioned`). The registration order keeps REQ-584's order: the plugin hook `merged` runs before the merge notification. The subscribers live in `app`, which may import legacy modules (`state`, `notify`, `journal`, `config`); `services` may not.

Rejected: subscribers in `services/`. They need `config`, `notify` and `state`, which `services` may not import (ADR-0119 Decision 6); wrapping each in a port first would make this step a port step as well.

### Decision 2: A subscriber writes only durable requests and lines; the work that can fail stays in the pass

A subscriber gets each event at most once (ADR-0122). A subscriber that calls `bd` or runs git and fails would lose its reaction. So:

- `release-trigger` writes the trigger into `state.json` through `state._rewrite_state` (read the disk document, change the two sections, atomic replace), like `StateOutbox`. `release_triggers` and `release_requested` are in `_DICT_SECTIONS`, so the pass's later `save_state` adopts the new disk entries. The release pipeline sees the trigger at the next pass's state load.
- `follow-up` writes a request into the new section `follow_ups`. `pipeline.follow_ups(s)`, called once per pass, does the git reads and `bd` calls and retries a failure at the next pass.
- `notifications` and `journal` call `notify.event` and `journal.append_pipeline`, which already never raise into the caller.

Rejected: writing the trigger into the pass's in-memory state. A subscriber delivered after a restart has no pass state, and two code paths for one reaction is what A2 removes.

### Decision 3: The trigger is written after the close, from the event's row

`release-trigger` takes the ticket id from the event's `row` (`id`) and the flag from the row's metadata (`state.flagged`). On `UnitMerged`: target = the repo's base → `after` None; else a non-empty `change` → `after` = `change`; else nothing (as today). On `UnitClosed` with outcome `finished` → `after` None. `write_release_trigger` keeps its at-most-once rule. Because `_publish_merged` runs after `bd_close`, a merge whose close fails writes no trigger; `finish_merged` closes it later and publishes then. What the release pipeline does with a trigger (`_collect_triggers`, the log `release <db>: flag of <id> ignored: no release pipeline`) is unchanged.

Rejected: keeping the write before the close in `_after_merge` and only moving `specs._finish`. It leaves two writers, the cause of `beads-orch-lrgb`.

### Decision 4: Event fields for the reactions

- `Event.data`: a read-only mapping from string to string, integer or null, default empty, stored in the record form beside `row`. `event_from_record` refuses any other value. A fully delivered entry drops `data` with `row` (REQ-586).
- `UnitMerged.change`: the change key `<db>:<folder>` of a merge into an integration branch or of a change merge, empty otherwise; `_publish_merged` sets it from `change_key`.
- `ChangeArchived.target` and `ChangeArchived.commit`: the branch the archive ticket merged into and its tip after the merge.
- `UnitClosed.outcome` gets the value `finished`: a change closed by `specs._finish` (unit `change:<db>:<name>`, row the change ticket) and a run end (unit `pipeline-run:<db>:<run>` or `release-run:<db>:<run>`). `plugin-hooks` keeps acting only on `unchanged`.

An older orch refuses a stored entry with the new fields as `events: skipped stored entry <key>: unknown event field` and never delivers it (REQ-586), which matches a rollback after a crash.

Rejected: new event types (`StepFinished`, `Released`). The candidate asks for subscribers of the A1 events; a run step is a transition of the run unit.

### Decision 5: Run events replace `_journal`, `_journal_command` and the run notifications

`pipeline._run_event(db, e, kind, before, after, **data)` publishes `UnitTransitioned` with `before` = step (or empty for a start), `after` = outcome, and `data` = `change`, `command`, `exit`, `start`, `end` (ISO), `message`, and for a sub-command `label`. It is published where `_journal`, `_journal_now`, `_journal_command` and the `pipeline-started`, `pipeline-step` and `released` `_info` calls are today; `_advance` publishes `UnitClosed` (outcome `finished`) for the run end. `released` carries `version`, `tag` and `changes` (the change names the notification lists today). A failed publish is logged as `<prefix> <db>: run event not published: <Type>` and never changes the run.

`journal` writes one line per `UnitTransitioned` of a run unit except `started` and `released`, with today's fields: type from the unit kind, step = `before` (plus `:<label>` for a sub-command). `notifications` builds today's texts from `data`: `pipeline-started` from `message`, `pipeline-step` for outcome `done` of a step (not of a sub-command), `pipeline-finished` from `UnitClosed`, `released` from `version`, `tag` and `changes`, and `change-merged` from a `UnitMerged` of a change unit.

Rejected: keeping the journal lines inline and moving only the notifications. The candidate names both, and one event per step feeds both.

### Decision 6: The follow-up is requested at the change merge and filed by the pass

`follow-up` records a request when an archived change reaches the base: a `UnitMerged` of unit `change:<db>:<name>` into the base, or a `ChangeArchived` whose `target` is the base (a repo without an integration branch). The request key is `<db>:<name>@<commit>`, the record `{db, name, change, commit, ticket: null, due: false, at}`. It records nothing when the repo's change and release pipelines list no `follow-up` step or the repo keeps Spec Kit features.

`pipeline.follow_ups(s)` runs once per pass for every repo, whatever the state of its runs, and for each record:

- without a ticket: read the section at `commit` as today; none → drop the record with today's log line; else title it with the lowest tag that contains `commit` or `(unreleased)`, quote the section as today, create the ticket with `ensure_ticket` (key `follow-up:<name>:<commit>`), link it to the change ticket; a tagged ticket's record is dropped. A failure logs `follow-up: <name> not filed: <why>; retried next pass` and keeps the record.
- with a ticket and `due`: version it with today's rules (contained, earlier tag, already versioned, closed) and drop it; a record the tag does not contain loses `due`; a failure keeps `due` for the next pass.

A `UnitTransitioned` with `after` = `released` sets `due` on every ticketed record of its repo. The `released` notification lists the names of the ticketed records plus the run's own change, as today.

Rejected: filing the ticket inside the subscriber. A `bd` failure would lose the follow-up for good (at most once), where today it holds and is retried.

### Decision 7: Migration and the `follow-up` step

At dispatcher start, before `app_events.drain()`, when `state.json` has no `follow_ups_migrated`: each pipeline entry's `unreleased` record becomes a ticketed record (a record without a commit counts as contained, REQ-513's rule), and each change run that has a change name and has not passed its `follow-up` step gets a request at the run's `commit`. Then `unreleased` is emptied, `follow_ups_migrated` is set, and the log has `follow-up: migrated <n> records`.

The step `follow-up` keeps its name, its order rule and the `follow-up` feature's `configured` check, and is done at once with `follow-up: filed at the change merge`. The listing remains the opt-in.

Rejected: removing the step. It breaks every `orch.toml` that lists it, which needs an ADR and a `removed` fragment of its own.

### Decision 8: An AST guard for the moved call sites

`tests/unit/test_event_reactions.py` scans `src/beads_orch` and finds no call of `write_release_trigger` and no call of `append_pipeline` outside `app/reactions.py`, and no `notify.event`/`notify_event` call whose first argument is `change-merged`, `pipeline-started`, `pipeline-step`, `pipeline-finished` or `released` outside it.

Rejected: relying on review. The three reaction sites drifted apart before (`beads-orch-lrgb`).

## Invariants

- **No push, branch moves only through `merge_into`:** untouched. No subscriber moves a ref or creates a tag; the follow-up worker only reads git (`ls-tree`, `show`, `tag --contains`) as the step does today.
- **A plugin hook never stops the loop:** kept and widened as in ADR-0122 Decision 5: the bus catches each subscriber; `follow_ups(s)` catches each record's failure.
- **Untrusted data:** the follow-up section stays quoted text with `> ` and masked controls; ticket rows and `data` are read only by the comparisons and text building of today.

## Risks / Trade-offs

- **More `state.json` writes.** Each run event adds an outbox add, one mark per subscriber and a prune. Mitigation: the entries are small and pruned after 7 days; the Workflow follow-up measures pass time and `state.json` size.
- **Trigger seen one pass later.** The release run starts at the next pass instead of possibly the same one. The REQ-515 scenarios already say "at the next pass".
- **A delivery lost between mark and call** (crash) loses a notification or a journal line, as A1 accepted. The trigger and the follow-up request are written by one atomic replace each, right after the mark.

## Migration Plan

No `orch.toml` change. The first dispatcher start migrates the follow-up records once. Rollback: an older orch ignores `follow_ups` and `follow_ups_migrated`, skips stored entries with the new fields, and files follow-ups from its step again for the runs that reach it; follow-ups already requested but not filed are then lost, and the operator files them from the archived `tasks.md`.
