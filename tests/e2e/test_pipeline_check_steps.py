"""`orch run` refuses a pipeline step no plugin provides before any bd call (REQ-149 (e))."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.component("change")

SRC = str(Path(__file__).resolve().parents[2] / "src")

PIPELINE = """
[repos.csaf-toolkit.pipeline]
steps = ["deploy:staging"]
"""


@pytest.mark.req("REQ-149")
def test_req149_e_unknown_step_exits_2_before_any_bd_call(workspace, tmp_path):
    ws = workspace()
    cfg = ws.sys / "orch.toml"
    text = cfg.read_text(encoding="utf-8")
    assert "[repos.csaf-toolkit]" in text
    cfg.write_text(text + PIPELINE, encoding="utf-8")
    bd_log = tmp_path / "bd-calls.log"
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    shim = shim_dir / "bd"
    shim.write_text(f'#!/bin/sh\necho "$@" >> "{bd_log}"\nexit 1\n', encoding="utf-8")
    shim.chmod(0o755)
    env = dict(os.environ)
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    env["PATH"] = f"{shim_dir}{os.pathsep}{env['PATH']}"
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert r.returncode == 2, r.stdout + r.stderr
    assert (
        "orch run: [repos.csaf-toolkit.pipeline] steps: unknown step 'deploy:staging' "
        "(no built-in or plugin step kind)" in r.stderr
    )
    assert not bd_log.exists()
