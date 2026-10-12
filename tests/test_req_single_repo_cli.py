"""REQ-57 (a) and REQ-59 (a)-(e): plan and question routing in single-repo mode."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC = str(Path(__file__).resolve().parents[1] / "src")


def _creates(log):
    if not log.exists():
        return []
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x]
    return [r for r in rows if r["argv"] and r["argv"][0] == "create"]


def _orch(ws, log, *args):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        env=os.environ | {"FAKE_BD_LOG": str(log)},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _agent_ask(ws, log, *args, db="app"):
    env = os.environ | {
        "PYTHONPATH": SRC,
        "ORCH_DB": db,
        "ORCH_AGENT_CONFIG": str(ws.sys / "orch.toml"),
        "FAKE_BD_LOG": str(log),
    }
    return subprocess.run(
        [sys.executable, "-m", "beads_orch.agentcli", "ask", *args],
        cwd=ws.sys,
        env=env,
        input=json.dumps({"question": "q"}).encode(),
        capture_output=True,
    )


def _question_files(ws, prefix="app"):
    return list((ws.sys / ".orchestra" / "questions").glob(f"{prefix}__*.json"))


def _labels(ws, repo="app"):
    return [x["labels"] for x in ws.issues(repo).values()]


def _assert_one_opus_question(ws, log):
    creates = _creates(log)
    assert len(creates) == 1
    assert all(r["beads_dir"].endswith("app/.beads") for r in creates)
    questions = [x for x in ws.issues("app").values() if "question" in x["labels"]]
    assert len(questions) == 1
    assert "role:answer-opus" in questions[0]["labels"]
    for labels in _labels(ws):
        assert "role:answer-system" not in labels
    files = _question_files(ws)
    assert len(files) == 1
    assert json.loads(files[0].read_text(encoding="utf-8"))["mirror"] is None


@pytest.mark.e2e
def test_req57_a_single_repo_plan_is_role_plan(workspace, tmp_path):
    ws = workspace(single=True)
    log = tmp_path / "bd.log"
    r = _orch(ws, log, "plan", "X")
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(_creates(log)) == 1
    labels = _labels(ws)
    assert len(labels) == 1
    assert "role:plan" in labels[0]
    assert "role:system-plan" not in labels[0]


@pytest.mark.e2e
def test_req59_a_orch_ask_system(workspace, tmp_path):
    ws = workspace(single=True)
    tid = ws.bd("app", "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    r = _orch(
        ws, log, "ask", "--blocks", tid, "--question", "Q?", "--answerer", "system", "--db", "app"
    )
    assert r.returncode == 0, r.stdout + r.stderr
    _assert_one_opus_question(ws, log)


@pytest.mark.e2e
def test_req59_b_orch_agent_ask_system(workspace, tmp_path):
    ws = workspace(single=True)
    tid = ws.bd("app", "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    r = _agent_ask(ws, log, "--blocks", tid, "--answerer", "system")
    assert r.returncode == 0, r.stdout + r.stderr
    _assert_one_opus_question(ws, log)


@pytest.mark.e2e
def test_req59_c_human_answerer(workspace, tmp_path):
    ws = workspace(single=True)
    tid = ws.bd("app", "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    r = _orch(
        ws, log, "ask", "--blocks", tid, "--question", "Q?", "--answerer", "human", "--db", "app"
    )
    assert r.returncode == 0, r.stdout + r.stderr
    questions = [x for x in ws.issues("app").values() if "question" in x["labels"]]
    assert len(questions) == 1
    assert "answer:human" in questions[0]["labels"]
    for labels in _labels(ws):
        assert not any(x.startswith("role:answer-") for x in labels)


@pytest.mark.e2e
def test_req59_d_unknown_db_rejected(workspace, tmp_path):
    ws = workspace(single=True)
    tid = ws.bd("app", "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    r = _orch(
        ws, log, "ask", "--blocks", tid, "--question", "Q?", "--answerer", "system", "--db", "other"
    )
    assert r.returncode != 0
    assert _creates(log) == []
    assert _question_files(ws, "other") == []


@pytest.mark.e2e
def test_req59_e_multi_repo_system_answerer_keeps_mirror(workspace, tmp_path):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    r = _orch(
        ws,
        log,
        "ask",
        "--blocks",
        tid,
        "--question",
        "Q?",
        "--answerer",
        "system",
        "--db",
        "csaf-toolkit",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    mirrors = [
        x
        for x in ws.issues("sys").values()
        if "Question from csaf-toolkit" in x["title"] and "role:answer-system" in x["labels"]
    ]
    assert len(mirrors) == 1
    files = _question_files(ws, "csaf-toolkit")
    assert len(files) == 1
    assert json.loads(files[0].read_text(encoding="utf-8"))["mirror"]
