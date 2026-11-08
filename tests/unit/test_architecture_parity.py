"""Parity matrix of the target architecture (ADR-0119, docs/architecture-target.md).

Each row merges one unit through the merge service with in-memory ports and checks that exactly
one `UnitMerged` is published (REQ-624); no row carries an xfail marker.
Adding a unit kind to `core.units.UnitKind` adds an admission row on its own.
"""

from __future__ import annotations

import pytest

from beads_orch.core.admission import CLASS_OF
from beads_orch.core.events import EVENT_TYPES, UnitMerged
from beads_orch.core.merge import AfterEffects, MergeKind
from beads_orch.core.units import UnitKind
from tests.unit.test_merge_service import UNIT, World, change_service, release_spec, service, spec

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


#: The release kinds: no gate, the release sync and no close epilogue (REQ-653).
RELEASE_KINDS = ("release-into-release-branch", "release-merge-back")
#: The change-level kinds: the integration branch of a change record merges into the base.
CHANGE_KINDS = ("change-merge", "bug-batch")


def merge_events(kind: str) -> list[UnitMerged]:
    """Merge one unit of `kind` with fakes and return the UnitMerged events it emitted."""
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
    elif kind in RELEASE_KINDS:
        result = change_service(world).merge(UNIT, release_spec(kind=MergeKind(kind)))
    else:
        merge_spec = spec(kind=MergeKind(kind))
        result = service(world).merge(UNIT, merge_spec)
    assert result.ok
    return [e for e in world.published if isinstance(e, UnitMerged)]


def admission_class(kind: UnitKind) -> str:
    """Return the admission class (limit) that a started unit of `kind` counts against."""
    return CLASS_OF[kind]


@pytest.mark.parametrize("kind", MERGE_KINDS)
def test_req624_ticket_kinds_checked(kind):
    """REQ-624: all eight rows merge one unit through the MergeService, no xfail."""
    events = merge_events(kind)
    assert len(events) == 1
    assert isinstance(events[0], UnitMerged)


@pytest.mark.parametrize("kind", list(UnitKind))
def test_every_unit_kind_counts_in_admission(kind):
    assert admission_class(kind)


def test_unit_merged_is_a_known_event():
    assert EVENT_TYPES["UnitMerged"] is UnitMerged
