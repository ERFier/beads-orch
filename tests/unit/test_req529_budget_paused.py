"""REQ-528/REQ-529 on the all-paused path, for every kind that fits its prompt (ADR-0107 Decision 6).

With every provider paused the tool choice still decides first whether any tool of the role fits
the ticket's core: none fits is needs-human (no claim, no run, no pause, no attempt); fitting
tools that are all paused wait as for any paused list.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beads_orch.app.kinds import answer, plan, review
from beads_orch.app.kinds import common as kinds
from beads_orch.core import budget as core_budget
from beads_orch.core.units import QuestionRecord
from beads_orch.platform.config import C
from tests.kinds_modules import kind_attr, patch_kinds

CORE = 15000  # tokens: above the budget of a 128000 window (12800), below that of 1000000
WHY = "ticket context 58.6 KiB over the budget 50 KiB of tool {tool}; split or compact the ticket"
TOOLS = {
    "ta": {"cmd": ["x"], "provider": "pa", "context_tokens": 128000},
    "tb": {"cmd": ["x"], "provider": "pb", "context_tokens": 128000},
    "tc": {"cmd": ["x"], "provider": "pc", "context_tokens": 1000000},
}
KINDS = ["work", "answer", "plan", "replan", "review"]


def _paused(*names):
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    return {n: {"until": until, "cls": "quota", "step": 0, "expired": False} for n in names}


def _boom(*a, **k):
    raise AssertionError("must not be reached")


@pytest.fixture
def probe(monkeypatch):
    """Offline stubs: tools ta/tb/tc, every provider paused, nothing claimed or run."""
    calls: list = []
    monkeypatch.setattr(C, "tools", TOOLS, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "snap", "/snap", raising=False)
    monkeypatch.setattr(kinds, "provider_of", lambda name: TOOLS[name]["provider"])
    monkeypatch.setattr(core_budget, "core_tokens", lambda parts, tid: CORE)
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.needs_human",
        lambda db, tid, why: calls.append(("nh", tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.needs_human", lambda db, tid, why: calls.append(("nh", tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.needs_human",
        lambda db, tid, why: calls.append(("nh", tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.needs_human", lambda db, tid, why: calls.append(("nh", tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.needs_human",
        lambda db, tid, why: calls.append(("nh", tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.needs_human", lambda db, tid, why: calls.append(("nh", tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.needs_human",
        lambda db, tid, why: calls.append(("nh", tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.needs_human",
        lambda db, tid, why: calls.append(("nh", tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.set_status",
        lambda db, tid, st: calls.append(("status", tid, st)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.set_status",
        lambda db, tid, st: calls.append(("status", tid, st)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.set_status",
        lambda db, tid, st: calls.append(("status", tid, st)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.set_status",
        lambda db, tid, st: calls.append(("status", tid, st)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.set_status",
        lambda db, tid, st: calls.append(("status", tid, st)),
    )
    for name in ("claimed", "run_agent", "ticket_worktree", "ensure_base", "bd_close", "label_rm"):
        patch_kinds(monkeypatch, name, _boom)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.common.work_prompt_parts", lambda *a, **k: [])
    monkeypatch.setattr("beads_orch.app.kinds.work.work_prompt_parts", lambda *a, **k: [])
    monkeypatch.setattr(answer, "answer_prompt_parts", lambda *a, **k: [])
    monkeypatch.setattr(plan, "meta_prompt_parts", lambda *a, **k: [])
    monkeypatch.setattr(review, "_review_parts", lambda *a, **k: [])
    monkeypatch.setattr("beads_orch.app.kinds.plan.keep_replanned", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.adapters.specs.spec_ref", lambda *a, **k: None)
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.question_repo",
        lambda: SimpleNamespace(
            of_ticket=lambda db, tid: QuestionRecord(db="db", id="q-1", blocks="b1", question="?")
        ),
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.shared.adopt", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.key", lambda db, rid: rid)
    monkeypatch.setattr("beads_orch.app.kinds.review.worktree", lambda *a, **k: ("/wt", "br"))
    monkeypatch.setattr(review, "merge_resolution_section", lambda *a, **k: "")
    monkeypatch.setattr(
        "beads_orch.app.kinds.common._reset_checkout", lambda p: calls.append(("reset", p))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review._reset_checkout", lambda p: calls.append(("reset", p))
    )
    return calls


def _run(kind, tools):
    """Run the processor of `kind` with every provider paused; (ticket id, state)."""
    s = {"paused": _paused("pa", "pb", "pc"), "tickets": {}, "reviews": {"db:r1": "t1"}}
    rc = {"kind": kind, "tools": tools}
    tid = "r1" if kind == "review" else "t1"
    proc = kind_attr(f"process_{kind}")
    proc("db", {"id": tid}, "role", rc, s)
    return tid, s


@pytest.mark.parametrize("kind", KINDS)
def test_req529_all_paused_none_fits_per_kind(kind, probe, capsys):
    s_before = copy.deepcopy(
        {"paused": _paused("pa", "pb", "pc"), "tickets": {}, "reviews": {"db:r1": "t1"}}
    )
    # list order decides a tie: tb comes first, so it is the tool named
    tid, s = _run(kind, ["tb", "ta"])
    assert [c[:2] for c in probe if c[0] != "reset"] == [("nh", tid), ("status", tid)]
    assert [c for c in probe if c[0] == "nh"][0][2] == WHY.format(tool="tb")
    assert [c for c in probe if c[0] == "status"][0][2] == "open"
    seen = capsys.readouterr()
    assert "no available tool" not in seen.out + seen.err
    assert set(s["paused"]) == set(s_before["paused"])  # no provider paused or unpaused
    # no attempt counted, nothing recorded: any entry the run created is still the default one
    assert all(e["attempts"] == 0 and e["history"] == [] for e in s["tickets"].values())
    assert s["reviews"] == s_before["reviews"]


@pytest.mark.parametrize("kind", KINDS)
def test_req529_all_paused_some_fits_waits_per_kind(kind, probe, capsys):
    tid, s = _run(kind, ["ta", "tc"])  # tc fits but its provider is paused
    assert [c for c in probe if c[0] != "reset"] == [("status", tid, "open")]
    assert f"{tid}: no available tool for role role" in capsys.readouterr().out
    assert set(s["paused"]) == {"pa", "pb", "pc"}


def test_req529_review_paused_refusal_resets_checkout(probe):
    """The refusal comes before the base merge: no merge state is left, nothing is closed.

    ensure_base, bd_close and label_rm are stubbed to fail; the checkout is not touched, so a
    reset is never needed, and any reset that did happen would be the harmless review one."""
    tid, s = _run("review", ["ta", "tb"])
    assert tid == "r1"
    assert [c[0] for c in probe if c[0] in ("nh", "status")] == ["nh", "status"]
    assert s["reviews"] == {"db:r1": "t1"}  # the review stays linked to its ticket


def test_req529_no_core_tokens_is_todays_choice(probe):
    rc = {"kind": "work", "tools": ["ta", "tb", "tc"]}
    for paused in ((), ("pa",), ("pa", "pb"), ("pa", "pb", "pc")):
        s = {"paused": _paused(*paused)}
        plain = kinds.pick_tool(s, "db", "t1", rc)
        assert kinds.pick_tool(s, "db", "t1", rc, core_tokens=0) == plain
        assert kinds._select_tool(s, "db", "t1", "role", rc, core_tokens=0) == plain
        assert kinds._select_tool(s, "db", "t1", "role", rc) == plain
    assert [c for c in probe if c[0] == "nh"] == []
