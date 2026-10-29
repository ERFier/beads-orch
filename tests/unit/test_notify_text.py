"""Every built-in notification is a typed event whose text names its subject (REQ-342, REQ-343)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from beads_orch import gitops, loop, schedule
from beads_orch import notify as notify_module
from beads_orch.config import C
from beads_orch.notify import Notification
from beads_orch.schedule import Active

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
    monkeypatch.setattr(gitops, "log", lambda *a: None)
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
    loop.notify_human_tasks({"notified": []}, {"app": [row]})


@pytest.mark.req("REQ-342")
@pytest.mark.parametrize(
    ("call", "event"),
    [
        (_needs_human, "needs-human"),
        (_merge_failure, "merge-blocked"),
        (_env_fault, "merge-blocked-env"),
        (_human_task, "human-task"),
    ],
    ids=["needs-human", "sent-back-ticket", "env-fault", "human-task"],
)
def test_req342_events_of_callers(sent, monkeypatch, call, event):
    monkeypatch.setattr(loop, "q_all", lambda: [])
    call()
    assert [(n.event, n.db, n.subject) for n in sent] == [(event, "app", "app:app-7")]
    assert "app-7 Fix login (app)" in sent[0].text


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
    for path in sorted(SRC.glob("*.py")):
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
