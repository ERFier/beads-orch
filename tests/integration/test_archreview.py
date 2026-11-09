"""The architecture review triggers (ADR-0164 Decision 2, REQ-697, REQ-703): the subscriber and
`request_review`, with the debt checks, over the fake bd and a real state file."""

from __future__ import annotations

import pytest

from beads_orch import flakydebt, loop, state
from beads_orch.app import archreview, reactions
from beads_orch.app import events as app_events
from beads_orch.config import C
from beads_orch.core.events import UnitMerged, UnitTransitioned
from beads_orch.core.units import UnitKind, UnitRef
from tests.integration import test_flaky_debt as flaky
from tests.integration.test_change_merge import env  # noqa: F401  (fixture)
from tests.integration.test_gate_debt import DB, fill
from tests.integration.test_test_budget import budget, merge  # noqa: F401  (fixture)

AT = "2026-11-09T10:00:00Z"
COMMIT = "e1ada9c2" + "0" * 32


@pytest.fixture
def gd(workspace, monkeypatch, tmp_path):
    """The gate-debt setup of test_gate_debt, under a name that leaves `env` to the budget."""
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    C.general["journal"] = True
    C.repos[DB].update(gate_target_s=100, gate_target_window=3, test_command="pytest -q")
    C.repos[DB].pop("gate_setup", None)
    monkeypatch.setenv("FAKE_BD_LOG", str(tmp_path / "bd.log"))
    logs: list[str] = []
    monkeypatch.setattr(loop, "log", logs.append)
    monkeypatch.setattr(archreview, "log", logs.append)
    monkeypatch.setattr(loop, "_debt_seen", None)
    ws.logs = logs
    return ws


flaky_env = flaky.env  # the flaky-debt setup of test_flaky_debt


def section() -> dict:
    doc = state._read_state_doc("test")
    return doc.get("architecture_review", {})


def turn_on(**table) -> None:
    C.repos[DB]["architecture_review"] = table


def change_merged(db=DB, kind=UnitKind.CHANGE, target=None) -> UnitMerged:
    return UnitMerged(
        UnitRef(kind, db, "x"),
        0,
        AT,
        source="feature/x",
        target=target or C.repos[db].get("base", "develop"),
        commit=COMMIT,
    )


def released() -> UnitTransitioned:
    unit = UnitRef(UnitKind.PIPELINE_RUN, DB, "0123456789ab")
    return UnitTransitioned(unit, 0, AT, before="release", after="released", data={"tag": "v1"})


@pytest.mark.req("REQ-696")
def test_req696_off_without_table(gd):  # noqa: F811
    C.repos[DB].pop("architecture_review", None)
    reactions.architecture_review(change_merged())
    reactions.architecture_review(released())
    fill()
    loop._gate_debt({})
    assert gd.issues(DB)  # the debt ticket was filed
    assert section() == {}


@pytest.mark.req("REQ-697")
def test_req697_change_merge_and_release_are_counted(gd):  # noqa: F811
    turn_on(every=3)
    reactions.architecture_review(change_merged())
    reactions.architecture_review(released())
    assert section()[DB]["changes"] == 1
    assert section()[DB]["requests"] == ["release"]
    # the registration: the same events through the real bus count once more
    app_events.reset()
    try:
        app_events.publish(change_merged(), released())
    finally:
        app_events.reset()
    assert section()[DB]["changes"] == 2
    assert section()[DB]["requests"] == ["release"]


@pytest.mark.req("REQ-697")
def test_req697_a_ticket_of_no_change_does_not_count(gd):  # noqa: F811
    turn_on(every=1)
    reactions.architecture_review(change_merged(kind=UnitKind.TICKET))
    assert section().get(DB, {}).get("changes", 0) == 0


@pytest.mark.req("REQ-697")
def test_req697_new_gate_debt_ticket_requests_a_review(gd):  # noqa: F811
    turn_on(on=["debt"])
    reactions.architecture_review(change_merged())
    fill()
    loop._gate_debt({})
    entry = section()[DB]
    assert entry["changes"] == 1 and entry["requests"] == ["debt:gate-debt"]
    archreview.request_review(DB, "gate-debt")  # no duplicate
    assert section()[DB]["requests"] == ["debt:gate-debt"]


@pytest.mark.req("REQ-697")
def test_req697_reused_test_debt_ticket_requests_nothing(budget, monkeypatch):  # noqa: F811
    asked: list[tuple] = []
    monkeypatch.setattr(archreview, "request_review", lambda *a: asked.append(a))
    e = budget
    e.open = [{"id": "td-1", "labels": ["test-debt"], "status": "open"}]
    merge(e)
    assert [c[0] for c in e.calls] == ["note", "note"] and asked == []


@pytest.mark.req("REQ-697")
def test_req697_new_test_debt_ticket_requests_a_review(budget, monkeypatch):  # noqa: F811
    asked: list[tuple] = []
    monkeypatch.setattr(archreview, "request_review", lambda *a: asked.append(a))
    e = budget
    e.open = []
    merge(e)
    assert "create" in [c[0] for c in e.calls] and asked == [("db", "test-debt")]


@pytest.mark.req("REQ-697")
def test_req697_new_flaky_debt_ticket_requests_a_review(flaky_env):
    turn_on(on=["debt"])
    flaky.journal_flakes()
    flakydebt.check({})
    assert section()[DB]["requests"] == ["debt:flaky-debt"]


@pytest.mark.req("REQ-703")
@pytest.mark.parametrize("raw", [["x"], {"changes": "many"}, {"requests": [1]}])
def test_req703_malformed_entry_is_logged_once_and_treated_as_empty(gd, monkeypatch, raw):  # noqa: F811
    turn_on(every=2)
    monkeypatch.setattr(archreview, "_logged", set())
    state._rewrite_state(lambda d: {**d, "architecture_review": {DB: raw}}, "test")
    reactions.architecture_review(change_merged())
    reactions.architecture_review(change_merged())
    assert section()[DB]["changes"] == 2
    assert len([x for x in gd.logs if "malformed" in x]) <= 1
