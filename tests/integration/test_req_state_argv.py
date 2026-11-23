"""REQ-190 (b): no stored approval or pause value reaches a subprocess argument list (ADR-0030).

A `sitecustomize` module in every `orch` process records the argv of each `subprocess.Popen`;
the commands that read or write `approvals`, `paused` and `dispatch_pause` then run with
hostile values in `by` and the reason.
"""

from __future__ import annotations

import json
import os
import re

import pytest

from tests.e2e.test_req_provider_pause import RECORD
from tests.integration.test_manual_pause import _lines, _toolkit_ticket

pytestmark = pytest.mark.component("tracker")

REPO = "csaf-toolkit"

RECORDER = """
import json
import os
import subprocess

_real = subprocess.Popen.__init__


def _init(self, args, *a, **kw):
    argv = [args] if isinstance(args, (str, bytes, os.PathLike)) else list(args)
    with open(os.environ["ARGV_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps([os.fsdecode(x) for x in argv]) + "\\n")
    _real(self, args, *a, **kw)


subprocess.Popen.__init__ = _init
"""


def test_req190_b_no_state_value_reaches_a_subprocess_argument(workspace, tmp_path, monkeypatch):
    marker = tmp_path / "p"
    by = f"--upload-pack=touch {marker}"
    reason = f"$(touch {marker})"
    ws = workspace()
    toml = ws.sys / "orch.toml"
    head, sep, rest = toml.read_text(encoding="utf-8").partition(f"[repos.{REPO}]\n")
    rest = re.sub(r"require_approval = .*\n", "require_approval = true\n", rest, count=1)
    toml.write_text(head + sep + rest, encoding="utf-8")
    hook = tmp_path / "hook.py"
    hook.write_text(RECORD.format(dump=str(tmp_path / "dump.jsonl")), encoding="utf-8")
    tid = _toolkit_ticket(ws, "Approved", hook)
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]

    spy = tmp_path / "spy"
    spy.mkdir()
    (spy / "sitecustomize.py").write_text(RECORDER, encoding="utf-8")
    log = tmp_path / "argv.jsonl"
    path = os.pathsep.join(filter(None, [str(spy), os.environ.get("PYTHONPATH")]))
    monkeypatch.setenv("PYTHONPATH", path)
    monkeypatch.setenv("ARGV_LOG", str(log))
    for var in ("LOGNAME", "USER", "LNAME", "USERNAME"):
        monkeypatch.setenv(var, by)

    state_file = ws.sys / ".orchestra" / "state.json"
    ws.orch("approve", tid)
    approval = json.loads(state_file.read_text(encoding="utf-8"))["approvals"][f"{REPO}:{tid}"]
    assert approval["by"] == by[:64] and re.fullmatch(r"[0-9a-f]{40}", approval["tip"])
    ws.orch("pause", "--all", "--reason", reason)
    stored = json.loads(state_file.read_text(encoding="utf-8"))["dispatch_pause"]
    assert stored["by"] == by[:64] and stored["reason"] == reason
    merged = ws.orch("run", "--once")
    assert f"{tid}: merged into {REPO}/" in merged
    ws.orch("status")
    ws.orch("pause", "--all", "--reason", reason)
    ws.orch("unpause")

    argvs = _lines(log)
    assert len(argvs) > 5, "the recorder saw too few subprocesses to prove anything"
    assert any(a[0] == "git" or a[0].endswith("git") for a in argvs)
    secret = [approval["by"], reason, stored["since"], "--upload-pack", "touch"]
    leaks = [a for a in argvs for x in a for v in secret if v in x]
    assert leaks == []
    assert not marker.exists()
