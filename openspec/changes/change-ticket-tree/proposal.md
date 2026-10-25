# Proposal

## Why

- **The tickets of one change do not form one tree.** Change `docs-only-gate` (2026-10-22) is spread over separate tickets:
  - candidate `beads-orch-cjnm` (label `batch:docs-only-gate`, no parent);
  - ranking `beads-orch-jcy4` (linked only through that label);
  - proposal `beads-orch-mxs7` (no parent, no link to the candidate, the plan or the epic);
  - plan `beads-orch-ib22` (no parent, only a `related` link to the epic);
  - the planner's own epic `beads-orch-9fth` with children `.1`–`.12`.

  Only the epic's description text names the candidate. Starting from the candidate or the proposal, the work can be found only by someone who knows the change name. orch infers the change record's epic as the most common root of the recorded tickets (`specs.record_plan`), and links each created epic to the plan ticket as `related` (`specs.label_change`).
- **A ticket's reviews are not below the ticket.** `kinds.process_work` creates each review ticket with `parent = root_of(tid)`. That is the root epic of the reviewed ticket, or no parent at all for a top-level ticket. The link to the reviewed ticket exists only in the description (`Review of <id> on branch …`) and in orch's state (`s["reviews"]`). Example: `beads-orch-grhq` has two reviews, `beads-orch-tnpv` (round 1, changes requested) and `beads-orch-0vpe` (round 2). In Beads, neither has a parent or a link to `grhq`. Of the 891 review tickets in this repo's database on 2026-10-25, 76 are top-level. The other 815 sit under a root epic, and none sits under the ticket it reviews. The tester's defect-fix ticket is placed the same way.
- **Children inherit their parent's labels.** `bd create --parent` in bd 1.3.1 copies the parent's labels unless `--no-inherit-labels` is given. The reviews `beads-orch-9fth.6`–`.11` and the question `9fth.9` carry `change:docs-only-gate`, which they got from the epic, not from orch. Under a work ticket, a review would also inherit that ticket's `role:` label. `beads.role_of` would then read the first role label, so the review could be dispatched as work.

This change adds no claim of saving time, process starts or tests.

This change takes the candidate `beads-orch-r2dn` (both points: the change tree and the ticket tree).

Candidates: beads-orch-r2dn

## What Changes

- **One change ticket per change.** When the pipeline's `propose` step takes a batch, orch first creates the change ticket: type `epic`, title `Change <batch>`, label `change:<batch>`. It adds a `related` link from each candidate of the batch to that ticket. The proposal ticket and the plan ticket are created as its children. The archive ticket and a delta plan's `Replan:` ticket already go below the record's epic, so they now land below the change ticket too. `orch plan --change/--spec` for a folder that has no open change ticket creates one itself and plans below it.
- **The planner plans below the change ticket.** The plan ticket's `$EPIC` is the change ticket, because `root_of` of its child id is the change ticket. `planner.md` tells the planner to create every ticket with `--parent $EPIC`. orch sends back a plan of a folder with a change ticket when one of its accepted created tickets is not the change ticket or one of its descendants. This counts an attempt, as a coverage gap does. The record's epic is the change ticket and is never inferred for such a record.
- **A ticket's reviews and defect fixes are its children.** orch creates each review ticket and the tester's defect-fix ticket with `--parent <ticket>`. The defect fix needs no `blocks` dependency: the existing open-sub-ticket hold (ADR-0012) makes the tester ticket wait for it. When `bd` refuses the parent, orch creates the ticket as today, adds a `related` link to the ticket and logs one line.
- **orch sets the labels of the children it creates.** Every ticket that orch creates below a parent in this change is created with `--no-inherit-labels`, with exactly the labels orch names. A review also gets the reviewed ticket's `change:` label, which today it inherits from the root epic.
- **Children do not change what their parent means.** Closed review and fix children never hold the dispatch, merge or close of their ticket. Open ones hold like any open sub-ticket. Records and tickets from earlier versions keep their shape; nothing is migrated.

New state fields:
- the pipeline entry field `change_ticket`, also stored in each `proposed` entry;
- `change_ticket` in a folder's record in `s["specs"]`.

Older versions ignore both. No new `orch.toml` key, result-file field, journal field, hook event, kind, label, placeholder, CLI command or dependency. `planner.md` changes one rule and keeps its first line. Not BREAKING for `orch.toml` or result files. The planner's contract changes, so the ADR and a `changed` fragment record it.

Out of scope:
- Question tickets, the security-measure plan ticket (`_plan_mitigations`) and decision tickets keep their placement. A question blocks its ticket, and the measure plan waits for its ticket. As a child, either would form a parent–child cycle with that `blocks` edge, which `bd` refuses or which never resolves (design Decision 6).
- Pipeline hold tickets and `human:` tasks stay top-level. As children of the change ticket, they would hold the change's completion, and they also exist outside of any change.
- The ranking ticket stays top-level. One ranking covers many batches.
- A shared merge-gate failure links an existing ticket of the change (ADR-0033), and `orch backlog --from <id>` adds a `discovered-from` link. Both already connect to the tree, so neither changes.
- Re-parenting existing tickets, and migrating in-flight changes or old reviews.
- Showing the tree in `orch status` or `orch pipeline`.

## Capabilities

### New Capabilities

- `ticket-tree`: each change has one change ticket that is the root of its proposal, plan, planned tickets and archive ticket, with the candidates linked. Each ticket's reviews and defect fixes are its children, created with orch's labels only, with a fallback when `bd` refuses the parent.

### Modified Capabilities

- `change-pipeline`: `propose` creates the batch's change ticket before the proposal ticket. The proposal and plan tickets are its children.

## Impact

- **Code:**
  - `beads.py`: `bd_create` gets an `inherit_labels` option, which adds `--no-inherit-labels`, and a helper that creates below a parent with the fallback;
  - `pipeline.py`: the change ticket in `_create_proposal`, the state field, and `_plan`, which passes the change ticket on;
  - `specs.py`: `plan_change` and its change ticket, the tree check next to `coverage`, `record_plan`;
  - `kinds.py`: the review and defect-fix creates, and the tree finding in `_spec_gap`.
- **Prompts:** `planner.md`, one rule in "Where tickets go"; the first line is unchanged.
- **Tests:** all offline. Unit tests for the `bd_create` arguments and the tree check. Integration tests with the fake `bd`:
  - review and fix placement;
  - the fallback, through the existing `FAKE_BD_FAIL` matching on `--parent <id>`;
  - `plan_change`.

  Two existing e2e tests are extended: the pipeline propose-and-plan run, and a work flow with two review rounds. `tests/fakes/` is unchanged. The fake planner already puts its tickets below `root_of` of a dotted plan ticket.
- **Docs:** ADR-0041 and its line in `docs/decisions.md`, `docs/architecture.md` (ticket tree, state fields), `docs/extending.md` if it names the planner's parent rule, the threat model (plan acceptance by tree, ADR-0012 surface), and the fragments `+change-ticket-tree.added.md` and `+change-ticket-tree.changed.md`.
- **Invariants:** no push, branch moves only through `merge_into`, and hooks never stopping the loop are not touched. Created ids stay untrusted. The tree check compares the dotted ids that Beads assigns, and no id becomes an argument other than a checked one.
