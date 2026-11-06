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
