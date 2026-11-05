"""Parity matrix of the target architecture (ADR-0119, docs/architecture-target.md).

Each row is a promise of the rework that today's code does not keep yet. The rows are strict
xfails that expect `NotImplementedError` from a probe: the candidate that keeps a promise
replaces the probe with a real check and removes the marker, and any other error fails the gate.
Adding a unit kind to `core.units.UnitKind` adds an admission row on its own.
"""

from __future__ import annotations

import pytest

from beads_orch.core.events import EVENT_TYPES, UnitMerged
from beads_orch.core.units import UnitKind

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


def merge_events(kind: str) -> list[UnitMerged]:
    """Merge one unit of `kind` with fakes and return the UnitMerged events it emitted."""
    raise NotImplementedError(f"{kind}: no MergeService yet (beads-orch-ycti, -ox4y, -un4i)")


def admission_class(kind: UnitKind) -> str:
    """Return the admission class (limit) that a started unit of `kind` counts against."""
    raise NotImplementedError(f"{kind}: no admission manager yet (beads-orch-uyhw)")


@pytest.mark.xfail(raises=NotImplementedError, strict=True, reason="merge service")
@pytest.mark.parametrize("kind", MERGE_KINDS)
def test_every_merge_kind_emits_unit_merged(kind):
    events = merge_events(kind)
    assert len(events) == 1
    assert isinstance(events[0], UnitMerged)


@pytest.mark.xfail(raises=NotImplementedError, strict=True, reason="admission manager")
@pytest.mark.parametrize("kind", list(UnitKind))
def test_every_unit_kind_counts_in_admission(kind):
    assert admission_class(kind)


def test_unit_merged_is_a_known_event():
    assert EVENT_TYPES["UnitMerged"] is UnitMerged
