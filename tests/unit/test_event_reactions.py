"""Reactions write release triggers and journal lines from events (REQ-599, REQ-602, ADR-0129)."""

from __future__ import annotations

import json

import pytest

from beads_orch.app import reactions
from beads_orch.core.events import ChangeArchived, UnitClosed, UnitMerged, UnitTransitioned
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform.config import C

FLAGGED = {"id": "t-1", "metadata": {"release_after_merge": "true"}}
CHANGE = "db:openspec/changes/c"
AT = "2026-11-06T10:00:00Z"


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    monkeypatch.setattr(C, "repos", {"db": {"base_branch": "develop"}}, raising=False)
    return tmp_path


def triggers(st):
    f = st / "state.json"
    return (
        json.loads(f.read_text(encoding="utf-8")).get("release_triggers", {}) if f.exists() else {}
    )


def merged(target, change="", row=FLAGGED):
    unit = UnitRef(UnitKind.TICKET, "db", "t-1")
    return UnitMerged(unit, 0, AT, source="b", target=target, change=change, row=row)


def closed(outcome, row=FLAGGED):
    return UnitClosed(UnitRef(UnitKind.CHANGE, "db", "c"), 0, AT, outcome=outcome, row=row)


@pytest.mark.req("REQ-599")
@pytest.mark.parametrize(
    ("event", "after"),
    [
        (merged("develop"), None),
        (merged("develop", CHANGE), None),
        (merged("feature/x", CHANGE), CHANGE),
        (closed("finished"), None),
    ],
)
def test_req599_flagged_row_writes_one_trigger(st, event, after):
    reactions.release_trigger(event)
    ((key, trig),) = triggers(st).items()
    assert key == "db:t-1" and trig["after"] == after
    assert (trig["db"], trig["source"]) == ("db", "t-1")


@pytest.mark.req("REQ-599")
@pytest.mark.parametrize(
    "event",
    [
        merged("feature/x"),  # another branch without a change
        merged("develop", row={"id": "t-1", "metadata": {}}),  # not flagged
        merged("develop", row={"metadata": FLAGGED["metadata"]}),  # no id
        closed("merged"),  # the merge wrote it
        closed("unchanged"),
        closed("finished", row={"id": "t-1"}),
    ],
)
def test_req599_nothing_is_written(st, event):
    reactions.release_trigger(event)
    assert triggers(st) == {}


@pytest.mark.req("REQ-599")
def test_req599_repeated_source_writes_one_trigger(st):
    reactions.release_trigger(merged("develop"))
    first = dict(triggers(st))
    reactions.release_trigger(closed("finished"))
    reactions.release_trigger(merged("feature/x", CHANGE))
    assert triggers(st) == first


@pytest.mark.req("REQ-599")
@pytest.mark.parametrize(
    "row",
    [
        {"id": "t-1", "metadata": '{"release_after_merge": "true"'},  # malformed JSON string
        {"id": "t-1", "metadata": "not json"},
        {"id": "t-1", "metadata": ["release_after_merge", "true"]},  # non-dict
        {"id": "t-1", "metadata": 42},
        {"id": "t-1", "metadata": None},
        {"id": "t-1", "metadata": {"release_after_merge": "yes"}},
        {"id": None, "metadata": {"release_after_merge": "true"}},  # bad ids
        {"id": 7, "metadata": {"release_after_merge": "true"}},
        {"id": ["t-1"], "metadata": {"release_after_merge": "true"}},
        {"id": "", "metadata": {"release_after_merge": "true"}},
    ],
)
@pytest.mark.parametrize(
    "make", [lambda r: merged("develop", row=r), lambda r: closed("finished", r)]
)
def test_req599_odd_rows_write_no_trigger_and_raise_nothing(st, row, make):
    reactions.release_trigger(make(row))
    assert triggers(st) == {}


@pytest.mark.req("REQ-599")
def test_req599_a_run_unit_finishing_writes_nothing(st):
    unit = UnitRef(UnitKind.PIPELINE_RUN, "db", "run-1")
    reactions.release_trigger(UnitClosed(unit, 0, AT, outcome="finished"))
    assert triggers(st) == {}


@pytest.mark.req("REQ-599")
def test_req599_an_unreadable_state_raises_for_the_bus_and_changes_nothing(st):
    (st / "state.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(RuntimeError):
        reactions.release_trigger(merged("develop"))
    assert (st / "state.json").read_text(encoding="utf-8") == "{not json"


# ---------------------------------------------------------------- journal subscriber (REQ-602)

T0, T1 = "2026-11-06T10:00:00+00:00", "2026-11-06T10:00:02.500000+00:00"


def run_event(after, unit_kind=UnitKind.PIPELINE_RUN, before="release", **data):
    d = {"change": "c", "command": "make", "exit": 0, "start": T0, "end": T1, **data}
    return UnitTransitioned(
        UnitRef(unit_kind, "db", "r1"), 0, AT, before=before, after=after, data=d
    )


@pytest.fixture
def lines(monkeypatch):
    out = []
    monkeypatch.setattr(reactions.journal_log, "append_pipeline", lambda **kw: out.append(kw))
    return out


@pytest.mark.req("REQ-602")
def test_req602_step_line(lines):
    reactions.journal(run_event("done", UnitKind.RELEASE_RUN))
    (line,) = lines
    assert line["kind"] == "release-pipeline" and (line["repo"], line["run"]) == ("db", "r1")
    assert (line["step"], line["outcome"], line["exit"], line["command"]) == (
        "release",
        "done",
        0,
        "make",
    )
    assert line["duration_s"] == 2.5 and line["change"] == "c"


@pytest.mark.req("REQ-602")
def test_req602_sub_command_keeps_default_type(lines):
    reactions.journal(run_event("done", UnitKind.RELEASE_RUN, label="version"))
    (line,) = lines
    assert line["kind"] == "pipeline" and line["step"] == "release:version"


@pytest.mark.req("REQ-602")
@pytest.mark.parametrize(
    "event",
    [
        run_event("started"),
        run_event("released"),
        run_event("done", start="nope"),
        run_event("done", exit="x"),
        run_event("done", exit=True),
        UnitClosed(UnitRef(UnitKind.PIPELINE_RUN, "db", "r1"), 0, AT, outcome="finished"),
    ],
)
def test_req602_no_line(lines, event):
    reactions.journal(event)
    assert lines == []


@pytest.mark.req("REQ-602")
def test_req602_journal_off_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(reactions.journal_log, "enabled", lambda: False)
    monkeypatch.setattr(reactions.journal_log, "append", lambda e: pytest.fail("written"))
    reactions.journal(run_event("done"))


def _run(kind, after, *, before="", **data):
    return UnitTransitioned(UnitRef(kind, "db", "r1"), 0, AT, before=before, after=after, data=data)


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(
        reactions, "notify_event", lambda name, text, **k: out.append((name, text, k))
    )
    return out


@pytest.mark.req("REQ-601")
@pytest.mark.parametrize(
    ("event", "expected"),
    [
        (
            _run(UnitKind.PIPELINE_RUN, "started", message="run r1 started for change login"),
            ("pipeline-started", "pipeline db: run r1 started for change login", "db"),
        ),
        (
            _run(UnitKind.RELEASE_RUN, "started", message="run r1 started by x"),
            ("pipeline-started", "release db: run r1 started by x", "db"),
        ),
        (
            _run(UnitKind.PIPELINE_RUN, "done", before="plan", name="login", message="ok"),
            ("pipeline-step", "pipeline db: plan done, change login: ok", "db"),
        ),
        (
            _run(UnitKind.PIPELINE_RUN, "done", before="plan"),
            ("pipeline-step", "pipeline db: plan done", "db"),
        ),
        (
            _run(
                UnitKind.RELEASE_RUN,
                "released",
                version="0.5.0",
                tag="v0.5.0",
                changes="change login",
            ),
            ("released", "release db: released v0.5.0, tag v0.5.0, change login", "db"),
        ),
        (
            UnitClosed(
                UnitRef(UnitKind.PIPELINE_RUN, "db", "r1"),
                0,
                AT,
                outcome="finished",
                data={"name": "login"},
            ),
            ("pipeline-finished", "pipeline db: run r1 finished, change login", "db"),
        ),
        (
            UnitMerged(
                UnitRef(UnitKind.CHANGE, "db", "x"),
                0,
                AT,
                source="feature/x",
                target="develop",
                row={"id": "t-9", "title": "Add login"},
            ),
            ("change-merged", "change feature/x merged into develop: ", "db:t-9"),
        ),
    ],
)
def test_req601_texts_and_subjects(sent, event, expected):
    reactions.notifications(event)
    [(name, text, kw)] = sent
    assert (name, kw["subject"], kw["db"]) == (expected[0], expected[2], "db")
    assert text.startswith(expected[1])


@pytest.mark.req("REQ-601")
def test_req601_sub_command_sends_no_step(sent):
    reactions.notifications(_run(UnitKind.PIPELINE_RUN, "done", before="plan", label="towncrier"))
    reactions.notifications(_run(UnitKind.PIPELINE_RUN, "fail", before="plan"))
    assert sent == []


@pytest.mark.req("REQ-601")
def test_req601_failing_notification_is_logged(monkeypatch):
    logs = []

    def boom(*a, **k):
        raise OSError("no bus")

    monkeypatch.setattr(reactions, "notify_event", boom)
    monkeypatch.setattr(reactions, "log", logs.append)
    reactions.notifications(_run(UnitKind.RELEASE_RUN, "started", message="m"))
    assert logs == ["release db: notification failed: OSError"]


COMMIT = "e1ada9c2" + "0" * 32


@pytest.fixture
def fu(st, monkeypatch):
    """A repo whose change pipeline lists `follow-up`, with an OpenSpec base."""
    monkeypatch.setattr(C, "pipelines", {"db": {"steps": ["follow-up"]}}, raising=False)
    monkeypatch.setattr(C, "releases", {}, raising=False)
    monkeypatch.setattr(reactions, "repo_format", lambda db: "openspec")
    return st


def requests(st):
    f = st / "state.json"
    return json.loads(f.read_text(encoding="utf-8")).get("follow_ups", {}) if f.exists() else {}


def change_merged(target, name="x"):
    unit = UnitRef(UnitKind.CHANGE, "db", name)
    return UnitMerged(unit, 0, AT, source="feature/x", target=target, commit=COMMIT)


def archived(target, name="x"):
    unit = UnitRef(UnitKind.CHANGE, "db", name)
    return ChangeArchived(unit, 0, AT, target=target, commit=COMMIT)


def released(run="0123456789ab", data=None):
    unit = UnitRef(UnitKind.PIPELINE_RUN, "db", run)
    return UnitTransitioned(
        unit, 0, AT, before="release", after="released", data=data or {"tag": "v1.0.0"}
    )


@pytest.mark.req("REQ-603")
@pytest.mark.parametrize("event", [change_merged("develop"), archived("develop")])
def test_req603_request_at_the_base(fu, event):
    reactions.follow_up(event)
    assert requests(fu) == {
        f"db:x@{COMMIT}": {
            "db": "db",
            "name": "x",
            "change": "db:openspec/changes/x",
            "commit": COMMIT,
            "ticket": None,
            "due": False,
            "at": requests(fu)[f"db:x@{COMMIT}"]["at"],
        }
    }


@pytest.mark.req("REQ-603")
def test_req603_archive_into_an_integration_branch_records_nothing(fu):
    reactions.follow_up(archived("feature/x"))
    assert requests(fu) == {}


@pytest.mark.req("REQ-603")
@pytest.mark.parametrize("case", ["not-opted-in", "speckit", "release-pipeline"])
def test_req603_no_request(fu, monkeypatch, case):
    if case == "not-opted-in":
        monkeypatch.setattr(C, "pipelines", {"db": {"steps": ["propose"]}}, raising=False)
    elif case == "speckit":
        monkeypatch.setattr(reactions, "repo_format", lambda db: "speckit")
    else:  # a release pipeline that lists the step is enough to opt in
        monkeypatch.setattr(C, "pipelines", {"db": {"steps": ["propose"]}}, raising=False)
        monkeypatch.setattr(C, "releases", {"db": {"steps": ["follow-up"]}}, raising=False)
    reactions.follow_up(change_merged("develop"))
    assert bool(requests(fu)) == (case == "release-pipeline")


@pytest.mark.req("REQ-603")
def test_req603_existing_request_is_not_overwritten(fu):
    reactions.follow_up(change_merged("develop"))
    f = fu / "state.json"
    doc = json.loads(f.read_text(encoding="utf-8"))
    doc["follow_ups"][f"db:x@{COMMIT}"].update(ticket="t-9", at="old")
    f.write_text(json.dumps(doc), encoding="utf-8")
    reactions.follow_up(archived("develop"))
    rec = requests(fu)[f"db:x@{COMMIT}"]
    assert rec["ticket"] == "t-9" and rec["at"] == "old"


@pytest.mark.req("REQ-605")
def test_req605_released_sets_due_on_the_requests_of_its_repo(fu):
    reactions.follow_up(change_merged("develop"))
    reactions.follow_up(change_merged("develop", "y"))
    f = fu / "state.json"
    doc = json.loads(f.read_text(encoding="utf-8"))
    doc["follow_ups"][f"db:x@{COMMIT}"]["ticket"] = "t-1"
    doc["follow_ups"]["other:z@" + COMMIT] = {"db": "other", "ticket": "t-2", "due": False}
    f.write_text(json.dumps(doc), encoding="utf-8")
    reactions.follow_up(released())
    got = requests(fu)
    assert got[f"db:x@{COMMIT}"]["due"] is True
    assert got[f"db:x@{COMMIT}"]["run"] == "0123456789ab"
    assert got[f"db:x@{COMMIT}"]["tag"] == "v1.0.0"
    assert got[f"db:y@{COMMIT}"]["due"] is True  # a request being filed misses no mark
    assert got["other:z@" + COMMIT]["due"] is False


@pytest.mark.req("REQ-662")
@pytest.mark.parametrize("kind", [UnitKind.TICKET, UnitKind.REVIEW])
def test_req662_subscribers_ignore_ticket_and_review_transitions(st, monkeypatch, kind):
    sent: list[object] = []
    monkeypatch.setattr(reactions, "notify_event", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(reactions.journal_log, "append_pipeline", lambda **k: sent.append(k))
    event = UnitTransitioned(
        UnitRef(kind, "db", "t-1"), 3, AT, before="attempt-gate", after="review", row=FLAGGED
    )
    for subscriber in (reactions.notifications, reactions.journal, reactions.follow_up):
        subscriber(event)
    assert sent == []
    assert not (st / "state.json").exists()


@pytest.mark.req("REQ-668")
def test_req668_flag_propagation_registered_after_follow_up(st):
    from beads_orch.app import events as app_events

    app_events.reset()
    try:
        names = list(app_events._get()._registry._subscribers)
    finally:
        app_events.reset()
    assert names.index("flag-propagation") == names.index("follow-up") + 1


@pytest.mark.req("REQ-687")
@pytest.mark.parametrize(
    "kind", [UnitKind.CHANGE, UnitKind.BUG_BATCH, UnitKind.MINI_CHANGE, UnitKind.ARCHIVE]
)
@pytest.mark.parametrize("after", ["done", "archive", "released", "started"])
def test_req687_subscribers_ignore_change_level_transitions(
    st, monkeypatch, sent, lines, kind, after
):
    marked = []
    monkeypatch.setattr(reactions, "_mark_due", lambda *a: marked.append(a))
    event = UnitTransitioned(UnitRef(kind, "db", "x"), 2, AT, before="tickets", after=after)
    reactions.notifications(event)
    reactions.journal(event)
    reactions.follow_up(event)
    reactions.release_trigger(event)
    assert sent == [] and lines == [] and marked == [] and triggers(st) == {}
