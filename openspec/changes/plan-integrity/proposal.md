# Proposal

## Why

orch trusts a plan as soon as the planner says it is complete. Afterwards it cannot tell which tickets belong to which change, or when a change or a replanned ticket is really finished. Each of these gaps has cost hand repairs:

- **Plans can silently drop tasks** (`beads-orch-9cf`). The coverage check reads only `spec_tasks_covered` from the planner's result. For `native-fake-bd` the planner put `Spec tasks: 1.1, …, 5.2` on the epic and reported every task covered. No ticket implemented 5.1 and 5.2, and they were found by hand. Free text after `Spec tasks:` is also split into words and stored as task ids (`'none'`, `'(architect-added;'`, …; again in `kda.13`).
- **A change is archived while its work is still open** (`beads-orch-9cf`, notes). `sync_specs` waits only for the tickets recorded at plan time. In `agent-hardening`, `kda.43` was added under the epic later, and the archive ticket `kda.86` was created and merged while it was still open. Closing the epic afterwards fails on the open child.
- **Replans do not hold the original** (`beads-orch-wil`). `replanner.md` tells the agent to run `bd dep add $TICKET <sub-id>`. Beads 1.3.1 rejects that ("cannot be blocked by its descendant"), so the original stays dispatchable. `xgb.2` was re-dispatched after each of three replans. `782.23` implemented the whole feature and merged while `782.23.4` was open. orch's close after the merge then failed ("cannot close: open child issues"), and the review went to needs-human as a dispatcher error.
- **Plans cannot be traced** (`beads-orch-hln`). Six plan tickets are titled `Plan: Proposal`, because the OpenSpec template's heading is `# Proposal`. The epic carries the planner's own wording, has no link to the plan ticket and no label naming the change. Getting from a change name to its tickets means reading close reasons.
- **Delta plans lose replacements** (`beads-orch-w6w`). `spec-delta.md` closes a changed task's ticket with the replacement id only in the close reason, although `bd supersede` records a visible link.

`flow-scheduling` (`orch expedite --change`) and `orch-graph` need a reliable change → tickets mapping, so this comes before them.

## What Changes

- **orch checks coverage against the created tickets themselves.** A task counts as covered only when a created ticket that will be worked (it has a role or `human-task` label and is not an epic) names it on its `Spec tasks:` line. The planner's `spec_tasks_covered` no longer counts on its own; tasks in `spec_tasks_skipped`/`spec_tasks_withdrawn` still need a reason. An epic naming tasks sends the plan back.
- **Strict `Spec tasks:` lines.** A line holds comma-separated task ids from tasks.md, or `none` with an optional parenthesised reason. Anything else, including unknown ids, sends the plan back with a finding that names the ticket and the line. Free text is never stored as task ids.
- **A change is finished only when nothing below its epic is open.** The archive ticket (OpenSpec) or the epic close (Spec Kit) waits for the recorded tickets and for every open descendant of the change's epic, except the archive ticket itself.
- **A ticket with open sub-tickets is not dispatched.** orch skips any non-epic ticket that has an open descendant, so a replanned original waits for its sub-tickets without a dependency edge. `replanner.md` drops the impossible `bd dep add $TICKET <sub-id>` step. The merge refuses a ticket with open descendants before merging: the ticket keeps `ready-to-merge` and gets `needs-human`. It is never merged and then left unclosable.
- **Plans are traceable.** The plan ticket is titled after the folder name (`Plan: plan-integrity`), with the proposal or spec heading appended only when it is not a template heading (`Proposal`, `Change`, `Feature Specification`). orch labels the plan ticket, every ticket a plan or replan of that folder creates, and the archive ticket with `change:<folder name>`. It links each created epic to the plan ticket with a `related` dependency. `bd list --label change:<name>` then shows the whole change.
- **Delta plans supersede.** `spec-delta.md` creates the replacement first, then runs `bd supersede <old> --with <new>` for a changed task with an open ticket; removed tasks keep `bd close --reason "Withdrawn: …"`.
- The fake agent, both fake `bd`s (`supersede`, refusing to close a ticket with open children, listing children), `docs/specs.md` and the planner prompts follow.

## Capabilities

### New Capabilities
- `spec-planning`: how orch plans a spec folder and tracks it until it is finished: the plan ticket, coverage of tasks, the `Spec tasks:` line, the `change:` label, delta plans, and when a change is archived or its epic closed.

### Modified Capabilities
- `escalation`: a replanned ticket waits for its sub-tickets, and a ticket with open descendants is neither dispatched nor merged.

## Impact

- Code: `specs.py` (`coverage_gaps`, `ticket_tasks`, `record_plan`, `sync_specs`, `title_of`), `kinds._process_meta` and `_spec_gap`, `cli.cmd_plan`, `loop.next_ticket`, `gitops.do_merge`, `beads.py` (one helper for open descendants).
- Prompts: `openspec-input.md`, `spec-kit-input.md`, `spec-delta.md`, `replanner.md`, `planner.md`. Fakes: `tests/fakes/agent`, `tests/fakes/bd`, `tests/fakes/bd-go` (rebuilt binaries, see ADR-0005).
- Config and result-file contract: no new keys or fields. **BREAKING (behaviour):** a plan whose result claims tasks no worked ticket names is now sent back; a ticket with open sub-tickets waits. Both are what the docs already promise.
- Docs: ADR-0012 (the `change:` label and the ticket-hierarchy rules), `docs/specs.md`, `docs/architecture.md`, changelog fragments.
- Existing state: records written before this change keep working. Their already-stored free-text "task ids" are ignored when the record is read.
- Out of scope: `orch expedite` (`beads-orch-7th`), `orch-graph` (`beads-orch-fep`), status display of held tickets (`beads-orch-l9x`), moving plan state into Beads (`beads-orch-1t6`), the fake bd's non-atomic writes (`beads-orch-zep`).
