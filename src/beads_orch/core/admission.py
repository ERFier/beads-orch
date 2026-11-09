"""What admission is: the class of every unit kind, a start request and the resource types.

Types only (ADR-0119, ADR-0138). The rules live in `services.admission`. `ResourceNeed` and
`Readings` carry the fields of `pool.Need` and `pool.Readings`, so those can become names of them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from .units import UnitKind


class AdmissionClass(StrEnum):
    """The limit family a started unit counts against (ADR-0138 Decision 4)."""

    NEW_WORK = "new-work"
    FINISHING = "finishing"
    CHANGE_SLOT = "change-slot"
    CHANGE_START = "change-start"


#: One class per unit kind; `tests/unit/test_architecture_parity.py` fails a kind without one.
CLASS_OF: Mapping[UnitKind, AdmissionClass] = MappingProxyType(
    {
        UnitKind.TICKET: AdmissionClass.NEW_WORK,
        UnitKind.WORK_PACKAGE: AdmissionClass.NEW_WORK,
        UnitKind.REVIEW: AdmissionClass.FINISHING,
        UnitKind.QUESTION: AdmissionClass.FINISHING,
        UnitKind.ARCHIVE: AdmissionClass.FINISHING,
        UnitKind.RESOLUTION: AdmissionClass.FINISHING,
        UnitKind.RELEASE_RUN: AdmissionClass.FINISHING,
        UnitKind.CHANGE: AdmissionClass.CHANGE_SLOT,
        UnitKind.MINI_CHANGE: AdmissionClass.CHANGE_SLOT,
        UnitKind.BUG_BATCH: AdmissionClass.CHANGE_SLOT,
        UnitKind.PIPELINE_RUN: AdmissionClass.CHANGE_START,
        UnitKind.RANKING: AdmissionClass.CHANGE_START,
        UnitKind.PROPOSAL: AdmissionClass.CHANGE_START,
    }
)


@dataclass(frozen=True)
class StartRequest:
    """One unit start the manager is asked about.

    `new` means the start begins a unit that does not exist yet: a pipeline run, a proposal
    before it exists, a ranking, a planned change (kind `change`), a bug batch. `stage` is the
    dispatch stage of a ticket (4 is new work, 0 unknown). `holds_slot` says the unit belongs to
    a unit that holds a change slot. `waiting_record` says the unit's record waits for a slot;
    `asks_slot` that the start asks for a new slot (`plan`, a new bug batch), ranked by
    `priority`, `since` and `key`, the same `key` as in `SlotUnit`. `providers` are the providers
    of the role's tools; none means the start needs no provider.
    """

    kind: UnitKind
    db: str
    key: str = ""
    providers: tuple[str, ...] = ()
    expedited: bool = False
    stage: int = 0
    new: bool = False
    holds_slot: bool = False
    waiting_record: bool = False
    asks_slot: bool = False
    priority: int = 2
    since: str | None = None


@dataclass(frozen=True)
class Refusal:
    """Why a start waits: a stable `code` and today's `detail` text."""

    code: str
    detail: str


@dataclass(frozen=True)
class ResourceNeed:
    """What a start needs: its work key, kind of run, estimate and, while running, its use.

    `tool_limit` is the tool's `max_parallel` for an agent run; `rss_mb` the resident memory of
    a running start (None: unknown). The caller fills both.
    """

    work: str
    repo: str
    tool: str
    gate: bool
    mem_mb: float | None
    cores: float | None
    source: str = ""
    tool_limit: int | None = None
    rss_mb: float | None = None
    expedited: bool = False  # the unit is marked by `orch expedite` (its gate goes first)
    ticket: str = ""  # the ticket a gate start belongs to ("" when unknown)


@dataclass(frozen=True)
class ResourceLimits:
    """The active limits the resource checks read (the fields of `schedule.Active`)."""

    max_gates: int = 1
    memory_reserve_mb: int | None = None
    cpu_target: int | None = None
    gate_cpu_target: int | None = None


@dataclass(frozen=True)
class Readings:
    """Host counters; a missing one is None and does not prevent admission."""

    mem_available_mb: float | None
    swap_used_mb: float | None
    load1: float | None
    cpus: int
