"""Parity matrix of the target architecture (ADR-0119, docs/architecture-target.md).

Each row is a promise of the rework that today's code does not keep yet. The rows are strict
xfails that expect `NotImplementedError` from a probe: the candidate that keeps a promise
replaces the probe with a real check and removes the marker, and any other error fails the gate.
Adding a unit kind to `core.units.UnitKind` adds an admission row on its own.
"""

from __future__ import annotations

import pytest

from beads_orch.core.events import EVENT_TYPES, UnitMerged
from beads_orch.core.merge import AfterEffects, MergeKind
from beads_orch.core.units import UnitKind
from tests.unit.test_merge_service import UNIT, World, change_service, service, spec

#: Every way orch merges a branch today. A new merge kind needs a row here.
MERGE_KINDS = (
    "ticket-into-base",
    "ticket-into-change-branch",
    "change-merge",
    "mini-change",
    "bug-batch",
    "resolution",
    "release-into-release-branch",
    "release-merge-back",
)


SERVICE_KINDS = (
    "ticket-into-base",
    "ticket-into-change-branch",
    "change-merge",
    "mini-change",
    "bug-batch",
)
#: The change-level kinds: the integration branch of a change record merges into the base.
CHANGE_KINDS = ("change-merge", "bug-batch")


def merge_events(kind: str) -> list[UnitMerged]:
    """Merge one unit of `kind` with fakes and return the UnitMerged events it emitted."""
    if kind not in SERVICE_KINDS:
        raise NotImplementedError(f"{kind}: not on the MergeService yet (beads-orch-un4i)")
    world = World()
    if kind in CHANGE_KINDS:
        # The values app.merge.change_spec builds for a change record (REQ-640).
        merge_spec = spec(
            kind=MergeKind(kind),
            checkout=None,
            gate_scope="full",
            sync="integration",
            detached=True,
            after=AfterEffects(
                close_reason="Change merged into main",
                decision_scope="base",
                change_key="repo:openspec/changes/c",
                change_merge=True,
            ),
        )
        result = change_service(world).merge(UNIT, merge_spec)
    else:
        merge_spec = spec(kind=MergeKind(kind))
        result = service(world).merge(UNIT, merge_spec)
    assert result.ok
    return [e for e in world.published if isinstance(e, UnitMerged)]


def admission_class(kind: UnitKind) -> str:
    """Return the admission class (limit) that a started unit of `kind` counts against."""
    raise NotImplementedError(f"{kind}: no admission manager yet (beads-orch-uyhw)")


@pytest.mark.parametrize(
    "kind",
    [
        kind
        if kind in SERVICE_KINDS
        else pytest.param(
            kind,
            marks=pytest.mark.xfail(
                raises=NotImplementedError, strict=True, reason="merge service"
            ),
        )
        for kind in MERGE_KINDS
    ],
)
def test_req624_every_merge_kind_emits_unit_merged(kind):
    """REQ-624: the ticket rows merge through the MergeService; the other rows stay xfail."""
    events = merge_events(kind)
    assert len(events) == 1
    assert isinstance(events[0], UnitMerged)


@pytest.mark.xfail(raises=NotImplementedError, strict=True, reason="admission manager")
@pytest.mark.parametrize("kind", list(UnitKind))
def test_every_unit_kind_counts_in_admission(kind):
    assert admission_class(kind)


def test_unit_merged_is_a_known_event():
    assert EVENT_TYPES["UnitMerged"] is UnitMerged
