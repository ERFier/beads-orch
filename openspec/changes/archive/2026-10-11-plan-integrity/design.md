# Design

## Context

- `kinds._process_meta` calls `specs.coverage_gaps`. That function trusts the result's `spec_tasks_covered`, `spec_tasks_skipped` and `spec_tasks_withdrawn`; the tickets themselves are not read. `specs.record_plan` reads each created ticket's `Spec tasks:` line with `ticket_tasks`, which splits any text on commas and spaces. It already skips epics, and so does `sync_specs` (the 0.2.0 fix for the epic deadlock).
- `sync_specs` decides completion from `rec["tickets"]`, the tickets recorded at plan time. `_finish` closes `rec["epic"]`, the most common root of the recorded tickets.
- Beads ids are hierarchical (`x-1a2b.3.1`). `config.root_of` already relies on that, and so does `loop.sync_work_packages`, which finds open tickets below a repo epic by id prefix in `open_issues`. Beads 1.3.1 refuses a blocks edge from a parent to its descendant, refuses to close an issue with open children, and lists a parent with open children in `bd ready`.
- `loop.next_ticket` walks `bd ready` per database and skips tickets with a hold label. `gitops.do_merge` closes the ticket after the `--no-ff` merge with `bd_close(..., check=True)`.
- `cli.cmd_plan` titles the plan ticket `Plan: <title_of(ref)>`. `openspec.title` and `speckit.title` strip only `Proposal:`/`Change:` and `Feature Specification:`, so a bare `# Proposal` stays `Proposal`.
- The fake agent's plan branch already writes `Spec tasks:` lines on the tickets it creates. With `FAKE_EPIC_SPEC_TASKS` it also writes one on the epic and lists the epic in `created`, which the 0.2.0 deadlock test uses. Both fake `bd`s accept `dep --type` and store non-blocking links. Neither knows `supersede`, and both close an issue that has open children.

## Goals / Non-Goals

**Goals:**
- Coverage is derived from tickets that will be worked, not from the planner's claim.
- A change is archived, and an epic closed, only when nothing below the epic is open.
- A replanned ticket waits for its sub-tickets without a dependency Beads rejects, and is never merged while it has open children.
- Every ticket of a change can be found by one label, and the plan ticket says which change it plans.

**Non-Goals:**
- `orch expedite`, `orch-graph` and status display of held tickets (they build on the label).
- Moving plan records from `state.json` into Beads (`beads-orch-1t6`).
- Backfilling `change:` labels on changes planned before this release.
- Fewer `bd` calls per loop pass (`beads-orch-euz`): this change adds at most one `bd list` per database and pass, see Risks.

## Decisions

### 1. Coverage comes from the tickets' `Spec tasks:` lines

After a successful plan, orch reads every ticket the result lists in `created` (and those the plan created in earlier attempts, `st["created"]`). A ticket is *worked* when its type is not `epic` and it has a `role:` label or `human-task`. Covered tasks are the union of the worked tickets' parsed lines, plus, for a delta plan, the tasks of tickets already recorded for the folder. Accounted tasks are covered tasks plus `spec_tasks_skipped`, plus `spec_tasks_withdrawn` for removed tasks. Gaps are computed exactly as today over that set.

`spec_tasks_covered` stays in the result schema (no contract change) but no longer counts on its own. When it claims a task no worked ticket names, the gap finding says so: "your result lists 2.1 as covered, but no ticket names it".

*Alternative rejected:* keep trusting the result and only drop epics from recording. A planner could still claim tasks no ticket implements, which is what happened with 7gh.

A follow-up `role:plan` ticket that names later task groups is a worked ticket and covers them. This keeps the planner's "decisions first" pattern working: the follow-up plan plans those groups as a delta of an unchanged folder, and the coverage check finds no new tasks.

### 2. One grammar for `Spec tasks:` lines

```
Spec tasks: <id>[, <id>]*
Spec tasks: none[ (<reason>)]
```

`<id>` is a key of the folder's `tasks_of()` (OpenSpec `1.2`, Spec Kit `T012`); separators are commas with optional spaces. orch parses strictly in the coverage step, for the tickets this plan created. It sends the plan back (`_spec_gap`, same attempt counting) with one finding that lists every offending ticket and its line: unparseable text, an unknown id, or a `Spec tasks:` line on an epic. Reading lines of tickets recorded earlier stays lenient: only known task ids are kept. Old records with stored words are filtered the same way when read, so `state.json` needs no migration.

### 3. A change is finished when nothing below its epic is open

`sync_specs` adds one condition to "all recorded tickets closed": no open issue has an id starting with `<epic>.`, except the archive ticket. `_finish` for OpenSpec additionally requires that condition after the archive ticket is closed. Otherwise it waits for the next pass instead of calling `bd close` on an epic Beads would refuse. Open issues are read once per database and pass (`open_issues`). Folders without an epic (a Spec Kit plan the planner did not group) keep today's rule.

### 4. Held by open descendants, not by a label or dependency

`next_ticket` skips a ticket that is not an epic when any open issue's id starts with `<id>.`. The set of held ids is derived from one `open_issues(db)` call per database per pass, built only when `bd ready` returned a candidate. No state is stored and no label is set, so nothing can go stale. A human who closes or supersedes the last sub-ticket releases the original on the next pass.

*Alternatives rejected:* a hold label (`awaiting-subtasks`) needs setting, clearing and crash recovery, and goes stale when a human edits tickets. The dependency edge from `replanner.md` is refused by Beads 1.3.1. An epic-only parent would need the planner to restructure tickets.

In practice only replans create children of a non-epic ticket: planners create children of the epic, and `orch backlog` uses `discovered-from`. A human who adds a child to a ticket by hand gets the same hold, which is the point.

`do_merge` checks the same condition before the merge gate. An open descendant goes through `hold_after_env_fault` with a new kind `children`: the ticket keeps `ready-to-merge`, gets `needs-human`, no attempt is counted, and the log names the descendants. Merging first and failing to close afterwards (782.23) cannot happen.

### 5. Plan ticket title from the folder name

Each format module gets a `TEMPLATE_HEADINGS` set (`openspec`: `proposal`, `change`; `speckit`: `feature specification`). `specs.title_of` returns the folder name, plus `: <heading>` when the stripped heading is non-empty and not in that set (case-insensitive). `cmd_plan` keeps `Plan:`/`Replan:` and the 64-character cut, so the folder name always survives.

### 6. `change:<folder name>` labels, set by orch

orch adds the label itself, never through the prompt. After a successful plan or replan it labels the plan ticket and every created ticket. It also labels the replan's sub-tickets when the replanned ticket carries a `change:` label, and passes the label to `bd_create` for the archive ticket. Failures are logged, not fatal, like the other bookkeeping writes. Both formats use the same key, so later tools (`expedite --change`, `orch-graph`) need one lookup. The value is the folder's last path component. Two folders with the same last component in one repo would share a label; `docs/specs.md` says so, and it is accepted as rare.

Each created ticket of type `epic` gets `dep_add(db, epic, plan_tid, "related")`. That call already runs with `check=False` for typed deps.

### 7. Delta plans use `bd supersede`

`spec-delta.md`: create the replacement first, then `bd supersede <old> --with <new>`; removed tasks keep `bd close --reason "Withdrawn: …"`. The ticket-lifecycle guard restores only the run's own ticket, so superseding other tickets stays allowed. Both fake `bd`s learn `supersede` (close and store a `supersedes` link), and the fake agent's delta branch uses it.

### 8. Fakes model Beads' child rule

Both fake `bd`s refuse `close` on an issue with open descendants: exit 1 and "cannot close: open child issues" on stderr, matching Beads 1.3.1. Without that, the flow tests could not catch a regression of Decisions 3 and 4. The Go fake's binaries are rebuilt and committed (ADR-0005).

### 9. ADR-0012

One ADR records the `change:` label convention (Decision 6) and the hierarchy rules: an open descendant holds dispatch, merge and change completion (Decisions 3 and 4). These are conventions other tools and humans rely on beyond this change. Decisions 1, 2, 5 and 7 are behaviour covered by the spec and need no ADR.

## Risks / Trade-offs

- **Stricter plans get sent back more often.** Planners that wrote prose on `Spec tasks:` lines or tasks on epics now lose an attempt. Mitigation: the input prompts state the grammar and the epic rule, and the finding names the exact line to fix.
- **Extra `bd list` per pass.** `next_ticket` and `sync_specs` each need open issues per database. Both use one cached `open_issues` result per database and pass, so the cost is one call per database. `beads-orch-euz` can fold it into its own cache.
- **Hierarchical ids are assumed.** A Beads configuration without hierarchical ids would make holds and completion fall back to today's behaviour (no prefix ever matches), not break. `docs/specs.md` states the assumption.
- **Tickets of changes planned before this release** have no `change:` label and, if a replan already happened, may have open children now. Such an original is now held until they close. That is the intended behaviour; the release note names it.
- **The 0.2.0 test with `FAKE_EPIC_SPEC_TASKS`** now expects the plan to be sent back instead of passing. The deadlock it guarded is still covered: epics are never recorded, and the completion rule ignores them.
