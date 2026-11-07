"""Flow types: the machine a flow engine checks transitions against (ADR-0139).

Types only. A `FlowMachine` is the shape of one level (its edges and the configured bound
values), an `Observation` is one transition the code made, an `Expectation` is what the engine
expects for it, and a `Drift` is a difference between the two. The engine lives in
`services.flowengine`; `FlowState`, `Transition` and `Refusal` are the input and result of
`FlowEngine.fire` (ADR-0144); the machine is built from the legacy flow definition by an adapter, so
nothing here imports it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType


class DriftKind(StrEnum):
    """Why an observed transition differs from the machine (ADR-0139)."""

    NO_EDGE = "no-edge"
    OUT_OF_STEP = "out-of-step"
    NO_RULE = "no-rule"
    OTHER_TARGET = "other-target"


@dataclass(frozen=True)
class FlowEdge:
    """One edge of a machine; `id` is `<from>><to>:<label>` (ADR-0139)."""

    frm: str
    to: str
    label: str
    bound: str | None = None

    @property
    def id(self) -> str:
        return f"{self.frm}>{self.to}:{self.label}"


@dataclass(frozen=True)
class FlowMachine:
    """A level's edges and the configured bound values, keyed by bound id (ADR-0139)."""

    level: str
    edges: tuple[FlowEdge, ...]
    bounds: Mapping[str, int]

    def __post_init__(self) -> None:
        object.__setattr__(self, "bounds", MappingProxyType(dict(self.bounds)))


@dataclass(frozen=True)
class Observation:
    """One transition the code made. Counters are the values before its own increment."""

    unit: str
    before: str
    outcome: str
    after: str
    counters: Mapping[str, int]
    flags: frozenset[str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "counters", MappingProxyType(dict(self.counters)))


@dataclass(frozen=True)
class Expectation:
    """The expected edge, or the reason none fits (ADR-0139)."""

    edge: FlowEdge | None
    reason: DriftKind | None


@dataclass(frozen=True)
class Drift:
    """A difference between an observed transition and the machine (ADR-0139)."""

    unit: str
    kind: DriftKind
    before: str
    outcome: str
    actual: str
    expected: str | None


@dataclass(frozen=True)
class FlowState:
    """Where a unit is: a level, a node of it and the unit's counters (ADR-0144)."""

    level: str
    node: str
    counters: Mapping[str, int]

    def __post_init__(self) -> None:
        object.__setattr__(self, "counters", MappingProxyType(dict(self.counters)))


@dataclass(frozen=True)
class Transition:
    """The one edge an outcome takes, its target node and the counters after it (ADR-0144)."""

    edge: FlowEdge
    after: str
    counters: Mapping[str, int]

    def __post_init__(self) -> None:
        object.__setattr__(self, "counters", MappingProxyType(dict(self.counters)))


@dataclass(frozen=True)
class Refusal:
    """No edge fits, or several do; the engine never guesses (ADR-0144)."""

    reason: DriftKind
