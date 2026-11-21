"""Every built-in notification is a typed event whose text names its subject (REQ-342, REQ-343)."""

from __future__ import annotations

import ast
from argparse import Namespace
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import notify as notify_module
from beads_orch.adapters.notify import Notification
from beads_orch.app import candidates as app_candidates
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.app.cli import approve
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import rank
from beads_orch.app.loop import housekeeping, merges
from beads_orch.app.pipeline import propose, release
from beads_orch.app.pipeline import propose as app_pipeline_propose
from beads_orch.app.pipeline import run as pipeline
from beads_orch.core import candidates as core_candidates
from beads_orch.core.units import PipelineRunRecord
from beads_orch.platform import schedule
from beads_orch.platform.config import C
from beads_orch.platform.schedule import Active
from beads_orch.store.questions import question_from

from .ranking_view import record


def _question_repo(rows):
    """A question repository over stored dicts, filtered like `FileQuestions.questions`."""
    recs = [question_from(r) for r in rows]

    def questions(db=None, blocks=None):
        return iter(
            [
                r
                for r in recs
                if (db is None or r.db == db) and (blocks is None or r.blocks == blocks)
            ]
        )

    return SimpleNamespace(questions=questions)


SRC = Path(__file__).resolve().parents[2] / "src" / "beads_orch"
CUT = " [cut by orch]"


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[Notification]:
    out: list[Notification] = []
    monkeypatch.setattr(C, "notify", {}, raising=False)
    monkeypatch.setattr(schedule, "_CURRENT", Active())
    monkeypatch.setattr(notify_module, "log", lambda *a: None)
    monkeypatch.setattr(notify_module, "_last_sent", {})
    monkeypatch.setattr(notify_module, "_send", lambda n, names: out.append(n) or True)
    monkeypatch.setattr(gitops, "label_add", lambda *a: None)
    monkeypatch.setattr(gitops, "label_rm", lambda *a: None)
    monkeypatch.setattr(gitops, "set_status", lambda *a: None)
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: None)
    monkeypatch.setattr(gitops, "send_back", lambda *a, **k: True)
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid, "title": "Fix login"})
    return out


def _needs_human():
    gitops.needs_human("app", "app-7", "stuck")


def _merge_failure():
    gitops.reopen_after_merge_failure("app", {"id": "app-7", "title": "Fix login"}, {}, "boom")


def _env_fault():
    gitops.hold_after_env_fault("app", "app-7", "dirty checkout", "checkout")


def _human_task():
    row = {"id": "app-7", "title": "Fix login", "labels": ["human-task"]}
    housekeeping.notify_human_tasks({"notified": []}, {"app": [row]})


def _question():
    return {"id": "q1", "db": "app", "blocks": "app-7", "question": "Which?", "answerer": "human"}


def _cmd_notify():
    approve.cmd_notify(Namespace())


def _ready_without_summary():
    gitops.notify_ready("app", {"id": "app-7", "title": "Fix login"}, {"tickets": {}, "index": {}})


def _approval_void(monkeypatch):
    monkeypatch.setattr("beads_orch.app.loop.order.held_change", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.held_change", lambda *a: None)
    monkeypatch.setattr(merges, "_merge_blocked", lambda *a: False)
    monkeypatch.setattr("beads_orch.app.loop.merges.ticket_base", lambda *a: "develop")
    monkeypatch.setattr("beads_orch.app.loop.order.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.loop.run.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.do_merge", lambda *a, **k: (False, "moved", "approval-moved")
    )
    monkeypatch.setattr("beads_orch.app.loop.merges.route_merge_failure", lambda *a: "waiting")
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda *a: None)
    x = {"id": "app-7", "title": "Fix login"}
    s = {"approvals": {"app:app-7": {"tip": "abc"}}}
    merges._merge_approved(s, "app", x, s["approvals"]["app:app-7"], set())


def _provider_paused(monkeypatch):
    monkeypatch.setattr("beads_orch.app.kinds.common.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.common.emit", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.emit", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.emit", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", lambda *a: None)
    meta = {"provider": "claude", "kind": "quota", "detail": "limit"}
    kinds.handle_unavailable("app", "app-7", 1, {"paused": {}}, meta)


def _close_check(monkeypatch):
    monkeypatch.setattr(pipeline.agents, "ran_during", lambda t: True)
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda *a: None)
    pipeline._close_needs_confirm("app", PipelineRunRecord(db="app"), "app-7", datetime.now(UTC))


def _release_started(monkeypatch):
    @contextmanager
    def worktree(*a, **k):
        yield Path(".")

    class Stop(Exception):
        pass

    def stop(*a, **k):
        raise Stop

    monkeypatch.setattr(gates, "test_cmd", lambda *a, **k: "true")
    monkeypatch.setattr("beads_orch.app.pipeline.release.release_worktree", worktree)
    monkeypatch.setattr(gates, "release_gate", stop)
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.vcs", lambda db: SimpleNamespace(head=lambda at: "c")
    )
    ctx = SimpleNamespace(record=PipelineRunRecord(db="app", commit="c", change="add-x"), db="app")
    with pytest.raises(Stop):
        release._release_commit(ctx, {"version": "1.2.3", "branch": "release/1.2.3"}, ".", "f")


@pytest.mark.req("REQ-342")
@pytest.mark.parametrize(
    ("call", "event", "db", "subject", "named"),
    [
        (lambda m: _needs_human(), "needs-human", "app", "app:app-7", True),
        (lambda m: _merge_failure(), "merge-blocked", "app", "app:app-7", True),
        (lambda m: _env_fault(), "merge-blocked-env", "app", "app:app-7", True),
        (lambda m: _human_task(), "human-task", "app", "app:app-7", True),
        (lambda m: _cmd_notify(), "question", None, None, False),
        (lambda m: _ready_without_summary(), "ready-to-merge", "app", "app:app-7", True),
        (_approval_void, "approval-void", "app", "app:app-7", True),
        (_provider_paused, "provider-paused", "app", "claude", False),
        (_close_check, "pipeline-close-check", "app", "app", False),
        (_release_started, "release-started", "app", "app", False),
    ],
    ids=[
        "needs-human",
        "sent-back-ticket",
        "env-fault",
        "human-task",
        "cmd-notify",
        "ready-to-merge",
        "approval-void",
        "provider-paused",
        "pipeline-close-check",
        "release-started",
    ],
)
def test_req342_events_of_callers(sent, monkeypatch, call, event, db, subject, named):
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.question_repo",
        lambda: SimpleNamespace(questions=lambda *a: iter(())),
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.parser.question_repo", lambda: _question_repo([_question()])
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.questions.question_repo", lambda: _question_repo([_question()])
    )
    monkeypatch.setattr("beads_orch.app.cli.approve.q_display", lambda q: "Which?")
    monkeypatch.setattr("beads_orch.app.cli.questions.q_display", lambda q: "Which?")
    call(monkeypatch)
    assert [(n.event, n.db, n.subject) for n in sent] == [(event, db, subject)]
    if named:
        assert "app-7 Fix login (app)" in sent[0].text


@pytest.mark.req("REQ-342")
def test_req342_release_started_names_the_change(sent, monkeypatch):
    _release_started(monkeypatch)
    assert "change add-x, release 1.2.3" in sent[0].text


@pytest.mark.req("REQ-343")
def test_req343_orch_notify_keeps_the_fixed_title_and_counts(sent, monkeypatch):
    monkeypatch.setattr(
        "beads_orch.app.cli.parser.question_repo", lambda: _question_repo([_question()])
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.questions.question_repo", lambda: _question_repo([_question()])
    )
    monkeypatch.setattr("beads_orch.app.cli.approve.q_display", lambda q: "Which?")
    monkeypatch.setattr("beads_orch.app.cli.questions.q_display", lambda q: "Which?")
    _cmd_notify()
    (n,) = sent
    assert n.title == "New question for you" and n.text.startswith("1 open question(s)")


@pytest.mark.req("REQ-343")
@pytest.mark.parametrize(
    ("title", "why", "check"),
    [
        ("Fix login", "stuck", lambda n: "app-7 Fix login (app)" in n.text),
        (
            "bad\x1b[31m" + "x" * 500 + "\nsecond line",
            "stuck",
            lambda n: n.text == "app-7 bad?[31m" + "x" * 72 + " (app): stuck",
        ),
        (
            "Fix login",
            "w" * 5000,
            lambda n: len(n.text) == notify_module.TEXT_LIMIT and n.text.endswith(CUT),
        ),
    ],
    ids=["names-the-title", "hostile-title", "long-why"],
)
def test_req343_text(sent, title, why, check):
    gitops.needs_human("app", "app-7", why, title)
    (n,) = sent
    assert n.title == "Ticket needs you" and check(n)


@pytest.mark.req("REQ-343")
def test_req343_needs_human_leaves_out_title_when_read_fails(sent, monkeypatch):
    def boom(db, tid):
        raise RuntimeError("bd down")

    monkeypatch.setattr(gitops, "issue", boom)
    gitops.needs_human("app", "app-7", "stuck")
    assert sent[0].text == "app-7 (app): stuck"


@pytest.mark.req("REQ-342")
def test_req342_no_untyped_callers():
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        if path.name == "notify.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module == "notify":
                if any(a.name == "notify" for a in node.names):
                    offenders.append(path.name)
            elif isinstance(node, ast.Call):
                f = node.func
                if (isinstance(f, ast.Name) and f.id == "notify") or (
                    isinstance(f, ast.Attribute)
                    and f.attr == "notify"
                    and isinstance(f.value, ast.Name)
                    and f.value.id in {"notify", "notify_module"}
                ):
                    offenders.append(path.name)
    assert offenders == []


def _ctx(entry=None):
    s = {"candidates": {"batches": [{"name": "login", "candidates": ["app-3"]}]}}
    return SimpleNamespace(s=s, db="app", entry=entry or {})


@pytest.mark.req("REQ-352")
def test_req352_batch_chosen(sent, monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda *a: None)
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.next_batch", lambda s, db, run, live: ("login", [])
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.next_batch", lambda s, db, run, live: ("login", [])
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.issue", lambda db, tid: {"id": tid, "title": "Add login"}
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.issue", lambda db, tid: {"id": tid, "title": "Add login"}
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.issue", lambda db, tid: {"id": tid, "title": "Add login"}
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.issue", lambda db, tid: {"id": tid, "title": "Add login"}
    )
    ranking = record({"batches": [{"name": "login", "candidates": ["app-3"]}]})
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.ranking_repo",
        lambda s: SimpleNamespace(ranking=lambda: ranking),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.ranking_repo",
        lambda s: SimpleNamespace(ranking=lambda: ranking),
    )
    ctx = SimpleNamespace(s={}, db="app", record=PipelineRunRecord(db="app"), kind=pipeline.CHANGE)
    assert propose._chosen_batch(ctx) == ("login", None)
    (n,) = sent
    assert (n.event, n.db, n.subject) == ("batch-chosen", "app", "app")
    assert "login" in n.text and "app-3 Add login" in n.text


@pytest.mark.req("REQ-352")
def test_req352_ranking_sent_once(sent, monkeypatch):
    ranking = SimpleNamespace(batches=[{"name": "login"}, {"name": "docs"}], housekeeping=[])
    monkeypatch.setattr("beads_orch.app.kinds.common._select_tool", lambda *a: "claude")
    monkeypatch.setattr("beads_orch.app.kinds.rank._select_tool", lambda *a: "claude")
    monkeypatch.setattr("beads_orch.app.kinds.common.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.set_status", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", lambda *a: True)
    monkeypatch.setattr("beads_orch.app.kinds.work.bd_close", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.bd_close", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.bd_close", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.bd_close", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.snapshot_lease", lambda dbs: _lease())
    monkeypatch.setattr("beads_orch.app.kinds.answer.snapshot_lease", lambda dbs: _lease())
    monkeypatch.setattr("beads_orch.app.kinds.rank.snapshot_lease", lambda dbs: _lease())
    monkeypatch.setattr("beads_orch.app.kinds.plan.all_dbs", lambda: ["app"])
    monkeypatch.setattr("beads_orch.app.kinds.answer.all_dbs", lambda: ["app"])
    monkeypatch.setattr("beads_orch.app.kinds.rank.all_dbs", lambda: ["app"])
    monkeypatch.setattr("beads_orch.app.kinds.common.render", lambda *a, **k: "prompt")
    monkeypatch.setattr("beads_orch.app.kinds.rank.render", lambda *a, **k: "prompt")
    monkeypatch.setattr("beads_orch.app.kinds.summary.render", lambda *a, **k: "prompt")
    monkeypatch.setattr("beads_orch.app.kinds.common.result_path", lambda snap: Path("/nowhere/r"))
    monkeypatch.setattr("beads_orch.app.kinds.work.result_path", lambda snap: Path("/nowhere/r"))
    monkeypatch.setattr("beads_orch.app.kinds.review.result_path", lambda snap: Path("/nowhere/r"))
    monkeypatch.setattr("beads_orch.app.kinds.plan.result_path", lambda snap: Path("/nowhere/r"))
    monkeypatch.setattr("beads_orch.app.kinds.answer.result_path", lambda snap: Path("/nowhere/r"))
    monkeypatch.setattr("beads_orch.app.kinds.rank.result_path", lambda snap: Path("/nowhere/r"))
    monkeypatch.setattr("beads_orch.app.kinds.summary.result_path", lambda snap: Path("/nowhere/r"))
    monkeypatch.setattr(kinds, "note_run", lambda rec, meta: rec)
    monkeypatch.setattr("beads_orch.app.kinds.common.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.review.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.plan.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.answer.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.rank.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok"}),
    )
    monkeypatch.setattr(app_candidates, "open_ticket", lambda s: None)
    monkeypatch.setattr(app_candidates, "gather_rows", lambda: [])
    monkeypatch.setattr(
        app_candidates,
        "build_final_input",
        lambda *a, **k: SimpleNamespace(spent=[], doc={"candidates": [{}]}, details=[], rest=[]),
    )
    monkeypatch.setattr(app_candidates, "build_bug_input", lambda *a, **k: SimpleNamespace(doc={}))
    monkeypatch.setattr(app_candidates, "drop_pins", lambda s, spent: [])
    monkeypatch.setattr(core_candidates, "input_text", lambda inp: "")
    monkeypatch.setattr(app_candidates, "write_details", lambda *a: [])
    monkeypatch.setattr(app_candidates, "clear_details", lambda *a: None)
    monkeypatch.setattr(app_candidates, "validate_final", lambda res, inp, **_kw: ("part", []))
    monkeypatch.setattr(app_candidates, "combine", lambda bug, final, short=None: (ranking, []))
    monkeypatch.setattr(core_candidates, "bug_origins", lambda inp: {})
    monkeypatch.setattr(app_candidates, "store", lambda *a: [])
    monkeypatch.setattr(C, "candidates", {"autonomy": 1}, raising=False)
    rank.process_rank("app", {"id": "app-9"}, "rank", {}, {"candidates": {}})
    (n,) = sent
    assert (n.event, n.db, n.subject) == ("ranking", "app", "app:app-9")
    assert "app-9" in n.text and "2 batches" in n.text and "login" in n.text


@contextmanager
def _lease():
    yield Path("/nowhere/snap")


@pytest.mark.req("REQ-352")
def test_req352_restarted_sent_once(sent, monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda *a: None)
    ctx = SimpleNamespace(
        stopping=lambda: False,
        record=PipelineRunRecord(db="app", since="2026-10-19T12:00:00+00:00"),
        db="app",
        started_at=datetime(2026, 10, 19, 13, 0, tzinfo=UTC),
    )
    assert propose._restart_self(ctx).message == "already running the new process"
    (n,) = sent
    assert n.event == "restarted" and app_pipeline_propose.__version__ in n.text


@pytest.mark.req("REQ-352")
def test_req352_provider_resumed_sent_once(sent, monkeypatch):
    until = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.emit", lambda *a, **k: None)
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.pause_entries",
        lambda s, now, covered=(): {"claude": {"expired": False, "until": until, "cls": "quota"}},
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.pause_entries",
        lambda s, now, covered=(): {"claude": {"expired": False, "until": until, "cls": "quota"}},
    )
    housekeeping._expire_pauses({"paused": {"claude": {}}}, datetime(2026, 2, 1, tzinfo=UTC))
    (n,) = sent
    assert (n.event, n.db, n.subject) == ("provider-resumed", None, "claude")
    assert "claude" in n.text


@pytest.mark.req("REQ-352")
def test_req352_gate_flaky_sent_once(sent, monkeypatch):
    monkeypatch.setattr(gates, "flaky_note", lambda *a, **k: None)
    gates.record_flaky("app", {"id": "app-7", "title": "Fix login"}, "pytest", "t", ["a", "b"])
    (n,) = sent
    assert (n.event, n.db, n.subject) == ("gate-flaky", "app", "app:app-7")
    assert "app-7 Fix login (app)" in n.text and "2 test" in n.text


def test_env_fault_hold_emits_needs_human_with_label(sent, monkeypatch):
    events, labels = [], []
    monkeypatch.setattr(gitops, "emit", lambda name, **kw: events.append((name, kw)))
    monkeypatch.setattr(gitops, "label_add", lambda db, tid, lab: labels.append(lab))
    _env_fault()
    assert [e[0] for e in events] == ["needs_human"] and events[0][1]["tid"] == "app-7"
    assert labels == ["ready-to-merge", "needs-human"] and len(sent) == 1
