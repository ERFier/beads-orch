"""Units: the things orch drives through a state machine (ADR-0119).

Types only. A unit is one piece of work with its own life: a ticket, its review, a question
for an agent or a human, a delegated work package, a change and the runs around them. Every
unit has a kind, a reference that names it across restarts, and a versioned record. The
repositories that read and write records live in `store` (candidates beads-orch-td2a, -xnby,
-yb73); the state machines live in the flow engine (beads-orch-26ha).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType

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
