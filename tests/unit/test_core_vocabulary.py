"""The shared vocabulary of the target architecture: units and events (ADR-0119)."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import types
from types import MappingProxyType

import pytest

from beads_orch.core.events import EVENT_TYPES, Event, UnitClosed, UnitMerged, event_from_record
from beads_orch.core.units import (
    RECORD_SCHEMA,
    ArchiveRecord,
    ArchiveState,
    BugBatchRecord,
    ChangeRecord,
    ChangeState,
    MiniChangeRecord,
    PendingReview,
    QuestionMirror,
    QuestionRecord,
    QuestionState,
    ResolutionRecord,
    ResolutionState,
    ReviewRecord,
    TicketRecord,
    UnitKind,
    UnitRecord,
    UnitRef,
    WorkPackageRecord,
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
    assert rec.to_unit().state == str(ChangeState(state))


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
    assert (unit.version, unit.state) == (2, "conflict")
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


def test_req633_transitions_match_todays_writers(monkeypatch):
    from beads_orch import kinds, state

    monkeypatch.setattr(state, "label_rm", lambda *a: None)
    monkeypatch.setattr(state, "label_add", lambda *a: None)
    monkeypatch.setattr(state, "log", lambda *a, **k: None)
    monkeypatch.setattr(state, "q_save", lambda q: None)
    monkeypatch.setattr(state, "bd_close", lambda *a, **k: None)
    monkeypatch.setattr(state, "add_pending_decision", lambda *a, **k: None)
    monkeypatch.setattr(kinds, "q_save", lambda q: None)

    class _Lock:
        def __enter__(self):
            return None

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(kinds, "state_lock", lambda: _Lock())

    def fields_of(d):
        return {k: v for k, v in d.items() if k not in ("version", "schema")}

    def todays(fn):
        d = json.loads(json.dumps(_QDICT))
        fn(d)
        return d

    q = _question()
    monkeypatch.setattr(state.time, "strftime", lambda *_: "2026-11-06 11:00")
    cases = [
        (q.triaged("r"), lambda d: state.triage_question(d, "r")),
        (q.deferred(), lambda d: kinds.set_notify_deferred(d, True)),
        (q.deferred().released(), lambda d: kinds.set_notify_deferred(d, False)),
        (
            q.answered("A) one — n", "architect", "2026-11-06 11:00", True),
            lambda d: state.record_answer(d, "a", "architect", note="n", general=True),
        ),
    ]
    for rec, fn in cases:
        assert fields_of(rec.stored()) == todays(fn)

    # escalation: drive the real kinds.process_answer path with its collaborators stubbed
    stub = {
        "q_by_ticket": lambda db, i: d_esc,
        "_choose_for": lambda *a, **k: "tool",
        "claimed": lambda *a: True,
        "issue": lambda *a: {},
        "answer_prompt_parts": lambda *a, **k: types.SimpleNamespace(parts=[]),
        "_refused_over": lambda *a: False,
        "_prompt_info": lambda *a, **k: {},
        "run_agent": lambda *a, **k: (True, {"escalate": True, "reason": "why"}, {}),
        "handle_unavailable": lambda *a, **k: False,
        "label_rm": lambda *a: None,
        "label_add": lambda *a: None,
        "set_status": lambda *a: None,
        "notify_event": lambda *a, **k: None,
        "q_display": lambda q: "",
        "snapshot_lease": lambda dbs: contextlib.nullcontext(None),
        "all_dbs": lambda: [],
    }
    for name, fn in stub.items():
        monkeypatch.setattr(kinds, name, fn)
    d_esc = todays(lambda d: None)
    kinds.process_answer("r1", {"id": "t-1"}, "answer-opus", {}, {})
    assert fields_of(q.escalated("why").stored()) == fields_of(d_esc)

    # mirrored: the mirror write of the real kinds.complete_ask
    monkeypatch.setattr(kinds, "blocks_ids", lambda b: [])
    monkeypatch.setattr(kinds, "dep_add", lambda *a: None)
    monkeypatch.setattr(kinds, "ensure_ticket", lambda *a, **k: "m-1")
    monkeypatch.setattr(kinds.C, "system", "sys", raising=False)
    d_mir = todays(lambda d: d.update(asked_for="system"))
    kinds.complete_ask(d_mir, blocked={})
    qs = _question({**_QDICT, "asked_for": "system"})
    assert fields_of(qs.mirrored("sys", "m-1").stored()) == fields_of(d_mir)

    # reused: cli._reuse_answer writes the field as one literal assignment (its other steps
    # create tickets), so this compares with that assignment rather than calling it.
    d_re = todays(lambda d: d.update(reused_from="q-0"))
    assert fields_of(q.reused("q-0").stored()) == fields_of(d_re)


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
