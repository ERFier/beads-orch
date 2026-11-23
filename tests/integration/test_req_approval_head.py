"""REQ-130 (a)-(d): an automatic merge under "policy" merges only the decided head (ADR-0024).

In-process on real temporary repositories with the fake `bd`. Every Git call of `gitops` and
`approval` goes through one recorder, a hook sits between the decision and the merge gate, and
"the next pass" is a second `gitops.merge_or_hold` call followed by the merge queue
(`loop._merge_pending_ready`), the only place that merges (beads-orch-x6g9), on the same state dict.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.adapters.git import ops
from beads_orch.adapters.git import ops as git_ops
from beads_orch.app import approval, gitops
from beads_orch.app import gate as gates
from beads_orch.app.loop import merges as loop_merges
from beads_orch.platform.config import C
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_gitops import patch_vcs
from tests.integration.test_req_merge_mechanics import Recorder, commit, g, human_commit

pytestmark = pytest.mark.component("dispatch")

DB = "csaf-toolkit"
SPEC = f"{DB}:openspec/changes/x"


def _append(path, name, text):
    """Commit `name` in the checkout `path` (a ticket worktree) and return the new tip."""
    path = Path(path)
    (path / name).parent.mkdir(parents=True, exist_ok=True)
    return commit(path, name, text)


def _commit_on_branch(repo, branch, scratch, name, text):
    """Commit on a branch that has no checkout, through a scratch worktree."""
    g(repo, "worktree", "add", str(scratch), branch)
    try:
        (scratch / name).parent.mkdir(parents=True, exist_ok=True)
        return commit(scratch, name, text)
    finally:
        g(repo, "worktree", "remove", "--force", str(scratch))


@pytest.fixture
def env(workspace, tmp_path, monkeypatch):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    C.repos[DB]["require_approval"] = "policy"
    C.repos[DB]["adr_dir"] = "docs/adr"
    repo = ws.root / DB
    g(repo, "config", "commit.gpgsign", "false")
    g(repo, "checkout", "-qb", "docs/human")  # develop has no checkout: update-ref path
    rec = Recorder(gitops.git)
    monkeypatch.setattr("beads_orch.app.gitops.git", rec)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", rec)
    monkeypatch.setattr("beads_orch.app.gitops.git", rec)
    monkeypatch.setattr(adapters_git, "git", rec)
    monkeypatch.setattr(approval, "git", rec)
    merges, outcomes = [], []
    real_do_merge = gitops.do_merge

    def merge_into(real, branch, target, **kw):
        merges.append((branch, target))
        return real.merge_into(branch, target, **kw)

    def do_merge(*a, **k):
        r = real_do_merge(*a, **k)
        outcomes.append((k, r))
        return r

    patch_vcs(monkeypatch, merge_into=merge_into)
    monkeypatch.setattr(gitops, "do_merge", do_merge)
    monkeypatch.setattr("beads_orch.app.loop.merges.do_merge", do_merge)
    ran = []

    def run_gate(*a, **k):
        ran.append(a)
        return True, "", "code"

    monkeypatch.setattr(gates, "run_gate", run_gate)
    state = {"index": {}, "tickets": {}, "reviews": {}, "wps": {}, "specs": {}}
    return SimpleNamespace(
        ws=ws,
        repo=repo,
        rec=rec,
        merges=merges,
        outcomes=outcomes,
        gates=ran,
        s=state,
        tmp=tmp_path,
    )


def _ticket(env, branch="feature/t", readme="readme change\n"):
    """A ticket whose branch (named in the state) carries a README change, score 0."""
    tid = env.ws.bd(DB, "create", "Update readme", "-t", "task", "-l", "role:impl-simple")["id"]
    g(env.repo, "branch", branch, "develop")
    scratch = env.tmp / "seed"
    tip = _commit_on_branch(env.repo, branch, scratch, "README", readme)
    repo = ticket_repo(env.s)
    repo.put(repo.ticket(DB, tid).evolve(branch=branch))
    return tid, tip


def _change(env, readme="readme change\n"):
    """A change epic with an integration branch that carries a README change."""
    eid = env.ws.bd(DB, "create", "Change x", "-t", "epic", "-l", "role:arch")["id"]
    name = "feature/change-x"
    g(env.repo, "branch", name, "develop")
    tip = _commit_on_branch(env.repo, name, env.tmp / "seed", "README", readme)
    env.s["specs"][SPEC] = {
        "integration": True,
        "epic": eid,
        "integration_branch": name,
        "change_merge": "pending",
        "tickets": {},
    }
    return eid, name, tip


def _pass(env, tid):
    gitops.merge_or_hold(DB, gitops.issue(DB, tid), env.s)
    loop_merges._merge_pending_ready(env.s)


def _entry(env, tid):
    return approval.stored(env.s, DB, tid)


def _hook_once(monkeypatch, name, action):
    """Wrap `gitops.<name>` so the first call runs `action(args)` before the real function."""
    mods = [m for m in (gitops, git_ops) if hasattr(m, name)]  # both halves of P2-7
    real, fired = getattr(mods[0], name), []

    def wrapper(*a, **k):
        if not fired:
            fired.append(a)
            action(a)
        return real(*a, **k)

    for mod in mods:
        monkeypatch.setattr(mod, name, wrapper)
    return fired


def _updates(env):
    return [a for a in env.rec.commands("update-ref") if a[3].startswith("refs/heads/develop")]


# ---------------------------------------------------------------- (a) a ticket


def _path_of(env, tid):
    return ops.wt_path(DB, tid)


def test_req130_a_adr_commit_on_the_branch_after_the_decision_is_not_merged(
    env, monkeypatch, capsys
):
    """REQ-130 (a): a contract file committed after the automatic decision waits as moved."""
    tid, tip = _ticket(env)
    develop = g(env.repo, "rev-parse", "develop")
    fired = _hook_once(
        monkeypatch,
        "ensure_base",
        lambda a: _append(a[1], "docs/adr/0099-x.md", "adr\n"),
    )
    _pass(env, tid)
    assert fired
    ((kw, result),) = env.outcomes
    assert kw == {"decided": tip}
    assert result[0] is False and result[2] == "moved" and "decided again" in result[1]
    assert env.merges == [] and env.gates == [] and _updates(env) == []
    assert g(env.repo, "rev-parse", "develop") == develop
    assert not env.rec.commands("commit-tree")
    assert _entry(env, tid)["human"] is False and _entry(env, tid)["fingerprint"]["tip"] == tip
    out = capsys.readouterr().out
    assert f"{tid}: merge waits (moved)" in out and "merged automatically" not in out
    assert "ready-to-merge" in gitops.issue(DB, tid)["labels"]

    # The next pass decides the new head again: the ADR directory makes it a human decision.
    new_tip = g(env.repo, "rev-parse", "feature/t")
    assert new_tip != tip
    _pass(env, tid)
    entry = _entry(env, tid)
    assert entry["human"] is True and "adr-dir:docs/adr" in entry["rules"]
    assert entry["fingerprint"]["tip"] == new_tip
    assert len(env.outcomes) == 1  # no second do_merge: the unit waits
    assert env.merges == [] and g(env.repo, "rev-parse", "develop") == develop
    out = capsys.readouterr().out
    assert f"{tid}: ready to merge, waiting for approval" in out and "adr-dir:docs/adr" in out
    assert "merged automatically" not in out and gitops.issue(DB, tid)["status"] != "closed"


def test_req130_a_readme_commit_after_the_decision_is_decided_again_and_merged(
    env, monkeypatch, capsys
):
    """REQ-130 (a): an uncritical commit moves the head; the fresh automatic decision merges it."""
    tid, tip = _ticket(env)
    _hook_once(monkeypatch, "ensure_base", lambda a: _append(a[1], "README", "second line\n"))
    _pass(env, tid)
    ((kw, result),) = env.outcomes
    assert kw == {"decided": tip} and result[2] == "moved"
    assert env.merges == [] and _updates(env) == []
    assert "merged automatically" not in capsys.readouterr().out
    new_tip = g(env.repo, "rev-parse", "feature/t")
    assert new_tip != tip and _entry(env, tid)["fingerprint"]["tip"] == tip

    _pass(env, tid)  # second pass: new decision on the new tip, merged in this pass
    entry = _entry(env, tid)
    assert entry["human"] is False and entry["score"] == 0
    assert entry["fingerprint"]["tip"] == new_tip
    (kw2, result2) = env.outcomes[1]
    assert kw2 == {"decided": new_tip} and result2 == (True, "", "")
    assert env.merges == [("feature/t", "develop")] and len(_updates(env)) == 1
    out = capsys.readouterr().out
    assert f"{tid}: merged into {DB}/develop" in out
    assert f"{tid}: merged automatically, score 0 < 40" in out
    assert gitops.issue(DB, tid)["status"] == "closed"
    assert g(env.repo, "show", "develop:README") == "second line"


def test_req130_a_base_merge_on_the_decided_head_is_merged_automatically(env, monkeypatch, capsys):
    """REQ-130 (a): the base moved meanwhile; orch's own merge of it onto the decided head merges."""
    tid, tip = _ticket(env)
    _hook_once(monkeypatch, "ensure_base", lambda a: human_commit(env.repo, "human-1"))
    _pass(env, tid)
    ((kw, result),) = env.outcomes
    assert kw == {"decided": tip} and result == (True, "", "")
    assert len(env.gates) == 1 and env.merges == [("feature/t", "develop")]
    assert len(env.outcomes) == 1
    new = g(env.repo, "rev-parse", "develop")
    head = g(env.repo, "show", "-s", "--format=%P", new).split()[1]  # the branch is deleted
    assert g(env.repo, "show", "-s", "--format=%P", head).split()[0] == tip  # orch's base merge
    assert g(env.repo, "show", "develop:human-1") == "human-1"
    assert _entry(env, tid)["human"] is False and _entry(env, tid)["fingerprint"]["tip"] == tip
    out = capsys.readouterr().out
    assert f"{tid}: merged automatically, score 0 < 40" in out
    assert "moved" not in out


def test_req130_a_commit_and_base_move_together_is_not_merged(env, monkeypatch, capsys):
    """REQ-130 (a): a base merge on top of an undecided commit is not orch's merge on the head."""
    tid, tip = _ticket(env)

    def both(a):
        _append(a[1], "docs/adr/0099-x.md", "adr\n")
        human_commit(env.repo, "human-1")

    _hook_once(monkeypatch, "ensure_base", both)
    _pass(env, tid)
    ((kw, result),) = env.outcomes
    assert result[2] == "moved" and env.merges == [] and env.gates == []
    assert _updates(env) == []
    assert "merged automatically" not in capsys.readouterr().out


# ---------------------------------------------------------------- (b) a change epic


def test_req130_b_adr_commit_on_the_integration_branch_is_not_merged(env, monkeypatch, capsys):
    """REQ-130 (b): the change's integration branch moved after the decision; the unit waits."""
    eid, name, tip = _change(env)
    develop = g(env.repo, "rev-parse", "develop")
    scratch = env.tmp / "hook"
    _hook_once(
        monkeypatch,
        "sync_integration",
        lambda a: _commit_on_branch(env.repo, name, scratch, "docs/adr/0099-x.md", "adr\n"),
    )
    _pass(env, eid)
    ((kw, result),) = env.outcomes
    assert kw == {"decided": tip}
    assert result[0] is False and result[2] == "moved" and "decided again" in result[1]
    assert env.merges == [] and env.gates == [] and _updates(env) == []
    assert g(env.repo, "rev-parse", "develop") == develop
    assert env.s["specs"][SPEC]["change_merge"] == "pending"
    assert _entry(env, eid)["human"] is False and _entry(env, eid)["fingerprint"]["tip"] == tip
    assert f"{eid}: merge waits (moved)" in capsys.readouterr().out

    new_tip = g(env.repo, "rev-parse", name)
    assert new_tip != tip
    _pass(env, eid)
    entry = _entry(env, eid)
    assert entry["human"] is True and "adr-dir:docs/adr" in entry["rules"]
    assert entry["fingerprint"]["tip"] == new_tip
    assert len(env.outcomes) == 1 and env.merges == []
    out = capsys.readouterr().out
    assert f"{eid}: ready to merge, waiting for approval" in out
    assert "merged automatically" not in out
    assert env.s["specs"][SPEC]["change_merge"] == "pending"


def test_req130_b_readme_commit_on_the_integration_branch_is_decided_again_and_merged(
    env, monkeypatch, capsys
):
    """REQ-130 (b): a README commit moves the integration head; the fresh decision merges it."""
    eid, name, tip = _change(env)
    scratch = env.tmp / "hook"
    _hook_once(
        monkeypatch,
        "sync_integration",
        lambda a: _commit_on_branch(env.repo, name, scratch, "README", "second line\n"),
    )
    _pass(env, eid)
    ((kw, result),) = env.outcomes
    assert kw == {"decided": tip} and result[2] == "moved"
    assert env.merges == [] and _updates(env) == []
    new_tip = g(env.repo, "rev-parse", name)
    assert new_tip != tip and "merged automatically" not in capsys.readouterr().out

    _pass(env, eid)
    entry = _entry(env, eid)
    assert entry["human"] is False and entry["fingerprint"]["tip"] == new_tip
    assert env.outcomes[1][0] == {"decided": new_tip} and env.outcomes[1][1] == (True, "", "")
    assert env.merges == [(name, "develop")] and len(_updates(env)) == 1
    out = capsys.readouterr().out
    assert f"{eid}: change {name} merged into {DB}/develop" in out
    assert f"{eid}: merged automatically, score 0 < 40" in out
    assert env.s["specs"][SPEC]["change_merge"] == "merged"
    assert gitops.issue(DB, eid)["status"] == "closed"


def test_req130_b_base_merge_on_the_decided_integration_head_is_merged_automatically(
    env, monkeypatch, capsys
):
    """REQ-130 (b): the base moved; orch's merge of it into the integration branch merges."""
    eid, name, tip = _change(env)
    _hook_once(monkeypatch, "sync_integration", lambda a: human_commit(env.repo, "human-1"))
    _pass(env, eid)
    ((kw, result),) = env.outcomes
    assert kw == {"decided": tip} and result == (True, "", "")
    assert len(env.gates) == 1 and env.merges == [(name, "develop")]
    assert g(env.repo, "show", "develop:human-1") == "human-1"
    assert _entry(env, eid)["human"] is False and _entry(env, eid)["fingerprint"]["tip"] == tip
    out = capsys.readouterr().out
    assert f"{eid}: merged automatically, score 0 < 40" in out and "moved" not in out
    assert env.s["specs"][SPEC]["change_merge"] == "merged"


# ---------------------------------------------------------------- (c) the state branch


def test_req130_c_the_decision_and_the_merge_use_the_state_branch(env, capsys):
    """REQ-130 (c): a state branch that differs from branch_name(i) is decided and merged."""
    tid, tip = _ticket(env, branch="custom/odd-name")
    other = gitops.branch_name(gitops.issue(DB, tid))
    assert other != "custom/odd-name"
    _pass(env, tid)
    ((kw, result),) = env.outcomes
    assert kw == {"decided": tip} and result == (True, "", "")
    named = [
        a
        for a, _ in env.rec.calls
        if a[0] == "rev-parse" and any("custom/odd-name" in x for x in a)
    ]
    decided = ("rev-parse", "--verify", "refs/heads/custom/odd-name^{commit}")
    assert decided in named
    assert named.count(decided) >= 2  # the decision and merge_into resolve the same ref
    assert not [a for a, _ in env.rec.calls if any(other in x for x in a)]
    assert env.merges == [("custom/odd-name", "develop")]
    assert _entry(env, tid)["fingerprint"]["tip"] == tip
    new = g(env.repo, "rev-parse", "develop")
    assert g(env.repo, "show", "-s", "--format=%B", new) == (
        "Merge branch 'custom/odd-name' into develop"
    )
    assert f"{tid}: merged automatically, score 0 < 40" in capsys.readouterr().out


# ---------------------------------------------------------------- (d) the pin check


def test_req130_d_commit_while_the_gate_runs_is_moved_for_a_ticket(env, monkeypatch, capsys):
    """REQ-130 (d) / REQ-101: a commit landing while the merge gate runs returns moved."""
    tid, tip = _ticket(env)
    develop = g(env.repo, "rev-parse", "develop")
    fired = []

    def gate(db, i, path, **k):
        fired.append(path)
        _append(path, "README", "during the gate\n")
        return True, "", "code"

    monkeypatch.setattr(gates, "run_gate", gate)
    _pass(env, tid)
    assert len(fired) == 1
    ((kw, result),) = env.outcomes
    assert kw == {"decided": tip}
    assert result == (False, "feature/t changed while the merge gate ran.", "moved")
    assert env.merges == [] and _updates(env) == []
    assert g(env.repo, "rev-parse", "develop") == develop
    assert f"{tid}: merge waits (moved)" in capsys.readouterr().out
    assert gitops.issue(DB, tid)["status"] != "closed"
    assert _entry(env, tid)["fingerprint"]["tip"] == tip


def test_req130_d_commit_while_the_gate_runs_is_moved_for_a_change(env, monkeypatch, capsys):
    """REQ-130 (d) / REQ-101: the same on a change epic's integration branch."""
    eid, name, tip = _change(env)
    develop = g(env.repo, "rev-parse", "develop")

    def gate(db, i, path, **k):
        # the gate runs in a detached worktree of the integration head; move the branch on
        (path / "README").write_text("during the gate\n")
        g(path, "add", "README")
        g(path, "commit", "-qm", "during the gate")
        new = g(path, "rev-parse", "HEAD")
        g(env.repo, "update-ref", f"refs/heads/{name}", new, tip)
        return True, "", "code"

    monkeypatch.setattr(gates, "run_gate", gate)
    _pass(env, eid)
    ((kw, result),) = env.outcomes
    assert kw == {"decided": tip}
    assert result == (False, f"{name} changed while the merge gate ran.", "moved")
    assert env.merges == [] and _updates(env) == []
    assert g(env.repo, "rev-parse", "develop") == develop
    assert env.s["specs"][SPEC]["change_merge"] == "pending"
    assert f"{eid}: merge waits (moved)" in capsys.readouterr().out
