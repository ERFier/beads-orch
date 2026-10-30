# Design

## Context

The decisions rely on these code facts (`src/beads_orch/pipeline.py`, `config.py`, `beads.py`, the fakes; ADR-0026, ADR-0050, ADR-0062):

- **The follow-up step today** (`_follow_up`, ADR-0062). It checks, in this order: no tag → `follow-up skipped: nothing released in this run`; no change name → `follow-up skipped: no change in this run`; not OpenSpec → `follow-up skipped: not an OpenSpec change`. Then it reads the archived `tasks.md` at `e["commit"]` with `git ls-tree` and `git show`, takes the section with `follow_up_section`, and builds the description with `follow_up_text(name, tag, run, path, commit, section)`. It creates `Workflow follow-up of <name> (<tag>)` with `bd_create(db, title, text, ["human-task"], 2, None, "task")`, links it `related` to the change ticket of the spec record, and is `done` with `created <id>`.
- **The config check.** `config._check_pipeline_table` refuses `follow-up` when no `release` comes before it: `steps: step 'follow-up' needs a release step before it`.
- **The doctor feature.** `pipeline.py` registers the feature `follow-up` (since `0.39.0`); it applies when a pipeline lists `release` and is configured when each such pipeline lists `follow-up`.
- **The run entry** `s["pipeline"][db]` is loaded field by field after a shape check (`_entry`). `_begin` resets the run's fields at the start of a run and keeps the repo's long-lived fields (`seen`, `queue`, `paused`, `proposed`). `proposed` is a capped list (`PROPOSED_MAX = 20`) of checked dicts.
- **A run's tag.** `e["tag"]` is set by `release`, or kept by `orch pipeline skip release` when the tag exists on the release merge (ADR-0050). A release that finds no fragment sets `nothing_released` and no tag.
- **Beads writes.** `beads.notes_append(db, tid, text)` runs `bd update <id> --append-notes <text>`. `beads.issue(db, tid)` reads one ticket with `bd show --json`. Neither fake `bd` (`tests/fakes/bd`, `tests/fakes/bd-go/main.go`) supports `update --title` yet; the real `bd` does.
- **This repo's workflow.** Since 2026-10-29, `steps = ["close-candidates", "propose", "plan"]`. For a change merge that should be released, the supervisor adds `release`, `command:install`, `restart-self` and `follow-up`.

Goals:
- Every merged OpenSpec change with a Workflow follow-up gets exactly one follow-up ticket, whether or not its run released.
- A ticket of a change that is not released yet says so. Once a release ships the change, the ticket names that version.
- A release after every change gives today's result.

Non-goals:
- orch acting on the follow-up's content.
- A Spec Kit counterpart.
- Reopening tickets a human closed.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirement gets the reserved id REQ-356 (class `spec`, from `orch-agent ids REQ-`). The MODIFIED requirements keep their ids: REQ-326 and REQ-327 (`change-pipeline`), REQ-341 (`workspace-doctor`). The ADR number ADR-0073 is reserved.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-326 | The follow-up step creates the Workflow follow-up after the release | change-pipeline | MODIFIED |
| REQ-327 | The follow-up step comes after the release step | change-pipeline | MODIFIED |
| REQ-341 | The built-in opt-in features are registered | workspace-doctor | MODIFIED |
| REQ-356 | A release versions the unreleased follow-ups | change-pipeline | ADDED |

The names of REQ-326 and REQ-327 stay unchanged, so their index lines and test names stay valid; their text says what changed.

## Decisions

### Decision 1: File at the change merge, marked `(unreleased)`

In a run without a tag, the step no longer skips. It goes through the other checks (change name, OpenSpec, archived `tasks.md`, section) as today. Then it creates the ticket with the title `Workflow follow-up of <name> (unreleased)`, the same labels (`human-task`), no parent, priority 2, type `task`, and the same `related` link.

`follow_up_text` takes `tag: str | None`. With `None`, its first line is:

```
Workflow follow-up of change <name>, merged at <commit[:12]> (pipeline run <run>), not released yet.
It ships with the next release; orch then adds the version to the title. Items for before the release can be done now.
```

The other header lines and the quoted section are unchanged. With a tag, the text is exactly today's.

*Rejected:*
- **Filing at the release, for every change archived since the previous tag** (the candidate's alternative). It needs the previous tag and a diff of the archive folder between two commits, which is more git reading and guessing (a change archived but reverted, a hand-made tag). It also files nothing for a change that is never released, though its pre-release items are due now.
- **Keeping the skip and filing later from the queue of merged changes.** The run entry keeps no list of earlier change merges; `seen` only names spec records, and adding the archive lookup per record at release time is the alternative above.
- **A ticket without a marker.** A human could not tell whether "after the release" items are due yet.

### Decision 2: Record unreleased tickets in the pipeline entry

The entry gets a long-lived field `unreleased`: a list of `{"ticket": <id>, "name": <change name>, "run": <run id>}`.

- The step appends a record right after `bd_create` of an `(unreleased)` ticket.
- `_entry` loads only items that are dicts with `ticket` passing `_id_or_none`, `name` passing `check_change_name`, and `run` a string matching the run id shape. Anything else is dropped. The list is cut to the last 50 (`UNRELEASED_MAX`). A record dropped by the cap is logged once as `pipeline <db>: follow-up: <id> no longer tracked`.
- `_begin` keeps the field, like `proposed`.
- Older versions ignore the field. A newer version reading an older state finds an empty list.

*Rejected:*
- **Finding the tickets in Beads by their title** (`(unreleased)` and label `human-task`). Titles are free text that humans and agents can write; any ticket with that title would get a version. The state is orch's own data.
- **A field in the spec record** (`s["specs"][<key>]`). A record exists only for planned folders, and the release would have to scan all of them.
- **Uncapped.** A workspace that never releases would grow the state without bound.

### Decision 3: A run with a tag versions every recorded ticket first

In a run with a tag, the step first works through `unreleased` in order, before any of its own checks:

- `beads.issue(db, id)`. A ticket that is `closed` is dropped from the record, with the log line `pipeline <db>: follow-up: <id> closed before <tag>, not versioned`.
- Otherwise one call `bd update <id> --title "Workflow follow-up of <name> (<tag>)" --append-notes "released as <tag> (pipeline run <run>)"` through a new helper `beads.title_set(db, tid, title, note)`. Then the record leaves the list, and the log has `pipeline <db>: follow-up: <id> versioned as <tag>`.
- A failing `bd show` or `bd update` is `fail` with `follow-up: <id> not versioned: <Type>`. Records already versioned have left the list, so `orch pipeline resume` versions only the rest. `orch pipeline skip follow-up` leaves the rest recorded for the next release.

Then the step handles its own change as in Decision 1 (with the version, so today's ticket). A run started by `orch pipeline start`, or in a Spec Kit repo, versions the recorded tickets and then skips its own follow-up with today's message. The step's `done` message is the message of its own part, as today.

The title and note use only the recorded `name` (checked again by `check_change_name`), the run's tag (`v` + `VERSION_RE`) and orch's run id. No text of the ticket is read back except its status.

*Rejected:*
- **Versioning in the `release` step** (from the candidate). `release` is a recorded, resumable sequence of git sub-steps (ADR-0050); a Beads write there adds a sub-step for a concern that is not the release. A pipeline without `follow-up` would also start writing tickets.
- **Reopening a closed ticket.** A human closed it on purpose; orch does not overrule that.
- **Versioning closed tickets too.** It writes into tickets nobody looks at; the log line is enough.
- **One `bd update` for the title and a second for the note.** A failure between the two leaves a versioned title without the note; one call keeps them together.

### Decision 4: At most one ticket per change merge

Before creating an `(unreleased)` ticket, the step looks for a record with the current run id. If one exists (a resume after the record was saved), it creates nothing and is done with `created <id>` of that record. A run with a tag files no record for its own change. The exposure of a crash between `bd_create` and the state save stays as in ADR-0062 (a visible duplicate).

*Rejected:* one record per change name. A folder merged twice is two change merges with possibly different sections; the run is the unit the pipeline already uses.

### Decision 5: `follow-up` needs `release` before it only when both are listed

`config._check_pipeline_table` refuses `follow-up` only when `steps` also lists `release` and `release` is not before it. The message is today's: `steps: step 'follow-up' needs a release step before it`. `steps = ["close-candidates", "follow-up", "propose", "plan"]` loads.

The doctor feature `follow-up` applies to every repo with a pipeline (`_pipeline_steps(cfg)` not empty) and is configured when every pipeline lists `follow-up`. The summary becomes "a repo pipeline lists the follow-up step"; the since version stays `0.39.0`.

*Rejected:*
- **Dropping the order check** (from the candidate). With `follow-up` before `release`, a releasing run would file its own change as `(unreleased)` and version it only at the next release. The order check keeps the result of a release after every change as today.
- **Keeping the feature tied to `release`.** A pipeline that releases on demand, like this repo's, would never be told about the step.

### Invariants

- **No push, tag, merge or branch move.** The step reads git objects, reads ticket status and creates or updates tickets.
- **Branches move only through `merge_into`.** Untouched.
- **Hooks never stop the loop.** Untouched. The step runs inside the per-repo `try`/`except` of `tick`; failures become holds.
- **Untrusted text.** The section text reaches only the ticket description, cleaned, quoted and cut as today. The new title and note are built only from the checked change name, the checked tag and the run id. The record holds only checked values.

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| **A human acts on post-release items of an `(unreleased)` ticket too early.** | The header says the change is not released and that the version is added at the release; the title says `(unreleased)`. |
| **A crash between `bd_create` and the state save creates a second ticket on resume.** | Same exposure as today (ADR-0062). The record is saved with the step's outcome; a duplicate is visible and harmless. |
| **A crash between `bd update` and the state save versions a ticket twice.** | The second update writes the same title and appends the same note again; harmless. |
| **A human retitles or relabels a recorded ticket.** | orch overwrites only the title at the release, from its own values. |
| **A workspace never releases.** | The record is capped at 50; dropped records are logged. |
| **More than one repo.** | The record is per repo entry; each repo's release versions only its own tickets. |
| **A repo upgrades with `release` and `follow-up` and a run that releases nothing.** | It now gets an `(unreleased)` ticket instead of a skip; the `changed` fragment says so. |

## Migration

None. Every configuration that loads today still loads. Without `follow-up` in `steps`, nothing changes. Old state has no `unreleased` field and reads as an empty list. Rollback reverts the change merge; an older orch ignores the field, and `(unreleased)` tickets then stay unversioned until a human closes them. A `steps` list with `follow-up` but without `release` must get `follow-up` removed before a downgrade, because an older orch refuses it at load (exit 2).
