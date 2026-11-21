"""A ticket reparented under a change epic is a member of that change (beads-orch-cx32s).

Runs `orch` against the fake bd and a temporary git repository: an existing ticket is moved
under the change's epic with `bd update --parent`, then dispatched and merged by the loop.
A ticket its change cannot take is held: one question, needs-human, no worktree, no merge.
"""

from __future__ import annotations

import json
import os
import subprocess

from tests.e2e.test_flow_change_integration import (
    BRANCH,
    KEY,
    REPO,
    _configure,
    _git,
    _plan,
    _rev,
    _state,
)
from tests.e2e.test_openspec import change_epic

SECOND = "csaf-toolkit:openspec/changes/second-change"
SECOND_BRANCH = "feature/second-change"


def _standalone(ws, parent=None) -> str:
    extra = ["--parent", parent] if parent else []
    return ws.bd(
        REPO,
        "create",
        "Round-2 fix",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true",
        *extra,
    )["id"]


def _questions_of(ws, tid):
    return [
        i
        for i, x in ws.issues(REPO).items()
        if x["title"].startswith("Question:") and tid in x["title"]
    ]


def _edit_state(ws, edit):
    path = ws.sys / ".orchestra" / "state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    edit(state)
    path.write_text(json.dumps(state), encoding="utf-8")


def _advance_integration_branch(ws):
    """Let the loop merge the first member, so the integration tip differs from develop."""
    for _ in range(30):
        ws.orch("run", "--once", "--max", "1")
        if any(
            x["status"] == "closed" and x["title"].startswith("Implement spec task")
            for x in ws.issues(REPO).values()
        ):
            break
    else:
        raise AssertionError("no member was merged")
    tip = _rev(ws, BRANCH)
    assert tip != _rev(ws, "develop")
    return tip


def _foreign_branch(ws, branch):
    """A branch orch did not create, one commit ahead of develop: the change blocks on it."""
    tree = _git(ws, "rev-parse", "develop^{tree}")
    who = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
    sha = _git(ws, *who, "commit-tree", tree, "-p", "develop", "-m", "Foreign")
    _git(ws, "branch", branch, sha)


def _record_starts(ws):
    """Make the fake agent record the HEAD of its worktree when it starts, before any merge
    preparation can move the branch: one `<branch>.head` file per ticket branch."""
    heads = ws.root / "starts"
    heads.mkdir(exist_ok=True)
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    probe = f"git rev-parse HEAD >> {heads}/$(git rev-parse --abbrev-ref HEAD | tr / _).head; "
    assert "exec agent -p" in text
    path.write_text(text.replace("exec agent -p", probe + "exec agent -p"), encoding="utf-8")
    _git(ws, "commit", "-qam", "Record starts", repo="sys")


def _start_of(ws, branch) -> str:
    """The commit the ticket's worktree was at when its agent first ran."""
    heads = ws.root / "starts" / (branch.replace("/", "_") + ".head")
    return heads.read_text(encoding="utf-8").split()[0]


def _is_ancestor(ws, older, newer) -> bool:
    return (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", older, newer],
            cwd=ws.root / REPO,
            check=False,
        ).returncode
        == 0
    )


def _branch_of(ws, tid):
    return _state(ws)["tickets"][f"{REPO}:{tid}"]["branch"]


def _merge_of(ws, branch, into):
    """The merge commit of `branch` on `into` (the ticket branch is deleted after the merge)."""
    log = _git(ws, "log", "--first-parent", "--format=%H %s", into)
    hits = [
        x.split()[0] for x in log.splitlines() if x.endswith(f"Merge branch '{branch}' into {into}")
    ]
    assert len(hits) == 1, log
    return hits[0]


def _run_until_closed(ws, tid, rounds=30):
    for _ in range(rounds):
        ws.orch("run", "--once", "--max", "1")
        if ws.issues(REPO)[tid]["status"] == "closed":
            return
    raise AssertionError(f"{tid} was not merged")


def _no_branch(ws, tid):
    entry = _state(ws).get("tickets", {}).get(f"{REPO}:{tid}", {})
    assert not entry.get("branch")


def test_reparented_ticket_is_based_on_the_integration_tip_and_merges_there(workspace):
    ws = workspace()
    _configure(ws)
    _record_starts(ws)
    _plan(ws)
    tip = _advance_integration_branch(ws)
    develop = _rev(ws, "develop")
    tid = _standalone(ws)
    assert tid not in _state(ws)["specs"][KEY]["tickets"]
    ws.bd(REPO, "update", tid, "--parent", change_epic(ws))
    _run_until_closed(ws, tid)
    assert tid in _state(ws)["specs"][KEY]["tickets"]
    branch = _branch_of(ws, tid)
    merge = _merge_of(ws, branch, BRANCH)
    assert _is_ancestor(ws, tip, f"{merge}^2")  # the ticket branch contains the tip
    start = _start_of(ws, branch)  # dispatch, before the merge preparation synchronized anything
    assert _is_ancestor(ws, tip, start)
    assert start != develop
    assert _rev(ws, "develop") == develop  # the change merges later, not the member


def _finish_change(state):
    state["specs"][KEY]["done"] = True  # the change cannot take a ticket any more


def _held_after_three_passes(ws, tid):
    for _ in range(3):
        ws.orch("run", "--once")
    row = ws.issues(REPO)[tid]
    assert "needs-human" in row["labels"]
    assert len(_questions_of(ws, tid)) == 1
    assert row["status"] != "closed"
    _no_branch(ws, tid)
    assert _git(ws, "branch", "--list", f"*{tid}*") == ""


def test_membership_that_cannot_be_resolved_asks_once_and_sets_needs_human(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    ws.orch("run", "--once", "--max", "1")  # the plan ticket runs and files the member tickets
    tid = _standalone(ws)
    ws.bd(REPO, "update", tid, "--parent", change_epic(ws))
    _edit_state(ws, _finish_change)
    develop = _rev(ws, "develop")
    _held_after_three_passes(ws, tid)
    assert tid not in _state(ws)["specs"][KEY]["tickets"]
    assert _rev(ws, "develop") == develop


def test_recorded_member_of_a_blocked_change_is_held_once_across_passes(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    _foreign_branch(ws, BRANCH)
    for _ in range(2):
        ws.orch("run", "--once", "--max", "1")
    assert _state(ws)["specs"][KEY].get("blocked")
    tid = _standalone(ws, parent=change_epic(ws))
    _edit_state(ws, lambda st: st["specs"][KEY]["tickets"].__setitem__(tid, []))
    assert tid in _state(ws)["specs"][KEY]["tickets"]
    _held_after_three_passes(ws, tid)


def _second_change(ws):
    """A second integration change: its epic ticket, a record copied from the first, and its
    branch one commit ahead of develop. Returns (epic, tip of the second branch)."""
    epic = ws.bd(REPO, "create", "Change second-change", "-t", "epic")["id"]
    tree = _git(ws, "rev-parse", "develop^{tree}")
    who = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
    tip = _git(ws, *who, "commit-tree", tree, "-p", "develop", "-m", "Second tip")
    _git(ws, "branch", SECOND_BRANCH, tip)

    def edit(state):
        rec = dict(state["specs"][KEY])
        rec.update(
            {
                "epic": epic,
                "change_ticket": epic,
                "tickets": {},
                "integration_branch": SECOND_BRANCH,
            }
        )
        rec.pop("open_plan", None)
        state["specs"][SECOND] = rec

    _edit_state(ws, edit)
    return epic, tip


def test_ticket_with_old_epic_prefix_reparented_under_another_change_uses_that_change(workspace):
    ws = workspace()
    _configure(ws)
    _record_starts(ws)
    _plan(ws)
    ws.orch("run", "--once", "--max", "1")  # the plan ticket runs and files the member tickets
    old = change_epic(ws)
    second, second_tip = _second_change(ws)
    tid = _standalone(ws, parent=old)
    assert tid.startswith(old + ".")  # the id prefix names the first change's epic
    ws.bd(REPO, "update", tid, "--parent", second)
    develop = _rev(ws, "develop")
    _run_until_closed(ws, tid)
    specs = _state(ws)["specs"]
    assert tid in specs[SECOND]["tickets"]
    assert tid not in specs[KEY]["tickets"]
    branch = _branch_of(ws, tid)
    start = _start_of(ws, branch)  # at dispatch: the second change's tip, not develop or the first
    assert _is_ancestor(ws, second_tip, start)
    assert start != develop
    _merge_of(ws, branch, SECOND_BRANCH)
    first_log = (
        _git(ws, "log", "--format=%s", BRANCH) if _git(ws, "branch", "--list", BRANCH) else ""
    )
    assert f"Merge branch '{branch}'" not in first_log  # the first change got nothing
    assert _rev(ws, "develop") == develop


STALE_HOOK = """\
import os, subprocess
from beads_orch.app import gitops

_real = gitops.do_merge


def do_merge(db, tid, s, target=None, **k):
    spec = os.environ.pop("ORCH_TEST_REPARENT", "")
    if spec and spec.split(":")[0] == tid and target == "develop":
        _, epic, beads = spec.split(":", 2)
        env = os.environ | {"BEADS_DIR": beads}
        subprocess.run(
            ["bd", "update", tid, "--parent", epic], env=env, check=True, capture_output=True
        )
        open(os.environ["ORCH_TEST_REPARENT_MARK"], "w").close()
    return _real(db, tid, s, target, **k)


gitops.do_merge = do_merge
"""


def test_queued_merge_with_a_stale_develop_target_merges_into_the_integration_branch(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    _advance_integration_branch(ws)  # the integration branch exists, as after the first member
    tid = _standalone(ws)
    develop = _rev(ws, "develop")
    for _ in range(30):  # approval is required on develop: the ticket waits there
        ws.orch("run", "--once", "--max", "1")
        if "ready-to-merge" in ws.issues(REPO)[tid]["labels"]:
            break
    else:
        raise AssertionError(f"{tid} never waited for its merge")
    branch = _branch_of(ws, tid)
    ws.orch("approve", tid)  # the merge queue now holds target=develop for it
    hook = tmp_path / "stale-hook"
    hook.mkdir()
    (hook / "sitecustomize.py").write_text(STALE_HOOK, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", f"{hook}{os.pathsep}{os.environ['PYTHONPATH']}")
    mark = tmp_path / "reparented"
    monkeypatch.setenv("ORCH_TEST_REPARENT_MARK", str(mark))
    beads = str(ws.root / REPO / ".beads")
    # the ticket moves under the change after the queue took target=develop, before do_merge
    monkeypatch.setenv("ORCH_TEST_REPARENT", f"{tid}:{change_epic(ws)}:{beads}")
    _run_until_closed(ws, tid)
    assert mark.exists()  # the reparent happened inside do_merge(target="develop")
    _merge_of(ws, branch, BRANCH)
    assert tid in _state(ws)["specs"][KEY]["tickets"]
    assert f"Merge branch '{branch}'" not in _git(ws, "log", "--format=%s", "develop")
    assert _rev(ws, "develop") == develop
