"""Next-batch selection follows the shown ranking (ADR-0026 Decision 11)."""

from __future__ import annotations

import copy
import subprocess
from types import SimpleNamespace

import pytest

from beads_orch.app import candidates
from beads_orch.app.pipeline import propose
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform.config import C
from beads_orch.store.runs import runs, stored

from .entry_ctx import EntryContext
from .ranking_view import record

pytestmark = pytest.mark.req("REQ-156")


def entry(s, db):
    """The run record of `db` in its stored form (what `pipeline.entry` gave)."""
    return stored(runs(s).run("pipeline", db))


def next_batch(s, db, *, live):
    return pipeline.next_batch(s, db, runs(s).run("pipeline", db), live=live)


def next_choice(s, db, *, live):
    return pipeline.next_choice(s, db, runs(s).run("pipeline", db), live=live)


def batch(name, *ids):
    return {"name": name, "candidates": list(ids), "size": "S", "blocked_by": []}


@pytest.fixture
def env(monkeypatch):
    out = SimpleNamespace(issues={}, calls=[], logs=[])
    monkeypatch.setattr(C, "candidates", {"autonomy": 3}, raising=False)
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["sys", "app"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["sys", "app"])
    monkeypatch.setattr(pipeline, "_batch_skips", set())
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", out.logs.append)

    def issue(db, tid):
        out.calls.append((db, tid))
        row = out.issues.get(tid, {"status": "open"})
        if isinstance(row, Exception):
            raise row
        return row

    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", issue)
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", issue)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", issue)
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", issue)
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
    assert next_batch(s, "sys", live=live) == ("requested", [])
    assert s == before and not env.calls and not env.logs


@pytest.mark.parametrize("level", range(3))
def test_req156_g_lower_levels_wait_for_a_request(env, level):
    C.candidates["autonomy"] = level
    assert next_batch(state(batch("first", "c-1")), "sys", live=True) == (None, [])
    assert not env.calls


@pytest.mark.parametrize("live", [False, True])
def test_req156_g_order_is_expedited_then_pinned_then_agent(env, live):
    s = state(batch("agent", "c-1"), batch("pin", "c-2"), batch("urgent", "c-3.1"))
    s["candidates"]["pins"] = ["c-2"]
    s["expedited"] = [{"db": "sys", "id": "c-3", "kind": "ticket", "since": "now"}]
    before = copy.deepcopy(s)
    assert next_batch(s, "sys", live=live) == ("urgent", [])
    assert s == before
    s["expedited"] = []
    assert next_batch(s, "sys", live=live) == ("pin", [])
    s["candidates"]["pins"] = []
    assert next_batch(s, "sys", live=live) == ("agent", [])
    assert not env.logs


@pytest.mark.parametrize("live", [False, True])
def test_req156_g_open_ranking_waits_and_closed_reference_does_not_write_state(env, live):
    s = state(batch("first", "c-1"))
    s["candidates"]["open"] = {"db": "sys", "id": "rank-2", "since": "now", "trigger": "manual"}
    before = copy.deepcopy(s)
    assert next_batch(s, "sys", live=live) == (None, ["waiting for ranking ticket rank-2"])
    env.issues["rank-2"] = {"status": "closed"}
    assert next_batch(s, "sys", live=live) == ("first", [])
    assert s == before


def test_req156_g_no_ranking_and_empty_ranking(env):
    assert next_batch({}, "sys", live=True) == (None, ["no candidate ranking yet"])
    s = state()
    s["candidates"]["housekeeping"] = [{"type": "link", "ids": ["c-1", "c-2"]}]
    assert next_batch(s, "sys", live=True) == (None, ["no batch left in the ranking"])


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
    assert next_batch(s, "sys", live=live) == ("ok", expected)
    assert env.logs == expected
    assert next_batch(s, "sys", live=live) == ("ok", expected)
    assert env.logs == expected
    s["pipeline"]["sys"]["run"] = "run-2"
    next_batch(s, "sys", live=live)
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
    assert next_batch(s, "sys", live=live) == ("first", [])


@pytest.mark.parametrize("live", [False, True])
@pytest.mark.parametrize(
    ("change_row", "archived", "skipped"),
    [
        ({"status": "closed"}, False, False),
        ({"status": "open"}, True, False),
        ({"status": "open"}, False, True),
        ({}, True, False),  # a missing change ticket: the archive shows the change finished
        (RuntimeError("bd failed"), True, False),  # an unreadable one too
        ({}, False, True),  # no closed ticket and no archive: still in flight
        (RuntimeError("bd failed"), False, True),
        ({"status": "closed"}, pipeline.BaseUnreadable("no base"), False),
        ({"status": "open"}, pipeline.BaseUnreadable("no base"), True),  # base unreadable
    ],
)
def test_req156_g_batch_is_skipped_only_while_its_earlier_change_is_in_flight(
    env, monkeypatch, live, change_row, archived, skipped
):
    def change_archived(db, change):
        if isinstance(archived, Exception):
            raise archived
        return archived

    monkeypatch.setattr(pipeline, "change_archived", change_archived)
    s = state(batch("again", "c-1"))
    s["pipeline"]["sys"]["proposed"] = [
        {
            "batch": "again",
            "change": "again",
            "ticket": "p-1",
            "candidates": ["c-1"],
            "change_ticket": "ct-1",
        }
    ]
    env.issues["ct-1"] = change_row  # c-1 stays open as partly covered
    out = next_batch(s, "sys", live=live)
    if skipped:
        assert out == (
            None,
            [
                "pipeline sys: batch again skipped: already proposed in p-1",
                "no batch left in the ranking",
            ],
        )
    else:
        assert out == ("again", [])


@pytest.mark.parametrize("live", [False, True])
def test_req156_g_finished_change_with_a_run_still_to_come_stays_skipped(env, monkeypatch, live):
    monkeypatch.setattr(pipeline, "change_archived", lambda db, change: False)
    env.issues["ct-1"] = {"status": "closed"}
    proposed = [
        propose.ProposalRecord(
            batch="again", change="again", ticket="p-1", candidates=("c-1",), change_ticket="ct-1"
        )
    ]
    args = ("sys", batch("again", "c-1"), {"c-1": "sys"}, proposed)
    assert pipeline._batch_skip(*args, live=live) is None
    assert pipeline._batch_skip(*args, pending={"again"}, live=live) == "already proposed in p-1"


@pytest.mark.parametrize("live", [False, True])
@pytest.mark.parametrize(("archived", "expected"), [(True, ("again", [])), (False, None)])
def test_req156_g_legacy_proposal_without_change_ticket_finishes_by_its_archive(
    env, monkeypatch, live, archived, expected
):
    monkeypatch.setattr(pipeline, "change_archived", lambda db, change: archived)
    s = state(batch("again", "c-1"))
    s["pipeline"]["sys"]["proposed"] = [
        {"batch": "again", "change": "again", "ticket": "p-1", "candidates": ["c-1"]}
    ]
    out = next_batch(s, "sys", live=live)
    assert (out == expected) if expected else out[0] is None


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

    assert entry(s, "sys")["proposed"][0]["ticket"] is None
    line = "pipeline sys: batch used skipped: already proposed in ?"
    assert next_batch(s, "sys", live=live) == ("next", [line])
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
    assert entry(s, "sys")["proposed"][0]["candidates"] == valid
    if valid:
        line = "pipeline sys: batch first skipped: already proposed in p-1"
        assert next_batch(s, "sys", live=live) == (
            None,
            [line, "no batch left in the ranking"],
        )
        assert env.calls == [("sys", "c-1")]
    else:
        assert next_batch(s, "sys", live=live) == ("first", [])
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
    assert next_batch(s, "sys", live=False) == ("closed", [])
    expected = [
        "pipeline sys: batch closed skipped: all candidates closed",
        "pipeline sys: batch blocked skipped: c-4 is blocked by b-3",
    ]
    assert next_batch(s, "sys", live=True) == (
        None,
        [*expected, "no batch left in the ranking"],
    )
    assert env.logs == expected
    assert ("sys", "b-1") not in env.calls and ("sys", "agent-1") not in env.calls
    env.issues["b-3"] = {"status": "closed"}
    assert next_batch(s, "sys", live=True) == ("blocked", expected[:1])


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

    result = next_batch(s, "sys", live=True)

    assert result == (expected_batch, expected_log)
    assert env.logs == expected_log


def test_req156_g_blocked_by_invalid_id_is_not_read(env):
    s = state(batch("b", "c-1"), batch("c", "c-2"))
    s["candidates"]["batches"][0]["blocked_by"] = ["--all"]

    assert next_batch(s, "sys", live=True) == ("b", [])
    assert ("sys", "--all") not in env.calls


@pytest.mark.parametrize("bad", ["--all", "", None, "x" * 500, 7, ["x-1"]])
def test_req156_g_blocked_by_bad_entries_are_not_read_and_do_not_skip(env, bad):
    s = state(batch("b", "c-1"), batch("c", "c-2"))
    s["candidates"]["batches"][0]["blocked_by"] = [bad]

    assert next_batch(s, "sys", live=True) == ("b", [])
    assert {tid for _, tid in env.calls} <= {"c-1", "agent-1"}


@pytest.mark.parametrize("junk", ["x-9", 5, {"x-9": 1}, None])
def test_req156_g_blocked_by_non_list_is_ignored(env, junk):
    env.issues["x-9"] = {"status": "open"}
    s = state(batch("b", "c-1"))
    s["candidates"]["batches"][0]["blocked_by"] = junk

    assert next_batch(s, "sys", live=True) == ("b", [])
    assert ("sys", "x-9") not in env.calls


def test_req156_g_blocked_by_bad_entries_do_not_hide_an_open_blocker(env):
    env.issues["x-9"] = {"status": "open"}
    s = state(batch("b", "c-1"), batch("c", "c-2"))
    s["candidates"]["batches"][0]["blocked_by"] = ["--all", "", None, "x-9"]

    assert next_batch(s, "sys", live=True) == (
        "c",
        ["pipeline sys: batch b skipped: x-9 named in blocked_by is open"],
    )
    assert ("sys", "--all") not in env.calls and ("sys", "") not in env.calls


def test_req156_g_blocked_by_is_not_read_when_not_live(env):
    s = state(batch("b", "c-1"))
    s["candidates"]["batches"][0]["blocked_by"] = ["x-9"]

    assert next_batch(s, "sys", live=False) == ("b", [])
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
    assert next_batch(s, "sys", live=True) == ("first", [])
    assert ("sys", "b-2") not in env.calls and ("sys", "agent-1") not in env.calls


@pytest.mark.parametrize("exc", [OSError("x"), subprocess.SubprocessError("x"), ValueError("x")])
def test_propose_waits_when_next_batch_cannot_check_eligibility(monkeypatch, exc):
    e = {"batch": None, "proposal": None}
    ctx = EntryContext(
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

    monkeypatch.setattr("beads_orch.app.pipeline.run.next_batch", failed_check)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.next_batch", failed_check)
    out = propose._propose(ctx)

    assert out.state == "wait"
    assert out.message == f"waiting for batch eligibility check ({type(exc).__name__})"
    assert e["batch"] is None and e["proposal"] is None


# ------------------------------------------------ bugs planned into the change (REQ-507)


@pytest.fixture
def bugs_env(monkeypatch):
    out = SimpleNamespace(rows={}, parents=[], logs=[], integration=True)
    out.rows["x-7"] = {"id": "x-7", "status": "open", "labels": ["role:worker"]}
    ranking = {
        "batches": [{"name": "doctor", "candidates": [], "bugs": ["x-7"]}],
        "bug_where": {"x-7": "sys"},
    }
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", out.logs.append)
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.ranking_repo",
        lambda s: SimpleNamespace(ranking=lambda: record(ranking)),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.ranking_repo",
        lambda s: SimpleNamespace(ranking=lambda: record(ranking)),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.integration_branches", lambda db: out.integration
    )
    monkeypatch.setattr(candidates, "issue", lambda db, tid: out.rows[tid])
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.set_parent", lambda db, t, p: out.parents.append((t, p))
    )
    monkeypatch.setattr("beads_orch.app.pipeline.propose.labels", lambda row: row.get("labels", []))

    def plan_change(s, db, folder, intro="", change_ticket=None):
        s.setdefault("specs", {})[f"{db}:{folder}"] = {"tickets": {}, "integration": True}
        return "p-1"

    monkeypatch.setattr("beads_orch.app.pipeline.propose.plan_change", plan_change)
    monkeypatch.setattr(propose, "_record_in_flight", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", lambda db, tid: {})
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["sys"])

    def run():
        e = entry(
            {
                "pipeline": {
                    "sys": {
                        "proposal": {
                            "ticket": "p-0",
                            "change": "doctor",
                            "folder": "openspec/changes/doctor",
                            "candidates": [],
                        },
                        "batch": "doctor",
                        "change_ticket": "ct-1",
                    }
                }
            },
            "sys",
        )
        s: dict = {"tickets": getattr(out, "tickets", {})}
        ctx = EntryContext(
            db="sys", step="plan", arg="", index=0, entry=e, data={}, cfg={}, s=s, now=None
        )
        res = propose._plan(ctx)
        assert res.state == "done"
        return s

    out.run = run
    return out


def test_req507_bug_planned_into_the_change(bugs_env, monkeypatch):
    from beads_orch.app import gitops

    s = bugs_env.run()
    assert bugs_env.parents == [("x-7", "ct-1")]
    rec = s["specs"]["sys:openspec/changes/doctor"]
    assert rec["tickets"] == {"x-7": []}
    rec.update({"epic": "ct-1", "integration_branch": "feature/doctor"})
    assert gitops.change_of("sys", "x-7", s) is not None
    monkeypatch.setattr(gitops, "integration_branches", lambda db: True, raising=False)
    assert gitops.ticket_base("sys", {"id": "x-7"}, s) == "feature/doctor"


def test_req507_bug_started_meanwhile(bugs_env):
    bugs_env.tickets = {"sys:x-7": {"branch": "feature/x-7"}}
    bugs_env.run()
    assert bugs_env.parents == []
    assert any("x-7 keeps the direct path" in x for x in bugs_env.logs)


def test_req507_without_integration_branches_nothing_moves(bugs_env):
    bugs_env.integration = False
    s = bugs_env.run()
    assert bugs_env.parents == []
    assert s["specs"]["sys:openspec/changes/doctor"]["tickets"] == {}
    assert len([x for x in bugs_env.logs if "no integration branches" in x]) == 1


def test_req507_bug_a_bug_batch_already_took_stays_and_is_logged(bugs_env):
    bugs_env.rows["x-7"]["parent"] = "bb-epic"  # a bug batch's epic holds it
    s = bugs_env.run()
    assert bugs_env.parents == []
    assert s["specs"]["sys:openspec/changes/doctor"]["tickets"] == {}
    assert len([x for x in bugs_env.logs if "x-7 keeps the direct path" in x]) == 1


# ---------------------------------------------------------------- REQ-555: parked proposals


def parked(name, *ids):
    return {
        "run": "c" * 12,
        "batch": name,
        "proposal": {
            "ticket": f"t-{name}",
            "change": name,
            "folder": "f",
            "candidates": list(ids),
            "change_ticket": None,
        },
        "change_ticket": None,
        "at": "t",
    }


def with_parked(s, *entries):
    s["pipeline"]["sys"]["parked"] = list(entries)
    return s


def mark(tid):
    return {"db": "sys", "id": tid, "kind": "ticket", "since": "now"}


@pytest.mark.req("REQ-555")
@pytest.mark.parametrize("live", [False, True])
def test_req555_parked_proposal_before_the_rest(env, live):
    s = with_parked(state(batch("first", "c-1")), parked("p", "p-1"), parked("q", "q-1"))
    before = copy.deepcopy(s)
    out = next_choice(s, "sys", live=live)
    assert (out[0], out[1]["batch"], out[2]) == (None, "p", [])
    assert s == before


@pytest.mark.req("REQ-555")
def test_req555_expedited_batch_before_a_parked_proposal(env):
    s = with_parked(state(batch("first", "c-1"), batch("urgent", "u-1")), parked("p", "p-1"))
    s["expedited"] = [mark("u-1")]
    assert next_choice(s, "sys", live=True) == ("urgent", None, [])
    s["expedited"] = [mark("p-1"), mark("u-1")]  # the parked proposal is marked first
    assert next_choice(s, "sys", live=True)[1]["batch"] == "p"
    s["expedited"] = [mark("u-1"), mark("p-1")]
    assert next_choice(s, "sys", live=True)[0] == "urgent"


@pytest.mark.req("REQ-555")
def test_req555_expedited_parked_proposal_before_the_oldest_one(env):
    s = with_parked(state(batch("first", "c-1")), parked("o", "o-1"), parked("p", "p-1"))
    s["expedited"] = [mark("p-1")]
    assert next_choice(s, "sys", live=True)[1]["batch"] == "p"
