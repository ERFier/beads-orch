"""Units: the things orch drives through a state machine (ADR-0119).

Types only. A unit is one piece of work with its own life: a ticket, its review, a question
for an agent or a human, a delegated work package, a change and the runs around them. Every
unit has a kind, a reference that names it across restarts, and a versioned record. The
repositories that read and write records live in `store` (candidates beads-orch-td2a, -xnby,
-yb73); the state machines live in the flow engine (beads-orch-26ha).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from enum import StrEnum
from types import MappingProxyType
from typing import ClassVar, Self

#: Version of the record layout; a store migrates older records when it reads them.
RECORD_SCHEMA = 1


class UnitKind(StrEnum):
    """The kinds of unit. The value is the stable name used in references and stored records."""

    TICKET = "ticket"
    REVIEW = "review"
    QUESTION = "question"
    WORK_PACKAGE = "work-package"
    CHANGE = "change"
    MINI_CHANGE = "mini-change"
    BUG_BATCH = "bug-batch"
    ARCHIVE = "archive"
    RESOLUTION = "resolution"
    PIPELINE_RUN = "pipeline-run"
    RELEASE_RUN = "release-run"
    RANKING = "ranking"
    PROPOSAL = "proposal"


@dataclass(frozen=True, order=True)
class UnitRef:
    """Names one unit: its kind, the repo database and a key unique within kind and database.

    The key is the Beads id for ticket-backed units and the change folder or run id otherwise.
    `str()` gives `<kind>:<db>:<key>`; `parse` reads it back.
    """

    kind: UnitKind
    db: str
    key: str

    def __post_init__(self) -> None:
        if not self.db or ":" in self.db:
            raise ValueError(f"unit db must be non-empty without ':': {self.db!r}")
        if not self.key:
            raise ValueError("unit key must be non-empty")

    def __str__(self) -> str:
        return f"{self.kind.value}:{self.db}:{self.key}"

    @classmethod
    def parse(cls, text: str) -> UnitRef:
        """Read a reference written by `str()`; the key may contain ':'."""
        kind, sep, rest = text.partition(":")
        db, sep2, key = rest.partition(":")
        if not (sep and sep2):
            raise ValueError(f"not a unit reference: {text!r}")
        return cls(UnitKind(kind), db, key)


@dataclass(frozen=True)
class UnitRecord:
    """The persisted state of one unit.

    `version` grows by one with every write; a store refuses a write whose version is not the
    stored version plus one (optimistic concurrency). `state` is the unit's state-machine state.
    `data` holds the kind-specific fields; typed views over it come with the kind's candidate.
    """

    ref: UnitRef
    state: str
    version: int = 1
    updated: str = ""
    data: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))
    schema: int = RECORD_SCHEMA

    def __post_init__(self) -> None:
        if self.version < 1:
            raise ValueError(f"record version must be >= 1: {self.version}")
        if not self.state:
            raise ValueError("record state must be non-empty")
        if not isinstance(self.data, MappingProxyType):
            object.__setattr__(self, "data", MappingProxyType(dict(self.data)))

    def advance(self, state: str, updated: str, **data: object) -> UnitRecord:
        """Return the next version in `state`, with `data` merged over the current fields."""
        return replace(
            self,
            state=state,
            version=self.version + 1,
            updated=updated,
            data=MappingProxyType({**self.data, **data}),
        )


class StaleRecord(RuntimeError):
    """A repository write did not advance its held record's version by one."""


def _freeze(value: object) -> object:
    """Copy stored containers so nested mappings cannot mutate a record."""
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    return value


def _thaw(value: object) -> object:
    """Turn frozen containers back into plain JSON data: mappings to dicts, tuples to lists."""
    if isinstance(value, Mapping):
        return {k: _thaw(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_thaw(v) for v in value]
    return value


@dataclass(frozen=True, kw_only=True)
class _RunRecord:
    """Run fields shared by tickets and their review tickets.

    Optional fields default to None because a new entry does not create them. Findings remain
    stored text; history and created ids are immutable sequences in the typed view.
    """

    _KIND: ClassVar[UnitKind]
    ref: UnitRef = field(kw_only=False)
    version: int = 1
    schema: int = RECORD_SCHEMA
    attempts: int = 0
    review_rounds: int = 0
    sendbacks: int = 0
    conflict_sendbacks: int = 0
    replans: int = 0
    history: tuple[str, ...] = ()
    findings: str | None = None
    branch: str | None = None
    sent_back: Mapping[str, object] | None = None
    questions_at_replan: int | None = None
    review_tool: str | None = None
    session: Mapping[str, object] | None = None
    last_gate: Mapping[str, object] | None = None
    gate_ok: Mapping[str, object] | None = None
    target_red: Mapping[str, object] | None = None
    created: Sequence[str] | None = None
    had_defect: bool | None = None
    flaky_gates: int | None = None
    decision: Mapping[str, object] | None = None
    structural_debt: Sequence[Mapping[str, object]] | None = None
    approval: Mapping[str, object] | None = None
    approval_summary: Mapping[str, object] | None = None
    human_approval: str | None = None
    review_request: Mapping[str, object] | None = None
    node: str | None = None
    extra: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if self.ref.kind is not self._KIND:
            raise ValueError(f"{type(self).__name__} requires a {self._KIND.value} reference")
        if self.version < 1:
            raise ValueError(f"record version must be >= 1: {self.version}")
        for f in fields(self):
            value = getattr(self, f.name)
            if isinstance(value, (Mapping, list, tuple)):
                object.__setattr__(self, f.name, _freeze(value))

    def evolve(self, **changes: object) -> Self:
        """Return the next version; identity and record metadata cannot be replaced."""
        allowed = {f.name for f in fields(self)} - {"ref", "version", "schema"}
        unknown = changes.keys() - allowed
        if unknown:
            raise TypeError(f"fields cannot be evolved: {', '.join(sorted(unknown))}")
        # Field names are checked above; replace cannot statically type dynamic keyword values.
        return replace(self, version=self.version + 1, **changes)  # type: ignore[arg-type]

    def noted(self, *lines: str) -> Self:
        """Append history lines in a new version."""
        return self.evolve(history=(*self.history, *lines))

    def to_unit(self) -> UnitRecord:
        """The unit view; its state is the stored flow node (`start` for a record without one)."""
        data = dict(self.extra)
        data.update(
            (f.name, getattr(self, f.name))
            for f in fields(self)
            if f.name not in {"ref", "version", "schema", "extra"}
        )
        return UnitRecord(
            self.ref,
            self.node or "start",
            version=self.version,
            schema=self.schema,
            data=data,
        )


@dataclass(frozen=True)
class TicketRecord(_RunRecord):
    """Typed, versioned run state of a ticket."""

    _KIND: ClassVar[UnitKind] = UnitKind.TICKET
    escalations: int = 0


@dataclass(frozen=True)
class ReviewRecord(_RunRecord):
    """A review ticket's run state and the ticket it reviews."""

    _KIND: ClassVar[UnitKind] = UnitKind.REVIEW
    review_of: str


@dataclass(frozen=True)
class PendingReview:
    """A review creation request retained for crash recovery."""

    title: str
    role: str
    desc: str
    started: str


class ChangeState(StrEnum):
    """The derived state of a change-level unit, in the order the checks run."""

    DONE = "done"
    MERGED = "merged"
    CONFLICT = "conflict"
    BLOCKED = "blocked"
    MERGE_PENDING = "merge-pending"
    WAITING_SLOT = "waiting-slot"
    OPEN = "open"


class ResolutionState(StrEnum):
    """Where a conflict resolution stands."""

    OPEN = "open"
    RESOLVING = "resolving"
    HANDED_BACK = "handed-back"


class ArchiveState(StrEnum):
    """Where the archive of a change stands."""

    WAITING = "waiting"
    FILED = "filed"


def _check_ref(record: object, ref: UnitRef, kind: UnitKind) -> None:
    if ref.kind is not kind:
        raise ValueError(f"{type(record).__name__} requires a {kind.value} reference")


@dataclass(frozen=True)
class ArchiveRecord:
    """The archive step of a change: the ticket once filed, else the tickets it waits for."""

    _KIND: ClassVar[UnitKind] = UnitKind.ARCHIVE
    ref: UnitRef
    ticket: str | None = None
    waiting_for: tuple[str, ...] = ()
    node: str | None = None

    def __post_init__(self) -> None:
        _check_ref(self, self.ref, self._KIND)
        object.__setattr__(self, "waiting_for", tuple(self.waiting_for))

    @property
    def state(self) -> ArchiveState:
        return ArchiveState.FILED if self.ticket else ArchiveState.WAITING


@dataclass(frozen=True)
class ResolutionRecord:
    """A merge conflict: the paths in conflict and the ticket that resolves them."""

    _KIND: ClassVar[UnitKind] = UnitKind.RESOLUTION
    ref: UnitRef
    paths: tuple[str, ...] = ()
    ticket: str | None = None

    def __post_init__(self) -> None:
        _check_ref(self, self.ref, self._KIND)
        object.__setattr__(self, "paths", tuple(self.paths))

    @property
    def exists(self) -> bool:
        """A resolution exists while paths are in conflict or a ticket is stored."""
        return bool(self.paths) or self.ticket is not None

    @property
    def state(self) -> ResolutionState:
        if self.ticket is None:
            return ResolutionState.OPEN
        return ResolutionState.RESOLVING if self.ticket else ResolutionState.HANDED_BACK


@dataclass(frozen=True, kw_only=True)
class _ChangeLevelRecord:
    """Fields and transitions shared by changes, mini changes and bug batches.

    A transition returns the next version and never checks the state it starts from.
    """

    _KIND: ClassVar[UnitKind]
    ref: UnitRef = field(kw_only=False)
    version: int = 1
    schema: int = RECORD_SCHEMA
    tickets: Mapping[str, tuple[str, ...]] = field(default_factory=lambda: MappingProxyType({}))
    epic: str | None = None
    integration: bool = False
    integration_branch: str | None = None
    blocked: str | None = None
    resolution: ResolutionRecord | None = None
    done: bool = False
    node: str | None = None
    extra: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        _check_ref(self, self.ref, self._KIND)
        if self.version < 1:
            raise ValueError(f"record version must be >= 1: {self.version}")
        for f in fields(self):
            value = getattr(self, f.name)
            if isinstance(value, (Mapping, list, tuple)):
                object.__setattr__(self, f.name, _freeze(value))

    @property
    def key(self) -> str:
        """The state key `<db>:<key>` that log lines use."""
        return f"{self.ref.db}:{self.ref.key}"

    def _merge(self) -> str | None:
        return None

    def _waiting_slot(self) -> bool:
        return False

    @property
    def state(self) -> ChangeState:
        merge = self._merge()
        if self.done:
            return ChangeState.DONE
        if merge == "merged":
            return ChangeState.MERGED
        if self.resolution is not None and self.resolution.exists:
            return ChangeState.CONFLICT
        if self.blocked:
            return ChangeState.BLOCKED
        if merge == "pending":
            return ChangeState.MERGE_PENDING
        if self._waiting_slot():
            return ChangeState.WAITING_SLOT
        return ChangeState.OPEN

    def evolve(self, **changes: object) -> Self:
        """Return the next version; identity and record metadata cannot be replaced."""
        allowed = {f.name for f in fields(self)} - {"ref", "version", "schema"}
        unknown = changes.keys() - allowed
        if unknown:
            raise TypeError(f"fields cannot be evolved: {', '.join(sorted(unknown))}")
        # Field names are checked above; replace cannot statically type dynamic keyword values.
        return replace(self, version=self.version + 1, **changes)  # type: ignore[arg-type]

    def to_unit(self) -> UnitRecord:
        """The unit view with the stored flow node as state; sub-records appear in `data`."""
        data = dict(self.extra)
        data.update(
            (f.name, getattr(self, f.name))
            for f in fields(self)
            if f.name not in {"ref", "version", "schema", "extra", "node"}
        )
        return UnitRecord(
            self.ref,
            self.node or derive_change_node(self),
            version=self.version,
            schema=self.schema,
            data=data,
        )

    def _resolution(self) -> ResolutionRecord:
        return self.resolution or ResolutionRecord(
            UnitRef(UnitKind.RESOLUTION, self.ref.db, self.ref.key)
        )

    def blocked_by(self, reason: str) -> Self:
        return self.evolve(blocked=reason)

    def unblocked(self) -> Self:
        return self.evolve(blocked=None)

    def in_conflict(self, paths: Sequence[str]) -> Self:
        return self.evolve(resolution=replace(self._resolution(), paths=tuple(paths)))

    def resolving(self, ticket: str) -> Self:
        return self.evolve(resolution=replace(self._resolution(), ticket=ticket))

    def handed_back(self) -> Self:
        return self.evolve(resolution=replace(self._resolution(), ticket=""))

    def conflict_cleared(self) -> Self:
        return self.evolve(resolution=None)

    def finished(self) -> Self:
        return self.evolve(done=True)

    def reopened(self, *, new_plan: bool, integration: bool) -> Self:
        """A plan was recorded again: drop `done`; a new plan also drops the integration state."""
        changes: dict[str, object] = {"done": False, "integration": integration}
        if new_plan:
            changes.update(integration_branch=None, resolution=None, blocked=None)
            if "change_merge" in {f.name for f in fields(self)}:
                changes["change_merge"] = None
        return self.evolve(**changes)


def derive_change_node(record: _ChangeLevelRecord) -> str:
    """The node of a change-level record stored without one (ADR-0161 Decision 1)."""
    if record.done:
        return "done"
    if getattr(record, "change_merge", None):
        return "change-merge"
    archive = getattr(record, "archive", None)
    if archive is not None and archive.ticket:
        return "archive"
    if getattr(record, "open_plan", None):
        return "replan" if record.tickets else "plan"
    return "tickets"


def derive_archive_node(labels: Collection[str] | None, status: str | None) -> str:
    """The node of an Archive stored without one, from its ticket's labels and status."""
    if labels is None or status is None:
        return "start"
    if "ready-to-merge" in labels or status == "closed":
        return "merge"
    return "run" if status == "in_progress" else "start"


@dataclass(frozen=True, kw_only=True)
class _MergeRecord(_ChangeLevelRecord):
    """Fields and transitions of units that merge into the base branch and are archived."""

    tasks: object = None
    change_merge: str | None = None
    archive: ArchiveRecord | None = None
    test_budget: object = None
    security_review: object = None

    def security_review_set(self, value: Mapping[str, object] | None) -> Self:
        return self.evolve(security_review=None if value is None else dict(value))

    def _merge(self) -> str | None:
        return self.change_merge

    def _archive(self) -> ArchiveRecord:
        return self.archive or ArchiveRecord(UnitRef(UnitKind.ARCHIVE, self.ref.db, self.ref.key))

    def merge_pending(self) -> Self:
        return self.evolve(change_merge="pending")

    def merged(self) -> Self:
        return self.evolve(change_merge="merged")

    def waiting_for(self, ids: Sequence[str]) -> Self:
        return self.evolve(archive=replace(self._archive(), waiting_for=tuple(ids)))

    def waiting_cleared(self) -> Self:
        return self.evolve(archive=replace(self._archive(), waiting_for=()))


@dataclass(frozen=True, kw_only=True)
class ChangeRecord(_MergeRecord):
    """A change folder: plan, integration branch, merge and archive."""

    _KIND: ClassVar[UnitKind] = UnitKind.CHANGE
    format: str | None = None
    commit: str | None = None
    change_ticket: str | None = None
    open_plan: object = None

    def archive_filed(self, ticket: str) -> Self:
        return self.evolve(archive=replace(self._archive(), ticket=ticket))


@dataclass(frozen=True, kw_only=True)
class BugBatchRecord(_MergeRecord):
    """A batch of bug tickets worked as one change; it may wait for a slot."""

    _KIND: ClassVar[UnitKind] = UnitKind.BUG_BATCH
    slot_waiting_since: str | None = None

    def _waiting_slot(self) -> bool:
        return self.slot_waiting_since is not None

    def slot_granted(self) -> Self:
        return self.evolve(slot_waiting_since=None)


@dataclass(frozen=True, kw_only=True)
class MiniChangeRecord(_ChangeLevelRecord):
    """The replan of one ticket; never merged as a change."""

    _KIND: ClassVar[UnitKind] = UnitKind.MINI_CHANGE
    branch_prefix: str | None = None


class QuestionState(StrEnum):
    """Where a question stands: answered, its notification deferred, or still asked."""

    ASKED = "asked"
    DEFERRED = "deferred"
    ANSWERED = "answered"


@dataclass(frozen=True)
class QuestionMirror:
    """The system-level question ticket that mirrors a repo question."""

    db: str
    id: str


@dataclass(frozen=True, kw_only=True)
class QuestionRecord:
    """Typed, versioned view of a stored question.

    `stored()` gives the dict of the stored form. A field that was absent in the stored dict
    stays absent: `_present` (not compared, not shown) holds the stored keys the record was read
    with, `evolve` adds the names it changes, and a field that is set (not None, options not
    empty) is written even when it is not listed. A transition returns the next version, sets
    the fields today's code sets and never checks the state it starts from.
    """

    db: str
    id: str
    blocks: str
    question: str
    context: str | None = None
    options: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    suggest: str | None = None
    answerer: str | None = None
    asked_for: str | None = None
    asked_at: str | None = None
    answer: str | None = None
    answered_by: str | None = None
    answered_at: str | None = None
    general: bool | None = None
    mirror: QuestionMirror | None = None
    triage_role: str | None = None
    notify_deferred: bool | None = None
    stop: str | None = None
    reused_from: str | None = None
    opus_note: str | None = None
    version: int = 1
    schema: int = RECORD_SCHEMA
    extra: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))
    _present: frozenset[str] = field(default=frozenset(), compare=False, repr=False)

    _STORED: ClassVar[tuple[str, ...]] = (
        "db", "id", "blocks", "question", "context", "options", "suggest", "answerer",
        "asked_for", "asked_at", "answer", "answered_by", "answered_at", "general", "mirror",
        "triage_role", "notify_deferred", "stop", "reused_from", "opus_note",
    )  # fmt: skip

    def __post_init__(self) -> None:
        if self.version < 1:
            raise ValueError(f"record version must be >= 1: {self.version}")
        object.__setattr__(self, "options", _freeze(dict(self.options)))
        object.__setattr__(self, "extra", _freeze(dict(self.extra)))
        object.__setattr__(self, "_present", frozenset(self._present))

    @property
    def ref(self) -> UnitRef:
        return UnitRef(UnitKind.QUESTION, self.db, self.id)

    @property
    def state(self) -> QuestionState:
        if self.answer:
            return QuestionState.ANSWERED
        return QuestionState.DEFERRED if self.notify_deferred is True else QuestionState.ASKED

    def evolve(self, **changes: object) -> Self:
        """Return the next version; identity and record metadata cannot be replaced."""
        allowed = {f.name for f in fields(self) if f.init} - {"version", "schema", "_present"}
        unknown = changes.keys() - allowed
        if unknown:
            raise TypeError(f"fields cannot be evolved: {', '.join(sorted(unknown))}")
        present = self._present | (changes.keys() & set(self._STORED))
        # Field names are checked above; replace cannot statically type dynamic keyword values.
        return replace(
            self,
            version=self.version + 1,
            _present=present,
            **changes,  # type: ignore[arg-type]
        )

    def to_unit(self) -> UnitRecord:
        data = self.stored()
        for name in ("version", "schema"):
            del data[name]
        return UnitRecord(self.ref, "recorded", version=self.version, schema=self.schema, data=data)

    def stored(self) -> dict[str, object]:
        """The dict of the stored form: extra first, then every field that is set or present."""
        out: dict[str, object] = {k: _thaw(v) for k, v in self.extra.items()}
        for name in self._STORED:
            value = getattr(self, name)
            if name in ("db", "id", "blocks", "question"):
                out[name] = value
            elif name == "options":
                if value or name in self._present:
                    out[name] = dict(value)
            elif value is not None or name in self._present:
                out[name] = (
                    {"db": value.db, "id": value.id} if name == "mirror" and value else value
                )
        out["version"] = self.version
        out["schema"] = self.schema
        return out

    def triaged(self, role: str) -> Self:
        return self.evolve(answerer="opus", triage_role=role, notify_deferred=False)

    def deferred(self) -> Self:
        return self.evolve(notify_deferred=True)

    def released(self) -> Self:
        return self.evolve(notify_deferred=False)

    def escalated(self, note: str | None) -> Self:
        return self.evolve(answerer="human", opus_note=note)

    def mirrored(self, db: str, id: str) -> Self:
        return self.evolve(mirror=QuestionMirror(db, id))

    def reused(self, earlier: str) -> Self:
        return self.evolve(reused_from=earlier)

    def answered(self, text: str, by: str, at: str, general: bool) -> Self:
        return self.evolve(answer=text, answered_by=by, answered_at=at, general=general)


@dataclass(frozen=True, kw_only=True)
class WorkPackageRecord:
    """A system ticket's work package: the repo database it targets and its epic."""

    db: str
    key: str
    target: str | None = None
    epic: str | None = None
    extra: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "extra", _freeze(dict(self.extra)))

    @property
    def ref(self) -> UnitRef:
        return UnitRef(UnitKind.WORK_PACKAGE, self.db, self.key)

    def stored(self) -> dict[str, object]:
        return {
            **{k: _thaw(v) for k, v in self.extra.items()},
            "db": self.target,
            "epic": self.epic,
        }


# ---------------------------------------------------------------- runs, releases and ranking

#: Length caps of the stored lists; they equal the caps of today's readers (pinned by a test).
PROPOSED_MAX = 20
PARKED_MAX = 20
IN_FLIGHT_MAX = 20
PENDING_MAX = 20
ASKED_MAX = 200


class RunState(StrEnum):
    """Where a pipeline run stands; the stored `state` of the entry."""

    RUNNING = "running"
    WAITING = "waiting"
    HELD = "held"
    DONE = "done"


class ProposalState(StrEnum):
    """Where a proposal stands: the run's own, parked for an expedited batch, or history."""

    OPEN = "open"
    PARKED = "parked"
    PROPOSED = "proposed"


class RankingState(StrEnum):
    """Where the candidate ranking stands."""

    EMPTY = "empty"
    RANKING = "ranking"
    RANKED = "ranked"


@dataclass(frozen=True)
class RunHold:
    """A run held at a step; `ticket` is the hold ticket once it exists."""

    ticket: str | None
    step: str
    index: int
    since: str
    reason: str


@dataclass(frozen=True)
class CloseCheck:
    """The check that a hold ticket was closed by a human."""

    ticket: str
    state: str


@dataclass(frozen=True)
class SlotWait:
    """A plan waiting for a change slot."""

    priority: int
    since: str


@dataclass(frozen=True)
class InFlightChange:
    """A planned change that still occupies a change slot."""

    name: str
    key: str
    change_ticket: str | None
    plan: str
    run: str


@dataclass(frozen=True)
class RestartMark:
    """The process that asked for a restart, when, and the version it was running."""

    from_pid: int
    at: str
    version: str = ""


@dataclass(frozen=True)
class PendingRelease:
    """Release triggers taken together: the sources and the earliest time."""

    by: tuple[str, ...]
    at: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "by", tuple(self.by))


@dataclass(frozen=True)
class ProposalRecord:
    """A proposal (kind proposal, key the change name).

    It has no version of its own: it is written with its run. History entries carry `batch` and
    `at`; their `ticket` and `folder` may be missing.
    """

    _KIND: ClassVar[UnitKind] = UnitKind.PROPOSAL
    change: str
    ticket: str | None = None
    folder: str | None = None
    candidates: tuple[str, ...] = ()
    change_ticket: str | None = None
    batch: str | None = None
    at: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "candidates", tuple(self.candidates))


@dataclass(frozen=True)
class ParkedProposal:
    """A proposal whose plan yielded to an expedited batch, with the run that made it."""

    run: str
    batch: str
    proposal: ProposalRecord
    change_ticket: str | None
    at: str


@dataclass(frozen=True)
class RunRequest:
    """A pause, resume, skip, start or batch request of `orch pipeline` or `orch release`."""

    key: str
    db: str
    action: str
    at: str
    batch: str | None = None
    step: str | None = None


@dataclass(frozen=True)
class ReleaseTrigger:
    """A flag that asks for a release, once its `after` record is done."""

    db: str
    source: str
    after: str | None
    at: str


@dataclass(frozen=True, kw_only=True)
class _PipelineRecord:
    """Every field of the change pipeline entry of one repo, typed.

    The stored `v` is `schema`, the stored `version` is `release_version`, and `run_state` is
    the stored `state`. A transition returns the next version, sets the fields today's code
    sets at that point and never checks the state it starts from.
    """

    _KIND: ClassVar[UnitKind] = UnitKind.PIPELINE_RUN
    db: str
    version: int = 1
    schema: int = RECORD_SCHEMA
    seen: tuple[str, ...] | None = None
    queue: tuple[str, ...] = ()
    run: str | None = None
    change: str | None = None
    name: str | None = None
    commit: str | None = None
    started: str | None = None
    steps: tuple[str, ...] = ()
    index: int = 0
    run_state: RunState = RunState.DONE
    since: str | None = None
    ticked: str | None = None
    message: str = ""
    ticket: str | None = None
    hold: RunHold | None = None
    close_check: CloseCheck | None = None
    batch: str | None = None
    change_ticket: str | None = None
    proposal: ProposalRecord | None = None
    plan: str | None = None
    release_version: str | None = None
    tag: str | None = None
    release: Mapping[str, object] | None = None
    nothing_released: bool = False
    installed: bool = False
    restart: RestartMark | None = None
    is_paused: bool = False
    history: tuple[ProposalRecord, ...] = ()
    unreleased: tuple[Mapping[str, object], ...] = ()
    in_flight: tuple[InFlightChange, ...] = ()
    parked_proposals: tuple[ParkedProposal, ...] = ()
    early: bool = False
    skipped_propose: bool = False
    slot_wait: SlotWait | None = None
    data: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))
    extra: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if self.version < 1:
            raise ValueError(f"record version must be >= 1: {self.version}")
        for f in fields(self):
            value = getattr(self, f.name)
            if isinstance(value, (Mapping, list, tuple)):
                object.__setattr__(self, f.name, _freeze(value))

    @property
    def kind(self) -> UnitKind:
        return self._KIND

    @property
    def ref(self) -> UnitRef | None:
        """`<kind>:<db>:<run>`; None before the first run of the repo."""
        return None if self.run is None else UnitRef(self._KIND, self.db, self.run)

    @property
    def state(self) -> RunState:
        return self.run_state

    def evolve(self, **changes: object) -> Self:
        """Return the next version; identity and record metadata cannot be replaced."""
        allowed = {f.name for f in fields(self)} - {"db", "version", "schema"}
        unknown = changes.keys() - allowed
        if unknown:
            raise TypeError(f"fields cannot be evolved: {', '.join(sorted(unknown))}")
        # Field names are checked above; replace cannot statically type dynamic keyword values.
        return replace(self, version=self.version + 1, **changes)  # type: ignore[arg-type]

    def to_unit(self) -> UnitRecord | None:
        """The unit view; None before the first run, which has no reference."""
        ref = self.ref
        if ref is None:
            return None
        data = dict(self.extra)
        data.update(
            (f.name, getattr(self, f.name))
            for f in fields(self)
            if f.name not in {"db", "version", "schema", "extra"}
        )
        return UnitRecord(
            ref, self.state.value, version=self.version, schema=self.schema, data=data
        )

    def proposals(self) -> Iterator[tuple[ProposalRecord, ProposalState]]:
        """Every proposal of the entry with its state."""
        if self.proposal is not None:
            yield self.proposal, ProposalState.OPEN
        for x in self.parked_proposals:
            yield x.proposal, ProposalState.PARKED
        for p in self.history:
            yield p, ProposalState.PROPOSED

    # -- transitions

    def begun(
        self,
        *,
        run: str,
        change: str | None,
        name: str | None,
        commit: str | None,
        steps: Sequence[str],
        index: int,
        now: str,
        early: bool = False,
    ) -> Self:
        """A run starts (today `_begin`): every field of the current run is reset."""
        return self.evolve(
            run=run,
            change=change,
            name=name,
            commit=commit,
            started=now,
            steps=tuple(steps),
            index=index,
            run_state=RunState.RUNNING,
            since=now,
            message="",
            ticket=None,
            hold=None,
            batch=None,
            change_ticket=None,
            proposal=None,
            plan=None,
            release_version=None,
            tag=None,
            release=None,
            nothing_released=False,
            installed=False,
            restart=None,
            early=early,
            slot_wait=None,
            data=MappingProxyType({}),
        )

    def _advanced(self, now: str) -> dict[str, object]:
        done = self.index + 1 >= len(self.steps)
        return {
            "index": self.index + 1,
            "ticket": None,
            "since": now,
            "run_state": RunState.DONE if done else RunState.RUNNING,
        }

    def step_done(self, now: str, message: str = "") -> Self:
        """The step finished: note its message and move to the next step (today `_advance`)."""
        return self.evolve(message=message, **self._advanced(now))

    def waiting(self, message: str) -> Self:
        return self.evolve(run_state=RunState.WAITING, message=message)

    def held(self, hold: RunHold) -> Self:
        """Hold the run (today `_set_hold`)."""
        return self.evolve(run_state=RunState.HELD, message=hold.reason, hold=hold)

    def hold_cleared(self, now: str) -> Self:
        """Resume a held run (today's request `resume`)."""
        return self.evolve(run_state=RunState.RUNNING, hold=None, since=now, close_check=None)

    def finished(self) -> Self:
        return self.evolve(run_state=RunState.DONE)

    def paused(self) -> Self:
        return self.evolve(is_paused=True)

    def resumed(self) -> Self:
        return self.evolve(is_paused=False)

    def skipped(self, now: str) -> Self:
        """Skip the current step (today's request `skip`)."""
        return self.evolve(hold=None, close_check=None, **self._advanced(now))

    def proposed(self, proposal: ProposalRecord) -> Self:
        """The propose step made a proposal ticket (today `_propose`)."""
        return self.evolve(ticket=proposal.ticket, proposal=proposal)

    def proposal_noted(self, now: str) -> Self:
        """Append the run's proposal to the history (today `_note_proposed`)."""
        p = self.proposal
        if p is None:
            return self.evolve()
        note = ProposalRecord(
            change=p.change,
            ticket=p.ticket,
            candidates=p.candidates,
            change_ticket=p.change_ticket,
            batch=self.batch or p.change,
            at=now,
        )
        return self.evolve(history=(*self.history, note)[-PROPOSED_MAX:])

    def parked(self, batch: str, now: str) -> Self:
        """Park the run's proposal for an expedited batch and end the run (today
        `_park_for_expedited`); the caller begins the next run."""
        if self.proposal is None or self.run is None:
            return self.evolve()
        x = ParkedProposal(self.run, batch, self.proposal, self.change_ticket, now)
        return self.evolve(
            parked_proposals=(*self.parked_proposals, x)[-PARKED_MAX:], run_state=RunState.DONE
        )

    def resumed_parked(self, ticket: str) -> Self:
        """Take the parked proposal of `ticket` up again as the run's proposal."""
        x = next((y for y in self.parked_proposals if y.proposal.ticket == ticket), None)
        if x is None:
            return self.evolve()
        return self.evolve(
            batch=x.batch,
            proposal=x.proposal,
            change_ticket=x.change_ticket,
            parked_proposals=tuple(y for y in self.parked_proposals if y.proposal.ticket != ticket),
        )

    def in_flight_added(self, item: InFlightChange) -> Self:
        return self.evolve(in_flight=(*self.in_flight, item)[-IN_FLIGHT_MAX:])

    def in_flight_pruned(self, keep: Iterable[str]) -> Self:
        """Keep the in-flight changes whose key is in `keep`."""
        kept = set(keep)
        return self.evolve(in_flight=tuple(x for x in self.in_flight if x.key in kept))

    def slot_waiting(self, wait: SlotWait) -> Self:
        return self.evolve(slot_wait=wait)

    def slot_cleared(self) -> Self:
        return self.evolve(slot_wait=None)

    def restart_requested(self, pid: int, now: str, version: str = "") -> Self:
        """A restart step asked for a new process (today `_restart`)."""
        return self.evolve(restart=RestartMark(pid, now, version), installed=False)

    def restart_cleared(self) -> Self:
        return self.evolve(restart=None)


@dataclass(frozen=True, kw_only=True)
class PipelineRunRecord(_PipelineRecord):
    """The change pipeline entry of one repo."""

    _KIND: ClassVar[UnitKind] = UnitKind.PIPELINE_RUN


#: The commit-valued fields of `ReleaseRunRecord.release`: the release commit, the merge into the
#: release target, the merge-back commit on the release branch and the merge into the base.
RELEASE_COMMIT_FIELDS = ("commit", "main_merge", "back", "merged_back")


@dataclass(frozen=True, kw_only=True)
class ReleaseRunRecord(_PipelineRecord):
    """The release pipeline entry of one repo: it also holds the pending request."""

    _KIND: ClassVar[UnitKind] = UnitKind.RELEASE_RUN
    pending: PendingRelease | None = None
    by: tuple[str, ...] = ()
    last: Mapping[str, object] | None = None

    def begun(
        self,
        *,
        run: str,
        change: str | None,
        name: str | None,
        commit: str | None,
        steps: Sequence[str],
        index: int,
        now: str,
        early: bool = False,
    ) -> Self:
        """A release run takes the sources of the pending request as `by`."""
        base = super().begun(
            run=run,
            change=change,
            name=name,
            commit=commit,
            steps=steps,
            index=index,
            now=now,
            early=early,
        )
        by = self.pending.by if self.pending else ()
        return replace(base, by=by, pending=None)

    def triggers_collected(self, sources: Iterable[str], at: str) -> Self:
        """Merge ready trigger sources into the pending request (today `_add_pending`)."""
        pending = self.pending
        by = sorted(set(sources) | set(pending.by if pending else ()))[:PENDING_MAX]
        return self.evolve(
            pending=PendingRelease(tuple(by), min(pending.at, at) if pending else at)
        )


@dataclass(frozen=True)
class RankOpen:
    """The open ranking ticket and what asked for it."""

    db: str
    id: str
    since: str
    trigger: str


@dataclass(frozen=True)
class ShownRanking:
    """The ranking ticket and the row keys a human was shown."""

    ticket: str
    at: str | None
    keys: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "keys", tuple(self.keys))


@dataclass(frozen=True, kw_only=True)
class RankingRecord:
    """The workspace entry of the candidate ranking and its bookkeeping (kind ranking).

    There is one per workspace, so the reference is not needed. Transitions return the next
    version and never check the state they start from.
    """

    _KIND: ClassVar[UnitKind] = UnitKind.RANKING
    version: int = 1
    schema: int = RECORD_SCHEMA
    at: str | None = None
    db: str | None = None
    ticket: str | None = None
    requested_at: str | None = None
    batches: tuple[Mapping[str, object], ...] = ()
    housekeeping: tuple[Mapping[str, object], ...] = ()
    bug_batches: tuple[Mapping[str, object], ...] = ()
    triage: tuple[Mapping[str, object], ...] = ()
    overlaps: tuple[Mapping[str, object], ...] = ()
    bug_where: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    bug_origin: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    where: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    previous: Mapping[str, object] | None = None
    asked: tuple[str, ...] = ()
    pins: tuple[str, ...] = ()
    applied: tuple[str, ...] = ()
    shown: ShownRanking | None = None
    open: RankOpen | None = None
    done_seen: tuple[str, ...] | None = None
    bug_step: Mapping[str, object] | None = None
    extra: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if self.version < 1:
            raise ValueError(f"record version must be >= 1: {self.version}")
        for f in fields(self):
            value = getattr(self, f.name)
            if isinstance(value, (Mapping, list, tuple)):
                object.__setattr__(self, f.name, _freeze(value))

    @property
    def state(self) -> RankingState:
        if self.open is not None:
            return RankingState.RANKING
        return RankingState.RANKED if self.at is not None else RankingState.EMPTY

    def evolve(self, **changes: object) -> Self:
        """Return the next version; record metadata cannot be replaced."""
        allowed = {f.name for f in fields(self)} - {"version", "schema"}
        unknown = changes.keys() - allowed
        if unknown:
            raise TypeError(f"fields cannot be evolved: {', '.join(sorted(unknown))}")
        # Field names are checked above; replace cannot statically type dynamic keyword values.
        return replace(self, version=self.version + 1, **changes)  # type: ignore[arg-type]

    def to_unit(self, db: str) -> UnitRecord:
        """The unit view of the workspace ranking, named by the system repo `db`."""
        data = dict(self.extra)
        data.update(
            (f.name, getattr(self, f.name))
            for f in fields(self)
            if f.name not in {"version", "schema", "extra"}
        )
        return UnitRecord(
            UnitRef(self._KIND, db, "ranking"),
            self.state.value,
            version=self.version,
            schema=self.schema,
            data=data,
        )

    def stored(
        self,
        *,
        db: str,
        ticket: str,
        now: str,
        batches: Sequence[Mapping[str, object]],
        housekeeping: Sequence[Mapping[str, object]],
        bug_batches: Sequence[Mapping[str, object]],
        triage: Sequence[Mapping[str, object]],
        overlaps: Sequence[Mapping[str, object]],
        bug_where: Mapping[str, str],
        bug_origin: Mapping[str, str],
        where: Mapping[str, str],
        known: Collection[str] | None = None,
    ) -> Self:
        """Store a validated ranking (today `candidates.store`); pins stay, applied is cleared."""
        previous: Mapping[str, object] | None = None
        if self.at is not None:
            previous = {
                "at": self.at,
                "ticket": self.ticket,
                "batches": [
                    {"name": b["name"], "candidates": list(b["candidates"])}  # type: ignore[call-overload]
                    for b in self.batches
                ],
            }
        kept_where = {k: v for k, v in bug_where.items() if known is None or v in known}
        return self.evolve(
            previous=previous,
            at=now,
            db=db,
            ticket=ticket,
            batches=tuple(batches),
            housekeeping=tuple(housekeeping),
            bug_batches=tuple(bug_batches),
            triage=tuple(triage),
            overlaps=tuple(overlaps),
            bug_where=kept_where,
            bug_origin={k: v for k, v in bug_origin.items() if k in kept_where},
            where={k: v for k, v in where.items() if known is None or v in known},
            applied=(),
        )

    def rank_opened(self, open_: RankOpen, asked: Iterable[str], now: str) -> Self:
        """A ranking ticket was requested; `asked` ids are noted once (today `request`)."""
        new = (x for x in dict.fromkeys(asked) if x not in self.asked)
        return self.evolve(requested_at=now, open=open_, asked=(*self.asked, *new)[-ASKED_MAX:])

    def rank_closed(self) -> Self:
        return self.evolve(open=None)

    def pins_set(self, pins: Iterable[str]) -> Self:
        return self.evolve(pins=tuple(pins))

    def pins_dropped(self, spent: Iterable[str]) -> Self:
        gone = set(spent)
        return self.evolve(pins=tuple(c for c in self.pins if c not in gone))

    def applied_noted(self, keys: Iterable[str]) -> Self:
        return self.evolve(applied=tuple(keys))

    def asked_noted(self, ids: Iterable[str]) -> Self:
        """Note ids a ranking was requested for: new ones only, at most ASKED_MAX kept."""
        new = (x for x in dict.fromkeys(ids) if x not in self.asked)
        return self.evolve(asked=(*self.asked, *new)[-ASKED_MAX:])

    def done_seen_noted(self, seen: Iterable[str]) -> Self:
        return self.evolve(done_seen=tuple(sorted(seen)))

    def shown_set(self, shown: ShownRanking | None) -> Self:
        return self.evolve(shown=shown)

    def bug_step_kept(
        self, digest: str, ticket: str, now: str, result: Mapping[str, object]
    ) -> Self:
        """Keep a bug step result under the digest of its input (replaces an older one)."""
        return self.evolve(
            bug_step={"digest": digest, "at": now, "ticket": ticket, "result": result}
        )
