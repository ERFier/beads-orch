"""REQ-24 case (d): a replayed `orch-agent ask` files its question once (stdin and argument forms)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import beads_orch

pytestmark = pytest.mark.component("runner")

SRC = str(Path(beads_orch.__file__).parent.parent)
DB = "csaf-toolkit"
OBJ = {"question": "q", "context": "c", "option": ["A=x", "B=y"], "suggest": "A"}
ARGS = [
    "--question",
    "q",
    "--context",
    "c",
    "--option",
    "A=x",
    "--option",
    "B=y",
    "--suggest",
    "A",
]


def ask(ws, log, blocks, *extra, data=b""):
    env = os.environ | {
        "PYTHONPATH": SRC,
        "ORCH_AGENT_CONFIG": str(ws.sys / "orch.toml"),
        "ORCH_DB": DB,
        "FAKE_BD_LOG": str(log),
    }
    return subprocess.run(
        [sys.executable, "-m", "beads_orch.app.cli.agent", "ask", "--blocks", blocks]
        + ["--answerer", "opus", *extra],
        cwd=ws.root,
        env=env,
        input=data,
        capture_output=True,
    )


def stdin_form(ws, log, blocks):
    return ask(ws, log, blocks, data=json.dumps(OBJ).encode("utf-8"))


def arg_form(ws, log, blocks):
    return ask(ws, log, blocks, *ARGS)


def question_creates(log):
    if not log.exists():
        return []
    argv = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    return [c for c in argv if c[0] == "create" and any(a.startswith("Question:") for a in c)]


def store(ws):
    d = ws.sys / ".orchestra" / "questions"
    return {p.name: p.read_bytes() for p in d.glob("*.json")} if d.exists() else {}


def question_issues(ws):
    return [x for x in ws.issues(DB).values() if "question" in x["labels"]]


def check_once(ws, log):
    assert len(question_creates(log)) == 1
    assert len(store(ws)) == 1
    assert len(question_issues(ws)) == 1


def test_req24_d_ask_replay_stdin_twice(workspace, tmp_path):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    first = stdin_form(ws, log, tid)
    assert first.returncode == 0, first.stderr
    before = store(ws)
    second = stdin_form(ws, log, tid)
    assert second.returncode == 0, second.stderr
    check_once(ws, log)
    assert store(ws) == before
    assert first.stdout == second.stdout


@pytest.mark.parametrize("order", ["stdin-first", "args-first"])
def test_req24_d_ask_replay_mixed_forms(workspace, tmp_path, order):
    ws = workspace()
    tid = ws.bd(DB, "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    forms = [stdin_form, arg_form] if order == "stdin-first" else [arg_form, stdin_form]
    first = forms[0](ws, log, tid)
    assert first.returncode == 0, first.stderr
    before = store(ws)
    second = forms[1](ws, log, tid)
    assert second.returncode == 0, second.stderr
    check_once(ws, log)
    assert store(ws) == before
    assert first.stdout == second.stdout
