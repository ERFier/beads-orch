"""REQ-617: the cli views keep untrusted text as data (ADR-0132 "Invariants").

Split from `test_readmodel_readonly.py`: these tests call the `cli` views in-process, so their
home is `ops`; the helpers and constants stay in the original module.
"""

# ruff: noqa: F811  (the `env` fixture is imported, then requested by name)

from __future__ import annotations

import json
import subprocess

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.beads.bd import label_add
from beads_orch.app import readmodel as builder
from beads_orch.app.cli import approve
from beads_orch.app.cli import status as cli_status
from beads_orch.core import approval as core_approval
from beads_orch.core.text import one_line
from beads_orch.platform.config import C
from beads_orch.services.readmodel import Need
from tests.integration.test_readmodel_readonly import (
    HOSTILE,
    HOSTILE_NAME,
    LONG_NAME,
    _no_control,
    _out,
    _save,
)
from tests.integration.test_req_approval_head import DB, _ticket, env  # noqa: F401

pytestmark = pytest.mark.component("ops")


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
