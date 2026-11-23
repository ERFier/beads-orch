"""REQ-614, REQ-617, REQ-618, REQ-619: the read model is read-only, keeps untrusted text as data
and reads nothing more than a view needs (ADR-0132 "Invariants").

`test_req614_read_only` drives the `orch` commands as processes while the run lock is held; the
other tests call the read model builder in-process on real temporary repositories with the
fake `bd`; the `cli` view tests are in `test_readmodel_readonly_views.py`.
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
from beads_orch.app.loop import recovery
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
