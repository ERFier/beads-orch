"""A replanned bug runs as a mini change on `fix/replan-<bug>` and is merged once (REQ-521 to REQ-523)."""

from __future__ import annotations

import pytest

from tests.e2e.test_flow_change_integration import REPO, _configure, _git, _parents, _rev, _state

pytestmark = pytest.mark.component("change")


@pytest.fixture(autouse=True)
def _python_bd(monkeypatch):
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")


def test_req521_522_523_replan_mini_change_merges_once(workspace, monkeypatch):
    """REQ-521 to REQ-523: replan into two sub-tickets, build on fix/replan-<bug>, one merge."""
    monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
    ws = workspace()
    _configure(ws)
    # the replanner's wrapper gives sub-ticket .1 a narrowing goal before orch reads the result
    goal = "Goal: never removes human-task."
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            'exec agent -p \\"$1\\"',
            'case \\"$1\\" in *\\"failed repeatedly\\"*) agent -p \\"$1\\"; r=$?; '
            f'bd update \\"$ORCH_TICKET.1\\" -d \\"{goal}\\"; exit $r;; esac; '
            'exec agent -p \\"$1\\"',
        ),
        encoding="utf-8",
    )
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "goal wrapper", repo="sys")
    # the bug's gate is red until its branch holds the first sub-ticket's file: the split fixes it
    bug = ws.bd(REPO, "create", "Broken thing", "-t", "bug", "-l", "role:impl-simple")["id"]
    ws.bd(REPO, "update", bug, "--set-metadata", f"test=test -f fake-change-{bug}.1.txt")
    branch = f"fix/replan-{bug}"
    key = f"{REPO}:replan/{bug}"
    develop = _rev(ws, "develop")

    out = ""
    for _ in range(12):  # the bug escalates to a replan, which splits it
        out += ws.orch("run", "--once")
        if any(x["title"].startswith("Sub 1 of") for x in ws.issues(REPO).values()):
            break
    assert "escalated impl-complex → replan" in out
    subs = sorted(i for i, x in ws.issues(REPO).items() if x["title"].startswith("Sub "))
    assert len(subs) == 2

    # REQ-521: the record exists with both sub-tickets
    rec = _state(ws)["specs"][key]
    assert rec["format"] == "replan" and rec["epic"] == bug
    assert set(rec["tickets"]) >= set(subs)

    # REQ-522: both sub-tickets merge into the fix branch, no approval, develop unchanged
    for _ in range(15):
        out += ws.orch("run", "--once")
        issues = ws.issues(REPO)
        if all(issues[s]["status"] == "closed" for s in subs):
            break
    assert all(ws.issues(REPO)[s]["status"] == "closed" for s in subs)
    assert _rev(ws, "develop") == develop
    assert _git(ws, "log", "--first-parent", "--format=%s", branch).count(f"into {branch}") == 2
    for s in subs:
        assert _git(ws, "show", f"{branch}:fake-change-{s}.txt").strip() == s

    # the bug's final run starts from the fix branch and waits for approval
    for _ in range(10):
        out += ws.orch("run", "--once")
        if "ready-to-merge" in ws.issues(REPO)[bug]["labels"]:
            break
    assert "ready-to-merge" in ws.issues(REPO)[bug]["labels"]
    own = _state(ws)["tickets"][f"{REPO}:{bug}"]["branch"]
    assert _git(ws, "merge-base", "--is-ancestor", branch, own) == ""
    assert _rev(ws, "develop") == develop

    # REQ-523: one approval, one merge commit holding all the work; branch gone, record done
    ws.approve_and_run(bug)
    # on develop's own line, exactly one commit, a merge; the sub-ticket merges ride inside it
    assert _git(ws, "rev-list", "--first-parent", "--count", f"{develop}..develop") == "1"
    assert (
        _git(ws, "rev-list", "--first-parent", "--merges", "--count", f"{develop}..develop") == "1"
    )
    assert len(_parents(ws, "develop")) == 2
    for s in subs:
        assert _git(ws, "show", f"develop:fake-change-{s}.txt").strip() == s
    assert _git(ws, "branch", "--list", branch) == ""
    assert ws.issues(REPO)[bug]["status"] == "closed"
    assert _state(ws)["specs"][key]["done"]

    # the bug's final run and its review saw the closed sub-ticket's goal as the replanned scope
    sessions = [f.read_text(encoding="utf-8") for f in (ws.root / "prompts").glob("*.txt")]
    scoped = [t for t in sessions if "\n## Replanned scope\n" in t and t.startswith("You are")]
    assert any("**code reviewer**" in t.split("\n", 1)[0] for t in scoped)
    assert any("**code reviewer**" not in t.split("\n", 1)[0] for t in scoped)
    for t in scoped:
        assert f"- {subs[0]}: Sub 1 of {bug} | {goal}" in t
        assert f"# Ticket {bug}:" in t
