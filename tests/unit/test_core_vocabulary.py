"""The shared vocabulary of the target architecture: units and events (ADR-0119)."""

from __future__ import annotations

import dataclasses

import pytest

from beads_orch.core.events import EVENT_TYPES, Event, UnitClosed, UnitMerged
from beads_orch.core.units import RECORD_SCHEMA, UnitKind, UnitRecord, UnitRef


def test_unit_ref_round_trip_keeps_colons_in_the_key():
    ref = UnitRef(UnitKind.CHANGE, "beads-orch", "openspec/changes/x:y")
    assert str(ref) == "change:beads-orch:openspec/changes/x:y"
    assert UnitRef.parse(str(ref)) == ref


@pytest.mark.parametrize("text", ["ticket", "ticket:db", "nope:db:k", "ticket::k", "ticket:db:"])
def test_unit_ref_parse_refuses(text):
    with pytest.raises(ValueError):
        UnitRef.parse(text)


def test_record_advance_bumps_version_and_merges_data():
    ref = UnitRef(UnitKind.TICKET, "db", "db-1")
    rec = UnitRecord(ref, "open", data={"a": 1})
    nxt = rec.advance("working", "2026-11-05T10:00:00Z", b=2)
    assert (nxt.version, nxt.state, dict(nxt.data)) == (2, "working", {"a": 1, "b": 2})
    assert (rec.version, dict(rec.data)) == (1, {"a": 1})
    assert nxt.schema == RECORD_SCHEMA
    with pytest.raises(TypeError):
        nxt.data["c"] = 3  # type: ignore[index]


@pytest.mark.parametrize(("state", "version"), [("", 1), ("open", 0)])
def test_record_refuses_bad_fields(state, version):
    with pytest.raises(ValueError):
        UnitRecord(UnitRef(UnitKind.TICKET, "db", "db-1"), state, version=version)


def test_event_key_names_event_unit_and_version():
    ref = UnitRef(UnitKind.TICKET, "db", "db-1")
    event = UnitMerged(ref, 3, "2026-11-05T10:00:00Z", source="a", target="b", commit="c")
    assert event.key == "UnitMerged@ticket:db:db-1#3"
    assert UnitClosed(ref, 3, "t").key != event.key


def test_event_types_are_frozen_events_with_unique_names():
    assert len(EVENT_TYPES) == 6
    for name, cls in EVENT_TYPES.items():
        assert issubclass(cls, Event) and cls.NAME == name
        assert cls.__dataclass_params__.frozen  # type: ignore[attr-defined]
        assert [f.name for f in dataclasses.fields(cls)][:3] == ["unit", "version", "at"]
