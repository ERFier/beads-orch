# ADR-0012: The `change:` label and the ticket hierarchy

Status: Accepted · Date: 2026-10-11 · Builds on ADR-0002 (Spec Kit folders), ADR-0003 (OpenSpec changes and delta plans), ADR-0006 (merge holds without a counted attempt)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (D4): with integration branches the epic closes after the change merge; [ADR-0041](0041-change-ticket-tree.md) (D5): plan and epic go below a change ticket; epic-related-to-plan link moot (unverified); [ADR-0062](0062-workflow-followups.md): coverage check (design D1/D2, not a numbered decision): bad line for follow-up ticket.

## Context

orch plans a spec folder (an OpenSpec change or a Spec Kit feature) into an epic and tickets, and tracks the folder until its work is merged, archived and its epic closed (`src/beads_orch/specs.py`). Today:

- **No ticket names its change.** The plan ticket is titled after the folder's first heading (`Plan: Proposal` for a bare `# Proposal`), the epic has no link to the plan ticket, and a replan's sub-tickets or the archive ticket carry no reference to the folder. Finding "every ticket of change X" means reading descriptions.
- **Hierarchy is ignored by dispatch and merge.** `loop.next_ticket` walks `bd ready` and skips only `HOLD_LABELS`. `replanner.md` step 4 asks the agent for `bd dep add $TICKET <sub-id>` so the original waits for its sub-tickets, but Beads 1.3.1 refuses a blocks edge from a parent to its descendant, and it lists a parent with open children in `bd ready`. So a replanned original is dispatched again while its sub-tickets are open. `gitops.do_merge` merges first and closes afterwards with `bd_close(..., check=True)`; Beads refuses to close an issue with open children, so the branch is already on the base branch when the close fails (782.23).
- **Completion ignores late children.** `sync_specs` decides from `rec["tickets"]`, the tickets recorded at plan time. A ticket added under the epic later (a replan's sub-ticket, a human's ticket) does not delay the archive ticket, and `_finish` then calls `bd close` on an epic Beads refuses to close.

Beads ids are hierarchical: `x-1a2b` is an epic, `x-1a2b.3` its child, `x-1a2b.3.1` a grandchild. `config.root_of` and `loop.sync_work_packages` (open tickets below a repo epic by id prefix in `open_issues`) already rely on that.

This ADR records Decisions 3, 4, 6 and 9 of `openspec/changes/plan-integrity/design.md` (delta specs `spec-planning` and `escalation`). They are conventions other tools (`orch expedite --change`, `orch-graph`) and humans rely on beyond this change. Decisions 1, 2, 5 and 7 (coverage from `Spec tasks:` lines, their grammar, the plan ticket title, `bd supersede` in delta plans) are behaviour covered by the spec and need no ADR. The security requirements of this change are written by the security-architect ticket of the epic (**pending**); where this ADR names a trust consequence, that ticket owns the requirement text.

## Decision

### 1. Hierarchy terms and the hierarchical-id assumption

- A **descendant** of ticket `T` in database `db` is any issue of `db` whose id starts with `T + "."`. It is **open** when its status is not `closed` (the filter `beads.open_issues` already applies; `in_progress`, `blocked` and `deferred` count as open).
- All checks below read open issues with `open_issues(db)`, at most **once per database per pass** of the caller, and test the prefix in Python. No state is stored and no label is set for a hold, so nothing can go stale: a human who closes or supersedes the last descendant releases the ticket on the next pass.
- **Assumption:** Beads hands out hierarchical ids for `--parent` children. **Fallback:** with a Beads configuration that does not, no id ever matches a prefix, so no ticket is held, `rec["epic"]` is not derived (`root_of` returns `None`) and completion keeps today's rule. Nothing breaks; the new guarantees are simply absent. `docs/specs.md` states the assumption.

### 2. An open descendant holds dispatch (design Decision 4)

`loop.next_ticket` skips a candidate from `bd ready` that is **not an epic** (`issue_type`/`type` ≠ `"epic"`) and has at least one open descendant. The open issues of a database are read only when a candidate of that database has passed the existing status, hold-label and role checks, and at most once per database per `next_ticket` call.

In practice only replans create children of a non-epic ticket: planners create children of the epic, and `orch backlog` links with `discovered-from`. A human who adds a child to a ticket by hand gets the same hold, which is intended. The replanner prompt drops its `bd dep add $TICKET <sub-id>` step (ordering *between* sub-tickets stays).

### 3. An open descendant holds the merge (design Decision 4)

`gitops.do_merge` checks for open descendants **first**, before `worktree`, `sync_with_base` and the merge gate. If any is open it returns `(False, why, "children")` with `why = "Open sub-tickets: <id>, <id>. Close them before merging."` (ids sorted). Every caller routes the new kind like `env` and `checkout` through `hold_after_env_fault(db, tid, why, "children")`: the ticket keeps `ready-to-merge`, gets `needs-human`, no attempt is counted, and the log line names the descendants. Merging first and failing to close afterwards can no longer happen. A human closes the descendants, removes `needs-human` and runs `orch approve` again (repos with `require_approval = false` pick it up in `_merge_pending_ready`, which already skips `needs-human`).

### 4. A change is finished only when nothing below its epic is open (design Decision 3)

For a folder record with an `epic`, `sync_specs` adds one condition to "all recorded tickets closed": the epic has **no open descendant other than the record's `archive_ticket`**.

- OpenSpec: the archive ticket is created only when the condition holds; after the archive ticket is closed, `_finish` (which closes the epic and sets `done`) runs only when the condition still holds. Otherwise the folder waits for the next pass; orch never calls `bd close` on an epic Beads would refuse.
- Spec Kit: `_finish` runs only when the condition holds.
- Folders without an `epic` (a Spec Kit plan the planner did not group, or the fallback of Decision 1) keep today's rule.

*Amendment 2026-10-15:* in a repo with `integration_branches = true`, the epic is closed and the folder marked `done` after the change merge into the base branch, not after the archive ticket is closed; see [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) Decision 4.

### 5. `change:<folder name>` labels, set by orch (design Decision 6)

orch adds the label itself after the run; it never depends on the prompt or the agent.

- **Value:** `change:` + the folder's last path component (`PurePosixPath(ref.path).name`), e.g. `change:plan-integrity`, `change:003-account-deletion`. The same key for OpenSpec and Spec Kit, so later tools need one lookup.
- **Labelled tickets:**
  1. after a **successful plan or delta plan** of the folder (kind `plan`, coverage passed): the plan ticket and every ticket the plan reports in `created` (this result's `created` plus earlier attempts' `st["created"]`, the same list `record_plan` gets);
  2. after a **successful replan** (kind `replan`) of a ticket that carries a `change:` label: every ticket the replan reports in `created`, with the replanned ticket's label value;
  3. the **archive ticket**: the label is passed in the label list of `bd_create` in `sync_specs`.
- **Epic link:** each created ticket of type `epic` gets `dep_add(db, epic, plan_tid, "related")` (a typed dep, so it already runs with `check=False`).
- **Failures are logged, not fatal**, like the other bookkeeping writes: a failing `label add` or `dep add` logs `<tid>: could not add <what>: <error>` and the plan still closes.
- **Same-name folders** in one repo (e.g. `openspec/changes/login` and `specs/login`) share a label. Accepted as rare; `docs/specs.md` says so.
- **No backfill:** changes planned before this release keep their tickets unlabelled.
- **Unusable names:** a folder name that is empty or contains a comma or whitespace yields no label (a comma would split the `-l` list of `bd_create`); orch logs `<key>: no change label for folder name <name!r>` and continues.

## Rejected alternatives

- **A hold label (`awaiting-subtasks`).** It must be set when the replan finishes, cleared when the last child closes, and repaired after a crash between the two; it goes stale whenever a human closes, supersedes or adds a child by hand. Deriving the hold from open issues on every pass needs none of that.
- **A parent→child `blocks` dependency** (today's `replanner.md` step 4). Beads 1.3.1 refuses a blocks edge from a parent to its descendant, so the step fails and the original is dispatched anyway.
- **An epic-only parent** (sub-tickets become siblings under the epic, the original blocked by them). The replanner would have to restructure tickets and move ids, and the link between an original and its sub-tickets would live only in dependencies.
- **Labels set by the prompt.** An agent can forget, misspell or invent a label; the label would then be wrong exactly when traceability matters. orch knows the folder and the created ids and writes the label itself.
- **A separate label per format** (`openspec:` / `speckit:`). Two keys for the same question; tools would need two lookups.

## Consequences and risks

- **Contract:** BREAKING (behaviour) only. No new `orch.toml` key, result-file field, event, kind or prompt placeholder. The new merge-failure kind `children` is internal (the `merged` event is unchanged; failures emit no event).
- **Behaviour change for existing workspaces:** a ticket of an older change that was replanned and still has open sub-tickets is now held from dispatch and merge until they close; an older change with a late child under its epic is archived later. Intended; the release note names it.
- **Cost:** one extra `bd list` per database and pass (`next_ticket` and `sync_specs` each read once; `do_merge` once per merge). `beads-orch-euz` can fold these reads into its cache.
- **Security:** `created` ids come from the agent's result file (untrusted data). They already reach `bd` as single list arguments in `record_plan`; labelling adds `bd label add <id>` and `bd dep add <id>`. Only ids that `issue(db, tid)` resolves to the same id are labelled or linked, and an id starting with `-` is skipped, so result text cannot become a `bd` option. The label value comes from the folder path (operator- or planner-chosen, validated by `check_path`), never from ticket text. A human or agent can add a child to hold a ticket; the effect is a visible `needs-human` hold, never a merge without approval. Requirement text: the epic's security-architect ticket (pending).
- **Risk: a stray child holds a ticket indefinitely.** Visible: the merge hold names the descendants in the log and notification; dispatch skips silently. `orch status` display of held tickets is a non-goal of this change.
- **Risk: Beads labels inherited from the parent.** If Beads copies the parent's labels to a `--parent` child, the `change:` label may already be present; `bd label add` of an existing label must stay harmless (both fakes: no-op, exit 0).
- **Affected docs and files** (by the implementation, not this ticket): `docs/specs.md` (completion rule, `change:` label, same-name caveat, no backfill, hierarchical-id assumption), `docs/architecture.md` (dispatch hold, `children` row in the merge-failure table, human retry), `src/beads_orch/prompts/replanner.md` (drop `bd dep add $TICKET`), `spec-delta.md`, `openspec-input.md`, `spec-kit-input.md` (orch sets `change:` labels; do not add them), `tests/fakes/agent` (replan branch without the dep step), both fake `bd`s (`tests/fakes/bd`, `tests/fakes/bd-go/main.go`: `label add` idempotent, `list --label`, `close` refused with open descendants per design Decision 8).
- **No new dependency** (ADR-0004).

## Implementation guidance

Work packages map to `openspec/changes/plan-integrity/tasks.md`. Packages 4.1, 5.1, 5.2 and 6.2 are `security-sensitive` (git operations, agent output parsing); 4.2, 5.3 and 6.3 are docs-only.

**Shared helper** (`src/beads_orch/beads.py`, lands with whichever of 4.1/5.1/5.2 comes first):

```python
def open_descendants(tid: str, issues: Iterable[dict]) -> list[str]:
    """Sorted ids of issues below `tid` (id prefix `tid + "."`) that are not closed (ADR-0012)."""


def is_epic(i: dict) -> bool:
    return (i.get("issue_type") or i.get("type")) == "epic"
```

Test `tests/test_beads.py`: `open_descendants("x.2", [{"id": "x.2.1", "status": "open"}, {"id": "x.20", "status": "open"}, {"id": "x.2.2", "status": "closed"}]) == ["x.2.1"]` (no match on `x.20`); no hierarchical ids → `[]`.

**4.1 — completion** (`specs.sync_specs`, `_finish` unchanged):

```python
def _late_children(repo: str, rec: dict, cache: dict[str, list[dict]]) -> list[str]:
    """Open descendants of rec["epic"] except rec.get("archive_ticket"); [] without an epic."""
```

`cache` is a dict local to one `sync_specs` call (`cache.setdefault(repo, open_issues(repo))` on first use). Skip the folder (`continue`) when the list is non-empty: before `_finish` for Spec Kit, before `bd_create` of the archive ticket, and before `_finish` after the archive ticket closed. Flow tests in `tests/test_flow.py`: a ticket added under the epic after planning delays the archive ticket until it is closed; an archive ticket closed while another child is open leaves `done` unset and the epic open without a `bd close` error; Spec Kit with a late child the same; a record without `epic` keeps today's behaviour.

**5.1 — dispatch hold** (`loop.next_ticket`): per database `opened: list[dict] | None = None`; for a candidate that passed status, `HOLD_LABELS` and role checks and `not is_epic(i)`, load `opened = open_issues(db)` once and `continue` when `open_descendants(i["id"], opened)`. Prompt: remove `bd dep add $TICKET <sub-id>` from `replanner.md` step 4; fake agent replan branch accordingly. Flow tests: after a replan creating two sub-tickets, the original is not dispatched until both are closed and then runs as `impl-complex`; `C.prompt_text("replanner")` (rendered) does not contain `bd dep add $TICKET`.

**5.2 — merge hold** (`src/beads_orch/gitops.py`):

```python
MERGE_HOLD_KINDS = frozenset({"env", "checkout", "children"})
```

`do_merge` starts with `kids = open_descendants(tid, open_issues(db))`; non-empty → `return False, f"Open sub-tickets: {', '.join(kids)}. Close them before merging.", "children"` (update the docstring's kind set). Replace the tuple `("env", "checkout")` with `MERGE_HOLD_KINDS` in `gitops.merge_or_hold`, `loop._merge_pending_ready` and `cli.cmd_approve`. Flow test: a ready-to-merge ticket that gets an open child is not merged (base branch head unchanged), keeps `ready-to-merge`, gets `needs-human`, its attempt count is unchanged, the log names the child; after the child is closed and `needs-human` removed, `orch approve` merges and closes it.

**6.2 — labels and epic link** (`src/beads_orch/specs.py`, called from `kinds._process_meta`):

```python
def change_label(ref: Ref) -> str | None:
    """`change:<last path component>`; None for an empty name or one with a comma or whitespace."""


def label_change(db: str, label: str, tids: Iterable[str], plan_tid: str | None = None) -> None:
    """Add `label` to each resolvable tid; link created epics to plan_tid as `related`.

    Skips ids starting with "-" or that issue(db, tid) does not resolve to tid. Every bd
    failure is caught (Exception), logged as "<tid>: could not add <what>: <error>", never raised.
    """
```

In `_process_meta`, kind `plan` with a `ref`: after the coverage check passed and before `bd_close`, `label_change(db, lbl, [tid, *created], plan_tid=tid)` when `lbl := change_label(ref)`, else log the unusable name. Kind `replan`: after a successful run, when `v := label_value(issue(db, tid), "change:")`, `label_change(db, f"change:{v}", res.get("created", []))` (no epic link). `sync_specs`: append `change_label(Ref(repo, path))` to the archive ticket's label list when not `None`. Flow tests: after a plan, `bd list --label change:<name>` in the fake returns plan ticket, epic and all tickets; the epic stores a `related` link to the plan ticket; replan sub-tickets and the archive ticket carry the label; a forced `label add` failure (`FAKE_BD_FAIL`) is logged and the plan still closes; a `created` entry `--help` is not passed to `bd label add`. Unit test `tests/test_specs.py`: `change_label` for `openspec/changes/plan-integrity`, `specs/003-account-deletion`, and a name with a space (`None`).

**Docs** (docs-only, no `TEST:` line): 4.2 completion rule in `docs/specs.md` + `changelog.d/+plan-integrity-archive.fixed.md`; 5.3 hold and `children` merge kind in `docs/architecture.md` + `changelog.d/+plan-integrity-replan-hold.fixed.md`; 6.3 `change:` label, same-name caveat, no backfill, hierarchical-id assumption in `docs/specs.md` + `changelog.d/+plan-integrity-traceability.added.md`. Check: `towncrier build --draft --version 0.0.0` lists each fragment.

**Error paths:** `open_issues` failing (`bd list` error) propagates like any other loop error, as in `sync_work_packages` (no silent dispatch or merge); label/link failures are logged, never raised; an unusable folder name is logged and labelling is skipped; a held merge never touches the worktree or base branch.

## Migration

None for configuration. After upgrading, check `bd list` for tickets whose originals were replanned before this release: they are held until their sub-tickets close. Close or supersede stale sub-tickets to release them. Rollback: an older orch ignores `change:` labels and the hierarchy again.
