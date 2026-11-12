"""The shared vocabulary of the target architecture: units and events (ADR-0119)."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime
from types import MappingProxyType, SimpleNamespace

import pytest

from beads_orch.core.events import EVENT_TYPES, Event, UnitClosed, UnitMerged, event_from_record
from beads_orch.core.flow import (
    DriftKind,
    FlowEdge,
    FlowMachine,
    FlowState,
    Refusal,
    Transition,
)
from beads_orch.core.units import (
    RECORD_SCHEMA,
    ArchiveRecord,
    ArchiveState,
    BugBatchRecord,
    ChangeRecord,
    ChangeState,
    InFlightChange,
    MiniChangeRecord,
    ParkedProposal,
    PendingRelease,
    PendingReview,
    PipelineRunRecord,
    ProposalRecord,
    ProposalState,
    QuestionMirror,
    QuestionRecord,
    QuestionState,
    RankingRecord,
    RankingState,
    RankOpen,
    ReleaseRunRecord,
    ResolutionRecord,
    ResolutionState,
    ReviewRecord,
    RunHold,
    RunState,
    SlotWait,
    TicketRecord,
    UnitKind,
    UnitRecord,
    UnitRef,
    WorkPackageRecord,
    derive_change_node,
)

from . import frozen_pipeline as frozen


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
    assert unit.state == "start"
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


def _ref(kind, key="openspec/changes/x"):
    return UnitRef(kind, "db", key)


def _change(**kw):
    return ChangeRecord(_ref(UnitKind.CHANGE), **kw)


def _batch(**kw):
    return BugBatchRecord(_ref(UnitKind.BUG_BATCH, "bug-batch/b"), **kw)


def _mini(**kw):
    return MiniChangeRecord(_ref(UnitKind.MINI_CHANGE, "replan/t-1"), **kw)


def _res(ticket=None, paths=("a.py",)):
    return ResolutionRecord(_ref(UnitKind.RESOLUTION), paths=paths, ticket=ticket)


@pytest.mark.parametrize(
    ("make", "fields", "state"),
    [
        (_change, {"done": True, "change_merge": "merged", "blocked": "x"}, ChangeState.DONE),
        (_change, {"change_merge": "merged", "resolution": _res(), "blocked": "x"}, "merged"),
        (_change, {"change_merge": "pending", "resolution": _res(), "blocked": "x"}, "conflict"),
        (_change, {"resolution": _res("t-9"), "blocked": "x"}, ChangeState.CONFLICT),
        (_change, {"resolution": _res("", ()), "blocked": "x"}, ChangeState.CONFLICT),
        (_change, {"blocked": "x", "change_merge": "pending"}, ChangeState.BLOCKED),
        (_change, {"resolution": _res(None, ())}, ChangeState.OPEN),
        (_change, {"change_merge": "pending"}, ChangeState.MERGE_PENDING),
        (_change, {}, ChangeState.OPEN),
        (_batch, {"slot_waiting_since": "t", "change_merge": "pending"}, "merge-pending"),
        (_batch, {"slot_waiting_since": "t"}, ChangeState.WAITING_SLOT),
        (_batch, {"blocked": "x", "slot_waiting_since": "t"}, ChangeState.BLOCKED),
        (_batch, {}, ChangeState.OPEN),
        (_mini, {"done": True}, ChangeState.DONE),
        (_mini, {"blocked": "x"}, ChangeState.BLOCKED),
        (_mini, {}, ChangeState.OPEN),
    ],
)
def test_req609_state_from_stored_fields(make, fields, state):
    rec = make(**fields)
    assert rec.state == state
    assert rec.to_unit().state == derive_change_node(rec)


def test_req609_conflict_over_merge_pending_has_open_resolution():
    rec = _change(change_merge="pending", resolution=_res(None, ("a.py",)))
    assert rec.state is ChangeState.CONFLICT
    assert rec.resolution.state is ResolutionState.OPEN


def test_resolution_and_archive_states():
    assert _res("t-1").state is ResolutionState.RESOLVING
    assert _res("").state is ResolutionState.HANDED_BACK
    assert _res().state is ResolutionState.OPEN
    ref = _ref(UnitKind.ARCHIVE)
    assert ArchiveRecord(ref, waiting_for=("a",)).state is ArchiveState.WAITING
    assert ArchiveRecord(ref, ticket="t-2").state is ArchiveState.FILED


_ANY_STATE = [
    _change(),
    _change(done=True),
    _change(blocked="x", change_merge="merged"),
    _change(resolution=_res("")),
]


@pytest.mark.parametrize("start", _ANY_STATE)
@pytest.mark.parametrize(
    ("call", "expected"),
    [
        (lambda r: r.blocked_by("why"), {"blocked": "why"}),
        (lambda r: r.unblocked(), {"blocked": None}),
        (lambda r: r.conflict_cleared(), {"resolution": None}),
        (lambda r: r.merge_pending(), {"change_merge": "pending"}),
        (lambda r: r.merged(), {"change_merge": "merged"}),
        (lambda r: r.finished(), {"done": True}),
        (lambda r: r.waiting_for(["a", "b"]), {"archive": ("a", "b")}),
        (lambda r: r.waiting_cleared(), {"archive": ()}),
        (lambda r: r.archive_filed("t-2"), {"archive_ticket": "t-2"}),
    ],
)
def test_change_transitions_set_their_fields(start, call, expected):
    nxt = call(start)
    assert nxt.version == start.version + 1
    for name, value in expected.items():
        if name == "archive":
            assert nxt.archive.waiting_for == value
        elif name == "archive_ticket":
            assert nxt.archive.ticket == value
        else:
            assert getattr(nxt, name) == value


@pytest.mark.parametrize("start", _ANY_STATE)
def test_resolution_transitions_set_paths_and_ticket(start):
    old = start.resolution
    nxt = start.in_conflict(["a.py"])
    assert nxt.version == start.version + 1
    assert nxt.resolution.paths == ("a.py",)
    assert nxt.resolution.ticket == (old.ticket if old else None)
    assert start.resolving("t-1").resolution.ticket == "t-1"
    assert start.handed_back().resolution.ticket == ""
    assert start.handed_back().version == start.version + 1


def test_slot_granted_and_reopened():
    batch = _batch(slot_waiting_since="t")
    nxt = batch.slot_granted()
    assert (nxt.version, nxt.slot_waiting_since) == (2, None)
    old = _change(
        done=True,
        integration=True,
        integration_branch="b",
        blocked="x",
        change_merge="merged",
        resolution=_res(),
    )
    fresh = old.reopened(new_plan=True, integration=False)
    assert (fresh.version, fresh.done, fresh.integration) == (2, False, False)
    assert (fresh.integration_branch, fresh.blocked, fresh.change_merge) == (None, None, None)
    assert fresh.resolution is None
    kept = old.reopened(new_plan=False, integration=True)
    assert (kept.done, kept.integration_branch, kept.change_merge) == (False, "b", "merged")


def test_transitions_exist_only_where_they_apply():
    assert not hasattr(_mini(), "merge_pending")
    assert not hasattr(_mini(), "merged")
    assert not hasattr(_change(), "slot_granted")
    assert not hasattr(_batch(), "archive_filed")


@pytest.mark.parametrize(
    "rec", [_change(), _batch(), _mini(), _res(), ArchiveRecord(_ref(UnitKind.ARCHIVE))]
)
def test_change_level_records_are_frozen(rec):
    with pytest.raises(dataclasses.FrozenInstanceError):
        rec.ref = rec.ref


def test_change_record_refuses_unknown_field_and_wrong_ref():
    with pytest.raises(TypeError):
        _change().evolve(nope=1)
    with pytest.raises(TypeError):
        _mini().evolve(version=5)
    with pytest.raises(ValueError):
        ChangeRecord(_ref(UnitKind.TICKET))
    with pytest.raises(ValueError):
        ResolutionRecord(_ref(UnitKind.CHANGE))
    with pytest.raises(ValueError):
        ArchiveRecord(_ref(UnitKind.CHANGE))


def test_change_record_to_unit_and_key():
    rec = _change(resolution=_res("t-1")).archive_filed("t-2")
    unit = rec.to_unit()
    assert unit.ref == rec.ref
    assert (unit.version, unit.state) == (2, "archive")
    assert unit.data["archive"].ticket == "t-2"
    assert unit.data["resolution"].state is ResolutionState.RESOLVING
    assert rec.key == "db:openspec/changes/x"


_QDICT = {
    "db": "r1", "id": "q-1", "blocks": "r1-9", "question": "Which?", "context": "ctx",
    "options": {"A": "one", "B": "two"}, "suggest": "A", "answerer": "human",
    "asked_for": "human", "asked_at": "2026-11-06 10:00", "notify_deferred": False,
    "custom": 1,
}  # fmt: skip


def _question(d=None):
    d = dict(_QDICT if d is None else d)
    known = set(QuestionRecord._STORED)
    kw = {k: v for k, v in d.items() if k in known and k != "mirror"}
    if d.get("mirror"):
        kw["mirror"] = QuestionMirror(**d["mirror"])
    extra = {k: v for k, v in d.items() if k not in known}
    return QuestionRecord(**kw, extra=extra, _present=frozenset(d) & known)


def test_req633_question_states():
    q = _question()
    assert q.state is QuestionState.ASKED
    assert q.deferred().state is QuestionState.DEFERRED
    assert q.deferred().answered("x", "me", "t", False).state is QuestionState.ANSWERED


def test_req633_triage_transition():
    q = _question({**_QDICT, "answerer": "human", "asked_for": "human"})
    t = q.triaged("answer-opus")
    assert (t.answerer, t.triage_role, t.notify_deferred) == ("opus", "answer-opus", False)
    assert t.asked_for == "human"
    assert t.version == q.version + 1


def test_req633_transitions_match_todays_writers(monkeypatch, tmp_path):
    """The question service writes the dicts the old writers wrote, field for field."""
    from beads_orch.platform.config import C
    from beads_orch.services.questions import QuestionRouter, QuestionSettings
    from beads_orch.store.questions import FileQuestions

    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "qdir", tmp_path / "questions", raising=False)

    class _Tracker:
        def __getattr__(self, name):
            return lambda *a, **k: None

    class _Effects:
        def ensure_ticket(self, *a, **k):
            return "m-1"

        def key_part(self, text):
            return "k"

        def describe(self, question):
            return question.question

        def __getattr__(self, name):
            return lambda *a, **k: None

    router = QuestionRouter(
        FileQuestions(),
        lambda db: _Tracker(),
        _Effects(),
        QuestionSettings(system_db="sys"),
        now=lambda: "2026-11-06 11:00",
    )

    def fields_of(d):
        return {k: v for k, v in d.items() if k not in ("version", "schema")}

    def written(rec):
        """The stored form after the service wrote `rec`'s question file."""
        return fields_of(FileQuestions().get(rec.db, rec.id).stored())

    def seed(d):
        return FileQuestions().put(_question({**_QDICT, **d}))

    q = _question()
    # triaged: a deferred human question released by the loop goes to the triage role
    held = seed({"notify_deferred": True, "triage_role": "r"})
    router.release([held])
    expected = {**_QDICT, "answerer": "opus", "triage_role": "r", "notify_deferred": False}
    assert written(held) == expected == fields_of(q.triaged("r").stored())

    # deferred, released: the flag is the only change
    assert fields_of(q.deferred().stored()) == {**_QDICT, "notify_deferred": True}
    assert fields_of(q.deferred().released().stored()) == _QDICT

    # answered: a letter becomes `A) text — note`, who, when, general
    base = seed({"id": "q-4"})
    answered = router.answer(base, "a", "architect", note="n", general=True)
    expected = {
        **_QDICT, "id": "q-4", "answer": "A) one — n", "answered_by": "architect",
        "answered_at": "2026-11-06 11:00", "general": True,
    }  # fmt: skip
    assert written(answered) == expected
    assert written(answered) == fields_of(
        _question({**_QDICT, "id": "q-4"})
        .answered("A) one — n", "architect", "2026-11-06 11:00", True)
        .stored()
    )

    # escalated: the answer run's reason becomes the note and the question goes to the human
    other = _question({**_QDICT, "id": "q-2"})
    FileQuestions().put(other)
    escalated = router.escalate(other, "why")
    assert written(escalated) == fields_of(
        _question({**_QDICT, "id": "q-2"}).escalated("why").stored()
    )
    assert written(escalated)["opus_note"] == "why"

    # mirrored: the system mirror of a question asked for the system
    system = _question({**_QDICT, "id": "q-3", "asked_for": "system"})
    FileQuestions().put(system)
    mirrored = router.complete(system, blocked={})
    assert written(mirrored) == fields_of(system.mirrored("sys", "m-1").stored())
    assert written(mirrored)["mirror"] == {"db": "sys", "id": "m-1"}

    # reused: `reused_from` is the one field the reuse path adds on top of the answer
    assert fields_of(q.reused("q-0").stored()) == {**_QDICT, "reused_from": "q-0"}


def test_req632_stored_is_plain_json():
    extra = {"n": {"x": [1, {"y": 2}]}, "t": [1, 2]}
    d = {**_QDICT, "extra_nested": extra}
    out = _question(d).stored()
    assert json.loads(json.dumps(out))["extra_nested"] == extra
    assert out["extra_nested"] == extra
    wp = WorkPackageRecord(db="system", key="sys-1", target="r1", epic="e", extra=extra)
    assert json.loads(json.dumps(wp.stored())) == {**extra, "db": "r1", "epic": "e"}


def test_req632_question_stored_round_trip():
    d = {**_QDICT, "mirror": {"db": "sys", "id": "m-1"}}
    out = _question(d).stored()
    assert out == {**d, "version": 1, "schema": RECORD_SCHEMA}
    assert "answer" not in out
    assert _question().to_unit().data["custom"] == 1


def test_req632_question_record_is_frozen_and_strict():
    q = _question()
    with pytest.raises(dataclasses.FrozenInstanceError):
        q.answer = "x"  # type: ignore[misc]
    with pytest.raises(TypeError):
        q.evolve(nope=1)
    with pytest.raises(TypeError):
        q.evolve(version=5)
    with pytest.raises(TypeError):
        q.options["C"] = "x"  # type: ignore[index]
    assert q.ref == UnitRef(UnitKind.QUESTION, "r1", "q-1")


def test_req632_work_package_record():
    wp = WorkPackageRecord(db="system", key="sys-1", target="r1", epic="e-1", extra={"x": 1})
    assert str(wp.ref) == "work-package:system:sys-1"
    assert WorkPackageRecord(db="system", key="sys-1", target="r1", epic="e").stored() == {
        "db": "r1",
        "epic": "e",
    }
    assert wp.stored() == {"x": 1, "db": "r1", "epic": "e-1"}


# ---------------------------------------------------------------- runs and ranking (ADR-0135)

NOW = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)
NOW_S = "2026-11-06T09:00:00Z"


def _prop(change, ticket=None, **kw):
    return ProposalRecord(change, ticket, f"openspec/changes/{change}", ("c-1", "c-2"), **kw)


def _stored(rec):
    """The stored form of a run record's fields that the legacy functions write."""
    return {
        "run": rec.run,
        "change": rec.change,
        "name": rec.name,
        "commit": rec.commit,
        "started": rec.started,
        "steps": list(rec.steps),
        "index": rec.index,
        "state": rec.state.value,
        "since": rec.since,
        "message": rec.message,
        "ticket": rec.ticket,
        "batch": rec.batch,
        "change_ticket": rec.change_ticket,
        "proposal": None if rec.proposal is None else _proposal_dict(rec.proposal),
        "version": rec.release_version,
        "tag": rec.tag,
        "release": rec.release,
        "nothing_released": rec.nothing_released,
        "installed": rec.installed,
        "restart": rec.restart,
        "early": rec.early,
        "slot_wait": rec.slot_wait,
        "data": dict(rec.data),
    }


def _proposal_dict(p):
    return {
        "ticket": p.ticket,
        "change": p.change,
        "folder": p.folder,
        "candidates": list(p.candidates),
        "change_ticket": p.change_ticket,
    }


def test_req626_proposal_states():
    rec = PipelineRunRecord(
        db="db",
        run="a1",
        proposal=_prop("a", "t-a"),
        parked_proposals=(ParkedProposal("r0", "b", _prop("b", "t-b"), None, NOW_S),),
        history=(_prop("c", "t-c", batch="c", at=NOW_S),),
    )
    assert [(p.change, st) for p, st in rec.proposals()] == [
        ("a", ProposalState.OPEN),
        ("b", ProposalState.PARKED),
        ("c", ProposalState.PROPOSED),
    ]


def test_req626_ranking_states():
    open_ = RankOpen("sys", "s-1", NOW_S, "manual")
    ranked = RankingRecord(at=NOW_S, open=open_)
    assert ranked.state is RankingState.RANKING
    assert ranked.rank_closed().state is RankingState.RANKED
    assert RankingRecord().state is RankingState.EMPTY
    assert RankingRecord().rank_opened(open_, [], NOW_S).state is RankingState.RANKING


def test_run_state_follows_the_transitions():
    rec = PipelineRunRecord(db="db", run="a1", steps=("a", "b"), run_state=RunState.RUNNING)
    hold = RunHold(None, "a", 0, NOW_S, "boom")
    assert rec.waiting("w").state is RunState.WAITING
    held = rec.held(hold)
    assert (held.state, held.message, held.hold) == (RunState.HELD, "boom", hold)
    assert held.hold_cleared(NOW_S).state is RunState.RUNNING
    assert rec.step_done(NOW_S, "ok").state is RunState.RUNNING
    assert rec.step_done(NOW_S).step_done(NOW_S).state is RunState.DONE
    assert rec.finished().state is RunState.DONE


@pytest.mark.parametrize("start", list(RunState))
def test_run_transitions_refuse_no_start_state(start):
    rec = PipelineRunRecord(db="db", run="a1", steps=("a",), proposal=_prop("a", "t-a"))
    rec = dataclasses.replace(rec, run_state=start)
    hold = RunHold(None, "a", 0, NOW_S, "r")
    calls = [
        lambda r: r.step_done(NOW_S),
        lambda r: r.waiting("m"),
        lambda r: r.held(hold),
        lambda r: r.hold_cleared(NOW_S),
        lambda r: r.finished(),
        lambda r: r.paused(),
        lambda r: r.resumed(),
        lambda r: r.skipped(NOW_S),
        lambda r: r.proposed(_prop("a", "t-a")),
        lambda r: r.proposal_noted(NOW_S),
        lambda r: r.parked("a", NOW_S),
        lambda r: r.resumed_parked("none"),
        lambda r: r.in_flight_pruned([]),
        lambda r: r.slot_waiting(SlotWait(1, NOW_S)),
        lambda r: r.slot_cleared(),
        lambda r: r.restart_requested(7, NOW_S),
        lambda r: r.restart_cleared(),
    ]
    for call in calls:
        assert call(rec).version == rec.version + 1


def test_simple_transitions_set_their_fields():
    rec = PipelineRunRecord(db="db", run="a1", steps=("a", "b"))
    assert rec.paused().is_paused and not rec.paused().resumed().is_paused
    item = InFlightChange("n", "db:n", None, "p-1", "a" * 12)
    added = rec.in_flight_added(item)
    assert added.in_flight == (item,)
    assert added.in_flight_pruned(["other"]).in_flight == ()
    assert added.in_flight_pruned(["db:n"]).in_flight == (item,)
    wait = SlotWait(2, NOW_S)
    assert (
        rec.slot_waiting(wait).slot_wait == wait
        and rec.slot_waiting(wait).slot_cleared().slot_wait is None
    )
    r = rec.restart_requested(42, NOW_S)
    assert (r.restart.from_pid, r.restart.at, r.installed) == (42, NOW_S, False)  # type: ignore[union-attr]
    assert r.restart_cleared().restart is None
    p = _prop("a", "t-a")
    assert rec.proposed(p).proposal == p and rec.proposed(p).ticket == "t-a"


def test_triggers_collected_merges_sources_for_a_release_run():
    rec = ReleaseRunRecord(db="db")
    one = rec.triggers_collected(["b", "a"], "2026-11-06T10:00:00Z")
    assert one.pending == PendingRelease(("a", "b"), "2026-11-06T10:00:00Z")
    two = one.triggers_collected(["c", "a"], NOW_S)
    assert two.pending == PendingRelease(("a", "b", "c"), NOW_S)
    assert not hasattr(PipelineRunRecord(db="db"), "triggers_collected")


@pytest.fixture
def legacy(monkeypatch):
    from beads_orch.app.pipeline import propose
    from beads_orch.platform.config import C

    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run._run_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release._run_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="a" * 40 + "\n"),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="a" * 40 + "\n"),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="a" * 40 + "\n"),
    )
    monkeypatch.setattr(C, "pipelines", {"db": {"steps": ["propose", "plan"]}}, raising=False)
    monkeypatch.setattr(C, "releases", {"db": {"steps": ["release"]}}, raising=False)
    return propose  # the proposal steps, in their own module since P2-11


@pytest.mark.parametrize("change", [None, "db:openspec/changes/one"])
def test_begun_sets_what_begin_sets(legacy, change):
    e = {**frozen._defaults(), "run": "old", "state": "held", "data": {"x": {"k": 1}}}
    frozen.begin_fields(e, change, 1, ["propose", "plan"], "a" * 40, NOW, False, frozen.CHANGE)
    base = PipelineRunRecord(db="db", run="old", run_state=RunState.HELD)
    rec = base.begun(
        run=e["run"],
        change=change,
        name=e["name"],
        commit=e["commit"],
        steps=("propose", "plan"),
        index=1,
        now=e["started"],
    )
    assert {k: v for k, v in _stored(rec).items()} == {k: e[k] for k in _stored(rec)}


def test_release_begun_takes_the_pending_request(legacy):
    e = {**frozen._defaults(frozen.RELEASE), "pending": {"by": ["a", "b"], "at": NOW_S}}
    frozen.begin_fields(e, None, 0, ["release"], "a" * 40, NOW, False, frozen.RELEASE)
    base = ReleaseRunRecord(db="db", pending=PendingRelease(("a", "b"), NOW_S))
    rec = base.begun(
        run=e["run"],
        change=None,
        name=None,
        commit=e["commit"],
        steps=("release",),
        index=0,
        now=e["started"],
    )
    assert (list(rec.by), rec.pending) == (e["by"], e["pending"]) == (["a", "b"], None)


def _ctx(e):
    """A step context over the stored-form entry `e`; the step's next record is written to `e`."""
    from .entry_ctx import EntryContext

    return EntryContext("db", "propose", "", 0, e, {}, {}, {}, NOW)


def test_proposal_noted_equals_note_proposed(legacy):
    e = {
        **frozen._defaults(),
        "batch": None,
        "proposal": _proposal_dict(_prop("a", "t-a", change_ticket="c-9")),
    }
    legacy._note_proposed(_ctx(e))
    rec = PipelineRunRecord(db="db", proposal=_prop("a", "t-a", change_ticket="c-9"))
    (note,) = rec.proposal_noted(e["proposed"][0]["at"]).history
    got = {
        "change": note.change,
        "batch": note.batch,
        "candidates": list(note.candidates),
        "ticket": note.ticket,
        "change_ticket": note.change_ticket,
        "at": note.at,
    }
    assert got == e["proposed"][0]


def test_parked_equals_park_for_expedited(legacy, monkeypatch):
    monkeypatch.setattr(legacy, "expedited_batch", lambda s, db, e: "fast")
    monkeypatch.setattr(legacy, "_expedited_ids", lambda s, db, c: [])
    monkeypatch.setattr(legacy, "_run_closed", lambda *a, **k: None)
    monkeypatch.setattr(legacy, "_begin", lambda rec, *a, **k: rec)
    p = _prop("a", "t-a")
    e = {
        **frozen._defaults(),
        "run": "r1",
        "state": "waiting",
        "change_ticket": "c-9",
        "proposal": _proposal_dict(p),
    }
    legacy._park_for_expedited(_ctx(e), legacy.Outcome("wait", "w"), "a")
    rec = PipelineRunRecord(
        db="db", run="r1", run_state=RunState.WAITING, change_ticket="c-9", proposal=p
    ).parked("a", e["parked"][0]["at"])
    (x,) = rec.parked_proposals
    assert {
        "run": x.run,
        "batch": x.batch,
        "proposal": _proposal_dict(x.proposal),
        "change_ticket": x.change_ticket,
        "at": x.at,
    } == e["parked"][0]
    assert rec.state.value == e["state"] == "done"


def test_resumed_parked_equals_resume_parked(legacy, monkeypatch):
    p, q = _prop("a", "t-a"), _prop("b", "t-b")
    entries = [
        {
            "run": "r1",
            "batch": "a",
            "proposal": _proposal_dict(p),
            "change_ticket": "c-1",
            "at": NOW_S,
        },
        {
            "run": "r2",
            "batch": "b",
            "proposal": _proposal_dict(q),
            "change_ticket": None,
            "at": NOW_S,
        },
    ]
    e = {**frozen._defaults(), "parked": [dict(x) for x in entries]}
    monkeypatch.setattr(legacy, "parked_drop_reason", lambda db, x: None)
    monkeypatch.setattr(legacy, "next_choice", lambda s, db, rec, live: (None, entries[0], []))
    legacy._resume_parked(_ctx(e))
    rec = PipelineRunRecord(
        db="db",
        parked_proposals=tuple(
            ParkedProposal(
                x["run"],
                x["batch"],
                _prop(x["batch"], "t-" + x["batch"]),
                x["change_ticket"],
                x["at"],
            )
            for x in entries
        ),
    ).resumed_parked("t-a")
    assert (rec.batch, _proposal_dict(rec.proposal), rec.change_ticket) == (  # type: ignore[arg-type]
        e["batch"],
        e["proposal"],
        e["change_ticket"],
    )
    assert [x.run for x in rec.parked_proposals] == [x["run"] for x in e["parked"]] == ["r2"]


def test_stored_sets_what_candidates_store_sets(monkeypatch):
    from beads_orch.app import candidates

    monkeypatch.setattr(candidates, "_known_dbs", lambda: {"sys"})
    first = candidates.Ranking(
        [{"name": "n1", "candidates": ["c-1"], "size": "S", "blocked_by": [], "reason": ""}],
        [],
        {"c-1": "sys"},
    )
    second = candidates.Ranking(
        [{"name": "n2", "candidates": ["c-2"], "size": "S", "blocked_by": [], "reason": ""}],
        [{"type": "t", "ids": ["c-2"]}],
        {"c-2": "sys", "c-3": "other"},
        bug_where={"b-1": "sys", "b-2": "other"},
    )
    s: dict = {"candidates": {"pins": ["c-1"], "applied": ["x"]}}
    candidates.store(s, "sys", "r-1", first, NOW)
    rec = RankingRecord(pins=("c-1",), applied=("x",)).stored(
        db="sys",
        ticket="r-1",
        now=NOW_S,
        batches=first.batches,
        housekeeping=first.housekeeping,
        bug_batches=first.bug_batches,
        triage=first.triage,
        overlaps=first.overlaps,
        bug_where=first.bug_where,
        bug_origin={},
        where=first.where,
        known={"sys"},
    )
    candidates.store(s, "sys", "r-2", second, NOW, {"b-1": "agent", "b-2": "human"})
    rec = rec.stored(
        db="sys",
        ticket="r-2",
        now=NOW_S,
        batches=second.batches,
        housekeeping=second.housekeeping,
        bug_batches=second.bug_batches,
        triage=second.triage,
        overlaps=second.overlaps,
        bug_where=second.bug_where,
        bug_origin={"b-1": "agent", "b-2": "human"},
        where=second.where,
        known={"sys"},
    )
    raw = s["candidates"]
    got = {
        f: json.loads(json.dumps(getattr(rec, f), default=dict))
        for f in (
            "previous",
            "at",
            "db",
            "ticket",
            "batches",
            "housekeeping",
            "bug_batches",
            "triage",
            "overlaps",
            "bug_where",
            "bug_origin",
            "where",
            "applied",
            "pins",
        )
    }
    assert got == {f: raw[f] for f in got}
    assert rec.version == 3


def test_ranking_bookkeeping_transitions():
    rec = RankingRecord(pins=("a", "b", "c"))
    assert rec.pins_dropped(["b"]).pins == ("a", "c")
    assert rec.pins_set(["z"]).pins == ("z",)
    assert rec.applied_noted(["k1"]).applied == ("k1",)
    assert rec.asked_noted(["a", "a", "b"]).asked_noted(["b", "c"]).asked == ("a", "b", "c")
    assert rec.done_seen_noted({"b", "a"}).done_seen == ("a", "b")
    assert rec.bug_step_kept("d", "t-1", NOW_S, {"status": "done"}).bug_step["digest"] == "d"  # type: ignore[index]
    open_ = RankOpen("sys", "s-1", NOW_S, "manual")
    opened = rec.rank_opened(open_, ["a"], NOW_S)
    assert (opened.open, opened.requested_at, opened.asked) == (open_, NOW_S, ("a",))
    assert opened.version == rec.version + 1


@pytest.mark.parametrize(
    "rec", [PipelineRunRecord(db="db", run="a1"), ReleaseRunRecord(db="db"), RankingRecord()]
)
def test_run_level_records_are_frozen_and_refuse_unknown_fields(rec):
    with pytest.raises(dataclasses.FrozenInstanceError):
        rec.version = 9  # type: ignore[misc]
    with pytest.raises(TypeError):
        rec.evolve(nope=1)
    with pytest.raises(TypeError):
        rec.evolve(version=3)
    assert rec.evolve().version == rec.version + 1


def test_run_ref_and_to_unit():
    assert PipelineRunRecord(db="db").ref is None
    assert PipelineRunRecord(db="db").to_unit() is None
    rec = ReleaseRunRecord(db="db", run="abc", release_version="1.2.0", extra={"x": 1})
    assert str(rec.ref) == "release-run:db:abc" and rec.kind is UnitKind.RELEASE_RUN
    unit = PipelineRunRecord(db="db", run="abc", version=3, run_state=RunState.HELD).to_unit()
    assert unit is not None
    assert (unit.ref.kind, str(unit.ref), unit.version, unit.state) == (
        UnitKind.PIPELINE_RUN,
        "pipeline-run:db:abc",
        3,
        "held",
    )
    assert rec.to_unit().data["x"] == 1  # type: ignore[union-attr]
    with pytest.raises(dataclasses.FrozenInstanceError):
        rec.run = "z"  # type: ignore[misc]


def test_run_record_caps_equal_the_readers_caps():
    from beads_orch.app.pipeline import run as pipeline
    from beads_orch.core import candidates as core_candidates
    from beads_orch.core import units
    from beads_orch.store import runs as slots

    assert (units.PROPOSED_MAX, units.PARKED_MAX, units.PENDING_MAX) == (
        pipeline.PROPOSED_MAX,
        pipeline.PARKED_MAX,
        pipeline.PENDING_MAX,
    )
    assert (units.IN_FLIGHT_MAX, units.ASKED_MAX) == (
        slots.IN_FLIGHT_MAX,
        core_candidates.ASKED_MAX,
    )


def test_flow_types_are_frozen_with_stable_drift_kinds():
    assert [k.value for k in DriftKind] == ["no-edge", "out-of-step", "no-rule", "other-target"]
    classes = (FlowEdge, FlowMachine, FlowState, Transition)
    for cls in (*classes, Refusal):
        assert cls.__dataclass_params__.frozen  # type: ignore[attr-defined]
    edge = FlowEdge("a", "b", "x")
    assert edge.id == "a>b:x"
    state = FlowState("ticket", "start", {"attempts": 1})
    done = Transition(edge, "b", {"attempts": 2})
    assert (state.node, done.after, Refusal(DriftKind.NO_RULE).reason) == ("start", "b", "no-rule")
    with pytest.raises(TypeError):
        state.counters["attempts"] = 3  # type: ignore[index]
    with pytest.raises(TypeError):
        done.counters["attempts"] = 3  # type: ignore[index]
    machine = FlowMachine("ticket", (edge,), {"attempts": 2})
    with pytest.raises(TypeError):
        machine.bounds["attempts"] = 3  # type: ignore[index]
