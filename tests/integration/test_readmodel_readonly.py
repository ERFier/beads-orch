"""REQ-614, REQ-617, REQ-618, REQ-619: the read model is read-only, keeps untrusted text as data
and reads nothing more than a view needs (ADR-0132 "Invariants").

`test_req614_read_only` drives the `orch` commands as processes while the run lock is held; the
other tests call the `cli` views in-process on real temporary repositories with the fake `bd`.
"""

# ruff: noqa: F811  (the `env` fixture is imported, then requested by name)

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.beads.bd import label_add
from beads_orch.app import readmodel as builder
from beads_orch.app.cli import approve
from beads_orch.app.cli import status as cli_status
from beads_orch.app.loop import recovery
from beads_orch.core import approval as core_approval
from beads_orch.core.text import one_line
from beads_orch.platform.config import C, ConfigError
from beads_orch.services.readmodel import Need
from tests.integration.test_req_approval_head import DB, _change, _ticket, env  # noqa: F401

pytestmark = pytest.mark.component("dispatch")

WRITES = {"create", "update", "close", "reopen", "dep", "label", "comment", "remember", "forget"}
HOSTILE = "T\x1b[31m\x07red\x01\tx\r\nsecond line " + "y" * 1200
HOSTILE_NAME = "../x;rm -rf \x1b[2J\nsecond " + "z" * 1200
LONG_NAME = "n" * 99  # the longest valid change name is 100 characters


def _save(env):
    C.state_file.parent.mkdir(parents=True, exist_ok=True)
    C.state_file.write_text(json.dumps(env.s, indent=2), encoding="utf-8")


def _out(capsys, view, **kw):
    capsys.readouterr()
    rc = view(SimpleNamespace(**kw))
    return rc, capsys.readouterr().out


def _no_control(text):
    return all(ch == "\n" or ch.isprintable() for ch in text)


def test_req614_read_only(workspace, tmp_path):
    ws = workspace()
    ws.bd(DB, "create", "Waiting", "-t", "task", "-l", "role:impl-simple")
    sf = ws.sys / ".orchestra" / "state.json"
    sf.parent.mkdir(exist_ok=True)
    sf.write_text(json.dumps({"index": {}, "tickets": {}}), encoding="utf-8")
    before = sf.read_bytes()
    release = recovery._acquire_lock(ws.sys / ".orchestra" / "orch.lock")
    try:
        for args in (("status",), ("pending",), ("queue", "--all")):
            ws.orch(*args)  # check=True: exit 0
            assert sf.read_bytes() == before, args
    finally:
        release()


def test_req617_untrusted_text_is_cleaned_and_cut_in_all_three_views(env, capsys, monkeypatch):  # noqa: F811
    tid, tip = _ticket(env)
    beads.bd(DB, "update", tid, "--title", HOSTILE)
    label_add(DB, tid, "ready-to-merge")
    label_add(DB, tid, "needs-human")
    env.s.setdefault("approvals", {})[f"{DB}:{tid}"] = {
        "by": HOSTILE_NAME,
        "at": "2026-11-01T10:00:00Z\x1b[0m",
        "tip": tip,
    }
    C.qdir.mkdir(parents=True, exist_ok=True)
    (C.qdir / "q1.json").write_text(
        json.dumps(
            {
                "id": "q1",
                "db": DB,
                "blocks": tid,
                "answerer": "human",
                "question": HOSTILE,
                "created": "2026-11-01T10:00:00Z",
            }
        )
    )
    monkeypatch.setattr(C, "pipelines", {DB: {"max_changes": 2}}, raising=False)
    env.s["pipeline"] = {
        DB: {
            "in_flight": [
                {
                    "name": LONG_NAME,
                    "key": f"{DB}:openspec/changes/{LONG_NAME}",
                    "change_ticket": None,
                    "plan": "p",
                    "run": "0123456789ab",
                }
            ]
        }
    }
    _save(env)
    title = beads.issue(DB, tid)["title"]

    _, status = _out(capsys, cli_status.cmd_status)
    _, pending = _out(capsys, approve.cmd_pending)
    _, queue = _out(capsys, cli_status.cmd_queue, repo=None, all=True, json=False)

    for text in (status, pending, queue):
        assert "\x1b" not in text and _no_control(text)
    # status: first line only, 80 characters, as `one_line`
    assert f"   {tid}: {one_line(title, 80)}\n" in status
    assert one_line(title, 80) in status and "y" * 100 not in status
    assert f"{q_line(tid)}{one_line(HOSTILE, 80)}\n" in status
    assert f"approved by {one_line(HOSTILE_NAME, 64)} at " in status
    # pending: whole title through approval.clean (newlines kept, control characters masked)
    assert f"{tid} ({DB}): {core_approval.clean(title)}\n" in pending
    assert f"approved by {one_line(HOSTILE_NAME, 64)} at " in pending
    # queue --all never prints a title or question text
    assert "second line" not in queue and "y" * 100 not in queue
    # the change name of a slot unit without a record is a data line cut to 80 characters
    assert f"change {one_line(LONG_NAME, 80)}: not planned yet\n" in status


def q_line(tid):
    return f"     {tid}: q1 (human) "


def test_req617_a_hostile_change_name_is_dropped_and_creates_no_branch_or_path(
    env,
    capsys,
    monkeypatch,  # noqa: F811
):
    name = "../x;rm -rf"
    monkeypatch.setattr(C, "pipelines", {DB: {"max_changes": 2}}, raising=False)
    env.s["pipeline"] = {
        DB: {
            "in_flight": [
                {
                    "name": name,
                    "key": f"{DB}:openspec/changes/{name}",
                    "change_ticket": None,
                    "plan": "p",
                    "run": "0123456789ab",
                }
            ]
        }
    }
    _save(env)
    refs = subprocess.run(
        ["git", "-C", str(env.repo), "for-each-ref"], capture_output=True, text=True, check=True
    ).stdout
    before_tree = sorted(p.name for p in env.tmp.parent.glob("*"))

    _, out = _out(capsys, cli_status.cmd_status)

    # `slots.in_flight_of` drops an entry whose name is not a valid change name, so the model
    # never sees it: it is neither rendered nor an error, and nothing is created for it
    assert "rm -rf" not in out and "../x" not in out
    assert not builder.build(env.s, Need.NONE, repo=DB).repo(DB).changes
    assert (
        subprocess.run(
            ["git", "-C", str(env.repo), "for-each-ref"], capture_output=True, text=True, check=True
        ).stdout
        == refs
    )
    assert not (env.repo / "x;rm -rf").exists() and not (env.repo.parent / "x;rm -rf").exists()
    assert sorted(p.name for p in env.tmp.parent.glob("*")) == before_tree


@pytest.mark.parametrize(
    "exc", [OSError("io"), subprocess.SubprocessError("sub"), ConfigError("c")]
)
def test_req618_a_failing_tip_reader_gives_tip_none_and_never_crashes(env, monkeypatch, exc):  # noqa: F811
    C.repos[DB]["require_approval"] = "policy"
    tid, _ = _ticket(env)
    label_add(DB, tid, "ready-to-merge")

    def boom(*a, **k):
        raise exc

    monkeypatch.setattr(builder, "approval_tip", boom)

    model = builder.build(env.s, Need.CLOSED, repo=DB)

    view = next(t for t in model.repo(DB).tickets if t.id == tid).approval
    assert view.tip is None
    assert view.kind in ("undecided", "hold")


def test_req614_need_closed_reads_no_blockers_and_no_tool_choice(env, monkeypatch):  # noqa: F811
    blocked, _ = _ticket(env, branch="feature/a")
    blocker, _ = _ticket(env, branch="feature/b")
    beads.dep_add(DB, blocked, blocker, "blocks")
    calls: list[tuple] = []
    real = beads.bd
    monkeypatch.setattr(beads, "bd", lambda db, *a, **k: calls.append(a) or real(db, *a, **k))
    picked: list[str] = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.pick_tool", lambda *a, **k: picked.append(a[2])
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.pick_tool", lambda *a, **k: picked.append(a[2])
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.pick_tool", lambda *a, **k: picked.append(a[2])
    )

    builder.build(env.s, Need.CLOSED, repo=DB)
    assert not [c for c in calls if c[:1] == ("show",)] and picked == []
    assert not [c for c in calls if c[:1] and c[0] in WRITES]

    builder.build(env.s, Need.WAITING, repo=DB)
    assert [c for c in calls if c[:1] == ("show",)] and picked == []


def test_req614_build_runs_only_read_only_git_commands(env):  # noqa: F811
    tid, _ = _ticket(env)
    label_add(DB, tid, "ready-to-merge")
    _change(env)
    env.rec.calls.clear()

    builder.build(env.s, Need.CLOSED | Need.WAITING | Need.TOOLS)

    verbs = {args[0] for args, _ in env.rec.calls}
    assert verbs <= {
        "rev-parse",
        "merge-base",
        "cat-file",
        "diff",
        "log",
        "show-ref",
        "for-each-ref",
    }
