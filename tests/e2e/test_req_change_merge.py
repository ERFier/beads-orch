"""The change merge against REQ-106, REQ-101 and REQ-102 (ADR-0019), end to end with the fakes.

`git` on PATH is a recorder that logs every call and can inject a human's commit on develop.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

import pytest

from tests.e2e.test_flow_change_integration import (
    BRANCH,
    KEY,
    REPO,
    _configure,
    _drive_to_epic,
    _epic,
    _git,
    _parents,
    _plan,
    _rev,
    _state,
)

pytestmark = pytest.mark.component("change")

REAL_GIT = shutil.which("git")
SEP, REC = "\x1f", "\x1e"
HEX40 = re.compile(r"^[0-9a-f]{40}$")

WRAPPER = r"""#!/bin/sh
printf '%s\036' "$PWD$(printf '\037')$(printf '\037%s' "$@")" >> "@LOG@"
if [ "$1" = update-ref ] && [ -e "@CTL@/inject" ]; then
  for a in "$@"; do
    if [ "$a" = refs/heads/develop ]; then
      if [ "$(cat "@CTL@/inject")" = once ]; then rm -f "@CTL@/inject"; fi
      n=$("@GIT@" commit-tree 'develop^{tree}' -p develop -m "human commit")
      "@GIT@" update-ref refs/heads/develop "$n"
      break
    fi
  done
fi
exec "@GIT@" "$@"
"""


class Calls:
    def __init__(self, path):
        self.path = path

    def all(self):
        if not self.path.exists():
            return []
        out = []
        for rec in self.path.read_text(encoding="utf-8").split(REC):
            if not rec.strip("\n"):
                continue
            cwd, _, rest = rec.lstrip("\n").partition(SEP)
            out.append((cwd, rest.split(SEP)[1:]))
        return out

    def args(self, *prefix):
        return [a for _, a in self.all() if a[: len(prefix)] == list(prefix)]


@pytest.fixture
def calls(tmp_path, monkeypatch):
    """Put a recording git wrapper first on PATH; return the call log and the control dir."""
    real = shutil.which("git")
    ctl = tmp_path / "ctl"
    ctl.mkdir()
    shim = tmp_path / "shim"
    shim.mkdir()
    log = tmp_path / "git-calls.log"
    script = shim / "git"
    script.write_text(
        WRAPPER.replace("@LOG@", str(log)).replace("@CTL@", str(ctl)).replace("@GIT@", real),
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}:{os.environ['PATH']}")
    c = Calls(log)
    c.ctl = ctl
    return c


def _setup(ws, calls, *, approval=True, gate_extra=""):
    """A planned change; the gate logs `<tree>` per run and honours the flag files."""
    calls.path.unlink(missing_ok=True)  # the fixture's own git calls are not orch's
    glog = ws.root / "gate.log"
    gate = f'git rev-parse "HEAD^{{tree}}" >> "{glog}"; {gate_extra}true'
    _configure(ws, approval=approval, gate=gate)
    _plan(ws)
    # the main checkout leaves develop, so every ref move is an update-ref (REQ-103)
    subprocess.run([REAL_GIT, "switch", "-q", "-c", "human-work"], cwd=ws.root / REPO, check=True)
    return glog


def _gate_trees(glog):
    return glog.read_text(encoding="utf-8").split() if glog.exists() else []


def _approve_flow(ws, calls, **kw):
    glog = _setup(ws, calls, **kw)
    develop = _rev(ws, "develop")
    epic = _drive_to_epic(ws)
    return glog, develop, epic


# ---- REQ-106 --------------------------------------------------------------------------------


def test_req106_a_one_approval_one_merge_commit_one_gate(workspace, calls):
    ws = workspace()
    glog, develop, epic = _approve_flow(ws, calls)
    eid = epic["id"]
    assert _rev(ws, "develop") == develop
    assert epic["status"] != "closed" and "ready-to-merge" in epic["labels"]
    head = _rev(ws, BRANCH)
    runs_before = len(_gate_trees(glog))

    out = ws.approve_and_run(eid)

    assert f"merged into {REPO}/develop" in out
    assert _git(ws, "rev-list", "--count", "--first-parent", f"{develop}..develop") == "1"
    assert _parents(ws, "develop") == [develop, head]
    tree = _git(ws, "rev-parse", f"{head}^{{tree}}")
    assert _git(ws, "rev-parse", "develop^{tree}") == tree
    assert len(_gate_trees(glog)) - runs_before == 1
    assert ws.issues(REPO)[eid]["status"] == "closed"
    assert _state(ws)["specs"][KEY]["change_merge"] == "merged"

    # a second approve of the merged change merges nothing and runs no gate
    merged = _rev(ws, "develop")
    runs = len(_gate_trees(glog))
    out = ws.orch("approve", eid, check=False)
    assert "not ready to merge" in out
    assert _rev(ws, "develop") == merged
    assert len(_gate_trees(glog)) == runs
    assert _git(ws, "rev-list", "--count", "--first-parent", f"{develop}..develop") == "1"


def test_req106_b_failing_change_gate_merges_nothing(workspace, calls):
    ws = workspace()
    flag = ws.root / "fail-change-gate"
    _setup(
        ws,
        calls,
        gate_extra=f'if [ -e "{flag}" ]; then echo "FAILED tests/t.py::t"; exit 1; fi; ',
    )
    develop = _rev(ws, "develop")
    eid = _drive_to_epic(ws)["id"]
    statuses = {i: x["status"] for i, x in ws.issues(REPO).items() if i != eid}
    flag.write_text("x", encoding="utf-8")

    ws.approve_and_run(eid)

    after = ws.issues(REPO)
    assert _rev(ws, "develop") == develop
    assert {"ready-to-merge", "needs-human"} <= set(after[eid]["labels"])
    assert after[eid]["status"] != "closed"
    assert {i: x["status"] for i, x in after.items() if i != eid} == statuses
    assert _state(ws)["specs"][KEY]["change_merge"] != "merged"
    assert _git(ws, "branch", "--list", BRANCH)
    assert not any(a[:2] == ["branch", "-D"] and BRANCH in a for a in calls.args("branch"))


def test_req106_d_head_moved_after_the_gate_is_moved(workspace, calls):
    ws = workspace()
    flag = ws.root / "move-head"
    move = (
        f'if [ -e "{flag}" ]; then n=$(git commit-tree "HEAD^{{tree}}" -p HEAD -m late); '
        f"git update-ref refs/heads/{BRANCH} $n; fi; "
    )
    _setup(ws, calls, gate_extra=move)
    develop = _rev(ws, "develop")
    eid = _drive_to_epic(ws)["id"]
    flag.write_text("x", encoding="utf-8")

    out = ws.approve_and_run(eid)

    after = ws.issues(REPO)[eid]
    assert _rev(ws, "develop") == develop
    assert "ready-to-merge" in after["labels"] and after["status"] != "closed"
    assert "needs-human" not in after["labels"]
    assert "moved" in out
    assert _state(ws)["specs"][KEY]["change_merge"] != "merged"
    assert _git(ws, "branch", "--list", BRANCH)


def test_req106_e_without_required_approval_merges_after_one_gate(workspace, calls):
    ws = workspace()
    glog = _setup(ws, calls, approval=False)
    develop = _rev(ws, "develop")
    for _ in range(30):
        ws.orch("run", "--once")
        if _state(ws)["specs"][KEY].get("done"):
            break
    rec = _state(ws)["specs"][KEY]
    assert rec["done"] is True and rec["change_merge"] == "merged"
    assert ws.issues(REPO)[rec["epic"]]["status"] == "closed"
    assert _git(ws, "rev-list", "--count", "--first-parent", f"{develop}..develop") == "1"
    final_tree = _git(ws, "rev-parse", "develop^{tree}")
    # the archive ticket's merge gate into feature/x + the one change gate
    assert _gate_trees(glog).count(final_tree) == 2
    assert _gate_trees(glog)[-1] == final_tree


# ---- REQ-101 --------------------------------------------------------------------------------


def _full_flow(ws, calls):
    glog, develop, epic = _approve_flow(ws, calls)
    # a human commit on develop (real git, not recorded): the next pass syncs it into the branch
    repo = ws.root / REPO
    n = subprocess.run(
        [REAL_GIT, "commit-tree", "develop^{tree}", "-p", "develop", "-m", "human"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    subprocess.run([REAL_GIT, "update-ref", "refs/heads/develop", n], cwd=repo, check=True)
    ws.orch("run", "--once")  # the pass syncs the human commit before the approval
    ws.approve_and_run(epic["id"])
    return epic["id"]


def test_req101_a_f_the_full_flow_moves_only_orchs_targets_and_deletes_the_branch_once(
    workspace, calls
):
    ws = workspace()
    _full_flow(ws, calls)
    # only orch's targets move, by compare-and-swap
    updates = calls.args("update-ref")
    assert updates
    seen = set()
    for a in updates:
        refs = [x for x in a if x.startswith("refs/heads/")]
        ids = [x for x in a if HEX40.match(x)]
        assert refs in (["refs/heads/develop"], [f"refs/heads/{BRANCH}"]), a
        assert len(ids) == 2, a
        seen.update(refs)
    # the per-pass sync moves the branch; develop may then be reached by a fast-forward instead
    assert f"refs/heads/{BRANCH}" in seen and seen <= {"refs/heads/develop", f"refs/heads/{BRANCH}"}
    assert any(f"orch: merge develop into {BRANCH}" in a for a in updates)
    # no force, reset, push or checkout of the main checkout
    wt_root = str(ws.root / ".orch-worktrees")
    main = str(ws.root / REPO)
    for cwd, a in calls.all():
        assert "push" not in a[:1], a
        if a[:1] == ["reset"]:
            # `reset --hard` only cleans a ticket worktree (archive, reviewer); never a ref move
            assert a == ["reset", "--hard"] and cwd.startswith(wt_root), (cwd, a)
        assert a[:2] != ["branch", "-f"] and not (a[:1] == ["branch"] and "--force" in a), a
        if a[:1] == ["checkout"] or a[:1] == ["switch"]:
            assert cwd != main, (cwd, a)
        if "-f" in a or "--force" in a:
            if a[:2] == ["checkout", "-f"]:
                # an orch-owned worktree or snapshot clone is reset to a detached base
                owned = (wt_root, str(ws.root / ".orch-snapshot"))
                assert "--detach" in a and cwd.startswith(owned), (cwd, a)
                continue
            assert a[:3] == ["worktree", "remove", "--force"], a
            assert a[3].startswith(wt_root) and f"/{REPO}/" in a[3], a
    # the integration branch is deleted once, after the last move of develop
    allc = [a for _, a in calls.all()]
    deletes = [n for n, a in enumerate(allc) if a[:2] == ["branch", "-D"] and BRANCH in a]
    assert len(deletes) == 1
    assert allc[deletes[0]] == ["branch", "-D", BRANCH]
    develop_updates = [
        n for n, a in enumerate(allc) if a[:1] == ["update-ref"] and "refs/heads/develop" in a
    ]
    assert not develop_updates or develop_updates[-1] < deletes[0]
    assert _git(ws, "branch", "--list", BRANCH) == ""


# ---- REQ-102 --------------------------------------------------------------------------------


def test_req102_a_human_commit_on_develop_is_kept_and_the_change_merge_retries(workspace, calls):
    ws = workspace()
    _setup(ws, calls)
    develop = _rev(ws, "develop")
    eid = _drive_to_epic(ws)["id"]
    (calls.ctl / "inject").write_text("once", encoding="utf-8")

    out = ws.approve_and_run(eid)

    assert f"merged into {REPO}/develop" in out
    assert not (calls.ctl / "inject").exists()
    human = _git(ws, "log", "--format=%H %s", "--all", "--grep=human commit").split()[0]
    assert _git(ws, "merge-base", "--is-ancestor", human, "develop") == ""
    assert _git(ws, "rev-parse", "develop^1") == human
    assert _parents(ws, "develop")[0] == human
    assert _git(ws, "merge-base", "--is-ancestor", develop, human) == ""
    assert ws.issues(REPO)[eid]["status"] == "closed"
    # first parents since the start: the human's commit, then the one change merge
    assert _git(ws, "rev-list", "--count", "--first-parent", f"{develop}..develop") == "2"
    assert _git(ws, "branch", "--list", BRANCH) == ""


def test_req102_second_move_keeps_the_hold_without_needs_human(workspace, calls):
    ws = workspace()
    _setup(ws, calls)
    eid = _drive_to_epic(ws)["id"]
    (calls.ctl / "inject").write_text("always", encoding="utf-8")

    ws.approve_and_run(eid)

    after = ws.issues(REPO)[eid]
    assert after["status"] != "closed"
    assert "ready-to-merge" in after["labels"] and "needs-human" not in after["labels"]
    assert _state(ws)["specs"][KEY]["change_merge"] != "merged"
    assert _git(ws, "branch", "--list", BRANCH)
    assert _epic(ws) == eid


# ---- an unarchived change is not merged ------------------------------------------------------


def test_change_merge_is_held_while_the_folder_is_unarchived_without_an_archive_ticket(
    workspace, calls, tmp_path
):
    """The record has no archive ticket and the folder is on the integration branch: the change
    merge holds (kind `archive`); with an archive ticket below the epic it goes on."""
    ws = workspace()
    _setup(ws, calls)
    develop = _rev(ws, "develop")
    eid = _drive_to_epic(ws)["id"]
    # the state of event-reactions: folder on the branch, no archive ticket
    wt = tmp_path / "wt"
    _git(ws, "worktree", "add", "-q", "--detach", str(wt), BRANCH)
    folder = wt / KEY.split(":", 1)[1]
    folder.mkdir(parents=True)
    (folder / "proposal.md").write_text("# Proposal\n", encoding="utf-8")
    for args in (["add", "."], ["commit", "-qm", "Unarchive"]):
        subprocess.run([REAL_GIT, *args], cwd=wt, check=True, capture_output=True)
    n = subprocess.run(
        [REAL_GIT, "rev-parse", "HEAD"], cwd=wt, check=True, capture_output=True, text=True
    ).stdout.strip()
    _git(ws, "update-ref", f"refs/heads/{BRANCH}", n)
    _git(ws, "worktree", "remove", "--force", str(wt))
    db = ws.root / REPO / ".beads" / "db.json"
    data = json.loads(db.read_text(encoding="utf-8"))
    archive = next(i for i, x in data["i"].items() if x["title"].startswith("Archive"))
    title = data["i"][archive]["title"]
    data["i"][archive]["title"] = "Something else"
    db.write_text(json.dumps(data), encoding="utf-8")
    state_file = ws.sys / ".orchestra" / "state.json"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    state["specs"][KEY].pop("archive_ticket", None)
    state["specs"][KEY].pop("archive_node", None)
    state_file.write_text(json.dumps(state), encoding="utf-8")

    out = ws.approve_and_run(eid)

    assert _rev(ws, "develop") == develop
    assert "still unarchived" in out and "no archive ticket" in out
    assert _state(ws)["specs"][KEY]["change_merge"] != "merged"

    data = json.loads(db.read_text(encoding="utf-8"))
    data["i"][archive]["title"] = title  # the archive ticket exists again
    db.write_text(json.dumps(data), encoding="utf-8")
    ws.bd(REPO, "label", "remove", eid, "needs-human")
    ws.approve_and_run(eid)

    assert _rev(ws, "develop") != develop
