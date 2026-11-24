"""No Beads label, and no agent removing one, decides the change security review (REQ-131 (e))."""

from __future__ import annotations

import tomllib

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

pytestmark = pytest.mark.component("change")

LABEL = "security-sensitive"
MODES = pytest.mark.parametrize("approval", ["false", '"policy"'])
REVIEW = "Security review of change"
FIXES = "Plan fixes for the security findings"


def _setup(ws, approval="false", role=True, integration=True):
    """The change flow with require_approval false or "policy" and the role set or empty."""
    _configure(ws, integration=integration, approval=False)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    # the csaf-toolkit repo's block (the first require_approval line belongs to [repos.sys])
    tail = ("integration_branches = true\n" if integration else "") + "test_command"
    assert text.count("require_approval = false\n" + tail) == 1
    text = text.replace(
        "require_approval = false\n" + tail, f"require_approval = {approval}\n" + tail
    )
    if not role:
        text = text.replace('security_review_role = "security-review"', 'security_review_role = ""')
    toml.write_text(text, encoding="utf-8")
    repo_table = tomllib.loads(text)["repos"][REPO]
    assert repo_table["require_approval"] == (False if approval == "false" else "policy")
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


WAITED = []  # per pass: (node, change_merge, a review is open)


def _drive(ws, each=None, rounds=150):
    """Passes of one ticket each until the change is done; approve a waiting epic.
    `each` runs before every pass; WAITED records what the change did while a review was open."""
    WAITED.clear()
    for _ in range(rounds):
        if each:
            each()
        ws.orch("run", "--once", "--max", "1")
        rec = _state(ws)["specs"][KEY]
        open_review = any(x["status"] != "closed" for x in _titled(ws, REVIEW).values())
        WAITED.append((rec.get("node"), rec.get("change_merge"), open_review))
        ws.approve_all(merge=True)
        if _state(ws)["specs"][KEY].get("done"):
            return
    raise AssertionError("the change never finished")


def _assert_reviewed(ws, rounds=1):
    # the change sat at security-review, its merge not done, before the reviews closed
    held = [w for w in WAITED if w[0] == "security-review"]
    assert held and all(w[1] != "merged" for w in held), WAITED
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
def test_req131_e_label_on_a_mini_change_not_due(workspace, monkeypatch, approval):
    """A labelled replanned bug (a MiniChange with an integration branch) keeps the per-ticket
    swap and gets no change security review."""
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    ws = workspace()
    _setup(ws, approval)
    # the replanner's wrapper labels both sub-tickets before orch reads the result
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    wrapped = text.replace(
        'exec agent -p \\"$1\\"',
        'case \\"$1\\" in *\\"failed repeatedly\\"*) agent -p \\"$1\\"; r=$?; '
        f'for n in 1 2; do bd label add \\"$ORCH_TICKET.$n\\" {LABEL}; done; exit $r;; esac; '
        'exec agent -p \\"$1\\"',
    )
    assert wrapped != text
    toml.write_text(wrapped, encoding="utf-8")
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "label wrapper", repo="sys")
    bug = ws.bd(REPO, "create", "Broken thing", "-t", "bug", "-l", "role:impl-simple")["id"]
    ws.bd(REPO, "update", bug, "--set-metadata", f"test=test -f fake-change-{bug}.1.txt")
    key = f"{REPO}:replan/{bug}"
    nodes = set()
    for _ in range(40):
        ws.orch("run", "--once")
        ws.approve_all(merge=True)
        rec = _state(ws)["specs"].get(key, {})
        nodes.add(rec.get("node"))
        if rec.get("done"):
            break
    rec = _state(ws)["specs"][key]
    assert rec["done"] is True and rec["integration_branch"] == f"fix/replan-{bug}"
    assert "security-review" not in nodes and rec.get("security_review") is None
    assert _titled(ws, REVIEW) == {}
    issues = ws.issues(REPO)
    subs = sorted(i for i, x in issues.items() if x["title"].startswith("Sub "))
    assert len(subs) == 2
    for s in subs:
        assert LABEL in issues[s]["labels"]
        review = issues[f"{s}.1"]  # the per-ticket review is the security review (REQ-705)
        assert review["title"] == f"Review {issues[s]['title']}"
        assert "role:security-review" in review["labels"]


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
