"""REQ-14 and REQ-17: `orch-agent` outside a run, and the result command."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from beads_orch.app.cli import agent as agentcli

pytestmark = pytest.mark.component("runner")

SRC = str(Path(__file__).resolve().parents[2] / "src")
UNIT_SEP = "\x1f"


def run_agent(cwd, *args, data=b"", config=None, log=None):
    env = os.environ | {"PYTHONPATH": SRC, "ORCH_DB": "csaf-toolkit"}
    env.pop("ORCH_AGENT_CONFIG", None)
    if config is not None:
        env["ORCH_AGENT_CONFIG"] = str(config)
    if log is not None:
        env["FAKE_BD_LOG"] = str(log)
    return subprocess.run(
        [sys.executable, "-m", "beads_orch.app.cli.agent", *args],
        cwd=cwd,
        env=env,
        input=data,
        capture_output=True,
    )


def findings(ws):
    return [x for x in ws.issues("csaf-toolkit").values() if "backlog" in x["labels"]]


@pytest.mark.parametrize("config", [None, ""])
@pytest.mark.parametrize(
    "args",
    [
        ("ask", "--blocks", "X", "--question", "q"),
        ("result", "--status", "done"),
    ],
)
def test_req14_a_unset_variable_changes_nothing(workspace, tmp_path, config, args):
    ws = workspace()
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    log = tmp_path / "bd.log"
    r = run_agent(cwd, *args, config=config, log=log)
    err = r.stderr.decode()
    assert r.returncode != 0
    assert err.strip() == agentcli.OUTSIDE_RUN
    assert "orch ask" in err and "orch backlog" in err
    assert not log.exists() or log.read_text() == ""
    assert list(cwd.iterdir()) == []
    assert all(ws.issues(repo) == {} for repo in ("sys", "csaf-toolkit", "csaf-pipeline"))


def test_req14_b_unknown_subcommand(workspace, tmp_path):
    ws = workspace()
    log = tmp_path / "bd.log"
    r = run_agent(tmp_path, "frobnicate", config=ws.sys / "orch.toml", log=log)
    err = r.stderr.decode()
    assert r.returncode != 0
    assert all(name in err for name in ("ask", "backlog", "ids", "result"))
    assert not log.exists() or log.read_text() == ""
    assert not (tmp_path / ".orch-result.json").exists()
    assert ws.issues("csaf-toolkit") == {}


def test_req14_c_backlog_literal_title(workspace, tmp_path):
    ws = workspace()
    config = ws.sys / "orch.toml"
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    title = "-x; rm -rf ~"
    args = ("backlog", "--from", tid, f"--title={title}", "--details", "d")
    first = run_agent(tmp_path, *args, config=config)
    assert first.returncode == 0, first.stderr
    assert [f["title"] for f in findings(ws)] == [title]
    second = run_agent(tmp_path, *args, config=config)
    assert second.returncode == 0, second.stderr
    assert [f["title"] for f in findings(ws)] == [title]
    assert Path.home().exists()


def test_req14_d_from_subdirectory(workspace, tmp_path):
    ws = workspace()
    config = ws.sys / "orch.toml"
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    sub = ws.root / "csaf-toolkit" / "src" / "pkg"
    sub.mkdir(parents=True)
    r = run_agent(sub, "backlog", "--from", tid, "--title", "From subdir", config=config)
    assert r.returncode == 0, r.stderr
    assert [f["title"] for f in findings(ws)] == ["From subdir"]
    r = run_agent(sub, "ask", "--blocks", tid, "--question", "Q?", config=config)
    assert r.returncode == 0, r.stderr
    assert any("question" in x["labels"] for x in ws.issues("csaf-toolkit").values())
    assert ws.issues("sys") == {}


def repo_dir(ws):
    return ws.root / "csaf-toolkit"


def test_req17_a_stdin_passthrough(tmp_path):
    obj = {"status": "done", "summary": "s", "role_x": [1]}
    r = run_agent(tmp_path, "result", data=json.dumps(obj).encode(), config="unused")
    assert r.returncode == 0, r.stderr
    assert json.loads((tmp_path / ".orch-result.json").read_bytes()) == obj


def test_req17_b_replay_is_idempotent(tmp_path):
    data = json.dumps({"status": "done", "summary": "é"}, ensure_ascii=False).encode()
    target = tmp_path / ".orch-result.json"
    run_agent(tmp_path, "result", data=data, config="unused")
    once = target.read_bytes()
    r = run_agent(tmp_path, "result", data=data, config="unused")
    assert r.returncode == 0
    assert target.read_bytes() == once
    assert sorted(p.name for p in tmp_path.iterdir()) == [".orch-result.json"]


@pytest.mark.parametrize("existing", [None, b'{"status":"old"}'])
def test_req17_c_parse_error_keeps_file(tmp_path, existing):
    target = tmp_path / ".orch-result.json"
    if existing is not None:
        target.write_bytes(existing)
    data = f'{{"status":"done","summary":"a{UNIT_SEP}b"}}'.encode()
    r = run_agent(tmp_path, "result", data=data, config="unused")
    err = r.stderr.decode()
    assert r.returncode != 0
    assert "Invalid control character" in err
    assert "line 1" in err and "column" in err
    assert "summary" in err  # excerpt around the position
    if existing is None:
        assert not target.exists()
    else:
        assert target.read_bytes() == existing
    assert sorted(p.name for p in tmp_path.iterdir()) == ([target.name] if existing else [])


def test_req17_c_excerpt_is_bounded(tmp_path):
    data = b'{"status":"done","summary":"' + b"x" * 500 + b"\x1f" + b"y" * 500 + b'"}'
    r = run_agent(tmp_path, "result", data=data, config="unused")
    assert r.returncode != 0
    assert len(r.stderr) < 300


@pytest.mark.parametrize("data", [b"[1]", b'{"summary":"x"}', b'{"status":1}'])
@pytest.mark.parametrize("existing", [None, b'{"status":"old"}'])
def test_req17_d_shape_errors_write_nothing(tmp_path, data, existing):
    target = tmp_path / ".orch-result.json"
    if existing is not None:
        target.write_bytes(existing)
    r = run_agent(tmp_path, "result", data=data, config="unused")
    assert r.returncode != 0
    assert r.stderr
    if existing is None:
        assert list(tmp_path.iterdir()) == []
    else:
        assert target.read_bytes() == existing
        assert [p.name for p in tmp_path.iterdir()] == [target.name]


def test_req17_e_options_with_control_characters(tmp_path):
    summary = f"a{UNIT_SEP}b\tc"
    r = run_agent(tmp_path, "result", "--status", "done", "--summary", summary, config="unused")
    assert r.returncode == 0, r.stderr
    obj = json.loads((tmp_path / ".orch-result.json").read_bytes())
    assert obj == {"status": "done", "summary": summary}


def test_req17_f_writes_at_git_top_level(workspace, tmp_path):
    ws = workspace()
    top = repo_dir(ws)
    sub = top / "src" / "x"
    sub.mkdir(parents=True)
    r = run_agent(sub, "result", "--status", "done", config="unused")
    assert r.returncode == 0, r.stderr
    assert json.loads((top / ".orch-result.json").read_bytes()) == {"status": "done"}
    assert not (sub / ".orch-result.json").exists()
    assert list(sub.iterdir()) == []


@pytest.mark.skipif(
    sys.platform == "win32" and not hasattr(os, "symlink"), reason="symlinks unavailable"
)
def test_req17_g_symlink_is_replaced(tmp_path):
    victim = tmp_path / "t"
    victim.write_bytes(b"precious")
    work = tmp_path / "work"
    work.mkdir()
    link = work / ".orch-result.json"
    try:
        link.symlink_to(victim)
    except OSError as e:
        pytest.skip(f"cannot create symlinks on this platform: {e}")
    r = run_agent(work, "result", "--status", "done", config="unused")
    assert r.returncode == 0, r.stderr
    assert not link.is_symlink()
    assert json.loads(link.read_bytes()) == {"status": "done"}
    assert victim.read_bytes() == b"precious"
