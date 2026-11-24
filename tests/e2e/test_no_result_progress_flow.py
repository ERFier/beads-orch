"""A run that ends without a result keeps its edits as a commit (beads-orch-ulk7d)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.test_flow_change_integration import (
    BRANCH,
    REPO,
    _configure,
    _contains_develop,
    _git,
    _land_on_develop,
    _plan,
)

pytestmark = pytest.mark.component("dispatch")

HOOK = """\
import os, subprocess
here = os.path.dirname(__file__)
marker = os.path.join(here, "asked")
if tid != "csaf-toolkit-001.2":
    pass
elif not os.path.exists(marker):
    open("wip.txt", "w").write("unfinished work\\n")
    open(marker, "w").close()
    import json
    q = {"question": "Which one?", "option": ["A=a", "B=b"], "suggest": "A"}
    subprocess.run(orch + ["ask", "--blocks", tid, "--answerer", "opus"],
                   input=json.dumps(q), text=True, check=True)
    EXIT = 0
elif tid == "csaf-toolkit-001.2":
    wip = open("wip.txt").read().strip() if os.path.exists("wip.txt") else "missing"
    landed = "landed" if os.path.exists("landed.txt") else "no-landed"
    log = subprocess.run(["git", "log", "--format=%s", "HEAD"], capture_output=True,
                         text=True, check=True).stdout
    head = ("wip-in-head" if f"Work in progress on {tid} (run ended without a result" in log
            else "no-wip")
    with open(os.path.join(here, "resumed"), "a") as f:
        f.write(" + ".join([wip, landed, head]) + "\\n")
"""


def test_a_member_that_asked_a_question_continues_from_its_committed_edits(workspace, tmp_path):
    """The agent edits, asks and stops; once the question is answered and the integration
    branch has advanced, the same ticket is dispatched again without a human step."""
    record = tmp_path / "checkouts.txt"
    ws = workspace()
    _configure(ws, record_checkout=record)
    _plan(ws)
    member = "csaf-toolkit-001.2"
    for _ in range(10):  # until planning created the members, before any of them runs
        ws.orch("run", "--once", "--max", "1")
        if member in ws.issues(REPO):
            break
    hook = tmp_path / "hook.py"
    hook.write_text(HOOK)
    desc = ws.issues(REPO)[member]["description"]
    ws.bd(REPO, "update", member, "-d", f"FAKE_HOOK: {hook}\n{desc}")
    start = f"{member} ({REPO}): starting"
    out = ""
    for _ in range(10):  # until the member asked and stopped
        out += ws.orch("run", "--once", "--max", "1")
        if (tmp_path / "asked").exists():
            break
    assert start in out
    _land_on_develop(ws, "landed.txt")  # the integration branch advances at the next sync
    assert not _contains_develop(ws)
    out = ""
    for _ in range(12):  # the question is answered, the change syncs, the member runs again
        out += ws.orch("run", "--once", "--max", "1")
        if out.count(start) >= 1 and _contains_develop(ws):
            break
    assert out.count(start) >= 1, out
    assert "deferred" not in out
    assert _git(ws, "show", f"{BRANCH}:landed.txt") == "landed"
    resumed = (tmp_path / "resumed").read_text(encoding="utf-8").splitlines()
    assert resumed and resumed[-1] == "unfinished work + landed + wip-in-head", resumed
    lines = [x for x in record.read_text(encoding="utf-8").splitlines() if member in x.split()[0]]
    assert len(lines) >= 2 and lines[-1].endswith(" yes"), lines
    assert (Path(lines[-1].split()[0]) / "wip.txt").read_text(encoding="utf-8") == (
        "unfinished work\n"
    )
