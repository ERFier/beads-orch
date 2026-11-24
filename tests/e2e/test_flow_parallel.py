"""REQ-263 to REQ-265 end to end: two changes of one repo run at once (parallel-dispatch 7.1).

The implement runs rendezvous through marker files the test-written agent wrapper creates, so the
overlap and the gate order show in the order of the journal's start and end times, never in
durations.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime

import pytest

from beads_orch.platform import journal
from tests.conftest import ORCH_RUN_DEADLINE, run_with_deadline
from tests.e2e.test_openspec import git

pytestmark = pytest.mark.component("dispatch")

REPO = "csaf-toolkit"
CHANGES = ("alpha", "beta")

# Each implement run announces itself and waits until the other one has too, so the runs can
# only finish if they overlap (the wait is a deadline against a hang, not a timing).
WRAPPER = """\
import os, sys, time
prompt = sys.argv[2]
if "Implement spec task" in prompt:
    mine = os.path.join({started!r}, os.environ["ORCH_TICKET"])
    open(mine, "w").close()
    deadline = time.monotonic() + 120
    while len(os.listdir({started!r})) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
os.execvp("agent", ["agent", *sys.argv[1:]])
"""

# Runs the real CLI in the child process and checks, after it returned and before the process
# exits, that no pool thread of orch is left alive.
LAUNCHER = """\
import sys, threading
from beads_orch.app.cli.main import main

code = 0
try:
    code = main(sys.argv[1:]) or 0
except SystemExit as e:
    code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
left = [t.name for t in threading.enumerate() if t.name.startswith("orch-job-")]
if left:
    print("pool threads left: " + ", ".join(left), file=sys.stderr)
    code = code or 97
sys.exit(code)
"""


def _add_changes(ws):
    d = ws.root / REPO
    (d / "openspec/specs/export").mkdir(parents=True)
    (d / "openspec/specs/export/spec.md").write_text(
        "# export\n\n### Requirement: CSV export\nThe system SHALL export cases as CSV.\n"
    )
    for name in CHANGES:
        c = d / "openspec/changes" / name
        (c / f"specs/{name}").mkdir(parents=True)
        (c / "proposal.md").write_text(f"# Proposal: {name}\n\n## Why\nNeeded.\n")
        (c / "design.md").write_text("# Design\nKeep it small.\n")
        (c / "tasks.md").write_text(f"# Tasks\n\n## 1. Work\n- [ ] 1.1 Do {name}\n")
        (c / f"specs/{name}/spec.md").write_text(
            f"## ADDED Requirements\n\n### Requirement: {name} export\n"
            f"The system SHALL export {name}.\n\n#### Scenario: {name}\n"
            "- WHEN exported\n- THEN it works\n"
        )
    git(ws, REPO, "add", ".")
    git(ws, REPO, "commit", "-qm", "Propose two changes")


def _configure(ws, tmp_path, monkeypatch):
    started = tmp_path / "started"
    started.mkdir()
    launcher = tmp_path / "launch_orch.py"
    launcher.write_text(LAUNCHER, encoding="utf-8")
    script = tmp_path / "wrap_agent.py"
    script.write_text(WRAPPER.format(started=str(started)), encoding="utf-8")
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    text = text.replace(
        'require_approval = true\ntest_command = "true"',
        'require_approval = true\nintegration_branches = true\ntest_command = "true"',
        1,
    )
    for tool in ("fake", "qwen"):
        old = f'[tools.{tool}]\ncmd = ["agent", "-p", "{{prompt}}"]'
        assert old in text
        text = text.replace(
            old, f'[tools.{tool}]\ncmd = ["{sys.executable}", "{script}", "-p", "{{prompt}}"]'
        )
    toml.write_text(text, encoding="utf-8")
    git(ws, "sys", "add", ".")
    git(ws, "sys", "commit", "-qm", "Configure")
    machine = tmp_path / "machine.toml"
    machine.write_text(
        '[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = 2\nmax_gates = 1\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    return launcher


def _run_once(ws, launcher):
    r = run_with_deadline(
        [sys.executable, str(launcher), "run", "--once"],
        timeout=ORCH_RUN_DEADLINE,
        what="orch run --once",
        cwd=ws.sys,
    )
    if r.returncode:
        pytest.fail(f"orch run --once failed ({r.returncode}):\n{r.stdout}\n{r.stderr}")


def _when(line, key):
    return datetime.fromisoformat(line[key])


def test_req263_two_changes_at_once(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _add_changes(ws)
    launcher = _configure(ws, tmp_path, monkeypatch)
    for name in CHANGES:
        ws.orch("plan", "--repo", REPO, "--change", name)

    for _ in range(12):
        _run_once(ws, launcher)
        if ws.approve_all():
            _run_once(ws, launcher)
        if not ws.open_ids(REPO):
            break

    issues = ws.issues(REPO)
    members = {i: x for i, x in issues.items() if x["title"].startswith("Implement spec task")}
    assert len(members) == 2
    assert all(x["status"] == "closed" for x in members.values())
    # each member's merge went to the integration branch of its own change
    by_change = {}
    for x in members.values():
        (name,) = [n for n in CHANGES if f"openspec/changes/{n}" in x["description"]]
        by_change[name] = x
        assert x.get("close_reason") == f"Merged into feature/{name}"
    assert sorted(by_change) == sorted(CHANGES)
    assert ws.open_ids(REPO) == []

    lines = journal.read(ws.sys / ".orchestra" / journal.FILE_NAME)
    agents = [x for x in lines if x["type"] == "agent" and x["ticket"] in members]
    assert sorted(x["ticket"] for x in agents) == sorted(members)
    first, second = sorted(agents, key=lambda x: _when(x, "start"))
    # journal times have a resolution of one second, so equal times count; the marker rendezvous
    # in the wrapper is what makes the runs overlap
    assert _when(second, "start") <= _when(first, "end")

    # every gate that ran (attempt and merge gates; a reused result ran nothing), in start order
    gates = sorted(
        (x for x in lines if x["type"] == "gate" and x["outcome"] != "reused"),
        key=lambda x: _when(x, "start"),
    )
    assert {x["ticket"] for x in gates} >= set(members)
    # journal times have a resolution of one second, so equal times count
    for before, after in zip(gates, gates[1:], strict=False):
        assert _when(after, "start") >= _when(before, "end")

    # each member merged into its change's integration branch; the change then landed on develop
    history = git(ws, REPO, "log", "--format=%s", "develop")
    for name in CHANGES:
        assert f"into feature/{name}" in history
        assert f"Merge branch 'feature/{name}'" in history

    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    assert not state.get("runs")
