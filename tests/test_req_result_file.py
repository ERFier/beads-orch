"""Security test cases REQ-77 (a)-(d): `ORCH_RESULT_FILE` is checked before any write (ADR-0015 D5).

Offline: `orch-agent result` runs as a subprocess in temporary directories, and the flow tests
start `orch` against the fakes. A fifth case checks that orch reads only the path it computed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC = str(Path(__file__).resolve().parents[1] / "src")
NAME = ".orch-result.json"


def _result(cwd, value=None, *, status="done"):
    env = os.environ | {"PYTHONPATH": SRC, "ORCH_DB": "csaf-toolkit", "ORCH_AGENT_CONFIG": "x.toml"}
    env.pop("ORCH_RESULT_FILE", None)
    if value is not None:
        env["ORCH_RESULT_FILE"] = value
    return subprocess.run(
        [sys.executable, "-m", "beads_orch.agentcli", "result", "--status", status],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )


def _tree(path):
    return sorted(str(p.relative_to(path)) for p in path.rglob("*"))


@pytest.mark.parametrize(
    "rel",
    [
        "rel/.orch-result.json",
        "result.json",
        ".orch-result.json.bak",
        "missing/.orch-result.json",
        "file-not-dir/.orch-result.json",
    ],
)
def test_req77_a_invalid_value_exits_2_and_writes_nothing(tmp_path, rel):
    (tmp_path / "rel").mkdir()  # the relative case has an existing parent: only "absolute" fails
    (tmp_path / "file-not-dir").write_bytes(b"x")
    existing = tmp_path / NAME
    existing.write_bytes(b"previous\n")
    value = rel if rel.startswith("rel/") else str(tmp_path / rel)
    before = _tree(tmp_path)
    r = _result(tmp_path, value)
    assert r.returncode == 2
    assert r.stderr.startswith("orch-agent result: ORCH_RESULT_FILE ")
    assert value not in r.stderr and str(tmp_path) not in r.stderr
    assert existing.read_bytes() == b"previous\n"
    assert _tree(tmp_path) == before
    assert r.stdout == ""


def test_req77_b_empty_value_uses_the_git_top_level(tmp_path):
    repo = tmp_path / "repo"
    sub = repo / "a" / "b"
    sub.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    r = _result(sub, "")
    assert r.returncode == 0, r.stderr
    assert json.loads((repo / NAME).read_bytes()) == {"status": "done"}
    assert not (sub / NAME).exists()


PLAN_HOOK = (
    "import os\n"
    "os.chdir(os.path.join(os.getcwd(), 'csaf-toolkit'))  # a repo copy below the snapshot root\n"
)


def _plan_ticket(ws, hook):
    return ws.bd(
        "csaf-toolkit", "create", "Plan it", "-t", "task", "-l", "role:plan", "-d",
        f"TEST: true\nFAKE_HOOK: {hook}\n", "-p", "1",
    )["id"]  # fmt: skip


@pytest.mark.e2e
def test_req77_c_plan_run_from_a_nested_repo_is_processed_as_done(workspace, tmp_path):
    ws = workspace()
    hook = tmp_path / "hook.py"
    hook.write_text(PLAN_HOOK, encoding="utf-8")
    tid = _plan_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert "no result" not in out and "plan failed" not in out, out
    assert f"{tid}.1" in ws.issues("csaf-toolkit"), out  # the plan's tickets were created
    assert not (ws.root / ".orch-snapshot" / "csaf-toolkit" / NAME).exists()


def test_req77_d_symlinked_target_is_replaced_by_a_regular_file(tmp_path):
    linked = tmp_path / "t"
    linked.write_bytes(b"unchanged")
    target = tmp_path / NAME
    target.symlink_to(linked)
    r = _result(tmp_path, str(target))
    assert r.returncode == 0, r.stderr
    assert not target.is_symlink() and target.is_file()
    assert json.loads(target.read_bytes()) == {"status": "done"}
    assert linked.read_bytes() == b"unchanged"


@pytest.mark.e2e
def test_req77_e_orch_reads_only_the_path_it_computed(workspace, tmp_path):
    ws = workspace()
    other = tmp_path / "other"
    other.mkdir()
    hook = tmp_path / "hook.py"
    hook.write_text(
        "import os, subprocess\n"
        f"os.environ['ORCH_RESULT_FILE'] = {str(other / NAME)!r}\n"
        "subprocess.run(['orch-agent', 'result', '--status', 'done'], check=True)\n"
        "EXIT = 0\n",
        encoding="utf-8",
    )
    tid = ws.bd(
        "csaf-toolkit", "create", "Redirect", "-t", "task", "-l", "role:impl-simple", "-d",
        f"TEST: true\nFAKE_HOOK: {hook}\n", "-p", "1",
    )["id"]  # fmt: skip
    out = ws.orch("run", "--max", "1")
    assert json.loads((other / NAME).read_bytes()) == {"status": "done"}  # written, never read
    assert f"{tid}: done, review" not in out, out
    assert "ready-to-merge" not in ws.issues("csaf-toolkit")[tid]["labels"]
