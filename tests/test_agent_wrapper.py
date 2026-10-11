"""The orch-agent wrapper written at `orch run` start (ADR-0009, REQ-15, REQ-16)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

import beads_orch
from beads_orch.agents import agent_wrapper_files, write_agent_wrapper

SRC = str(Path(beads_orch.__file__).parent.parent)
WINDOWS = os.name == "nt"
PY_PART = "interpreter path (sys.executable)"
DIR_PART = "package directory (beads_orch import path)"


def _orch_run(ws):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=os.environ | {"PYTHONPATH": SRC},
    )


def _bin(ws):
    return ws.sys / ".orchestra" / "bin"


def _ticket(ws):
    return ws.bd(
        "csaf-toolkit",
        "create",
        "T",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true",
        "-p",
        "1",
    )["id"]


def test_templates_exact_bytes():
    assert agent_wrapper_files("/v/bin/python", "/s/src", windows=False) == {
        "orch-agent": "#!/bin/sh\nPYTHONPATH='/s/src' exec '/v/bin/python' "
        '-P -m beads_orch.agentcli "$@"\n'
    }
    files = agent_wrapper_files(r"C:\v\python.exe", r"C:\s\src", windows=True)
    assert files["orch-agent.cmd"] == (
        '@setlocal DisableDelayedExpansion\r\n@set "PYTHONPATH=C:\\s\\src"\r\n'
        '@"C:\\v\\python.exe" -P -m beads_orch.agentcli %*\r\n'
    )
    assert set(files) == {"orch-agent", "orch-agent.cmd"}
    for text in files.values():
        assert " -I " not in text and " -E " not in text


@pytest.mark.parametrize(
    "py,d,windows,part,ch",
    [
        ("/a'b/python", "/s", False, PY_PART, "'"),
        ("/p", "/a'b", False, DIR_PART, "'"),
        ("/p", "/a:b", False, DIR_PART, ":"),
        ("/a'b", "/s", True, PY_PART, "'"),
        ("a%b", "/s", True, PY_PART, "%"),
        ('a"b', "/s", True, PY_PART, '"'),
        ("/p", "a%b", True, DIR_PART, "%"),
        ("/p", 'a"b', True, DIR_PART, '"'),
        ("/p", "a;b", True, DIR_PART, ";"),
    ],
)
def test_rejected_characters(py, d, windows, part, ch):
    with pytest.raises(ValueError) as e:
        agent_wrapper_files(py, d, windows)
    assert str(e.value) == f'cannot write the orch-agent wrapper: the {part} contains "{ch}"'


def test_windows_drive_letter_allowed():
    agent_wrapper_files(r"C:\v\python.exe", r"C:\s\src", windows=True)


def test_posix_allows_quote_free_percent_and_dquote():
    agent_wrapper_files("/p%q", '/d"e', windows=False)


def test_write_rejects_unsafe_parts_before_writing(tmp_path):
    with pytest.raises(ValueError, match="sys.executable"):
        write_agent_wrapper(tmp_path / "bin", python="/tmp/a'b/python")
    with pytest.raises(ValueError, match="import path"):
        write_agent_wrapper(tmp_path / "bin", import_dir="/tmp/a'b")
    assert not (tmp_path / "bin").exists()


def test_write_replaces_existing_content(tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    (b / "orch-agent").write_text("old")
    write_agent_wrapper(b, python="/v/python", import_dir="/s")
    assert (b / "orch-agent").read_bytes() == (
        agent_wrapper_files("/v/python", "/s", WINDOWS)["orch-agent"].encode()
    )
    assert sorted(p.name for p in b.iterdir()) == sorted(
        agent_wrapper_files("/v/python", "/s", WINDOWS)
    )


def test_write_cleans_temp_when_replace_fails(tmp_path, monkeypatch):
    b = tmp_path / "bin"

    def boom(src, dst):
        raise OSError("nope")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        write_agent_wrapper(b, python="/v/python", import_dir="/s")
    assert list(b.iterdir()) == []


def test_foreign_entries_named(tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    (b / "git").write_text("x")
    (b / "awk").write_text("x")
    with pytest.raises(ValueError, match="awk, git"):
        write_agent_wrapper(b, python="/v/python", import_dir="/s")


def test_run_writes_wrapper(workspace):
    ws = workspace()
    r = _orch_run(ws)
    assert r.returncode == 0, r.stdout + r.stderr
    f = _bin(ws) / "orch-agent"
    assert f.read_bytes() == agent_wrapper_files(sys.executable, SRC, WINDOWS)["orch-agent"].encode(
        "utf-8"
    )
    if not WINDOWS:
        assert f.stat().st_mode & 0o777 == 0o755


def test_wrapper_help_without_pythonpath(workspace):
    ws = workspace()
    assert _orch_run(ws).returncode == 0
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    exe = _bin(ws) / ("orch-agent.cmd" if WINDOWS else "orch-agent")
    r = subprocess.run([str(exe), "--help"], capture_output=True, text=True, env=env, cwd=ws.root)
    assert r.returncode == 0, r.stderr
    first = r.stdout.split("{", 1)[1].split("}", 1)[0]
    assert sorted(first.split(",")) == ["ask", "backlog", "result"]


def test_stale_wrapper_replaced(workspace):
    ws = workspace()
    _bin(ws).mkdir(parents=True)
    (_bin(ws) / "orch-agent").write_text("stale")
    assert _orch_run(ws).returncode == 0
    assert (_bin(ws) / "orch-agent").read_bytes().startswith(b"#!/bin/sh\nPYTHONPATH=")


@pytest.mark.skipif(WINDOWS, reason="symlinks need privileges on Windows")
def test_symlink_replaced_target_untouched(workspace, tmp_path):
    ws = workspace()
    target = tmp_path / "target"
    target.write_text("keep")
    _bin(ws).mkdir(parents=True)
    (_bin(ws) / "orch-agent").symlink_to(target)
    assert _orch_run(ws).returncode == 0
    assert not (_bin(ws) / "orch-agent").is_symlink()
    assert target.read_text() == "keep"


def test_foreign_entry_stops_run_before_dispatch(workspace):
    ws = workspace()
    tid = _ticket(ws)
    _bin(ws).mkdir(parents=True)
    (_bin(ws) / "git").write_text("#!/bin/sh\n")
    r = _orch_run(ws)
    assert r.returncode == 2
    assert "git" in r.stdout + r.stderr
    assert ws.issues("csaf-toolkit")[tid]["status"] != "in_progress"
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"


def test_only_wrapper_files_present_starts(workspace):
    ws = workspace()
    assert _orch_run(ws).returncode == 0
    assert _orch_run(ws).returncode == 0
