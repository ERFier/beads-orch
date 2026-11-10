"""No Beads label, and no agent removing one, decides the change security review (REQ-131 (e))."""

from __future__ import annotations

import pytest

from tests.e2e.test_flow_change_integration import (
    KEY,
    REPO,
    _configure,
    _git,
    _plan,
    _state,
    _titled,
)

LABEL = "security-sensitive"
MODES = pytest.mark.parametrize("approval", ["false", '"policy"'])
REVIEW = "Security review of change"
FIXES = "Plan fixes for the security findings"


def _setup(ws, approval="false", role=True, integration=True):
    """The change flow with require_approval false or "policy" and the role set or empty."""
    _configure(ws, integration=integration, approval=False)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    text = text.replace("require_approval = false\n", f"require_approval = {approval}\n", 1)
    if not role:
        text = text.replace('security_review_role = "security-review"', 'security_review_role = ""')
    toml.write_text(text, encoding="utf-8")
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Approval mode", "--allow-empty", repo="sys")


def _hook(tmp_path, name, body):
    path = tmp_path / f"{name}.py"
    path.write_text(
        "import subprocess\n"
        "def bd(*x):\n"
        "    return subprocess.run(['bd', *x, '--json'], capture_output=True, text=True)\n"
        f"{body}\n",
        encoding="utf-8",
    )
    return path


def _members(ws):
    return _titled(ws, "Implement spec task")


def _epic(ws):
    return _state(ws)["specs"].get(KEY, {}).get("epic") or ""


def _drive(ws, each=None, rounds=150):
    """Passes of one ticket each until the change is done; approve a waiting epic.
    `each` runs before every pass."""
    for _ in range(rounds):
        if each:
            each()
        ws.orch("run", "--once", "--max", "1")
        ws.approve_all(merge=True)
        if _state(ws)["specs"][KEY].get("done"):
            return
    raise AssertionError("the change never finished")


def _assert_reviewed(ws, rounds=1):
    assert _state(ws)["specs"][KEY]["change_merge"] == "merged"
    reviews = _titled(ws, REVIEW)
    assert len(reviews) == rounds
    assert all(x["status"] == "closed" for x in reviews.values())
    last = max(int(i.rsplit(".", 1)[1]) for i in reviews)
    archive = [i for i, x in ws.issues(REPO).items() if x["title"].startswith("Archive")]
    assert len(archive) == 1 and int(archive[0].rsplit(".", 1)[1]) > last


@pytest.mark.req("REQ-131")
@MODES
def test_req131_e_no_label_at_all(workspace, approval):
    ws = workspace()
    _setup(ws, approval)
    _plan(ws)
    _drive(ws)
    assert all(LABEL not in x["labels"] for x in ws.issues(REPO).values())
    _assert_reviewed(ws)


@pytest.mark.req("REQ-131")
@MODES
def test_req131_e_member_removes_the_label(workspace, tmp_path, approval):
    ws = workspace()
    _setup(ws, approval)
    _plan(ws)
    state = {"a": None, "b": None}

    def each():
        issues = ws.issues(REPO)
        members = sorted(_members(ws))
        fresh = [i for i in members if issues[i]["status"] == "open" and f"{i}.1" not in issues]
        if state["a"] is None and members and len(fresh) == len(members):
            # A carries the label; B waits for A to merge into the integration branch, and its
            # run then removes the label from A and from the epic
            a, b = fresh[:2]
            hook = _hook(
                tmp_path,
                "remove",
                f"for t in ({a!r}, {_epic(ws)!r}):\n    bd('label', 'remove', t, {LABEL!r})\n",
            )
            ws.bd(REPO, "label", "add", a, LABEL)
            ws.bd(REPO, "label", "add", _epic(ws), LABEL)
            ws.bd(REPO, "dep", "add", b, a)
            ws.bd(REPO, "update", b, "-d", f"{issues[b]['description']}\nFAKE_HOOK: {hook}")
            state.update(a=a, b=b)

    _drive(ws, each)
    assert state["a"] and state["b"]
    issues = ws.issues(REPO)
    assert LABEL not in issues[state["a"]]["labels"]
    assert LABEL not in issues[_epic(ws)]["labels"]
    _assert_reviewed(ws)


@pytest.mark.req("REQ-131")
@MODES
def test_req131_e_fix_round_planner_removes_labels(workspace, tmp_path, monkeypatch, approval):
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "1")
    ws = workspace()
    _setup(ws, approval)
    _plan(ws)
    hooked = []

    def each():
        issues = ws.issues(REPO)
        planner = [i for i, x in _titled(ws, FIXES).items() if x["status"] == "open"]
        if planner and not hooked:
            hook = _hook(
                tmp_path,
                "strip",
                f"for t in ({_epic(ws)!r}, *{sorted(_members(ws))!r}):\n"
                f"    bd('label', 'remove', t, {LABEL!r})\n",
            )
            desc = issues[planner[0]]["description"]
            ws.bd(REPO, "update", planner[0], "-d", f"{desc}\nFAKE_HOOK: {hook}")
            hooked.append(planner[0])
        elif not hooked and _members(ws):
            for i in _members(ws):
                if LABEL not in issues[i]["labels"]:
                    ws.bd(REPO, "label", "add", i, LABEL)
            if LABEL not in issues[_epic(ws)]["labels"] and _epic(ws):
                ws.bd(REPO, "label", "add", _epic(ws), LABEL)

    _drive(ws, each)
    assert hooked
    _assert_reviewed(ws, rounds=2)
    assert len(_titled(ws, FIXES)) == 1


@pytest.mark.req("REQ-131")
@MODES
def test_req131_e_label_without_branch_not_due(workspace, approval):
    ws = workspace()
    _setup(ws, approval, integration=False)
    _plan(ws)
    labelled = False
    for _ in range(150):
        ws.orch("run", "--once", "--max", "1")
        if not labelled and _members(ws):
            for i in _members(ws):
                ws.bd(REPO, "label", "add", i, LABEL)
            labelled = True
        ws.approve_all(merge=True)
        if _state(ws)["specs"][KEY].get("done"):
            break
    assert labelled and _state(ws)["specs"][KEY].get("done") is True
    assert _titled(ws, REVIEW) == {}


@pytest.mark.req("REQ-131")
@MODES
def test_req131_e_label_on_a_mini_change_not_due(workspace, approval):
    ws = workspace()
    _setup(ws, approval)
    ws.orch("run", "--once")  # writes the state file
    epic = ws.bd(REPO, "create", "Mini change gate-fix", "-t", "bug", "-l", LABEL)["id"]
    st = _state(ws)
    st["specs"][f"{REPO}:replan/{epic}"] = {
        "format": "replan",
        "tickets": {},
        "tasks": {},
        "epic": epic,
        "integration": True,
    }
    import json

    (ws.sys / ".orchestra" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    for _ in range(4):
        ws.orch("run", "--once")
    assert _titled(ws, REVIEW) == {}
    assert _state(ws)["specs"][f"{REPO}:replan/{epic}"].get("security_review") is None


@pytest.mark.req("REQ-131")
@MODES
def test_req131_e_role_empty_not_due(workspace, approval):
    ws = workspace()
    _setup(ws, approval, role=False)
    _plan(ws)
    labelled = False
    for _ in range(150):
        ws.orch("run", "--once", "--max", "1")
        if not labelled and _members(ws):
            for i in [*_members(ws), _epic(ws)]:
                if i:
                    ws.bd(REPO, "label", "add", i, LABEL)
            labelled = True
        ws.approve_all(merge=True)
        if _state(ws)["specs"][KEY].get("done"):
            break
    assert labelled and _state(ws)["specs"][KEY].get("done") is True
    assert _state(ws)["specs"][KEY]["change_merge"] == "merged"
    assert _titled(ws, REVIEW) == {}
