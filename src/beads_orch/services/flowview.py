"""Pure classification of Beads rows into orch-flow instances (ADR-0085, ADR-0143).

`project_graph` turns gathered `GraphFacts` into one immutable `GraphView`. Nothing here reads
Beads, git, config, state or files; the builder in `app` gathers the facts and has checked
every id. Titles, names and relation types stay data: no cut and no escape here (the renderer
in `graph` cuts with `core.text.one_line`).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypeGuard

if TYPE_CHECKING:
    from .readmodel import ApprovalView

HOLD_ORDER = ("needs-human", "awaiting-review", "ready-to-merge", "awaiting-repo")
_ID_OK = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")  # same shape as gitops._ID_OK
_LOOP_FIELDS = ("attempts", "review_rounds", "sendbacks", "replans")


@dataclass(frozen=True)
class RowFacts:
    """One Beads row as data; `status` is None when the row held no usable status."""

    db: str
    id: str
    title: str = ""
    status: str | None = "open"
    labels: tuple[str, ...] = ()
    issue_type: str = ""
    parent: str | None = None
    close_reason: str | None = None
    dependencies: tuple[tuple[str, str], ...] = ()  # (target id, dependency type)
    role: str | None = None
    role_kind: str | None = None
    shared_loops: Mapping[str, object] | None = None
    local_loops: Mapping[str, object] | None = None
    reviews: str | None = None  # shared.review_of
    local_review_of: str | None = None  # ticket record review mapping
    local_reviews: tuple[str, ...] = ()
    is_work_package: bool = False
    node: str | None = None  # the stored node of the ticket or review record (REQ-666)


@dataclass(frozen=True)
class JournalStep:
    """One journal line reduced to the fields `path_of` reads."""

    repo: str | None = None
    type: str | None = None
    ticket: str | None = None
    agent_kind: str | None = None
    change: str | None = None
    step: str | None = None
    gate_scope: str | None = None
    start: str | None = None
    end: str | None = None
    duration_s: float | None = None
    outcome: str | None = None


@dataclass(frozen=True)
class ChangeRecord:
    db: str
    key: str
    change_ticket: str | None
    integration: bool
    tickets: tuple[str, ...] = ()
    node: str | None = None
    archive_ticket: str | None = None
    archive_node: str | None = None


@dataclass(frozen=True)
class PipelineRun:
    db: str
    change_ticket: str | None
    step: str | None


@dataclass(frozen=True)
class QuestionFacts:
    db: str
    id: str
    answerer: str | None = None
    answered: bool = False
    blocks: str | None = None
    mirror_db: str | None = None
    mirror_id: str | None = None


@dataclass(frozen=True)
class WorkPackage:
    key: str
    epic: str | None
    target: str | None


@dataclass(frozen=True)
class Scope:
    """Selection mode: neither set is live work; `ticket` or `change` narrows it."""

    ticket: str | None = None
    change: str | None = None


@dataclass(frozen=True)
class GraphFacts:
    rows: Mapping[str, tuple[RowFacts, ...]]
    root_db: str | None
    system: str
    changes: tuple[ChangeRecord, ...] = ()
    runs: tuple[PipelineRun, ...] = ()
    questions: tuple[QuestionFacts, ...] = ()
    work_packages: tuple[WorkPackage, ...] = ()
    journal: tuple[JournalStep, ...] = ()
    steps: frozenset[str] = frozenset()
    pipeline_nodes: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class InstanceView:
    id: str
    kind: str
    repo: str
    title: str
    status: str
    step: str
    role: str | None
    loops: Mapping[str, int] | None
    path: tuple[Mapping[str, object], ...] | None
    queue: int | None


@dataclass(frozen=True)
class Relation:
    frm: str
    rel: str
    to: str


@dataclass(frozen=True)
class GraphView:
    instances: tuple[InstanceView, ...]
    relations: tuple[Relation, ...]


def instance_id(db: str, tid: str) -> str:
    """The unique flow instance id, `<repo>:<bead id>`."""
    return f"{db}:{tid}"


def _id_ok(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(_ID_OK.fullmatch(value)) and not value.startswith("-")


def _change_value_ok(value: str) -> bool:
    return (
        bool(value) and "," not in value and all(c.isprintable() and not c.isspace() for c in value)
    )


def _root_of(tid: str) -> str | None:
    return tid.split(".")[0] if "." in tid else None


def _is_open(row: RowFacts) -> bool:
    return isinstance(row.status, str) and row.status != "closed"


def status_of(row: RowFacts) -> str:
    """Decision 3: the first hold label in HOLD_ORDER, else the row status."""
    held = next((name for name in HOLD_ORDER if name in row.labels), None)
    if held is not None:
        return held
    return row.status if isinstance(row.status, str) else ""


def kind_of(row: RowFacts, facts: GraphFacts) -> str:
    """Decision 3 kind rules, first rule that applies:

    1. `question`: a question has the row as `id`, or as its mirror.
    2. `work-package`: a work package of the system repo.
    3. `change`: an epic without parent and without a dot in its id, labelled `change:<name>`.
    4. `review`: the role's kind is `review`, or the ticket record maps the row to a reviewed
       ticket, or the shared record names its parent.
    5. `ticket`: everything else, epics included.
    """
    if _questions_for(row, facts):
        return "question"
    if row.db == facts.system and row.is_work_package:
        return "work-package"
    if (
        row.issue_type == "epic"
        and not row.parent
        and "." not in row.id
        and any(label.startswith("change:") and len(label) > 7 for label in row.labels)
    ):
        return "change"
    if row.role_kind == "review" or row.local_review_of is not None or row.reviews is not None:
        return "review"
    return "ticket"


def _questions_for(row: RowFacts, facts: GraphFacts) -> list[QuestionFacts]:
    return [
        q
        for q in facts.questions
        if (q.db == row.db and q.id == row.id) or (q.mirror_db == row.db and q.mirror_id == row.id)
    ]


def _approval_step(approval: ApprovalView | None) -> str:
    """Design Decision 4; it applies after `needs-human`, so the kind `hold` never reaches it."""
    if approval is None:
        return "ticket:approval"
    if approval.needs_human:
        return "ticket:human-approval"
    if approval.kind in ("change-branch", "approved", "off", "policy-auto"):
        return "ticket:merge"
    return "ticket:approval"


def step_of(
    row: RowFacts, kind: str, facts: GraphFacts, approval: ApprovalView | None = None
) -> str:
    """Decision 4 step tables; the first rule that applies wins.

    `ticket`, `review` and `work-package`:

    | Rule | Step |
    |---|---|
    | closed, close reason starts with `Merged into ` or `Change merged into ` | `ticket:merged` |
    | label `needs-human` | `ticket:needs-human` |
    | label `awaiting-review` | `ticket:review` |
    | label `ready-to-merge` | `ticket:human-approval`, `ticket:merge` or `ticket:approval`
      by the row's approval view (`_approval_step`) |
    | label `awaiting-repo` | `ticket:implement` |
    | closed | `ticket:closed` |
    | role kind `review` | `ticket:review` |
    | role kind `replan` | `ticket:replan` |
    | role kind `plan` | `change:plan` |
    | role kind `openspec-archive` | `change:archive` |
    | status `in_progress` | `ticket:implement` |
    | otherwise (open, blocked, deferred) | `ticket:start` |

    A `ticket` or `review` row with a record node has the step `<kind>:<node>` instead (REQ-666);
    the rules above stay the fallback for rows without a record.

    `question`: answered or closed → `ticket:closed`; open with answerer `human` →
    `ticket:needs-human`; open otherwise → `ticket:implement`.

    `change`: closed → `change:done`; the pipeline run with this `change_ticket` at `propose`
    or `approve-proposal` → that step; an open descendant (among all rows of the repo) with
    role kind `plan`, `replan` or `openspec-archive` → `change:plan`, `change:replan` or
    `change:archive` (first in that order); a change record with `integration` true and no
    open descendant → `change:change-merge`; otherwise `change:tickets`.
    """
    status = row.status
    if kind == "question":
        qs = _questions_for(row, facts)
        if any(q.answered for q in qs) or status == "closed":
            return "ticket:closed"
        if any(q.answerer == "human" for q in qs):
            return "ticket:needs-human"
        return "ticket:implement"
    if kind == "change":
        return _change_step(row, facts)
    if kind == "ticket" and row.role_kind == "openspec-archive":
        for rec in facts.changes:
            if rec.db == row.db and rec.archive_ticket == row.id and rec.archive_node:
                return f"archive:{rec.archive_node}"  # REQ-690: the Archive's stored node
    if row.node and kind in ("ticket", "review"):
        return f"{kind}:{row.node}"  # REQ-666: the stored node, ahead of the label rules
    if (
        status == "closed"
        and isinstance(row.close_reason, str)
        and row.close_reason.startswith(("Merged into ", "Change merged into "))
    ):
        return "ticket:merged"
    for label, step in (
        ("needs-human", "needs-human"),
        ("awaiting-review", "review"),
        ("ready-to-merge", "approval"),
        ("awaiting-repo", "implement"),
    ):
        if label in row.labels:
            return _approval_step(approval) if label == "ready-to-merge" else "ticket:" + step
    if status == "closed":
        return "ticket:closed"
    if row.role_kind == "review":
        return "ticket:review"
    if row.role_kind == "replan":
        return "ticket:replan"
    if row.role_kind == "plan":
        return "change:plan"
    if row.role_kind == "openspec-archive":
        return "change:archive"
    if status == "in_progress":
        return "ticket:implement"
    return "ticket:start"


def _change_step(row: RowFacts, facts: GraphFacts) -> str:
    for rec in facts.changes:
        if rec.db == row.db and rec.change_ticket == row.id and rec.node:
            return f"change:{rec.node}"  # REQ-690: the record's stored node, ahead of REQ-432
    if row.status == "closed":
        return "change:done"
    for run in facts.runs:
        if (
            run.db == row.db
            and run.change_ticket == row.id
            and run.step in ("propose", "approve-proposal")
        ):
            return "change:" + run.step
    descendants = [
        d for d in facts.rows.get(row.db, ()) if d.id.startswith(row.id + ".") and _is_open(d)
    ]
    open_kinds = {d.role_kind for d in descendants}
    for role, step in (("plan", "plan"), ("replan", "replan"), ("openspec-archive", "archive")):
        if role in open_kinds:
            return "change:" + step
    integration = any(
        rec.db == row.db and rec.change_ticket == row.id and rec.integration
        for rec in facts.changes
    )
    if integration and not descendants:
        return "change:change-merge"
    return "change:tickets"


def loops_of(row: RowFacts) -> dict[str, int] | None:
    """Decision 6: checked shared/local counter maxima, keyed by ticket bound id."""
    if row.shared_loops is None and row.local_loops is None:
        return None
    counts: dict[str, int] = {}
    for field in _LOOP_FIELDS:
        values = [src.get(field) for src in (row.shared_loops, row.local_loops) if src is not None]
        counts[field.replace("_", "-")] = max(
            (v for v in values if type(v) is int and v >= 0), default=0
        )
    return counts


def path_of(
    row: RowFacts, kind: str, facts: GraphFacts, change_key: str | None
) -> tuple[dict[str, object], ...] | None:
    """Decision 6: matching, checked journal records in their original order."""
    pipeline_steps: dict[str, str] = {}
    for node in facts.pipeline_nodes:
        number, separator, name = node.partition("-")
        if separator and number.isdigit():
            pipeline_steps.setdefault(name, "pipeline:" + node)
    path: list[dict[str, object]] = []
    for line in facts.journal:
        if line.repo != row.db:
            continue
        step = None
        if line.type == "pipeline":
            if (
                kind == "change"
                and change_key is not None
                and line.change == change_key
                and isinstance(line.step, str)
            ):
                step = pipeline_steps.get(line.step)
        elif line.ticket == row.id:
            if line.type == "agent" and isinstance(line.agent_kind, str):
                step = {
                    "review": "ticket:review",
                    "replan": "ticket:replan",
                    "plan": "change:plan",
                }.get(line.agent_kind, "ticket:implement")
            elif line.type == "gate":
                if line.gate_scope == "attempt":
                    step = "ticket:attempt-gate"
                elif line.gate_scope in ("integration", "full"):
                    step = "ticket:merge"
        if step is None or step not in facts.steps:
            continue
        start, end, duration, outcome = line.start, line.end, line.duration_s, line.outcome
        if (
            not isinstance(start, str)
            or not isinstance(end, str)
            or not isinstance(outcome, str)
            or not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or duration < 0
            or (isinstance(duration, float) and not math.isfinite(duration))
        ):
            continue
        path.append(dict(step=step, start=start, end=end, duration_s=duration, outcome=outcome))
    return tuple(path) or None


def select(facts: GraphFacts, scope: Scope) -> dict[str, tuple[RowFacts, ...]]:
    """Decision 2: the rows of live work, of a ticket's tree or of a change, per repo.

    Raises `LookupError(name)` when a ticket or change selects nothing.
    """
    picked: dict[str, list[RowFacts]] = {}
    if scope.ticket is not None:
        root = _root_of(scope.ticket) or scope.ticket
        dbs = [facts.root_db] if facts.root_db is not None else list(facts.rows)
        for db in dbs:
            for r in facts.rows.get(db, ()):
                if r.id == root or r.id.startswith(root + "."):
                    picked.setdefault(db, []).append(r)
        if not picked:
            raise LookupError(scope.ticket)
    elif scope.change is not None:
        if not _change_value_ok(scope.change):
            raise LookupError(scope.change)
        label = "change:" + scope.change
        for db, rows in facts.rows.items():
            roots = [r.id for r in rows if label in r.labels]
            for r in rows:
                if any(r.id == x or r.id.startswith(x + ".") for x in roots):
                    picked.setdefault(db, []).append(r)
        if not picked:
            raise LookupError(scope.change)
    else:
        for db, rows in facts.rows.items():
            for r in rows:
                if _is_open(r) or (
                    r.status == "closed"
                    and ("awaiting-review" in r.labels or "ready-to-merge" in r.labels)
                ):
                    picked.setdefault(db, []).append(r)
    return {db: tuple(rows) for db, rows in picked.items()}


def _all_relations(facts: GraphFacts) -> set[Relation]:
    """Every relation of Decision 5 whose both ends are rows of `facts`."""
    known = {instance_id(db, r.id) for db, rows in facts.rows.items() for r in rows}
    found: set[Relation] = set()

    def add(frm: str, rel: str, to: str) -> None:
        if frm in known and to in known:
            found.add(Relation(frm, rel, to))

    for db, rows in facts.rows.items():
        for r in rows:
            tid = r.id
            if not _id_ok(tid):
                continue
            me = instance_id(db, tid)
            parent = r.parent
            if not _id_ok(parent):
                head, dot, tail = tid.rpartition(".")
                parent = head if dot and tail.isdigit() and _id_ok(head) else None
            if parent:
                add(me, "parent", instance_id(db, parent))
            for target, dtype in r.dependencies:
                if not _id_ok(target) or not dtype.strip() or dtype == "parent-child":
                    continue
                add(me, dtype, instance_id(db, target))
            if r.local_review_of is None and _id_ok(r.reviews):
                add(me, "reviews", instance_id(db, r.reviews))
            for rid in r.local_reviews:
                add(instance_id(db, rid), "reviews", me)
    for rec in facts.changes:
        if rec.db not in facts.rows or not _id_ok(rec.change_ticket):
            continue
        for t in rec.tickets:
            if _id_ok(t):
                add(instance_id(rec.db, rec.change_ticket), "plans", instance_id(rec.db, t))
    for wp in facts.work_packages:
        if _id_ok(wp.key) and _id_ok(wp.epic) and isinstance(wp.target, str):
            add(instance_id(facts.system, wp.key), "delegates", instance_id(wp.target, wp.epic))
    for q in facts.questions:
        if not _id_ok(q.id):
            continue
        me = instance_id(q.db, q.id)
        if _id_ok(q.blocks):
            add(me, "asks", instance_id(q.db, q.blocks))
        if isinstance(q.mirror_db, str) and _id_ok(q.mirror_id):
            add(instance_id(q.mirror_db, q.mirror_id), "mirrors", me)
    return found


def closure(
    facts: GraphFacts, selected: Mapping[str, tuple[RowFacts, ...]]
) -> tuple[dict[str, tuple[RowFacts, ...]], tuple[Relation, ...]]:
    """Decision 2, one hop: the selection plus every row a relation links to a selected row.

    Relations are kept only when at least one end is selected, so far ends carry only relations
    to selected rows. Both ends of every relation are rows of the returned selection.
    """
    chosen = {instance_id(db, r.id) for db, rows in selected.items() for r in rows}
    kept = sorted(
        (rel for rel in _all_relations(facts) if rel.frm in chosen or rel.to in chosen),
        key=lambda rel: (rel.frm, rel.rel, rel.to),
    )
    wanted = chosen | {end for rel in kept for end in (rel.frm, rel.to)}
    out: dict[str, tuple[RowFacts, ...]] = {}
    for db, rows in facts.rows.items():
        found = tuple(r for r in rows if instance_id(db, r.id) in wanted)
        if found:
            out[db] = found
    return out, tuple(kept)


def project_graph(
    facts: GraphFacts,
    approvals: Mapping[tuple[str, str], ApprovalView],
    orders: Sequence[tuple[str, Sequence[str]]],
    scope: Scope,
) -> GraphView:
    """The instances and relations of the selected live work (ADR-0143).

    The per-repo `orders` are numbered repo after repo in the given sequence order, from 1
    (Decision 5); a row in no order has no queue position.
    """
    selected = select(facts, scope)
    chosen, relations = closure(facts, selected)
    positions: dict[str, int] = {}
    position = 0
    for db, order in orders:
        for tid in order:
            position += 1
            positions.setdefault(instance_id(db, tid), position)
    instances = []
    for db, rows in chosen.items():
        for r in rows:
            kind = kind_of(r, facts)
            step = step_of(r, kind, facts, approvals.get((db, r.id)))
            change_key = next(
                (
                    instance_id(db, rec.key)
                    for rec in facts.changes
                    if rec.db == db and rec.change_ticket == r.id
                ),
                None,
            )
            me = instance_id(db, r.id)
            instances.append(
                InstanceView(
                    id=me,
                    kind=kind,
                    repo=db,
                    title=r.title,
                    status=status_of(r),
                    step=step,
                    role=r.role,
                    loops=loops_of(r),
                    path=path_of(r, kind, facts, change_key),
                    queue=positions.get(me),
                )
            )
    instances.sort(key=lambda i: i.id)
    return GraphView(tuple(instances), relations)
