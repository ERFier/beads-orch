"""What one merge is: its kind, branches, gate scope, sync rule, approval and after-effects."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from .units import UnitRef

GATE_SCOPES = ("full", "integration", "standalone", "none")
SYNC_RULES = ("base", "integration", "release", "none")


class MergeKind(StrEnum):
    """Every way orch merges a branch."""

    TICKET_INTO_BASE = "ticket-into-base"
    TICKET_INTO_CHANGE_BRANCH = "ticket-into-change-branch"
    CHANGE_MERGE = "change-merge"
    MINI_CHANGE = "mini-change"
    BUG_BATCH = "bug-batch"
    RESOLUTION = "resolution"
    RELEASE_INTO_RELEASE_BRANCH = "release-into-release-branch"
    RELEASE_MERGE_BACK = "release-merge-back"


@dataclass(frozen=True)
class ApprovalPolicy:
    """The approvals a merge accepts (None: any) and whether it is already approved."""

    accepted: frozenset[str] | None
    approved: bool


@dataclass(frozen=True)
class ConflictHandling:
    """How often a moved target is retried and the kind reported when it stays moved."""

    retries: int = 1
    moved_kind: str = "moved"


@dataclass(frozen=True)
class AfterEffects:
    """What happens after the merge: the close reason, the decision scope and change flags."""

    close_reason: str
    decision_scope: str
    change_key: str = ""
    change_merge: bool = False
    what: str = ""


@dataclass(frozen=True)
class MergeStep:
    """A merge step that was decided and not yet finished (ADR-0140).

    `pinned` is the head the gate passed; `at` is the time it was written (`util.utc_z` form).
    """

    unit: UnitRef
    kind: MergeKind
    source: str
    target: str
    pinned: str
    at: str
    closed: bool = False  # orch closed the ticket; only the post-close read and publish remain


@dataclass(frozen=True)
class MergeSpec:
    """One merge. `gate_scope` is "full", "integration", "standalone" or "none" (no gate).

    `sync` is "base", "integration" (the integration sync of a change record), "release" (the
    release sync of a release step) or "none".
    `detached` asks for the merge to run in a temporary detached checkout of the source.
    """

    kind: MergeKind
    db: str
    source: str
    target: str
    checkout: Path | None
    gate_scope: str
    sync: str
    approval: ApprovalPolicy
    conflict: ConflictHandling = field(default_factory=ConflictHandling)
    after: AfterEffects = field(default_factory=lambda: AfterEffects("", ""))
    detached: bool = False

    def __post_init__(self) -> None:
        if self.gate_scope not in GATE_SCOPES:
            raise ValueError(f"gate_scope must be one of {GATE_SCOPES}, not {self.gate_scope!r}")
        if self.sync not in SYNC_RULES:
            raise ValueError(f"sync must be one of {SYNC_RULES}, not {self.sync!r}")


@dataclass(frozen=True)
class MergeResult:
    """The outcome of a merge as the callers' (ok, why, kind) tuple."""

    ok: bool
    why: str = ""
    kind: str = ""

    def as_tuple(self) -> tuple[bool, str, str]:
        return self.ok, self.why, self.kind
