"""Security test cases REQ-77 (a)-(d): `ORCH_RESULT_FILE` is checked before any write (ADR-0015 D5).

Offline: `orch-agent result` runs as a subprocess in temporary directories, and the flow tests
start `orch` against the fakes. A fifth case checks that orch reads only the path it computed.
"""

from __future__ import annotations

import json

import pytest

from tests.integration.test_req_result_file import NAME, PLAN_HOOK, _plan_ticket

pytestmark = pytest.mark.component("runner")


def test_req77_c_plan_run_from_a_nested_repo_is_processed_as_done(workspace, tmp_path):
    ws = workspace()
    hook = tmp_path / "hook.py"
    hook.write_text(PLAN_HOOK, encoding="utf-8")
    tid = _plan_ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert "no result" not in out and "plan failed" not in out, out
    assert f"{tid}.1" in ws.issues("csaf-toolkit"), out  # the plan's tickets were created
    assert not (ws.root / ".orch-snapshot" / "csaf-toolkit" / NAME).exists()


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
        "csaf-toolkit", "create", "Redirect", "-t", "task", "-l", "role:impl-simple", "--metadata",
        '{"test": "true"}',
        "-d",
        f"FAKE_HOOK: {hook}\n", "-p", "1",
    )["id"]  # fmt: skip
    out = ws.orch("run", "--max", "1")
    assert json.loads((other / NAME).read_bytes()) == {"status": "done"}  # written, never read
    assert f"{tid}: done, review" not in out, out
    assert "ready-to-merge" not in ws.issues("csaf-toolkit")[tid]["labels"]
