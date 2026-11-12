"""work_prompt_parts / meta_prompt_parts: the sent prompt is the old concatenation (REQ-332)."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import specs as adapters_specs
from beads_orch.app import agents, specs
from beads_orch.app import gate as gates
from beads_orch.app.kinds import answer, plan, review, work
from beads_orch.app.kinds import common as kinds
from beads_orch.core.units import QuestionRecord
from beads_orch.platform import config
from beads_orch.platform.config import Config
from beads_orch.store import state as store_state
from tests.kinds_modules import MODULES as KINDS_MODULES

TOML = """
[workspace]
system_repo = "s"
prompts_dir = "p"
[repos.s]
path = "s"
level = "system"
base_branch = "main"
[repos.r]
path = "r"
base_branch = "develop"
[roles]
"""


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "role.md").write_text("Role $TICKET in $REPO")
    c = Config().load(tmp_path / "orch.toml")
    for mod in (agents, config, *KINDS_MODULES):
        monkeypatch.setattr(mod, "C", c, raising=False)
    monkeypatch.setattr(
        agents, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    monkeypatch.setattr(agents, "decisions_text", lambda db, ticket=None: "a decision")
    monkeypatch.setattr(agents, "memories_text", lambda db: "")
    monkeypatch.setattr(
        "beads_orch.app.specs.prompt_section", lambda ref, s, db, root=None: "## Spec input\nX\n"
    )
    return c


@pytest.mark.parametrize(
    ("kind", "ref", "kept"),
    [
        ("work", None, False),
        ("work", None, True),
        ("plan", None, False),
        ("plan", adapters_specs.Ref("r", "openspec/changes/x"), False),
        ("replan", None, True),
    ],
)
def test_req332_kind_prompt_unchanged(cfg, monkeypatch, tmp_path, kind, ref, kept):
    monkeypatch.setattr(
        kinds,
        "replanned_refs",
        lambda db, tid: [("refs/orch/replanned/r-1", "a" * 40)] if kept else [],
    )
    i = {"id": "r-1.2", "title": "T", "description": "D", "notes": "N"}
    st = {"findings": "F", "history": ["H"]}
    rc = {"prompt": "role.md"}
    snap = tmp_path / "snap"
    kw = {"TICKET": "r-1.2", "RESULT_PATH": "/x/.orch-result.json"}
    if kind == "work":
        got = kinds.work_prompt_parts(db := "r", i, st, rc, refs=(), snap=snap, **kw)
        old = (
            agents.render(rc, db, (), snap, **kw)
            + "\n\n"
            + agents.ticket_context(db, i, st)
            + kinds._earlier_attempt(db, "r-1.2")
        )
        assert [p.kind for p in got].count("earlier-attempt") == kept
    else:
        ref_kept = "refs/orch/replanned/r-1.2" if kind == "replan" else None
        got = plan.meta_prompt_parts(
            db := "r", i, st, rc, {}, kind, snap=snap, ref=ref, kept=ref_kept, **kw
        )
        old = agents.render(rc, db, snap=snap, **kw)
        if ref:
            old += "\n" + specs.prompt_section(ref, {}, db, snap)
        old += "\n\n" + agents.ticket_context(db, i, st, change_tickets=(kind == "replan"))
        if ref_kept:
            old += (
                "\n\n## Earlier attempt of this ticket\n"
                "The branch of this ticket is deleted when this replan finishes, so a "
                "sub-ticket's branch does not contain its commits. They are kept at "
                f"`{ref_kept}` (a git ref in the repo, not a branch). Never plan a sub-ticket "
                "as 'extend the existing ...' without saying so: write into its description "
                f"'the earlier attempt is at {ref_kept}; take what this ticket names from it' "
                "and name the files or commits to take."
            )
        assert [p.kind for p in got].count("spec") == bool(ref)
        assert [p.kind for p in got].count("earlier-attempt") == bool(ref_kept)
    assert "".join(p.text for p in got) == old
    assert isinstance(tmp_path, Path)


@pytest.mark.parametrize("source", ["field", "description"])
def test_req419_field_shown(cfg, source):
    quoted = "Quoted: `TEST: x` is only an example.\n"
    if source == "field":
        i = {
            "id": "r-1",
            "title": "T",
            "description": "D\n" + quoted,
            "metadata": {"test": "pytest tests/unit/test_a.py"},
        }
    else:
        i = {"id": "r-1", "title": "T", "description": "D\nTEST: pytest tests/unit/test_a.py\n"}
    text = agents.ticket_context("r", i, {})
    assert "\n\n## Gate command\nTEST: pytest tests/unit/test_a.py" in text
    assert i["description"] in text


def test_req419_no_gate_command(cfg):
    i = {"id": "r-1", "title": "T", "description": "D", "notes": "N"}
    assert "## Gate command" not in agents.ticket_context("r", i, {})


# ------------------------------------------------------------------ review and answer (ADR-0107)

BIG_LINES = "".join(f"note line {n} " + "x" * 40 + "\n" for n in range(2000))  # ~100 KB


def _review_kw(tmp_path):
    return {
        "rid": "r-1.r",
        "branch": "feature/r-1",
        "base": "develop",
        "path": tmp_path,
    }


def test_req525_review_parts_equal_todays_text(cfg, tmp_path):
    impl = {"id": "r-1", "title": "T", "description": "D", "notes": "N"}
    st = {"last_gate": {"command": "pytest", "commit": "abc1234def", "passed": True}}
    rc = {"prompt": "role.md"}
    for merge in ("", "## Merge resolution\n\nConflicted: a.py\n"):
        got = review.review_prompt_parts(
            rc, "r", (), "r-1", impl, st, merge_resolution=merge, **_review_kw(tmp_path)
        )
        old = (
            agents.render(
                rc,
                "r",
                (),
                None,
                TICKET="r-1",
                REVIEW="r-1.r",
                BRANCH="feature/r-1",
                BASE="develop",
                GATE_RESULT=gates.gate_result(st),
                RESULT_PATH=str(agents.result_path(tmp_path)),
            )
            + "\n\n"
            + agents.ticket_context("r", impl, {})
            + (f"\n\n{merge}" if merge else "")
        )
        assert "".join(p.text for p in got) == old
        assert (
            review.review_prompt(
                rc, "r", (), "r-1", impl, st, merge_resolution=merge, **_review_kw(tmp_path)
            )
            == old
        )
        assert [p.kind for p in got].count("merge-resolution") == bool(merge)


def test_req525_answer_parts_equal_todays_text(cfg, tmp_path):
    q = {"id": "q-1", "db": "r", "blocks": "r-1", "question": "Which?", "options": {"A": "a"}}
    blocked = {"id": "r-1", "title": "T", "description": "D", "notes": "N"}
    got = answer.answer_prompt_parts({"prompt": "role.md"}, "r", q, blocked, snap=tmp_path)
    old = (
        agents.render(
            {"prompt": "role.md"}, "r", snap=tmp_path, RESULT_PATH=str(agents.result_path(tmp_path))
        )
        + "\n\n## Question\n"
        + store_state.q_format(q)
        + "\n\n## Ticket it blocks (r)\n"
        + agents.ticket_context("r", blocked, {})
    )
    assert "".join(p.text for p in got) == old


class _Stop(Exception):
    pass


@pytest.fixture
def run(cfg, monkeypatch, tmp_path):
    """Drive one process function with its collaborators stubbed; returns the harness."""
    from contextlib import contextmanager

    h = type("H", (), {})()
    h.humans, h.statuses, h.prompts, h.calls = [], [], [], []
    h.tmp = tmp_path

    def run_agent(db, tool, prompt, *a, **kw):
        h.prompts.append(prompt)
        raise _Stop

    @contextmanager
    def lease(*a):
        yield (tmp_path, [])

    @contextmanager
    def snaplease(*a):
        yield tmp_path

    monkeypatch.setattr("beads_orch.app.kinds.common.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.review.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.answer.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.summary.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.common._select_tool", lambda *a, **k: "t1")
    monkeypatch.setattr("beads_orch.app.kinds.rank._select_tool", lambda *a, **k: "t1")
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.work.reference_lease", lease)
    monkeypatch.setattr("beads_orch.app.kinds.review.reference_lease", lease)
    monkeypatch.setattr("beads_orch.app.kinds.summary.reference_lease", lease)
    monkeypatch.setattr("beads_orch.app.kinds.plan.snapshot_lease", snaplease)
    monkeypatch.setattr("beads_orch.app.kinds.answer.snapshot_lease", snaplease)
    monkeypatch.setattr("beads_orch.app.kinds.rank.snapshot_lease", snaplease)
    monkeypatch.setattr("beads_orch.app.kinds.plan.all_dbs", lambda: ["r"])
    monkeypatch.setattr("beads_orch.app.kinds.answer.all_dbs", lambda: ["r"])
    monkeypatch.setattr("beads_orch.app.kinds.rank.all_dbs", lambda: ["r"])
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a: "develop")
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a: "develop")
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.needs_human", lambda db, tid, why: h.humans.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.needs_human", lambda db, tid, why: h.humans.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.needs_human", lambda db, tid, why: h.humans.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.needs_human", lambda db, tid, why: h.humans.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.needs_human", lambda db, tid, why: h.humans.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.needs_human", lambda db, tid, why: h.humans.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.needs_human",
        lambda db, tid, why: h.humans.append((tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.needs_human", lambda db, tid, why: h.humans.append((tid, why))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.set_status", lambda db, tid, status: h.statuses.append(status)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.set_status", lambda db, tid, status: h.statuses.append(status)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.set_status", lambda db, tid, status: h.statuses.append(status)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.set_status", lambda db, tid, status: h.statuses.append(status)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.set_status", lambda db, tid, status: h.statuses.append(status)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.ticket_worktree", lambda *a: (tmp_path, "feature/x")
    )
    monkeypatch.setattr("beads_orch.app.kinds.work.resolution_of", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.resolution_of", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.sync_with_base", lambda *a, **k: True)
    h.removed = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.remove_worktree",
        lambda db, tid, br: h.removed.append((tid, br)),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.remove_worktree", lambda db, tid, br: h.removed.append((tid, br))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.remove_worktree", lambda db, tid, br: h.removed.append((tid, br))
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.git", lambda *a, **k: h.calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.work.git", lambda *a, **k: h.calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.review.git", lambda *a, **k: h.calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.plan.git", lambda *a, **k: h.calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.summary.git", lambda *a, **k: h.calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.plan.keep_replanned", lambda *a: None)
    monkeypatch.setattr(plan, "_change_epic", lambda *a: "")
    monkeypatch.setattr(plan, "_issue_snapshot", lambda *a: set())
    monkeypatch.setattr("beads_orch.app.kinds.plan.all_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.adapters.specs.spec_ref", lambda i, db: None)
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.issue", lambda db, tid: {"id": tid, "title": "T", **h.ticket}
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.issue", lambda db, tid: {"id": tid, "title": "T", **h.ticket}
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.issue", lambda db, tid: {"id": tid, "title": "T", **h.ticket}
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.issue", lambda db, tid: {"id": tid, "title": "T", **h.ticket}
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.issue", lambda db, tid: {"id": tid, "title": "T", **h.ticket}
    )
    monkeypatch.setattr("beads_orch.app.shared.adopt", lambda *a: None)
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.worktree", lambda *a, **k: (tmp_path, "feature/x")
    )
    monkeypatch.setattr("beads_orch.app.kinds.work.ensure_base", lambda *a, **k: ("ok", []))
    monkeypatch.setattr("beads_orch.app.kinds.review.ensure_base", lambda *a, **k: ("ok", []))
    monkeypatch.setattr("beads_orch.app.kinds.review.foreign_commits", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.review_avoid_family", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.review_avoid_family", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.review_floor", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.review_floor", lambda *a: None)
    monkeypatch.setattr(review, "merge_resolution_section", lambda *a, **k: "")
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.question_repo",
        lambda: SimpleNamespace(
            of_ticket=lambda db, tid: QuestionRecord(db="r", id="q-1", blocks="r-9", question="?")
        ),
    )
    h.ticket = {}
    h.state = {"index": {}, "tickets": {}, "reviews": {}}

    def go(kind_name):
        i = {"id": "r-1", "title": "T", **h.ticket}
        rc = {"prompt": "role.md"}
        s = h.state
        if kind_name in ("work", "answer"):
            fn = {"work": work.process_work, "answer": answer.process_answer}[kind_name]
            return fn("r", i, "dev", rc, s)
        if kind_name == "review":
            s["reviews"]["r:r-1.r"] = "r-1"
            monkeypatch.setattr("beads_orch.app.kinds.rank.key", lambda db, tid: f"{db}:{tid}")
            return review.process_review("r", {**i, "id": "r-1.r"}, "reviewer", rc, s)
        return plan._process_meta("r", i, "planner", rc, s, kind_name)

    h.go = go
    return h


def test_req528_core_over_the_budget(run):
    run.ticket = {"description": "d" * 80_000}
    run.go("work")  # run_agent would raise _Stop
    assert run.prompts == []
    [(tid, why)] = run.humans
    assert tid == "r-1"
    assert "ticket context" in why
    assert "KiB over the budget 50 KiB of tool t1" in why
    assert "split or compact the ticket" in why
    assert why.startswith("ticket context 78.")
    assert run.state["tickets"]["r:r-1"]["attempts"] == 0
    assert run.statuses == ["open"]


@pytest.mark.parametrize("kind_name", ["work", "replan"])
def test_req528_refusal_releases_the_worktree(run, kind_name):
    run.ticket = {"description": "d" * 80_000}
    run.state["tickets"]["r:r-1"] = {"branch": "feature/x"}
    run.go(kind_name)
    assert run.removed == [("r-1", "feature/x")]
    assert run.state["tickets"]["r:r-1"]["branch"] is None
    assert run.statuses == ["open"]


def test_req528_review_refusal_resets_the_checkout(run):
    run.ticket = {"description": "d" * 80_000}
    run.go("review")
    assert [c[:2] for c in run.calls] == [("reset", "--hard"), ("clean", "-fd")]
    assert run.prompts == []


def test_req528_not_an_environment_failure(run):
    run.ticket = {"description": "d" * 80_000}
    run.state["paused"] = {}
    run.go("work")
    assert "environment/tool failure" not in run.humans[0][1]
    assert run.state["paused"] == {}


@pytest.mark.parametrize("kind_name", ["work", "plan", "replan", "review", "answer"])
def test_req525_oversized_notes_are_cut_in_the_sent_prompt(run, kind_name):
    run.ticket = {"description": "D", "notes": BIG_LINES}
    with pytest.raises(_Stop):
        run.go(kind_name)
    [sent] = run.prompts
    assert "[cut by orch: ticket-notes" in sent
    # the marker names the ticket whose notes were cut: the implementation ticket for a
    # review (the review is r-1.r) and the blocked ticket for an answer (the answer is r-1)
    cut_ticket = {"answer": "r-9"}.get(kind_name, "r-1")
    assert re.search(rf"full text: bd show {re.escape(cut_ticket)}(?![\w.-])", sent)
    assert len(sent.encode()) < 52_000
    assert run.humans == []
