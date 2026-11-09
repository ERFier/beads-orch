"""Read model projection and decisions (REQ-614..617, ADR-0132).

Pure: `project` turns gathered `Facts` into one immutable `ReadModel`; `approval_need` and
`waiting_reason` are the two decisions it uses. Nothing here reads git, Beads, config or files;
the builder in `app` gathers the facts. Titles, names and question texts stay data.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from ..core.units import UnitKind, UnitRef
from . import flowview
from .admission import gate_waits_text


class Need(enum.Flag):
    """Which optional facts were gathered; reading a view field without its need fails."""

    NONE = 0
    WAITING = enum.auto()
    TOOLS = enum.auto()
    CLOSED = enum.auto()
    FLOW = enum.auto()
    GRAPH = enum.auto()


ApprovalKind = Literal[
    "hold",
    "change-branch",
    "approved",
    "required",
    "off",
    "undecided",
    "policy-human",
    "policy-auto",
]
Slot = Literal["holding", "waiting", "none"]
UNPLANNED = "unplanned"


@dataclass(frozen=True)
class WaitReason:
    """Why an open ticket is not in the dispatch order: a code and its detail text."""

    code: str
    detail: str = ""


@dataclass(frozen=True)
class ApprovalFacts:
    """Everything `approval_need` decides from; gathered by the builder, none read here."""

    tip: str | None
    needs_human: bool
    is_change_epic: bool
    target: str
    base: str
    approved_tip: str | None = None
    approved_by: str = ""
    mode: bool | None = None
    forced: bool = False
    has_decision: bool = False
    decision_human: bool = False
    score: float | int | None = None
    threshold: float | int | None = None
    fingerprint_current: bool = False
    decision: Mapping[str, object] | None = field(default=None, hash=False)


@dataclass(frozen=True)
class ApprovalView:
    """The approval decision plus the data `cli` needs for its marker texts."""

    kind: ApprovalKind
    needs_human: bool
    tip: str | None = None
    target: str = ""
    approved_by: str = ""
    score: float | int | None = None
    threshold: float | int | None = None
    decision: Mapping[str, object] | None = field(default=None, hash=False)


_NEEDS_HUMAN: dict[str, bool] = {
    "hold": True,
    "change-branch": False,
    "approved": False,
    "required": True,
    "off": False,
    "undecided": False,
    "policy-human": True,
    "policy-auto": False,
}


def approval_need(f: ApprovalFacts) -> ApprovalView:
    """Decide in the order of ADR-0132 Decision 3: first matching kind wins."""
    kind: ApprovalKind
    if f.needs_human:
        kind = "hold"
    elif not f.is_change_epic and f.target != f.base:
        kind = "change-branch"
    elif f.approved_tip is not None and f.tip is not None and f.approved_tip == f.tip:
        kind = "approved"
    elif f.forced or f.mode is True:
        kind = "required"
    elif f.mode is False:
        kind = "off"
    elif not f.has_decision or f.tip is None or not f.fingerprint_current:
        kind = "undecided"
    elif f.decision_human:
        kind = "policy-human"
    else:
        kind = "policy-auto"
    return ApprovalView(
        kind,
        _NEEDS_HUMAN[kind],
        f.tip,
        f.target,
        f.approved_by,
        f.score,
        f.threshold,
        decision=f.decision,
    )


def waiting_reason(
    *,
    skip: tuple[str, str] | None,
    ready: bool,
    wip_text: str,
    status: str,
    job: str,
    question: tuple[str, str] | None,
    blockers: tuple[str, ...],
) -> WaitReason:
    """First reason that applies (ADR-0132 Decision 4).

    `skip` is the dispatch filter's reason, or `ancestor-running`, as `(code, detail)`;
    `question` is `(id, answerer)` of an unanswered question that blocks the ticket.
    """
    if skip is not None:
        return WaitReason(*skip)
    if ready:
        return WaitReason("wip", wip_text)
    if status == "in_progress":
        return WaitReason("in-progress", job)
    if question is not None:
        return WaitReason("question", f"{question[0]} ({question[1]})")
    if blockers:
        return WaitReason("blocked", ", ".join(blockers))
    return WaitReason("not-ready", "")


@dataclass(frozen=True)
class WipFacts:
    review: int = 0
    queued: int = 0
    merging: int = 0
    running_new: int = 0
    limit: int = 0
    held: bool = False
    gated: tuple[tuple[str, str], ...] = ()  # (key, target) of the counted gate waits

    @property
    def text(self) -> str:
        extra = f" (+{self.merging} merging, not counted)" if self.merging else ""
        return (
            f"{self.review} in review, {self.queued} queued for merge{extra}"
            f", {self.running_new} new running{gate_waits_text(self.gated)}"
            f", wip_limit {self.limit}"
        )


@dataclass(frozen=True)
class TicketFacts:
    """One open row of a repo with the per-ticket facts the builder gathered."""

    db: str
    id: str
    title: str = ""
    labels: tuple[str, ...] = ()
    status: str = "open"
    role: str = ""
    stage: str | None = None
    position: int | None = None
    #: the role belongs to the repo's level and the ticket is not in the dispatch order
    waits: bool = False
    skip: tuple[str, str] | None = None
    ready: bool = False
    job: str = ""
    question: tuple[str, str] | None = None
    blockers: tuple[str, ...] = ()
    approval: ApprovalFacts | None = None
    review: tuple[str, ...] = ()
    wp_repo: str = ""
    tool: str | None = None


@dataclass(frozen=True)
class ClosedFacts:
    id: str
    title: str = ""
    labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChangeFacts:
    """A change-level unit; `state` is the C2 state value, `None` without a record."""

    db: str
    name: str
    epic: str
    branch: str | None = None
    state: str | None = None
    slot: Slot = "none"
    resolution: str = ""
    blocked_reason: str = ""
    conflicts: tuple[str, ...] = ()
    epic_approval: ApprovalFacts | None = None
    #: the state key `<db>:<key>` the lines of `Changes:` sort by
    key: str = ""
    #: the in-flight display name of a unit in a slot (`bugs-<name>`, `replan-<ticket>`)
    slot_name: str = ""
    #: a planned change (`integration: true`) whose branch the first ticket will create
    not_started: bool = False
    #: the record waits for the change merge (`change_merge: pending`)
    merge_pending: bool = False


@dataclass(frozen=True)
class RepoFacts:
    db: str
    tickets: tuple[TicketFacts, ...] = ()
    changes: tuple[ChangeFacts, ...] = ()
    wip: WipFacts = WipFacts()
    slot_limit: int | None = None
    order: tuple[str, ...] = ()
    stages: tuple[tuple[str, int, str], ...] = ()
    closed: tuple[ClosedFacts, ...] = ()
    #: units holding a slot, in `slots.units` order; waiting units, in dispatch-rank order
    holding: tuple[UnitRef, ...] = ()
    waiting: tuple[UnitRef, ...] = ()


@dataclass(frozen=True)
class Facts:
    repos: tuple[RepoFacts, ...] = ()
    gathered: Need = Need.NONE
    paused: str | None = None
    marks: tuple[tuple[str, int], ...] = ()
    #: the stage counts over the candidates of every repo, with the oldest age text
    stages: tuple[tuple[str, int, str], ...] = ()
    #: the repos with a change or release pipeline, in the loop's repo order
    pipeline_repos: tuple[str, ...] = ()
    #: WIP counts of the whole workspace; `held` is true when any repo holds new work
    wip: WipFacts = WipFacts()
    #: the open rows each repo gave, for the readers of the blocks that are not unit sections
    open_rows: Mapping[str, list[dict]] = field(default_factory=dict)
    #: the graph facts, gathered only with `Need.GRAPH`, and the scope that selects from them
    graph: flowview.GraphFacts | None = None
    scope: flowview.Scope = flowview.Scope()
    #: one `graph: <repo>: <reason>` line per repo that was left out
    problems: tuple[str, ...] = ()


def _need(gathered: Need, need: Need, field: str) -> None:
    if need not in gathered:
        raise LookupError(f"{field} was not gathered (needs Need.{need.name})")


@dataclass(frozen=True)
class TicketView:
    db: str
    id: str
    title: str
    labels: tuple[str, ...]
    status: str
    role: str
    stage: str | None
    position: int | None
    approval: ApprovalView | None
    change: UnitRef | None
    review: tuple[str, ...]
    wp_repo: str
    gathered: Need
    _waiting: WaitReason | None = None
    _questions: tuple[str, ...] = ()
    _tool: str | None = None

    @property
    def waiting(self) -> WaitReason | None:
        _need(self.gathered, Need.WAITING, "TicketView.waiting")
        return self._waiting

    @property
    def tool(self) -> str | None:
        _need(self.gathered, Need.TOOLS, "TicketView.tool")
        return self._tool


@dataclass(frozen=True)
class ChangeView:
    ref: UnitRef
    name: str
    epic: str
    branch: str | None
    state: str
    slot: Slot
    open_members: tuple[str, ...]
    resolution: str
    blocked_reason: str
    conflicts: tuple[str, ...]
    epic_approval: ApprovalView | None
    key: str = ""
    slot_name: str = ""
    not_started: bool = False
    merge_pending: bool = False


@dataclass(frozen=True)
class RepoView:
    db: str
    tickets: tuple[TicketView, ...]
    changes: tuple[ChangeView, ...]
    wip: WipFacts
    wip_text: str
    slot_limit: int | None
    order: tuple[str, ...]
    stages: tuple[tuple[str, int, str], ...]
    gathered: Need
    _closed: tuple[ClosedFacts, ...] = ()
    holding: tuple[UnitRef, ...] = ()
    waiting: tuple[UnitRef, ...] = ()

    @property
    def closed(self) -> tuple[ClosedFacts, ...]:
        _need(self.gathered, Need.CLOSED, "RepoView.closed")
        return self._closed


@dataclass(frozen=True)
class ReadModel:
    repos: tuple[RepoView, ...]
    gathered: Need
    paused: str | None = None
    marks: tuple[tuple[str, int], ...] = ()
    stages: tuple[tuple[str, int, str], ...] = ()
    pipeline_repos: tuple[str, ...] = ()
    wip: WipFacts = WipFacts()
    open_rows: Mapping[str, list[dict]] = field(default_factory=dict)
    problems: tuple[str, ...] = ()
    _graph: flowview.GraphView | None = None

    @property
    def graph(self) -> flowview.GraphView:
        _need(self.gathered, Need.GRAPH, "ReadModel.graph")
        return self._graph if self._graph is not None else flowview.GraphView((), ())

    def repo(self, db: str) -> RepoView | None:
        return next((r for r in self.repos if r.db == db), None)


def _change_ref(c: ChangeFacts) -> UnitRef:
    return UnitRef(UnitKind.CHANGE, c.db, c.name)


def _member_of(ticket_id: str, changes: tuple[ChangeFacts, ...]) -> ChangeFacts | None:
    """The change whose epic the ticket descends from (longest epic wins)."""
    hits = [c for c in changes if c.epic and ticket_id.startswith(c.epic + ".")]
    return max(hits, key=lambda c: len(c.epic), default=None)


def _ticket_view(t: TicketFacts, repo: RepoFacts, gathered: Need) -> TicketView:
    owner = _member_of(t.id, repo.changes)
    waiting = None
    if Need.WAITING in gathered and t.waits:
        waiting = waiting_reason(
            skip=t.skip,
            ready=t.ready,
            wip_text=repo.wip.text,
            status=t.status,
            job=t.job,
            question=t.question,
            blockers=t.blockers,
        )
    return TicketView(
        db=t.db,
        id=t.id,
        title=t.title,
        labels=t.labels,
        status=t.status,
        role=t.role,
        stage=t.stage,
        position=t.position,
        approval=approval_need(t.approval) if t.approval is not None else None,
        change=_change_ref(owner) if owner is not None else None,
        review=t.review,
        wp_repo=t.wp_repo,
        gathered=gathered,
        _waiting=waiting,
        _questions=(t.question[0],) if t.question else (),
        _tool=t.tool,
    )


def _change_view(c: ChangeFacts, repo: RepoFacts) -> ChangeView:
    members = tuple(t.id for t in repo.tickets if c.epic and t.id.startswith(c.epic + "."))
    return ChangeView(
        ref=_change_ref(c),
        name=c.name,
        epic=c.epic,
        branch=c.branch,
        state=c.state if c.state is not None else UNPLANNED,
        slot=c.slot,
        open_members=members,
        resolution=c.resolution,
        blocked_reason=c.blocked_reason,
        conflicts=c.conflicts,
        epic_approval=approval_need(c.epic_approval) if c.epic_approval is not None else None,
        key=c.key,
        slot_name=c.slot_name,
        not_started=c.not_started,
        merge_pending=c.merge_pending,
    )


def project(facts: Facts) -> ReadModel:
    """Build the read model: views, change membership, change views and repo views."""
    repos = []
    for r in facts.repos:
        repos.append(
            RepoView(
                db=r.db,
                tickets=tuple(_ticket_view(t, r, facts.gathered) for t in r.tickets),
                changes=tuple(_change_view(c, r) for c in r.changes),
                wip=r.wip,
                wip_text=r.wip.text,
                slot_limit=r.slot_limit,
                order=r.order,
                stages=r.stages,
                gathered=facts.gathered,
                _closed=r.closed,
                holding=r.holding,
                waiting=r.waiting,
            )
        )
    graph = None
    if Need.GRAPH in facts.gathered and facts.graph is not None:
        approvals = {
            (t.db, t.id): approval_need(t.approval)
            for r in facts.repos
            for t in r.tickets
            if t.approval is not None
        }
        orders = [(r.db, r.order) for r in facts.repos]
        try:
            graph = flowview.project_graph(facts.graph, approvals, orders, facts.scope)
        except LookupError:
            if not facts.problems:
                raise
            graph = flowview.GraphView((), ())  # a failed repo explains the empty selection
    return ReadModel(
        tuple(repos),
        facts.gathered,
        facts.paused,
        facts.marks,
        facts.stages,
        facts.pipeline_repos,
        facts.wip,
        facts.open_rows,
        facts.problems,
        graph,
    )
