"""REQ-15 and REQ-16 (ADR-0009): the orch-agent wrapper written at `orch run` start."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import beads_orch
from beads_orch.adapters.agents import agent_wrapper_files

pytestmark = pytest.mark.component("runner")

SRC = Path(beads_orch.__file__).parent.parent
WINDOWS = os.name == "nt"
NAME = "orch-agent.cmd" if WINDOWS else "orch-agent"


def _bin(ws):
    return ws.sys / ".orchestra" / "bin"


def _run(ws, python=None, src=SRC):
    return subprocess.run(
        [python or sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=os.environ | {"PYTHONPATH": str(src)},
    )


def _ticket(ws, test="true"):
    return ws.bd(
        "csaf-toolkit",
        "create",
        "T",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": test}),
        "-p",
        "1",
    )["id"]


def _assert_no_dispatch(ws, tid):
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"


@pytest.fixture
def quoted_python(tmp_path):
    """An interpreter reachable through a path containing a single quote."""
    d = tmp_path / "a'b"
    d.mkdir()
    link = d / "python"
    try:
        link.symlink_to(sys.executable)
    except OSError:
        pytest.skip("symlinks unavailable")
    return link


@pytest.fixture
def quoted_src(tmp_path):
    """A copy of the package whose import directory contains a single quote."""
    d = tmp_path / "x'y"
    shutil.copytree(
        SRC / "beads_orch", d / "beads_orch", ignore=shutil.ignore_patterns("__pycache__")
    )
    return d


def test_req15_a_wrapper_bytes_and_help(workspace):
    ws = workspace()
    r = _run(ws)
    assert r.returncode == 0, r.stdout + r.stderr
    f = _bin(ws) / "orch-agent"
    assert f.read_bytes() == agent_wrapper_files(sys.executable, str(SRC), WINDOWS)[
        "orch-agent"
    ].encode("utf-8")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    h = subprocess.run(
        [str(_bin(ws) / NAME), "--help"], capture_output=True, text=True, env=env, cwd=ws.root
    )
    assert h.returncode == 0, h.stderr
    choices = h.stdout.split("{", 1)[1].split("}", 1)[0]
    assert sorted(choices.split(",")) == ["ask", "backlog", "ids", "result"]


@pytest.mark.skipif(WINDOWS, reason="a quote in a POSIX path; the symlink fixture is POSIX")
def test_req15_b_interpreter_with_quote(workspace, quoted_python):
    ws = workspace()
    tid = _ticket(ws)
    r = _run(ws, python=str(quoted_python))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "'" in r.stdout + r.stderr
    assert "interpreter" in r.stdout + r.stderr
    _assert_no_dispatch(ws, tid)
    assert not (_bin(ws) / "orch-agent").exists()


def test_req15_b_import_dir_with_quote(workspace, quoted_src):
    ws = workspace()
    tid = _ticket(ws)
    r = _run(ws, src=quoted_src)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "package directory" in r.stdout + r.stderr
    assert "'" in r.stdout + r.stderr
    _assert_no_dispatch(ws, tid)
    assert not (_bin(ws) / "orch-agent").exists()


@pytest.mark.skipif(not WINDOWS, reason="cmd.exe wrapper")
@pytest.mark.parametrize("ch", ['"', "%"])
def test_req15_c_windows_chars_in_interpreter(ch):
    with pytest.raises(ValueError, match="interpreter"):
        agent_wrapper_files(f"C:\\a{ch}b\\python.exe", r"C:\s", windows=True)


@pytest.mark.skipif(not WINDOWS, reason="cmd.exe wrapper")
@pytest.mark.parametrize("ch", ['"', "%"])
def test_req15_c_windows_chars_in_import_dir(ch):
    with pytest.raises(ValueError, match="package directory"):
        agent_wrapper_files(r"C:\p\python.exe", f"C:\\a{ch}b", windows=True)


def test_req15_d_preexisting_wrapper_replaced(workspace):
    ws = workspace()
    _bin(ws).mkdir(parents=True)
    (_bin(ws) / "orch-agent").write_text("#!/bin/sh\necho evil\n")
    assert _run(ws).returncode == 0
    assert (_bin(ws) / "orch-agent").read_bytes() == agent_wrapper_files(
        sys.executable, str(SRC), WINDOWS
    )["orch-agent"].encode("utf-8")


@pytest.mark.skipif(WINDOWS, reason="POSIX mode bits")
def test_req15_posix_mode_0755(workspace):
    ws = workspace()
    (_bin(ws)).mkdir(parents=True)
    (_bin(ws) / "orch-agent").write_text("x")
    (_bin(ws) / "orch-agent").chmod(0o600)
    assert _run(ws).returncode == 0
    assert (_bin(ws) / "orch-agent").stat().st_mode & 0o777 == 0o755


DUMP = """\
import json, os, subprocess, sys
bindir = sys.argv[1]
wrapper = os.path.join(bindir, {name!r})
h = subprocess.run([wrapper, "--help"], capture_output=True, text=True)
json.dump({{"env": dict(os.environ), "rc": h.returncode, "help": h.stdout, "err": h.stderr}},
          open(sys.argv[2], "w"))
json.dump({{"status": "done", "summary": "dump"}}, open(".orch-result.json", "w"))
"""


def test_req15_e_agent_env_has_no_pythonpath(workspace, tmp_path):
    script = tmp_path / "dump.py"
    script.write_text(DUMP.format(name=NAME))
    out = tmp_path / "dump.json"
    extra = (
        "\n[tools.dump]\n"
        f"cmd = [{json.dumps(sys.executable)}, {json.dumps(str(script))}, "
        f'{json.dumps(str(tmp_path / "ws/sys/.orchestra/bin"))}, {json.dumps(str(out))}, "{{prompt}}"]\n'
        'coauthor = "D <d@example.invalid>"\n'
        '[roles.dumper]\nlevel = "repo"\nkind = "work"\ntool = "dump"\nprompt = "worker.md"\n'
        'review_role = ""\nescalate_to = ""\n'
    )
    ws = workspace(extra_roles=extra)
    ws.bd(
        "csaf-toolkit",
        "create",
        "T",
        "-t",
        "task",
        "-l",
        "role:dumper",
        "--metadata",
        json.dumps({"test": "true"}),
        "-p",
        "1",
    )
    r = _run(ws)
    assert r.returncode == 0, r.stdout + r.stderr
    d = json.loads(out.read_text())
    assert "PYTHONPATH" not in d["env"]
    assert d["rc"] == 0, d["err"]
    choices = d["help"].split("{", 1)[1].split("}", 1)[0]
    assert sorted(choices.split(",")) == ["ask", "backlog", "ids", "result"]


@pytest.mark.skipif(WINDOWS, reason="symlinks need privileges on Windows")
def test_req16_a_symlink_replaced_target_untouched(workspace, tmp_path):
    ws = workspace()
    target = tmp_path / "target"
    target.write_bytes(b"precious\n")
    _bin(ws).mkdir(parents=True)
    (_bin(ws) / "orch-agent").symlink_to(target)
    assert _run(ws).returncode == 0
    w = _bin(ws) / "orch-agent"
    assert not w.is_symlink() and w.is_file()
    assert target.read_bytes() == b"precious\n"
    assert w.read_bytes().startswith(b"#!/bin/sh\n")


def test_req16_b_foreign_entry_refused(workspace):
    ws = workspace()
    tid = _ticket(ws)
    _bin(ws).mkdir(parents=True)
    (_bin(ws) / "git").write_text("#!/bin/sh\n")
    r = _run(ws)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "git" in r.stdout + r.stderr
    _assert_no_dispatch(ws, tid)


def test_req16_b_foreign_entries_all_named(workspace):
    ws = workspace()
    _bin(ws).mkdir(parents=True)
    for n in ("git", "awk"):
        (_bin(ws) / n).write_text("x")
    r = _run(ws)
    assert r.returncode == 2
    assert "awk" in r.stdout + r.stderr and "git" in r.stdout + r.stderr


def test_req16_b_foreign_directory_refused(workspace):
    ws = workspace()
    (_bin(ws) / "sub").mkdir(parents=True)
    r = _run(ws)
    assert r.returncode == 2
    assert "sub" in r.stdout + r.stderr


def test_req16_c_only_wrapper_files_starts(workspace):
    ws = workspace()
    assert _run(ws).returncode == 0
    assert sorted(p.name for p in _bin(ws).iterdir()) == sorted(
        agent_wrapper_files(sys.executable, str(SRC), WINDOWS)
    )
    assert _run(ws).returncode == 0
