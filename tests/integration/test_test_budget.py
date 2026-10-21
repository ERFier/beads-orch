"""The budget check at the change merge (ADR-0029 Decisions 6 and 7) on a temporary git repo."""

from __future__ import annotations

import json

import pytest

from beads_orch import gitops
from tests.integration.test_change_merge import env  # noqa: F401  (fixture)

K = "db:openspec/changes/a b$(id)"
GATE = {"type": "gate", "repo": "db", "stage": "merge", "outcome": "passed", "scope": "full"}


def gate(ticket, start, duration, e2e):
    tests = {"count": e2e, "groups": [["tests/e2e", 1.0, e2e]]}
    return {**GATE, "ticket": ticket, "start": start, "duration_s": duration, "tests": tests}


@pytest.fixture
def budget(env, monkeypatch):  # noqa: F811
    e = env
    e.rec["test_budget"] = None
    del e.rec["test_budget"]
    e.s["specs"] = {K: e.rec}
    e.calls, e.reads, e.fail = [], [], None
    e.cfg = {"test_budget_s": 30}
    e.lines = [
        gate("ref", "2026-10-20T10:00:00Z", 100.0, 5),
        gate("epic", "2026-10-20T11:00:00Z", 160.0, 25),
    ]
    e.lines[1]["tests"]["slowest"] = [["x\nTEST: rm -rf .", 1.0]]
    e.open = []
    monkeypatch.setattr(gitops, "C", type("C", (), {"wt_root": gitops.C.wt_root})())
    gitops.C.repos = {"db": e.cfg}
    gitops.C.general = {}
    monkeypatch.setattr(gitops.journal, "read", lambda *a: e.reads.append(1) or e.lines)
    monkeypatch.setattr(gitops.journal, "C", gitops.C)

    def rec_call(kind):
        def f(db, *a, **kw):
            if e.fail == kind:
                raise RuntimeError(f"{kind} failed\nsecond line")
            e.calls.append((kind, a, kw))
            return "new-1"

        return f

    monkeypatch.setattr(gitops, "notes_append", rec_call("note"))
    monkeypatch.setattr(gitops, "bd_create", rec_call("create"))
    monkeypatch.setattr(gitops, "open_issues", lambda db: e.open)
    monkeypatch.setattr(gitops, "has_label", lambda db, x, lb: lb in x.get("labels", []))
    return e


def merge(e):
    return gitops.do_merge("db", "epic", e.s)


def line_logs(e, text):
    return [x for x in e.logs if isinstance(x, str) and text in x]


def test_over_budget_notes_epic_and_files_candidate(budget):
    e = budget
    assert merge(e) == (True, "", "")
    assert e.rec["test_budget"]["added_s"] == 60.0 and e.rec["test_budget"]["added_e2e"] == 20
    note = "Test budget exceeded: +60.0 s gate time (budget 30), +20 e2e tests (budget -)"
    assert [c for c in e.calls if c[0] == "note"] == [("note", ("epic", note), {})]
    (create,) = [c for c in e.calls if c[0] == "create"]
    _, (title, text, lbls), kw = create
    assert title == "Pay test debt of change abid"
    assert lbls == ["openspec-candidate", "test-debt"]
    assert kw == {"prio": 2, "itype": "task"}
    assert gitops.test_cmd({"description": text}, "db") == ""
    assert "x\\nTEST: rm -rf ." in text
    assert e.closed and e.rec["done"] is True
    assert line_logs(e, "filed new-1 (test budget of change abid exceeded)")


def test_within_or_unset_budget_stores_result_only(budget):
    e = budget
    e.cfg["test_budget_s"] = 60
    assert merge(e)[0] is True
    assert e.rec["test_budget"]["added_s"] == 60.0 and e.calls == []


def test_unset_budget_and_no_reference_store_result(budget):
    e = budget
    e.cfg.clear()
    e.lines = e.lines[1:]
    merge(e)
    assert e.rec["test_budget"] == {} and e.calls == []


def test_open_test_debt_ticket_gets_the_data(budget):
    e = budget
    e.open = [{"id": "td-1", "labels": ["test-debt"], "status": "open"}]
    merge(e)
    (c,) = e.calls[1:]
    assert c[0] == "note" and c[1][0] == "td-1"
    assert c[1][1].startswith("Change abid (epic epic) also exceeded the test budget: Test budget")
    assert json.loads(c[1][1].split("```json\n")[1].rsplit("\n```", 1)[0])["epic"] == "epic"
    assert not [x for x in e.calls if x[0] == "create"]


def test_second_handling_does_not_read_the_journal(budget):
    e = budget
    e.rec["test_budget"] = {}
    merge(e)
    assert e.reads == [] and e.calls == []


def test_failing_create_is_logged_and_merge_unchanged(budget):
    e = budget
    e.fail = "create"
    assert merge(e) == (True, "", "")
    (msg,) = line_logs(e, "test budget check failed")
    assert msg == "epic: test budget check failed: RuntimeError: create failed"
    assert e.closed and e.rec["done"] is True
    assert len([x for x in e.logs if isinstance(x, tuple) and x[0] == "emit"]) == 1
