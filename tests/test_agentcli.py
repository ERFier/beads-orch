"""Offline coverage for the ADR-0007 agent callback command."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import agentcli, cli

SRC = str(Path(__file__).resolve().parents[1] / "src")


def run_agentcli(cwd, *args, data=b"", config="unused.toml", db="csaf-toolkit"):
    env = os.environ | {"PYTHONPATH": SRC, "ORCH_DB": db}
    if config is None:
        env.pop("ORCH_AGENT_CONFIG", None)
    else:
        env["ORCH_AGENT_CONFIG"] = str(config)
    return subprocess.run(
        [sys.executable, "-m", "beads_orch.agentcli", *args],
        cwd=cwd,
        env=env,
        input=data,
        capture_output=True,
    )


def test_question_and_backlog_use_run_db(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    config = ws.sys / "orch.toml"
    monkeypatch.setenv("ORCH_CONFIG", str(tmp_path / "missing.toml"))
    r = run_agentcli(
        tmp_path,
        "ask",
        "--blocks",
        tid,
        "--question",
        "Worker asks a question",
        "--context",
        "Some context",
        "--option",
        "A=First",
        "--suggest",
        "A",
        config=config,
    )
    assert r.returncode == 0, r.stderr
    issues = ws.issues("csaf-toolkit")
    qid = next(i for i, x in issues.items() if "question" in x["labels"])
    assert issues[qid]["title"] == "Question: Worker asks a question"
    assert qid in issues[tid]["deps"]
    assert ws.issues("sys") == {}
    subdir = ws.root / "csaf-toolkit" / "tests"
    subdir.mkdir()
    args = ("backlog", "--from", tid, "--title", "One finding", "--details", "Details")
    first = run_agentcli(subdir, *args, config=config)
    second = run_agentcli(tmp_path, *args, config=config)
    assert first.returncode == second.returncode == 0
    assert first.stdout == second.stdout
    findings = [x for x in ws.issues("csaf-toolkit").values() if "backlog" in x["labels"]]
    assert len(findings) == 1
    assert findings[0]["links"] == [[tid, "discovered-from"]]
    assert ws.issues("sys") == {}


@pytest.mark.parametrize("config", [None, ""])
@pytest.mark.parametrize(
    "args",
    [
        ("ask", "--blocks", "task", "--question", "Question"),
        ("backlog", "--title", "Finding"),
        ("result", "--status", "done"),
    ],
)
def test_outside_run_has_no_effects(workspace, tmp_path, config, args):
    ws = workspace()
    r = run_agentcli(tmp_path, *args, config=config)
    assert r.returncode == 2
    assert r.stderr.decode().strip() == agentcli.OUTSIDE_RUN
    assert all(ws.issues(repo) == {} for repo in ("sys", "csaf-toolkit", "csaf-pipeline"))
    assert not (tmp_path / ".orch-result.json").exists()


@pytest.mark.parametrize("config", [None, "unused"])
def test_unknown_subcommand(tmp_path, config):
    r = run_agentcli(tmp_path, "run", config=config)
    assert r.returncode == 2
    assert "invalid choice" in r.stderr.decode()
    assert all(sub in r.stderr.decode() for sub in agentcli.SUBCOMMANDS)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("summary", ["Added the parser and two tests", "tab\tcontrol\x1f", ""])
def test_result_options(tmp_path, summary):
    r = run_agentcli(tmp_path, "result", "--status", "done", "--summary", summary)
    assert r.returncode == 0, r.stderr
    target = tmp_path / ".orch-result.json"
    assert json.loads(target.read_bytes()) == {"status": "done", "summary": summary}
    assert r.stdout.decode().strip() == f"result written to {target}"


def test_result_options_override_stdin(tmp_path):
    r = run_agentcli(tmp_path, "result", "--status", "", data=b"not JSON")
    assert r.returncode == 0
    assert json.loads((tmp_path / ".orch-result.json").read_bytes()) == {"status": ""}


@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"])
def test_stdin_fields_unicode_and_replay(tmp_path, bom):
    obj = {"status": "approved", "findings": [], "notes": "ok é"}
    data = bom + json.dumps(obj, ensure_ascii=False).encode()
    target = tmp_path / ".orch-result.json"
    for _ in range(2):
        r = run_agentcli(tmp_path, "result", data=data)
        assert r.returncode == 0, r.stderr
        assert target.read_text() == json.dumps(obj, ensure_ascii=False)
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize(
    "data,problem",
    [
        (b'{"status":"done","summary":"raw\x00nul"}', "Invalid control character at"),
        (b'{"summary":"done"}', '"status" is required'),
        (b"[1]", "stdin must be a JSON object, got array"),
        (b'"text"', "stdin must be a JSON object, got string"),
        (b"1", "stdin must be a JSON object, got number"),
        (b"1.5", "stdin must be a JSON object, got number"),
        (b"true", "stdin must be a JSON object, got boolean"),
        (b"null", "stdin must be a JSON object, got null"),
        (b'{"status":1}', '"status" must be a string'),
        (b"\xff", "stdin is not valid UTF-8 (byte 0)"),
        (b"", "stdin is empty; expected a JSON object or --status"),
        (b" \r\n\t", "stdin is empty; expected a JSON object or --status"),
    ],
)
@pytest.mark.parametrize("existing", [False, True])
def test_invalid_stdin_preserves_result(tmp_path, data, problem, existing):
    target = tmp_path / ".orch-result.json"
    if existing:
        target.write_bytes(b"previous result\n")
    r = run_agentcli(tmp_path, "result", data=data)
    assert r.returncode == 2
    error = r.stderr.decode().strip()
    assert error.startswith("orch-agent result: ")
    assert problem in error
    assert len(r.stderr.decode().splitlines()) == 1
    if b"\x00" in data:
        assert "line 1 column 32" in error
        assert "raw\\x00nul" in error
    if existing:
        assert target.read_bytes() == b"previous result\n"
    else:
        assert not target.exists()
    assert not list(tmp_path.glob("*.tmp"))


def test_summary_requires_status(tmp_path):
    r = run_agentcli(tmp_path, "result", "--summary", "done", data=b'{"status":"done"}')
    assert r.returncode == 2
    assert r.stderr.decode().strip() == (
        "orch-agent result: --summary needs --status, or pipe a JSON object on stdin"
    )
    assert not (tmp_path / ".orch-result.json").exists()


def test_tty_requires_status(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ORCH_AGENT_CONFIG", "unused")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    with pytest.raises(SystemExit) as e:
        agentcli.main(["result"])
    assert e.value.code == 2
    assert capsys.readouterr().err.strip() == (
        "orch-agent result: --status is required, or pipe a JSON object on stdin"
    )
    assert list(tmp_path.iterdir()) == []


def test_result_at_git_top_level(workspace):
    ws = workspace()
    repo = ws.root / "csaf-toolkit"
    subdir = repo / "src" / "x"
    subdir.mkdir(parents=True)
    r = run_agentcli(subdir, "result", "--status", "done")
    assert r.returncode == 0
    assert json.loads((repo / ".orch-result.json").read_bytes()) == {"status": "done"}
    assert not (subdir / ".orch-result.json").exists()


def test_result_replaces_symlink(tmp_path):
    linked = tmp_path / "t"
    linked.write_bytes(b"unchanged")
    target = tmp_path / ".orch-result.json"
    target.symlink_to(linked)
    r = run_agentcli(tmp_path, "result", "--status", "done")
    assert r.returncode == 0
    assert not target.is_symlink()
    assert json.loads(target.read_bytes()) == {"status": "done"}
    assert linked.read_bytes() == b"unchanged"


@pytest.mark.parametrize("error", [FileNotFoundError("git"), OSError("unavailable")])
def test_git_failure_falls_back_to_cwd(tmp_path, monkeypatch, error):
    def fail(*args, **kwargs):
        assert args == ("rev-parse", "--show-toplevel")
        assert kwargs == {"cwd": tmp_path, "check": False}
        raise error

    monkeypatch.setattr(agentcli.util, "git", fail)
    assert agentcli.result_target(tmp_path) == tmp_path / ".orch-result.json"


@pytest.mark.parametrize("failure", ["serialize", "write", "replace"])
def test_atomic_write_failure_cleans_temp(tmp_path, monkeypatch, failure):
    target = tmp_path / ".orch-result.json"
    target.write_bytes(b"previous")
    obj = {"status": "done"}

    def fail(*args, **kwargs):
        raise OSError("failed")

    if failure == "serialize":
        obj["bad"] = object()
    elif failure == "write":

        class BrokenFile(io.StringIO):
            def write(self, value):
                raise OSError("failed")

        original = os.fdopen

        def broken_fdopen(fd, *args, **kwargs):
            original(fd, *args, **kwargs).close()
            return BrokenFile()

        monkeypatch.setattr(agentcli.os, "fdopen", broken_fdopen)
    else:
        monkeypatch.setattr(agentcli.os, "replace", fail)
    with pytest.raises((TypeError, OSError)):
        agentcli.write_result(obj, target)
    assert target.read_bytes() == b"previous"
    assert not list(tmp_path.glob("*.tmp"))


def test_delegation_load_order_and_shared_arguments(monkeypatch):
    monkeypatch.setenv("ORCH_AGENT_CONFIG", "explicit.toml")
    events = []
    monkeypatch.setattr(agentcli.C, "load", lambda path: events.append(("config", path)))
    monkeypatch.setattr(agentcli.hooks, "load_plugins", lambda: events.append("plugins"))
    for sub, flags in [
        ("ask", ["--blocks", "id", "--question", "question"]),
        ("backlog", ["--title", "finding"]),
    ]:
        monkeypatch.setattr(cli, f"cmd_{sub}", lambda a: events.append(a))
        agentcli.main([sub, *flags])
        assert events[:2] == [("config", Path("explicit.toml")), "plugins"]
        agent_args = vars(events[2])
        orch_args = vars(cli.build_parser().parse_args([sub, *flags]))
        orch_args.pop("f")
        orch_args.pop("config")
        assert agent_args == orch_args
        events.clear()


def test_json_error_excerpt_is_bounded():
    doc = " " * 100 + "!" + " " * 100
    with pytest.raises(json.JSONDecodeError) as exc:
        json.loads(doc)
    assert agentcli.json_error(exc.value) == (
        "Expecting value (line 1 column 101): " + repr(doc[80:120])
    )
