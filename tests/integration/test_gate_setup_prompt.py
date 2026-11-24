"""ADR-0071: a worker runs its gate command after the gate_setup its prompt names, without asking."""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.component("gate")

SENTINEL = "GATE_SETUP_SENTINEL"
HOOK = """
import re, subprocess
setup = re.search(r"gate setup, `([^`]*)`", p).group(1)
test = re.search(r"^## Gate command\\n(.*)$", p, re.MULTILINE).group(1)
r = subprocess.run(["bash", "-c", setup + " && " + test], capture_output=True, text=True)
open({out!r}, "w", encoding="utf-8").write(str(r.returncode))
"""


def test_worker_runs_its_test_line_after_the_gate_setup_from_its_prompt(workspace, tmp_path):
    ws = workspace()
    config = ws.root / "sys" / "orch.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            f'require_approval = true\ntest_command = "true"\ngate_setup = "export {SENTINEL}=ok"',
            1,
        ),
        encoding="utf-8",
    )
    out = tmp_path / "rc"
    hook = tmp_path / "hook.py"
    hook.write_text(HOOK.format(out=str(out)), encoding="utf-8")
    test = f'test "${SENTINEL}" = ok'
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "T",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": test}),
        "-d",
        f"FAKE_HOOK: {hook}",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--once")

    assert out.read_text(encoding="utf-8") == "0"
    issues = ws.issues("csaf-toolkit")
    assert "needs-human" not in issues[tid]["labels"]
    assert not [i for i in issues.values() if "question" in i["labels"]]
