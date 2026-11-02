"""Next-batch selection follows the shown ranking (ADR-0026 Decision 11)."""

from __future__ import annotations

import copy
import subprocess
from types import SimpleNamespace

import pytest

from beads_orch import candidates, pipeline
from beads_orch.config import C

pytestmark = pytest.mark.req("REQ-156")


def batch(name, *ids):
    return {"name": name, "candidates": list(ids), "size": "S", "blocked_by": []}


@pytest.fixture
def env(monkeypatch):
    out = SimpleNamespace(issues={}, calls=[], logs=[])
    monkeypatch.setattr(C, "candidates", {"autonomy": 3}, raising=False)
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["sys", "app"])
    monkeypatch.setattr(pipeline, "_batch_skips", set())
    monkeypatch.setattr(pipeline, "log", out.logs.append)

    def issue(db, tid):
        out.calls.append((db, tid))
        return out.issues.get(tid, {"status": "open"})

    monkeypatch.setattr(pipeline, "issue", issue)
    monkeypatch.setattr(candidates, "issue", issue)
    return out


def state(*batches):
    return {
        "pipeline": {"sys": {"run": "run-1"}},
        "expedited": [],
        "candidates": {
            "ticket": "rank-1",
            "batches": list(batches),
            "where": {tid: "sys" for b in batches for tid in b["candidates"]},
        },
    }


@pytest.mark.parametrize("level", range(4))
@pytest.mark.parametrize("live", [False, True])
def test_req156_g_requested_batch_bypasses_every_check(env, level, live):
    C.candidates["autonomy"] = level
    s = state(batch("other", "c-1"))
    s["pipeline"]["sys"]["batch"] = "requested"
    s["candidates"]["open"] = {"db": "sys", "id": "rank-2", "since": "now", "trigger": "manual"}
    before = copy.deepcopy(s)
    assert pipeline.next_batch(s, "sys", live=live) == ("requested", [])
    assert s == before and not env.calls and not env.logs


@pytest.mark.parametrize("level", range(3))
def test_req156_g_lower_levels_wait_for_a_request(env, level):
    C.candidates["autonomy"] = level
    assert pipeline.next_batch(state(batch("first", "c-1")), "sys", live=True) == (None, [])
    assert not env.calls


@pytest.mark.parametrize("live", [False, True])
def test_req156_g_order_is_expedited_then_pinned_then_agent(env, live):
    s = state(batch("agent", "c-1"), batch("pin", "c-2"), batch("urgent", "c-3.1"))
    s["candidates"]["pins"] = ["c-2"]
    s["expedited"] = [{"db": "sys", "id": "c-3", "kind": "ticket", "since": "now"}]
    before = copy.deepcopy(s)
    assert pipeline.next_batch(s, "sys", live=live) == ("urgent", [])
    assert s == before
    s["expedited"] = []
    assert pipeline.next_batch(s, "sys", live=live) == ("pin", [])
    s["candidates"]["pins"] = []
    assert pipeline.next_batch(s, "sys", live=live) == ("agent", [])
    assert not env.logs


@pytest.mark.parametrize("live", [False, True])
def test_req156_g_open_ranking_waits_and_closed_reference_does_not_write_state(env, live):
    s = state(batch("first", "c-1"))
    s["candidates"]["open"] = {"db": "sys", "id": "rank-2", "since": "now", "trigger": "manual"}
    before = copy.deepcopy(s)
    assert pipeline.next_batch(s, "sys", live=live) == (None, ["waiting for ranking ticket rank-2"])
    env.issues["rank-2"] = {"status": "closed"}
    assert pipeline.next_batch(s, "sys", live=live) == ("first", [])
    assert s == before


def test_req156_g_no_ranking_and_empty_ranking(env):
    assert pipeline.next_batch({}, "sys", live=True) == (None, ["no candidate ranking yet"])
    s = state()
    s["candidates"]["housekeeping"] = [{"type": "link", "ids": ["c-1", "c-2"]}]
    assert pipeline.next_batch(s, "sys", live=True) == (None, ["no batch left in the ranking"])


@pytest.mark.parametrize("live", [False, True])
def test_req156_g_other_repo_and_already_proposed_skips_precede_live_checks(env, live):
    s = state(batch("foreign", "c-1", "c-2"), batch("used", "c-3"), batch("ok", "c-4"))
    s["candidates"]["where"]["c-2"] = "app"
    s["pipeline"]["sys"]["proposed"] = [
        {"batch": "unrelated", "change": "a", "ticket": "p-1", "candidates": ["c-4"]},
        {"batch": "used", "change": "b", "ticket": "p-2", "candidates": ["c-5", "c-3"]},
    ]
    env.issues["c-5"] = {"status": "closed"}
    expected = [
        "pipeline sys: batch foreign skipped: candidates in other repos",
        "pipeline sys: batch used skipped: already proposed in p-2",
    ]
    assert pipeline.next_batch(s, "sys", live=live) == ("ok", expected)
    assert env.logs == expected
    assert pipeline.next_batch(s, "sys", live=live) == ("ok", expected)
    assert env.logs == expected
    s["pipeline"]["sys"]["run"] = "run-2"
    pipeline.next_batch(s, "sys", live=live)
    assert env.logs == expected * 2


@pytest.mark.parametrize("live", [False, True])
def test_req156_g_proposed_batch_can_be_reused_when_all_previous_candidates_closed_or_missing(
    env, live
):
    s = state(batch("first", "c-1"))
    s["pipeline"]["sys"]["proposed"] = [
        {"batch": "first", "change": "a", "ticket": "p-1", "candidates": ["c-2", "c-3"]}
    ]
    env.issues.update({"c-2": {}, "c-3": {"status": "closed"}})
    assert pipeline.next_batch(s, "sys", live=live) == ("first", [])


@pytest.mark.req("REQ-160")
@pytest.mark.parametrize("ticket", [None, 123, "", "-option", "p-1\nforged log", "p-1\x1b[31m"])
@pytest.mark.parametrize("live", [False, True])
def test_req156_g_malformed_proposed_ticket_is_normalised_and_logged_safely(env, ticket, live):
    s = state(batch("used", "c-1"), batch("next", "c-2"))
    proposed = {"change": "a", "batch": "used", "candidates": ["c-1"]}
    if ticket is not None:
        proposed["ticket"] = ticket
    s["pipeline"]["sys"]["proposed"] = [proposed]
    before = copy.deepcopy(s)

    assert pipeline.entry(s, "sys")["proposed"][0]["ticket"] is None
    line = "pipeline sys: batch used skipped: already proposed in ?"
    assert pipeline.next_batch(s, "sys", live=live) == ("next", [line])
    assert env.logs == [line]
    assert s == before


@pytest.mark.parametrize("ids", [["-option", "bad\nid", "c-1"], ["-option", "bad\nid"]])
@pytest.mark.parametrize("live", [False, True])
def test_req156_g_proposed_candidates_are_validated_before_issue_reads(env, ids, live):
    s = state(batch("first", "c-2"))
    s["pipeline"]["sys"]["proposed"] = [
        {"change": "a", "batch": "first", "ticket": "p-1", "candidates": ids}
    ]
    before = copy.deepcopy(s)
    valid = [tid for tid in ids if tid == "c-1"]
    assert pipeline.entry(s, "sys")["proposed"][0]["candidates"] == valid
    if valid:
        line = "pipeline sys: batch first skipped: already proposed in p-1"
        assert pipeline.next_batch(s, "sys", live=live) == (
            None,
            [line, "no batch left in the ranking"],
        )
        assert env.calls == [("sys", "c-1")]
    else:
        assert pipeline.next_batch(s, "sys", live=live) == ("first", [])
        assert env.calls == ([("sys", "c-2")] if live else [])
    assert s == before


def test_req156_g_live_skips_all_closed_and_blocked_and_reports_exhaustion(env):
    s = state(batch("closed", "c-1", "c-2"), batch("blocked", "c-3", "c-4"))
    env.issues.update(
        {
            "c-1": {"status": "closed"},
            "c-2": {},
            "c-3": {"status": "open", "dependencies": []},
            "c-4": {
                "status": "open",
                "dependencies": [
                    "junk",
                    {},
                    {"dependency_type": "blocks", "id": "-bad"},
                    {"dependency_type": "related", "id": "b-1"},
                    {"dependency_type": "blocks", "id": "b-2"},
                    {"dependency_type": "blocks", "id": "b-3"},
                ],
            },
            "b-2": {"status": "closed"},
        }
    )
    assert pipeline.next_batch(s, "sys", live=False) == ("closed", [])
    expected = [
        "pipeline sys: batch closed skipped: all candidates closed",
        "pipeline sys: batch blocked skipped: c-4 is blocked by b-3",
    ]
    assert pipeline.next_batch(s, "sys", live=True) == (
        None,
        [*expected, "no batch left in the ranking"],
    )
    assert env.logs == expected
    assert ("sys", "b-1") not in env.calls and ("sys", "agent-1") not in env.calls
    env.issues["b-3"] = {"status": "closed"}
    assert pipeline.next_batch(s, "sys", live=True) == ("blocked", expected[:1])


@pytest.mark.parametrize(
    ("blocked_status", "expected_batch", "expected_log"),
    [
        ("open", "c", ["pipeline sys: batch b skipped: x-9 named in blocked_by is open"]),
        ("closed", "b", []),
        ("missing", "b", []),
    ],
)
def test_req156_g_blocked_by_open_closed_or_missing(
    env, blocked_status, expected_batch, expected_log
):
    s = state(batch("b", "c-1"), batch("c", "c-2"))
    s["candidates"]["batches"][0]["blocked_by"] = ["x-9"]
    if blocked_status == "missing":
        env.issues["x-9"] = None
    else:
        env.issues["x-9"] = {"status": blocked_status}

    result = pipeline.next_batch(s, "sys", live=True)

    assert result == (expected_batch, expected_log)
    assert env.logs == expected_log


def test_req156_g_blocked_by_invalid_id_is_not_read(env):
    s = state(batch("b", "c-1"), batch("c", "c-2"))
    s["candidates"]["batches"][0]["blocked_by"] = ["--all"]

    assert pipeline.next_batch(s, "sys", live=True) == ("b", [])
    assert ("sys", "--all") not in env.calls


@pytest.mark.parametrize("bad", ["--all", "", None, "x" * 500, 7, ["x-1"]])
def test_req156_g_blocked_by_bad_entries_are_not_read_and_do_not_skip(env, bad):
    s = state(batch("b", "c-1"), batch("c", "c-2"))
    s["candidates"]["batches"][0]["blocked_by"] = [bad]

    assert pipeline.next_batch(s, "sys", live=True) == ("b", [])
    assert {tid for _, tid in env.calls} <= {"c-1", "agent-1"}


@pytest.mark.parametrize("junk", ["x-9", 5, {"x-9": 1}, None])
def test_req156_g_blocked_by_non_list_is_ignored(env, junk):
    env.issues["x-9"] = {"status": "open"}
    s = state(batch("b", "c-1"))
    s["candidates"]["batches"][0]["blocked_by"] = junk

    assert pipeline.next_batch(s, "sys", live=True) == ("b", [])
    assert ("sys", "x-9") not in env.calls


def test_req156_g_blocked_by_bad_entries_do_not_hide_an_open_blocker(env):
    env.issues["x-9"] = {"status": "open"}
    s = state(batch("b", "c-1"), batch("c", "c-2"))
    s["candidates"]["batches"][0]["blocked_by"] = ["--all", "", None, "x-9"]

    assert pipeline.next_batch(s, "sys", live=True) == (
        "c",
        ["pipeline sys: batch b skipped: x-9 named in blocked_by is open"],
    )
    assert ("sys", "--all") not in env.calls and ("sys", "") not in env.calls


def test_req156_g_blocked_by_is_not_read_when_not_live(env):
    s = state(batch("b", "c-1"))
    s["candidates"]["batches"][0]["blocked_by"] = ["x-9"]

    assert pipeline.next_batch(s, "sys", live=False) == ("b", [])
    assert ("sys", "x-9") not in env.calls


@pytest.mark.parametrize("deps", [None, "junk", [], [{"dependency_type": "blocks", "id": "b-1"}]])
def test_req156_g_live_ignores_display_blockers_and_closed_candidates_dependencies(env, deps):
    s = state(batch("first", "c-1", "c-2"))
    env.issues["c-1"] = {
        "status": "closed",
        "dependencies": [{"dependency_type": "blocks", "id": "b-2"}],
    }
    env.issues["c-2"] = {"status": "open", "dependencies": deps}
    env.issues["b-1"] = {"status": "closed"}
    assert pipeline.next_batch(s, "sys", live=True) == ("first", [])
    assert ("sys", "b-2") not in env.calls and ("sys", "agent-1") not in env.calls


@pytest.mark.parametrize("exc", [OSError("x"), subprocess.SubprocessError("x"), ValueError("x")])
def test_propose_waits_when_next_batch_cannot_check_eligibility(monkeypatch, exc):
    e = {"batch": None, "proposal": None}
    ctx = pipeline.StepContext(
        db="sys",
        step="propose",
        arg="",
        index=0,
        entry=e,
        data={},
        cfg={},
        s={},
        now=None,
    )

    def failed_check(*args, **kwargs):
        raise exc

    monkeypatch.setattr(pipeline, "next_batch", failed_check)
    out = pipeline._propose(ctx)

    assert out.state == "wait"
    assert out.message == f"waiting for batch eligibility check ({type(exc).__name__})"
    assert e["batch"] is None and e["proposal"] is None


def test_expedite_mark_of_a_candidate_carries_over_at_its_position(env, monkeypatch):
    monkeypatch.setattr(pipeline, "save_state", lambda s: None)
    marks = [
        {"db": "sys", "kind": "ticket", "id": "x-1", "since": "a"},
        {"db": "sys", "kind": "ticket", "id": "c-2", "since": "b"},
        {"db": "sys", "kind": "ticket", "id": "c-1", "since": "c"},
    ]
    s = {"expedited": marks}
    pipeline._carry_expedite(s, "sys", ["c-1", "c-2"], "chg-1")
    assert [m["id"] for m in s["expedited"]] == ["x-1", "chg-1", "c-2", "c-1"]
    assert s["expedited"][1]["kind"] == "ticket" and s["expedited"][1]["db"] == "sys"
    assert env.logs == ["expedite: c-2 -> change chg-1"]
    pipeline._carry_expedite(s, "sys", ["c-1", "c-2"], "chg-1")  # already marked: no change
    assert len(s["expedited"]) == 4


def test_expedite_without_a_candidate_mark_leaves_the_marks_alone(env, monkeypatch):
    monkeypatch.setattr(pipeline, "save_state", lambda s: None)
    s = {"expedited": [{"db": "app", "kind": "ticket", "id": "c-1", "since": "a"}]}
    before = copy.deepcopy(s)
    pipeline._carry_expedite(s, "sys", ["c-1"], "chg-1")
    assert s == before and not env.logs
