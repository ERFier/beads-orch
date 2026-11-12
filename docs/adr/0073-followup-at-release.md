# ADR-0073: The `follow-up` step files at the change merge and the release adds the version

Status: Accepted · Date: 2026-10-29 · Ticket `beads-orch-kfbx` · Spec `openspec/changes/followup-at-release` · Amends ADR-0062 (Decision 2 "Only after a real release" and the config check) · Builds on ADR-0026 (change pipeline, step kinds), ADR-0050 (release sub-steps, `nothing_released`, skip keeps tag)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Superseded by [ADR-0129](0129-event-reactions.md) (D1, D2, D3, D4): filed by the pass at the change merge; unreleased -> follow_ups; only D5 survives. Amended by [ADR-0103](0103-release-pipeline.md) (D3): release versions only follow-ups whose commit the tag contains.

Amended by ADR-0103 (Decision 5, 2026-11-03): a run with a tag versions only the recorded `(unreleased)` tickets whose `commit` is an ancestor of the tag (a record without `commit` counts as contained), and a change run without a tag titles its follow-up with the lowest existing `v<x>.<y>.<z>` tag that contains its commit.

## Context

- **This repo no longer releases after every change.** On 2026-10-29 the user moved beads-orch from a release after every change merge to releases on demand (a stability fix, else about one a day). `[repos.beads-orch.pipeline] steps` is now `["close-candidates", "propose", "plan"]`. For a change merge that should be released, the supervisor puts `release`, `command:install`, `restart-self` and `follow-up` back by hand.
- **The follow-ups of unreleased change merges are lost.** The `follow-up` step (ADR-0062, `pipeline._follow_up`) files a ticket only for the change of its own run, and only when that run has a tag. It checks, in this order: no tag → `follow-up skipped: nothing released in this run`; no change name → `follow-up skipped: no change in this run`; not OpenSpec → `follow-up skipped: not an OpenSpec change`. Then it reads the archived `tasks.md` at `e["commit"]` with `git ls-tree` and `git show`, takes the section with `follow_up_section`, builds the description with `follow_up_text(name, tag, run, path, commit, section)`, creates `Workflow follow-up of <name> (<tag>)` with `bd_create(db, title, text, ["human-task"], 2, None, "task")`, links it `related` to the change ticket of the spec record and is `done` with `created <id>`. So when a release combines several changes, only the last one's follow-up is filed; the Workflow follow-ups of every change merged in a run without a release are never filed, although their post-release items become due at the next release.
- **The config check and the doctor feature tie the step to `release`.** `config._check_pipeline_table` refuses `follow-up` when no `release` comes before it (`steps: step 'follow-up' needs a release step before it`). The doctor feature `follow-up` (since `0.39.0`) applies only to pipelines that list `release`.
- **The lost sections carry real checks.** The Workflow follow-ups of `host-in-journal` (name the host, check the journal fields after the first gates) and `notification-routing` (check the released notification) are post-release checks. The supervisor filed them by hand. Losing them silently undoes ADR-0062 for every workspace that does not release after each change.
- **No saving is claimed.** The change makes sure no follow-up is lost; it claims no time saving.
- **Code facts the decisions rely on.** The run entry `s["pipeline"][db]` is loaded field by field after a shape check (`_entry`). `_begin` resets the run's fields at the start of a run and keeps the repo's long-lived fields (`seen`, `queue`, `paused`, `proposed`); `proposed` is a capped list (`PROPOSED_MAX = 20`) of checked dicts. A run id is `uuid.uuid4().hex[:12]`. `e["tag"]` is set by `release`, or kept by `orch pipeline skip release` when the tag exists on the release merge (ADR-0050); a release without a fragment sets `nothing_released` and no tag. `beads.notes_append(db, tid, text)` runs `bd update <id> --append-notes <text>`; `beads.issue(db, tid)` reads one ticket with `bd show --json`. Neither fake `bd` (`tests/fakes/bd`, `tests/fakes/bd-go/main.go`) supports `update --title` yet; the real `bd` does.

This ADR takes the candidate `beads-orch-kfbx` in its preferred form: file at the change merge, add the version at the release.

Goals: every merged OpenSpec change with a Workflow follow-up gets exactly one follow-up ticket, whether or not its run released; a ticket of a change not released yet says so, and once a release ships the change the ticket names that version; a release after every change gives today's result. Non-goals: orch acting on the follow-up's content (orch never edits `orch.toml`; closing candidates stays the `close-candidates` step); a Spec Kit counterpart of the section; reopening tickets a human closed; changing this repo's `orch.toml` before the release that ships the change (Workflow follow-up of the change's `tasks.md`).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirement has the reserved id REQ-356 (class `spec`); the MODIFIED requirements keep their ids and names, so their index lines and test names stay valid.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-326 | The follow-up step creates the Workflow follow-up after the release | change-pipeline | MODIFIED |
| REQ-327 | The follow-up step comes after the release step | change-pipeline | MODIFIED |
| REQ-341 | The built-in opt-in features are registered | workspace-doctor | MODIFIED |
| REQ-356 | A release versions the unreleased follow-ups | change-pipeline | ADDED |

## Decision

### Decision 1: File at the change merge, marked `(unreleased)` (REQ-326)

In a run without a tag the step no longer skips. It goes through the other checks (change name, OpenSpec, archived `tasks.md`, section) as today, then creates the ticket `Workflow follow-up of <name> (unreleased)` with the same label (`human-task`), no parent, priority 2, type `task`, and the same `related` link.

`follow_up_text` takes `tag: str | None`. With `None` its first line is:

```
Workflow follow-up of change <name>, merged at <commit[:12]> (pipeline run <run>), not released yet.
It ships with the next release; orch then adds the version to the title. Items for before the release can be done now.
```

The other header lines and the quoted section are unchanged. With a tag the text is exactly today's.

Rejected:

- **Filing at the release, for every change archived since the previous tag** (the candidate's alternative). It needs the previous tag and a diff of the archive folder between two commits: more git reading and guessing (a change archived but reverted, a hand-made tag). It also files nothing for a change that is never released, though its pre-release items are due now.
- **Keeping the skip and filing later from the queue of merged changes.** The run entry keeps no list of earlier change merges; `seen` only names spec records, and an archive lookup per record at release time is the alternative above.
- **A ticket without a marker.** A human could not tell whether the "after the release" items are due yet.

### Decision 2: Record unreleased tickets in the pipeline entry

The entry `s["pipeline"][<db>]` gets a long-lived field `unreleased`: a list of `{"ticket": <id>, "name": <change name>, "run": <run id>}`.

- The step appends a record right after `bd_create` of an `(unreleased)` ticket.
- `_entry` loads only items that are dicts whose `ticket` passes `_id_or_none`, whose `name` passes `check_change_name`, and whose `run` is a string of the run id shape (12 lowercase hex characters). Anything else is dropped. The list is cut to the last 50 (`UNRELEASED_MAX = 50`); a record dropped by the cap is logged once as `pipeline <db>: follow-up: <id> no longer tracked`.
- `_begin` keeps the field, like `proposed`.
- Older versions ignore the field; a newer version reading older state finds an empty list.

Rejected:

- **Finding the tickets in Beads by their title** (`(unreleased)` and label `human-task`). Titles are free text that humans and agents can write; any ticket with that title would get a version. The state is orch's own data.
- **A field in the spec record** (`s["specs"][<key>]`). A record exists only for planned folders, and the release would have to scan all of them.
- **Uncapped.** A workspace that never releases would grow the state without bound.

### Decision 3: A run with a tag versions every recorded ticket first (REQ-356)

In a run with a tag, the step first works through `unreleased` in order, before any of its own checks:

- `beads.issue(db, id)`. A ticket that is `closed` is dropped from the record with the log line `pipeline <db>: follow-up: <id> closed before <tag>, not versioned`; it is not reopened.
- Otherwise one call `bd update <id> --title "Workflow follow-up of <name> (<tag>)" --append-notes "released as <tag> (pipeline run <run>)"` through a new helper `beads.title_set(db, tid, title, note)`. The record then leaves the list and the log has `pipeline <db>: follow-up: <id> versioned as <tag>`.
- A failing `bd show` or `bd update` is `fail` with `follow-up: <id> not versioned: <Type>`. Records already versioned have left the list, so `orch pipeline resume` versions only the rest. `orch pipeline skip follow-up` leaves the rest recorded for the next release.

Then the step handles its own change as in Decision 1, with the version, so it files today's ticket. A run started by `orch pipeline start`, or in a Spec Kit repo, versions the recorded tickets and then skips its own follow-up with today's message. The step's `done` message is the message of its own part, as today.

The title and note use only the recorded `name` (checked again by `check_change_name`), the run's tag (`v` + `VERSION_RE`) and orch's run id. Nothing of the ticket is read back except its status.

Rejected:

- **Versioning in the `release` step** (from the candidate). `release` is a recorded, resumable sequence of git sub-steps (ADR-0050); a Beads write there adds a sub-step for a concern that is not the release, and a pipeline without `follow-up` would start writing tickets.
- **Reopening a closed ticket.** A human closed it on purpose; orch does not overrule that.
- **Versioning closed tickets too.** It writes into tickets nobody looks at; the log line is enough.
- **One `bd update` for the title and a second for the note.** A failure between the two leaves a versioned title without the note; one call keeps them together.

### Decision 4: At most one ticket per change merge

Before creating an `(unreleased)` ticket, the step looks for a record with the current run id. If one exists (a resume after the record was saved), it creates nothing and is done with `created <id>` of that record. A run with a tag files no record for its own change. The exposure of a crash between `bd_create` and the state save stays as in ADR-0062 (a visible duplicate).

Rejected: one record per change name. A folder merged twice is two change merges with possibly different sections; the run is the unit the pipeline already uses.

### Decision 5: `follow-up` needs `release` before it only when both are listed (REQ-327, REQ-341)

`config._check_pipeline_table` refuses `follow-up` only when `steps` also lists `release` and `release` is not before it. The message is today's: `steps: step 'follow-up' needs a release step before it`. `steps = ["close-candidates", "follow-up", "propose", "plan"]` loads.

The doctor feature `follow-up` applies to every repo with a pipeline (`_pipeline_steps(cfg)` not empty) and is configured when every pipeline lists `follow-up`. Its summary becomes "a repo pipeline lists the follow-up step"; the since version stays `0.39.0`.

Rejected:

- **Dropping the order check** (from the candidate). With `follow-up` before `release`, a releasing run would file its own change as `(unreleased)` and version it only at the next release. The order check keeps the result of a release after every change as today.
- **Keeping the feature tied to `release`.** A pipeline that releases on demand, like this repo's, would never be told about the step.

### Invariants

- **No push, tag, merge or branch move.** The step reads git objects, reads ticket status and creates or updates tickets.
- **Branches move only through `merge_into`.** Untouched.
- **Hooks never stop the loop.** Untouched. The step runs inside the per-repo `try`/`except` of `tick`; failures become holds.
- **Untrusted text.** The section text reaches only the ticket description, cleaned, quoted and cut as today. The new title and note are built only from the checked change name, the checked tag and the run id. The record holds only checked values.

## Implementation guidance

- `src/beads_orch/pipeline.py`:
  - `UNRELEASED_MAX = 50` next to `PROPOSED_MAX`; `_entry` loads `unreleased` as in Decision 2 (a list of `dict[str, str]` with the keys `ticket`, `name`, `run`; malformed items dropped; cut to the last 50 with the log line); `_begin` keeps it.
  - `follow_up_text(name: str, tag: str | None, run: str, path: str, commit: str, section: str) -> str` with the unreleased header of Decision 1.
  - `_follow_up`: when `e["tag"]` is set, version the records first (Decision 3), then run today's checks; without a tag, run the checks, reuse a record of the current run (Decision 4) or create the `(unreleased)` ticket and append its record.
  - The feature `follow-up` applies when `_pipeline_steps(cfg)` is not empty (Decision 5).
- `src/beads_orch/beads.py`: `title_set(db: str, tid: str, title: str, note: str) -> None` runs `bd(db, "update", tid, "--title", title, "--append-notes", note)` (argument list, no shell).
- `src/beads_orch/config.py`: `_check_pipeline_table` refuses `follow-up` before `release` only when both are listed.
- `tests/fakes/bd` and `tests/fakes/bd-go/main.go`: `update --title <text>` sets the title, combinable with `--append-notes`.
- Tests, offline: `tests/unit` (ticket text, entry loading and cap, config check, doctor feature) and `tests/integration` (the step in a temporary git repo with the fake `bd`: two merges without a release, then one release; a closed record; a resume). No new e2e test. Two existing expectations change because the spec changes: the `["follow-up"]` case of `test_req327_follow_up_needs_release` now loads, and the "Nothing released" case of `test_req326_skips` now creates an `(unreleased)` ticket.
- Docs: `docs/extending.md` (Workflow follow-up, the step table, the config errors), the state table in `docs/architecture.md`, CP39 in `docs/security/threat-model.md`, the index line of REQ-356 in `docs/security/security-requirements.md`, one `changed` fragment.

## Consequences

- New: one state field, `unreleased` in the pipeline entry `s["pipeline"][<db>]` (a list of `{"ticket", "name", "run"}`, at most 50; older versions ignore it). No `orch.toml` key, step name, result-file field, journal field, hook event, kind, label, CLI command or option, environment variable, module of `beads_orch` or dependency. `tests/fakes/` gains `bd update --title` in both fake `bd` programs. Not BREAKING: every configuration that loads today still loads.
- A pipeline with `release` before `follow-up` gets the same ticket as today when it releases; it now also gets an `(unreleased)` ticket when a run releases nothing. A release after every change gives one ticket per change, titled with its version, and nothing recorded.
- **Security.** REQ-326, REQ-327, REQ-341 (modified) and REQ-356 (added) cover the step; the security architect updates CP39. The step gains one Beads write (`bd update --title --append-notes`) with an argument list built only from checked values (change name, tag, run id); ticket text other than the status is never read back. No new `R-` id.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | A human acts on post-release items of an `(unreleased)` ticket too early. | The header says the change is not released and that the version is added at the release; the title says `(unreleased)`. |
  | A crash between `bd_create` and the state save creates a second ticket on resume. | Same exposure as today (ADR-0062). The record is saved with the step's outcome; a duplicate is visible and harmless. |
  | A crash between `bd update` and the state save versions a ticket twice. | The second update writes the same title and appends the same note again; harmless. |
  | A human retitles or relabels a recorded ticket. | orch overwrites only the title at the release, from its own values. |
  | A workspace never releases. | The record is capped at 50; dropped records are logged. |
  | More than one repo. | The record is per repo entry; each repo's release versions only its own tickets. |
  | A repo upgrades with `release` and `follow-up` and a run that releases nothing. | It now gets an `(unreleased)` ticket instead of a skip; the `changed` fragment says so. |

- **Migration:** none. Every configuration that loads today still loads; without `follow-up` in `steps`, nothing changes. Old state has no `unreleased` field and reads as an empty list. Rollback reverts the change merge; an older orch ignores the field, and `(unreleased)` tickets then stay unversioned until a human closes them. A `steps` list with `follow-up` but without `release` must drop `follow-up` before a downgrade, because an older orch refuses it at load (exit 2).
