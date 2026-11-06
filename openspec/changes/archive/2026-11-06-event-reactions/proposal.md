# Proposal

## Why

- **Step A2 of the approved rework.** The user approved the architecture rework on 2026-11-05 (~08:20 UTC, ADR-0119). ADR-0119 Decision 2 says the release trigger, notifications, journal lines and plugin hooks become subscribers of the domain events, and their inline call sites are removed. A1 (`beads-orch-2c40`, ADR-0122) built the outbox and moved only the plugin hooks `merged` and `closed_unchanged`. ADR-0122 Decision 6 leaves the rest to this step (`beads-orch-s7a3`).
- **The release trigger was missing on one merge path.** On 2026-11-05 the flagged change `prompt-budget` (epic `beads-orch-w3re`) merged into `develop` at 02:10:41 UTC (`59d4b744`) through its integration branch, and no release ran (bug `beads-orch-lrgb`). The fix put the write into `gitops._after_merge`. Today (develop, 2026-11-06, `grep`) `state.write_release_trigger` is still called at 3 sites in 2 modules: 2 in `gitops._after_merge`, 1 in `specs._finish` (a change closed without a change merge).
- **Reactions are called inline.** `notify.event` is called at 22 sites in 6 modules, one of them `pipeline._info`, which 8 more sites call. `journal.append_pipeline` is called at 2 sites in `pipeline.py`: `_journal` (called at 4 places, one of them `_journal_now`, called at 5) and `_journal_command` (called at 2). There is no journal line for a merge; the only merge-related line, `gate_discarded`, records a gate result, not a merge.
- **Follow-ups wait for the pipeline (scope notes of the user on the candidate, 2026-11-05).** The `follow-up` step files a change's Workflow follow-up only when the change pipeline's run reaches it, in order behind `propose` and `plan`. With four changes merged during a pause, the follow-ups of `work-limits` (v0.52.0), `flaky-debt` and `propose-free-slot` (v0.53.0) waited hours; a paused pipeline holds them completely. The run also takes the base head at its own start as `commit`, not the change merge commit: on taizo, `work-limits` merged at `e1ada9c2` (v0.52.0), but its run recorded `f5689420` at 15:55, so the follow-up was filed `(unreleased)` and the next release would version it with the wrong tag.

**No saving is claimed.** The change adds work: each published event writes `state.json` once to store it, once per subscriber mark and once to prune (ADR-0122 Decision 2). A pipeline step that wrote one journal line and sent one notification now also writes these outbox entries. The Workflow follow-up measures it.

Candidates: beads-orch-s7a3

Coverage: beads-orch-s7a3 partial: the notifications that report no domain event (`question`, `human-task`, `needs-human`, `ready-to-merge`, `merge-blocked`, `merge-blocked-env`, `approval-void`, `provider-paused`, `provider-resumed`, `message`, `restarted`, `ranking`, `batch-chosen`, `release-started`, `pipeline-close-check`, `gate-flaky`, `flaky-debt`) keep their inline calls until the step that gives them an event (Q1, F2 and later)

## What Changes

- **One release-trigger subscriber (REQ-599).** The subscriber `release-trigger` writes the trigger of a flagged ticket on `UnitMerged`: into the base with no `after`, into an integration branch with the change as `after`. On `UnitClosed` with outcome `finished` (a change closed without a change merge) it writes the change ticket's trigger. `gitops._after_merge` and `specs._finish` no longer call `write_release_trigger`. The trigger is written after the close, not before it, and becomes visible to the release pipeline at the next pass.
- **Run events (REQ-600).** The change and release pipelines publish events where they journal or notify today: `UnitTransitioned` for a run start (`after` = `started`), each step result and each sub-command, the release step's `released`, and `UnitClosed` (outcome `finished`) for a run end. The unit is `pipeline-run:<db>:<run>` or `release-run:<db>:<run>`. The step's fields (change, command, exit, start, end, message, version, tag) go into the new event field `data`.
- **Notification subscriber (REQ-601).** The subscriber `notifications` sends `change-merged`, `pipeline-started`, `pipeline-step`, `pipeline-finished` and `released` from these events, with today's texts, subjects and order. The other notification events keep their inline calls (Coverage).
- **Journal subscriber (REQ-602).** The subscriber `journal` writes the `pipeline` and `release-pipeline` lines from the run events, with today's fields. No merge line is added.
- **Follow-up on the change merge (REQ-603 to REQ-605).** The subscriber `follow-up` records a follow-up request when an archived change reaches the base: on the change merge's `UnitMerged`, or on `ChangeArchived` when the archive ticket merged into the base. The request holds the merge commit. Each pass files the requested follow-ups, independent of the run, its order and its pause, and retries a failure at the next pass. A `released` event marks the recorded follow-ups for versioning; each pass versions those whose merge commit the tag contains. A repo opts in as today, by listing `follow-up` in its change or release pipeline.
- **Migration (REQ-606).** The `follow-up` step stays a valid step name and is done at once. Once, at dispatcher start, orch moves the `unreleased` records of each pipeline entry into the new section, and records a request for a run that has a change and has not passed its `follow-up` step yet.
- **No inline reaction (REQ-607).** An AST test in the gate finds no call of `write_release_trigger`, `append_pipeline` or `notify.event` with the moved event names outside their subscribers.
- **Events.** `Event` gets the read-only field `data` (dropped with `row` once delivered). `UnitMerged` gets `change` (the change key, empty when none). `ChangeArchived` gets `target` and `commit` (REQ-585, REQ-586 modified).
- **Docs.** ADR-0129, `docs/architecture.md`, `docs/architecture-target.md` (A2 done), `docs/extending.md` (the subscribers), the guide pages `change-pipeline.md`, `notifications.md` and `run-journal.md`, the `follow-up` feature registration and a `changed` fragment.

New:
- state: the top-level section `follow_ups` (request key → record) and the flag `follow_ups_migrated`;
- events: the field `data` of every event, `UnitMerged.change`, `ChangeArchived.target` and `ChangeArchived.commit`; the `UnitClosed` outcome `finished`; the units `pipeline-run:<db>:<run>` and `release-run:<db>:<run>` as event units;
- subscribers: `release-trigger`, `notifications`, `journal`, `follow-up`;
- log lines: `follow-up: <change> requested at <commit12>`, `follow-up: <change> not filed: <why>; retried next pass`, `follow-up: migrated <n> records`.

No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field, journal line type, notification event or dependency.

Out of scope:
- The notifications listed under Coverage; each moves with the step that gives it a domain event (ADR-0122 Decision 6).
- The journal's agent, gate, `gate_discarded`, `bd-gc` and `bd-calls` lines: they record runs and measurements, not unit transitions. Gate lines move with the `GateRunner` port.
- Removing the `follow-up` step name or its order rule (REQ: "The follow-up step comes after the release step"): that changes `orch.toml` and needs its own ADR.
- The release merges and the merge-back (B3, `beads-orch-un4i`): they publish no `UnitMerged` yet; the parity matrix row stays an xfail.
- Unit records for runs (C3, `beads-orch-yb73`): run events use the provisional version rule of ADR-0122 Decision 4.

## Capabilities

### New Capabilities

- `event-reactions`:
  - The release trigger is written by one subscriber (REQ-599).
  - Pipeline and release runs publish events (REQ-600).
  - Merge and run notifications are sent by a subscriber (REQ-601).
  - Pipeline journal lines are written by a subscriber (REQ-602).
  - A change merge requests its Workflow follow-up (REQ-603).
  - Requested follow-ups are filed each pass (REQ-604).
  - A release versions the follow-ups it contains (REQ-605).
  - Follow-up state migrates once; the step stays valid (REQ-606).
  - No reaction is called inline (REQ-607).

### Modified Capabilities

- `domain-events`: REQ-585 (merges, no-change closes and archives emit events: `UnitMerged.change`, `ChangeArchived` with target and commit, `UnitClosed` with outcome `finished` for a change closed without a change merge) and REQ-586 (a delivered entry also drops `data`).
- `release-pipeline`: REQ-515 (a flagged change ticket requests its release after its close, through the subscriber). REMOVED: REQ-513 "A release run versions the unreleased follow-ups" (replaced by REQ-605).
- `change-pipeline`: REMOVED "The follow-up step creates the Workflow follow-up after the release", "A release versions the unreleased follow-ups" and REQ-520 "A follow-up names the release that already contains its change" (replaced by REQ-603 to REQ-606).

## Impact

- **Code:**
  - `core/events.py`: `data`, `UnitMerged.change`, `ChangeArchived.target`/`commit`, the record form.
  - `store/outbox.py`: drops `data` with `row`.
  - `app/events.py`: registers the subscribers in the order `plugin-hooks`, `release-trigger`, `notifications`, `journal`, `follow-up`.
  - `app/reactions.py` (new): the four subscribers; they write state only through `state._rewrite_state`.
  - `gitops.py`: `_after_merge` drops the trigger write and the `notify` argument; `_publish_merged` fills the new fields.
  - `specs.py`: `_finish` publishes `UnitClosed` (outcome `finished`) instead of writing the trigger.
  - `pipeline.py`: `_journal`, `_journal_command`, the run start, `_advance`, the step result and `_release` publish run events; `_follow_up` is done at once; `follow_ups(s)` files and versions; the migration; `_released_changes` reads `follow_ups`.
  - `state.py`: `follow_ups` joins `_DICT_SECTIONS`.
  - `loop.py`: calls the migration before `app_events.drain()` and `pipeline.follow_ups(s)` once per pass.
- **Tests:** unit tests for the event fields and the subscribers with an in-memory outbox; integration tests for each merge kind's trigger, the run events, the follow-up flow and the migration; the AST guard. Existing tests of the moved paths keep their assertions.
- **Invariants:** no push, no branch move and no tag is added; a subscriber writes only `state.json`, Beads tickets and the journal. A subscriber never stops the loop (ADR-0122 Decision 5). The Workflow follow-up section stays quoted untrusted text.
