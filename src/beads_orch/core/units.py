"""Units: the things orch drives through a state machine (ADR-0119).

Types only. A unit is one piece of work with its own life: a ticket, its review, a question
for an agent or a human, a delegated work package, a change and the runs around them. Every
unit has a kind, a reference that names it across restarts, and a versioned record. The
repositories that read and write records live in `store` (candidates beads-orch-td2a, -xnby,
-yb73); the state machines live in the flow engine (beads-orch-26ha).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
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
    approval: Mapping[str, object] | None = None
    approval_summary: Mapping[str, object] | None = None
    human_approval: str | None = None
    review_request: Mapping[str, object] | None = None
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
        """Give later services the unit view without inventing a lifecycle state."""
        data = dict(self.extra)
        data.update(
            (f.name, getattr(self, f.name))
            for f in fields(self)
            if f.name not in {"ref", "version", "schema", "extra"}
        )
        return UnitRecord(self.ref, "recorded", version=self.version, schema=self.schema, data=data)


@dataclass(frozen=True)
class TicketRecord(_RunRecord):
    """Typed, versioned run state of a ticket."""

    _KIND: ClassVar[UnitKind] = UnitKind.TICKET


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
        """The unit view with the derived state; sub-records appear in `data`."""
        data = dict(self.extra)
        data.update(
            (f.name, getattr(self, f.name))
            for f in fields(self)
            if f.name not in {"ref", "version", "schema", "extra"}
        )
        return UnitRecord(
            self.ref, self.state.value, version=self.version, schema=self.schema, data=data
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


@dataclass(frozen=True, kw_only=True)
class _MergeRecord(_ChangeLevelRecord):
    """Fields and transitions of units that merge into the base branch and are archived."""

    tasks: object = None
    change_merge: str | None = None
    archive: ArchiveRecord | None = None
    test_budget: object = None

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
