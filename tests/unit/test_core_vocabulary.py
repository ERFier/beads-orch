"""The shared vocabulary of the target architecture: units and events (ADR-0119)."""

from __future__ import annotations

import dataclasses
import json
from types import MappingProxyType

import pytest

from beads_orch.core.events import EVENT_TYPES, Event, UnitClosed, UnitMerged, event_from_record
from beads_orch.core.units import (
    RECORD_SCHEMA,
    PendingReview,
    ReviewRecord,
    TicketRecord,
    UnitKind,
    UnitRecord,
    UnitRef,
)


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


@pytest.mark.parametrize(
    ("event_type", "has_parent"),
    [
        (cls, has_parent)
        for cls in EVENT_TYPES.values()
        for has_parent in ([False, True] if cls.NAME == "UnitCreated" else [False])
    ],
)
def test_req581_round_trip_every_event_type(event_type, has_parent):
    ref = UnitRef(UnitKind.TICKET, "db", "db-1")
    values = {
        "parent": UnitRef(UnitKind.CHANGE, "db", "change-1") if has_parent else None,
        "before": "open",
        "after": "closed",
        "source": "feature/example",
        "target": "develop",
        "commit": "abc123",
        "reason": "Completed",
        "outcome": "finished",
        "change": "db:openspec/changes/c",
    }
    event = event_type(
        ref,
        3,
        "2026-11-05T10:00:00Z",
        row={"labels": ["ready"], "dependencies": [{"id": "db-2", "type": "blocks"}]},
        data={"s": "x", "n": 3, "none": None},
    )
    event = dataclasses.replace(
        event, **{f.name: values[f.name] for f in dataclasses.fields(event) if f.name in values}
    )
    assert event_from_record(json.loads(json.dumps(event.to_record()))) == event


def test_event_record_without_data_loads_with_empty_data():
    event = UnitClosed(UnitRef(UnitKind.TICKET, "db", "db-1"), 1, "t")
    record = event.to_record()
    del record["data"]
    assert event_from_record(record).data == {}


@pytest.mark.parametrize("data", [{"k": ["x"]}, {"k": True}, {1: "x"}, ["x"], {"k": 1.5}], ids=str)
def test_req586_bad_data_value(data):
    record = UnitClosed(UnitRef(UnitKind.TICKET, "db", "db-1"), 1, "t").to_record()
    record["data"] = data
    with pytest.raises(ValueError, match="event data must map"):
        event_from_record(record)


def test_req581_event_row_is_read_only_and_copied():
    row = {"title": "Original"}
    event = UnitClosed(UnitRef(UnitKind.TICKET, "db", "db-1"), 1, "t", row=row)
    row["title"] = "Changed"
    assert event.row == {"title": "Original"}
    with pytest.raises(TypeError):
        event.row["title"] = "Changed"  # type: ignore[index]


def test_req581_unchanged_close_keeps_outcome_and_target():
    event = UnitClosed(
        UnitRef(UnitKind.TICKET, "db", "db-1"), 1, "t", outcome="unchanged", target="main"
    )
    restored = event_from_record(json.loads(json.dumps(event.to_record())))
    assert restored == event
    assert isinstance(restored, UnitClosed)
    assert (restored.outcome, restored.target) == ("unchanged", "main")


@pytest.mark.parametrize(
    "record",
    [
        None,
        [],
        "event",
        1,
        True,
        {"name": "unknown"},
        {"name": []},
        *(
            {"name": "UnitMerged", "unit": "ticket:db:db-1", "version": 1, "at": "t", "row": {}}
            | overrides
            for overrides in (
                {"unit": "x"},
                {"unit": None},
                {"version": 0},
                {"version": "1"},
                {"version": True},
                {"at": 1},
                {"row": []},
                {"unknown": "value"},
                {"source": 1},
                {"target": 1},
                {"commit": 1},
                {"name": "UnitCreated", "parent": "nope"},
                {"name": "UnitCreated", "parent": 1},
                {"name": "UnitClosed", "reason": 1},
                {"name": "UnitClosed", "outcome": 1},
                {"name": "UnitTransitioned", "before": 1},
                {"name": "UnitTransitioned", "after": 1},
            )
        ),
        *(
            {key: value for key, value in base.items() if key != missing}
            for base in [
                {"name": "UnitMerged", "unit": "ticket:db:db-1", "version": 1, "at": "t", "row": {}}
            ]
            for missing in base
        ),
    ],
)
def test_req581_event_from_record_refuses_malformed_records(record):
    with pytest.raises(ValueError):
        event_from_record(record)


@pytest.fixture(params=[UnitKind.TICKET, UnitKind.REVIEW])
def run_record(request):
    ref = UnitRef(request.param, "db", "db-1")
    if request.param is UnitKind.REVIEW:
        return ReviewRecord(ref, review_of="db-2")
    return TicketRecord(ref)


def test_req587_ticket_record_frozen_and_typed(run_record):
    record = dataclasses.replace(run_record, attempts=2, branch="feature/t-x")
    assert record.attempts == 2
    assert record.branch == "feature/t-x"
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.attempts = 3


@pytest.mark.parametrize(
    "name",
    [
        "sent_back",
        "session",
        "last_gate",
        "gate_ok",
        "target_red",
        "decision",
        "approval",
        "approval_summary",
        "review_request",
        "extra",
    ],
)
def test_req587_record_mappings_are_frozen(run_record, name):
    source = {"nested": {"value": 1}, "items": [{"value": 2}]}
    record = dataclasses.replace(run_record, **{name: source})
    source["nested"]["value"] = 3
    section = getattr(record, name)
    assert isinstance(section, MappingProxyType)
    assert section["nested"]["value"] == 1
    with pytest.raises(TypeError):
        section["new"] = 1
    with pytest.raises(TypeError):
        section["nested"]["value"] = 3
    with pytest.raises(TypeError):
        section["items"][0]["value"] = 3


def test_req587_defaults_equal_new_entry(run_record):
    assert {
        "attempts": run_record.attempts,
        "review_rounds": run_record.review_rounds,
        "sendbacks": run_record.sendbacks,
        "replans": run_record.replans,
        "history": list(run_record.history),
        "findings": run_record.findings,
        "branch": run_record.branch,
    } == {
        "attempts": 0,
        "review_rounds": 0,
        "sendbacks": 0,
        "replans": 0,
        "history": [],
        "findings": None,
        "branch": None,
    }
    assert run_record.version == 1
    assert run_record.schema == RECORD_SCHEMA
    assert run_record.history == ()


def test_req587_evolve_advances_version(run_record):
    record = run_record.evolve(attempts=2, findings="first\n\nsecond")
    assert type(record) is type(run_record)
    assert record.version == run_record.version + 1
    assert record.attempts == 2
    assert record.findings == "first\n\nsecond"
    assert record.ref == run_record.ref
    assert record.schema == run_record.schema
    assert run_record.attempts == 0
    assert run_record.findings is None
    if isinstance(record, ReviewRecord):
        assert record.review_of == "db-2"


def test_req587_noted_appends(run_record):
    first = run_record.noted("first")
    second = first.noted("second", "third")
    assert first.history == ("first",)
    assert second.history == ("first", "second", "third")
    assert second.version == first.version + 1 == run_record.version + 2
    assert run_record.history == ()


@pytest.mark.parametrize("name", ["unknown", "ref", "version", "schema"])
def test_req587_evolve_unknown_field_raises_type_error(run_record, name):
    with pytest.raises(TypeError):
        run_record.evolve(**{name: 2})


def test_req587_to_unit(run_record):
    record = run_record.evolve(
        attempts=2,
        branch="feature/t-x",
        findings="stored text",
        extra={"future": {"flag": True}},
    ).noted("ran")
    unit = record.to_unit()
    assert unit.ref == record.ref
    assert unit.ref.kind is record.ref.kind
    assert unit.version == record.version
    assert unit.schema == record.schema
    assert unit.state == "recorded"
    assert unit.data["attempts"] == 2
    assert unit.data["branch"] == "feature/t-x"
    assert unit.data["findings"] == "stored text"
    assert unit.data["history"] == ("ran",)
    assert unit.data["future"] == {"flag": True}
    assert not {"ref", "version", "schema", "extra"} & unit.data.keys()
    if isinstance(record, ReviewRecord):
        assert unit.data["review_of"] == "db-2"


@pytest.mark.parametrize(
    ("kind", "version"),
    [(UnitKind.TICKET, 1), (UnitKind.REVIEW, 0)],
)
def test_req587_review_record_refuses_bad_fields(kind, version):
    with pytest.raises(ValueError):
        ReviewRecord(UnitRef(kind, "db", "db-1"), "db-2", version=version)


def test_req587_pending_review_round_trip():
    stored = {
        "title": "Review db-1",
        "role": "review",
        "desc": "Review the implementation",
        "started": "2026-11-05T10:00:00",
    }
    record = PendingReview(**stored)
    assert dataclasses.asdict(record) == stored
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.started = "changed"  # type: ignore[misc]
