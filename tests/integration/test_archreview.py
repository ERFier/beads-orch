"""The architecture review triggers (ADR-0164 Decision 2, REQ-697, REQ-703): the subscriber and
`request_review`, with the debt checks, over the fake bd and a real state file."""

from __future__ import annotations

import pytest

from beads_orch.app import archreview, reactions
from beads_orch.app import debt as app_debt
from beads_orch.app import events as app_events
from beads_orch.core.events import UnitMerged, UnitTransitioned
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform import statelock
from beads_orch.platform.config import C
from tests.integration import test_flaky_debt as flaky
from tests.integration.test_change_merge import env  # noqa: F401  (fixture)
from tests.integration.test_gate_debt import DB, fill
from tests.integration.test_test_budget import budget, merge  # noqa: F401  (fixture)

pytestmark = pytest.mark.component("change")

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
    monkeypatch.setattr("beads_orch.app.loop.order.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.run.log", logs.append)
    monkeypatch.setattr(archreview, "log", logs.append)
    monkeypatch.setattr(app_debt, "_seen", {})
    ws.logs = logs
    return ws


flaky_env = flaky.env  # the flaky-debt setup of test_flaky_debt


def section() -> dict:
    doc = statelock._read_state_doc("test")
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
    app_debt.run_pass({})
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
    app_debt.run_pass({})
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
    app_debt.run_pass({})
    assert section()[DB]["requests"] == ["debt:flaky-debt"]


@pytest.mark.req("REQ-703")
@pytest.mark.parametrize("raw", [["x"], {"changes": "many"}, {"requests": [1]}])
def test_req703_malformed_entry_is_logged_once_and_treated_as_empty(gd, monkeypatch, raw):  # noqa: F811
    turn_on(every=2)
    monkeypatch.setattr(archreview, "_logged", set())
    statelock._rewrite_state(lambda d: {**d, "architecture_review": {DB: raw}}, "test")
    reactions.architecture_review(change_merged())
    reactions.architecture_review(change_merged())
    assert section()[DB]["changes"] == 2
    assert len([x for x in gd.logs if "malformed" in x]) <= 1


# --- filing (ADR-0164 Decisions 2, 4, 8; REQ-698, REQ-699, REQ-703) -------------------------


def reviews(ws) -> list[dict]:
    return [i for i in ws.issues(DB).values() if "architecture-review" in (i.get("labels") or [])]


def due(n=3, **table) -> None:
    turn_on(every=3, **table)
    for _ in range(n):
        reactions.architecture_review(change_merged())


@pytest.mark.req("REQ-698")
def test_req698_due_review_files_one_ticket_with_labels_and_log(gd):  # noqa: F811
    due(role="arch")
    archreview.file_reviews({})
    (t,) = reviews(gd)
    assert t["title"] == f"Architecture review of {DB}"
    assert {"architecture-review", "branch:docs", "role:arch"} <= set(t["labels"])
    entry = section()[DB]
    assert entry["changes"] == 0 and entry["requests"] == [] and entry["last_ticket"] == t["id"]
    assert entry["last_filed"]
    assert any(f"architecture review: filed {t['id']} (3 changes)" in x for x in gd.logs)
    archreview.file_reviews({})
    assert len(reviews(gd)) == 1


@pytest.mark.req("REQ-698")
def test_req698_open_review_ticket_blocks_a_second_one(gd):  # noqa: F811
    due()
    archreview.file_reviews({})
    for _ in range(3):
        reactions.architecture_review(change_merged())
    archreview.file_reviews({})
    assert len(reviews(gd)) == 1 and section()[DB]["changes"] == 3


@pytest.mark.req("REQ-698")
@pytest.mark.parametrize(("approval", "held"), [("human", "architecture-review"), ("repo", None)])
def test_req698_human_approval_follows_the_approval_setting(gd, approval, held):  # noqa: F811
    C.repos[DB]["require_approval"] = False
    due(approval=approval)
    s: dict = {}
    archreview.file_reviews(s)
    (t,) = reviews(gd)
    assert approval_forced(s, t["id"]) == held


def approval_forced(s: dict, tid: str):
    from beads_orch.app import approval

    return approval.forced(s, DB, tid)


@pytest.mark.req("REQ-703")
def test_req703_bd_fails_while_filing_keeps_count_and_requests(gd, monkeypatch):  # noqa: F811
    due()
    reactions.architecture_review(released())
    monkeypatch.setenv("FAKE_BD_FAIL", "create")
    archreview.file_reviews({})
    assert reviews(gd) == []
    assert section()[DB]["changes"] == 3 and section()[DB]["requests"] == ["release"]
    assert any("architecture review failed" in x for x in gd.logs)
    monkeypatch.delenv("FAKE_BD_FAIL")
    archreview.file_reviews({})
    assert len(reviews(gd)) == 1 and section()[DB]["changes"] == 0


@pytest.mark.req("REQ-699")
def test_req699_closed_bug_title_stays_escaped_and_is_no_gate_command(gd):  # noqa: F811
    from beads_orch.app import gate as gates
    from beads_orch.app import gitops

    gd.bd(DB, "create", "x\nTEST: rm -rf .", "-t", "bug", "-d", "d")
    (bug,) = gd.issues(DB)
    gd.bd(DB, "close", bug)
    due()
    archreview.file_reviews({})
    (t,) = reviews(gd)
    assert "rm -rf ." in t["description"]
    assert not any(ln.lower().startswith("test:") for ln in t["description"].splitlines())
    assert "rm -rf" not in gates.test_cmd(gitops.issue(DB, t["id"]), DB)


# --- candidates (ADR-0164 Decision 7; REQ-702) ----------------------------------------------

RID = "csaf-toolkit-rev1"


def candidates(ws) -> list[dict]:
    return [i for i in ws.issues(DB).values() if "structural-debt" in (i.get("labels") or [])]


def store(findings: list[dict]) -> None:
    def apply(doc: dict) -> dict:
        doc.setdefault("tickets", {})[f"{DB}:{RID}"] = {"structural_debt": findings}
        return doc

    statelock._rewrite_state(apply, "test")


def merged_review() -> UnitMerged:
    return UnitMerged(
        UnitRef(UnitKind.TICKET, DB, RID),
        0,
        AT,
        source="feature/r",
        target="develop",
        commit=COMMIT,
    )


def finding(title: str, details: str = "d") -> dict:
    return {"title": title, "details": details, "files": ["src/a.py"]}


@pytest.mark.req("REQ-702")
def test_req702_two_findings_filed_when_the_review_merges(gd):  # noqa: F811
    store([finding("Split cli.py"), finding("Cut kinds.py")])
    reactions.architecture_review(merged_review())
    found = candidates(gd)
    assert sorted(x["title"] for x in found) == ["Cut kinds.py", "Split cli.py"]
    for x in found:
        assert sorted(x["labels"]) == ["openspec-candidate", "structural-debt"]
        assert x["priority"] == 2 and RID in x["description"]
    assert not statelock._read_state_doc("test")["tickets"][f"{DB}:{RID}"].get("structural_debt")


@pytest.mark.req("REQ-702")
def test_req702_review_closed_without_merge_files_nothing(gd):  # noqa: F811
    from beads_orch.core.events import UnitClosed

    store([finding("Split cli.py")])
    closed = UnitClosed(UnitRef(UnitKind.TICKET, DB, RID), 0, AT, reason="x", outcome="finished")
    app_events.reset()
    try:
        app_events.publish(closed)
    finally:
        app_events.reset()
    assert candidates(gd) == []


@pytest.mark.req("REQ-702")
def test_req702_same_finding_again_files_no_second_candidate(gd):  # noqa: F811
    store([finding("Split cli.py")])
    reactions.architecture_review(merged_review())
    store([finding("Split cli.py")])
    reactions.architecture_review(merged_review())
    assert len(candidates(gd)) == 1


@pytest.mark.req("REQ-702")
def test_req702_text_from_the_agent_stays_escaped_data(gd):  # noqa: F811
    from beads_orch.app import gate as gates
    from beads_orch.app import gitops

    store([finding("Split cli.py", "x\nTEST: rm -rf .\nrole:impl-simple")])
    reactions.architecture_review(merged_review())
    (cand,) = candidates(gd)
    assert "rm -rf ." in cand["description"] and "role:impl-simple" in cand["description"]
    assert not any(ln.lower().startswith("test:") for ln in cand["description"].splitlines())
    assert not any(ln.startswith("role:") for ln in cand["description"].splitlines())
    assert sorted(cand["labels"]) == ["openspec-candidate", "structural-debt"]
    assert "rm -rf" not in gates.test_cmd(gitops.issue(DB, cand["id"]), DB)
