"""A work result with a `decision` field: commit body and review ticket (REQ-359, REQ-361)."""

from __future__ import annotations

import json
import sys

import pytest

from tests.e2e.test_flow_change_integration import REPO, _configure, _git, _titled

pytestmark = pytest.mark.component("tracker")

PATCH = (
    "import json,os,sys;p=os.environ['ORCH_RESULT_FILE'];r=json.load(open(p));"
    "r['decision']=json.load(open(sys.argv[1]));json.dump(r,open(p,'w'))"
)


def _script(d):
    return f'agent -p "$1"; {sys.executable} -c "{PATCH}" "{d}"'


def _setup(workspace, field, *, no_change=False):
    ws = workspace()
    _configure(ws)
    d = ws.root / "decision.json"
    d.write_text(json.dumps(field), encoding="utf-8")
    path = ws.sys / "orch.toml"
    script = _script(d)
    text = path.read_text(encoding="utf-8").replace(
        'cmd = ["sh", "-c", ', f'cmd = ["sh", "-c", {json.dumps(script)}, "wrap", "{{prompt}}"] #'
    )
    path.write_text(text, encoding="utf-8")
    _git(ws, "commit", "-qam", "Wrap", repo="sys")
    desc = ["-d", "FAKE_NO_CHANGE"] if no_change else []
    tid = ws.bd(
        REPO,
        "create",
        "Do nothing",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        *desc,
        "--metadata",
        '{"test": "true"}',
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--once", "--max", "1")
    return ws, tid


def _state(ws, tid):
    f = ws.sys / ".orchestra" / "state.json"
    return json.loads(f.read_text(encoding="utf-8"))["tickets"][f"{REPO}:{tid}"]


def _body(ws, tid):
    return _git(ws, "log", "-1", "--format=%B", f"{_branch(ws, tid)}")


def _branch(ws, tid):
    return _git(ws, "branch", "--list", f"*{tid}*", "--format=%(refname:short)").splitlines()[0]


def test_req359_commit_and_review(workspace):
    field = {"text": "Imports run in one process\x1b[31m $(rm -rf ~)", "areas": ["import"]}
    ws, tid = _setup(workspace, field)
    text = "Imports run in one process?[31m $(rm -rf ~)"
    assert _state(ws, tid)["decision"]["text"] == text
    assert f"\n\nDecision: {text}\n\n" in _body(ws, tid)
    (review,) = _titled(ws, "Review").values()
    assert f"Decision to record: {text}" in review["description"]
    assert "\x1b" not in review["description"]


def test_req359_bad_field_fails_attempt(workspace):
    ws, tid = _setup(workspace, {"text": "x" * 601})
    st = _state(ws, tid)
    assert st["attempts"] == 1 and "decision" not in st
    assert "Attempt with" in st["history"][-1] and "decision:" in st["history"][-1]
    assert not _titled(ws, "Review")
    assert not [i for i in ws.issues(REPO).values() if i.get("issue_type") == "decision"]


@pytest.mark.parametrize("case", ["decision only", "no decision"])
def test_req361_decision_only(workspace, case):
    if case == "decision only":
        ws, tid = _setup(workspace, {"text": "Answers are in English"}, no_change=True)
        assert _git(ws, "rev-list", "--count", f"develop..{_branch(ws, tid)}") == "1"
        assert "Decision: Answers are in English" in _body(ws, tid)
        assert len(_titled(ws, "Review")) == 1
    else:
        ws, tid = _setup(workspace, None, no_change=True)
        issue = ws.issues(REPO)[tid]
        assert issue["status"] == "closed"
        assert issue["close_reason"].startswith("no change: already on ")
        assert not _titled(ws, "Review")
