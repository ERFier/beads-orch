"""The `release-trigger` reaction writes release triggers from events (REQ-599, ADR-0129)."""

from __future__ import annotations

import json

import pytest

from beads_orch.app import reactions
from beads_orch.config import C
from beads_orch.core.events import UnitClosed, UnitMerged
from beads_orch.core.units import UnitKind, UnitRef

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
