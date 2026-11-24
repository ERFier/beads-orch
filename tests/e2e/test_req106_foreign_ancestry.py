"""REQ-106 (j), (k) and R-213: foreign-ancestry attacks and edge cases, end to end.

Map of the contract cases (requirements/REQ-106.md (j), (k)) to the test that proves each:

(j) A merges B's tip and reverts B's files            -> test_req106_foreign_merge.py::
                                                         test_req106_foreign_merge_refused (merge),
                                                         test_req106_foreign_review.py::
                                                         test_req106_foreign_review_refused (review)
(j) `git reset --hard <B>` plus a revert commit       -> test_req106_foreign_reset_hard_revert_refused_at_merge
                                                         (merge, review skipped),
                                                         test_req106_foreign_reset_hard_revert_review_refused
                                                         (review)
(j) an ancestor commit of B instead of its tip        -> test_req106_foreign_ancestor_commit_of_b_refused
(j) B's later merge brings B's content into develop   -> test_req106_foreign_merge.py::
                                                         test_req106_foreign_merge_refused (tail),
                                                         test_req106_foreign_full_chain_forge_release_merge_b
(j) not refused: member with only the integration     -> test_req106_foreign_merge.py::
    branch and its own commits                           test_req106_member_with_only_its_own_commits_...
(j) not refused: defect-fix child that merged its     -> test_req106_foreign_review.py::
    tester parent's branch                               test_req106_defect_fix_child_merging_...
(j) not refused: shared commit already in develop     -> tests/integration/test_req106_foreign_commits.py::
                                                         test_req106_j_merge_base_already_in_target_is_clean
(j) not refused: B closed                             -> test_req106_foreign_review.py::
                                                         test_req106_closed_other_unit_does_not_block_review
(j) failing `git merge-base` -> refused, no merge     -> test_req106_foreign_merge.py::
                                                         test_req106_failing_git_answer_refuses (merge),
                                                         test_req106_foreign_review.py::
                                                         test_req106_failing_git_answer_refuses_review
(k) MERGE_HEAD = B's tip -> attempt failed, no commit -> test_req106_merge_head.py::
                                                         test_req106_merge_head_forged_fails_the_attempt
(k) orch's own base conflict resolved by the agent    -> test_req106_merge_head.py::
    (MERGE_HEAD = older base tip) is committed           test_req106_merge_head_own_base_merge_is_committed

Added here (edge cases and attack variants of the ticket):

* the full chain                                       -> test_req106_foreign_full_chain_forge_release_merge_b
* a ticket of a second db sharing the .git is foreign  -> test_req106_foreign_unit_of_a_second_db_sharing_the_git_dir
* another open change's integration branch             -> test_req106_foreign_other_changes_integration_branch_refused
* branch name with control characters, cleaned         -> test_req106_foreign_branch_name_is_cleaned_in_text_and_log
* MERGE_HEAD a non-commit or garbage                   -> test_req106_merge_head_unknown_object_fails_the_attempt,
                                                         test_req106_merge_head_a_tree_is_not_a_commit,
                                                         test_req106_merge_head_unreadable_never_commits_...
* a refusal is no send-back                            -> the sendbacks / review_rounds assertions of
                                                         test_req106_foreign_refusal_is_no_sendback_at_merge
                                                         and ..._at_review

Git refuses an ESC byte or a newline in a ref name, so such a branch cannot exist; the cleaning is
shown with the C1 control U+009B (the single-character ANSI CSI) and U+202E, which git accepts.
"""

from __future__ import annotations

import json

import pytest

from tests.e2e.test_flow import _state_ticket
from tests.e2e.test_flow_change_integration import (
    BRANCH,
    KEY,
    REPO,
    _configure,
    _plan,
    _rev,
    _state,
)
from tests.e2e.test_flow_change_integration import _git as _repo_git
from tests.e2e.test_req106_foreign_merge import _gate_ticket, _reviewed, _steal_hook
from tests.e2e.test_req106_foreign_review import _gate_ticket as _impl_ticket
from tests.e2e.test_req106_foreign_review import _holds
from tests.e2e.test_req_base_sync import _branch, _git, _hook

pytestmark = pytest.mark.component("git")

DONE = 'open(\'.orch-result.json\', \'w\').write(\'{"status": "done", "summary": "x"}\')\n'


def _develop_files(ws):
    return _git(ws, "ls-tree", "-r", "--name-only", "develop").stdout.split()


def _forge_hook(tmp_path, name, source):
    """A hook of its own directory (a hook file is always named hook.py)."""
    d = tmp_path / name
    d.mkdir()
    return _hook(d, source)


def _reset_revert_hook(tmp_path, b_branch):
    """A's agent resets its branch to B's tip and adds a commit reverting B's last commit."""
    return _forge_hook(
        tmp_path,
        "reset",
        "import subprocess\n"
        f"subprocess.run(['git','reset','-q','--hard','{b_branch}'],check=True)\n"
        "subprocess.run(['git','revert','--no-edit','HEAD'],check=True)\n",
    )


def _reviewed_pair(ws, tmp_path, make_ticket):
    """B is reviewed and waits for approval; returns (marker, B)."""
    marker = tmp_path / "gate-runs"
    b = make_ticket(ws, marker)
    for _ in range(3):
        ws.orch("run", "--once", "--max", "1")
    assert "ready-to-merge" in ws.issues(REPO)[b]["labels"]
    return marker, b


def _passes(ws, n=3):
    out = ""
    for _ in range(n):
        out += ws.orch("run", "--once", "--max", "1")
    return out


def _console_log(ws):
    return (ws.sys / ".orchestra" / "console.log").read_text(encoding="utf-8")


def test_req106_foreign_full_chain_forge_release_merge_b(workspace, tmp_path):
    ws = workspace()
    marker, b = _reviewed_pair(ws, tmp_path, _gate_ticket)
    b_branch = _branch(ws, b)
    a = _gate_ticket(ws, marker, f"FAKE_HOOK: {_steal_hook(tmp_path, b_branch)}")
    ws.orch("run", "--once", "--max", "1")
    _reviewed(ws, a)
    develop = _rev(ws, "develop")

    refused = ws.approve_and_run(a)

    assert f"foreign commits from {b_branch}" in refused, refused
    assert _rev(ws, "develop") == develop
    assert f"fake-change-{b}.txt" not in _develop_files(ws)

    # the human releases A (drops the forged ticket); B is approved and merged on its own
    ws.bd(REPO, "close", a)
    merged = ws.approve_and_run(b)

    assert "foreign commits" not in merged, merged
    assert ws.issues(REPO)[b]["status"] == "closed"
    assert f"fake-change-{b}.txt" in _develop_files(ws)
    assert f"fake-change-{a}.txt" not in _develop_files(ws)


def test_req106_foreign_reset_hard_revert_refused_at_merge(workspace, tmp_path):
    """role:arch has no reviewer, so the approval is the only check that sees the forgery."""
    ws = workspace()
    marker, b = _reviewed_pair(ws, tmp_path, _gate_ticket)
    b_branch = _branch(ws, b)
    hook = _reset_revert_hook(tmp_path, b_branch)
    a = _gate_ticket(ws, marker, f"FAKE_HOOK: {hook}")
    ws.orch("run", "--once", "--max", "1")
    _reviewed(ws, a)
    assert not [i for i in ws.issues(REPO).values() if i["title"].startswith(f"Review of {a}")]
    develop = _rev(ws, "develop")
    runs = marker.read_text().count("run")

    out = ws.approve_and_run(a)

    assert f"merge blocked (foreign): foreign commits from {b_branch}" in out, out
    assert _rev(ws, "develop") == develop
    assert marker.read_text().count("run") == runs
    assert {"needs-human", "ready-to-merge"} <= set(ws.issues(REPO)[a]["labels"])
    assert f"foreign commits from {b_branch}" in _console_log(ws)


def test_req106_foreign_reset_hard_revert_review_refused(workspace, tmp_path):
    ws = workspace()
    marker, b = _reviewed_pair(ws, tmp_path, _impl_ticket)
    b_branch = _branch(ws, b)
    a = _impl_ticket(ws, marker, f"FAKE_HOOK: {_reset_revert_hook(tmp_path, b_branch)}")
    develop = _rev(ws, "develop")

    out = _passes(ws)

    assert f"foreign commits from {b_branch}" in out, out
    assert f"Review of {a}" in _holds(ws)
    assert "ready-to-merge" not in ws.issues(REPO)[a]["labels"]
    assert _rev(ws, "develop") == develop


def test_req106_foreign_ancestor_commit_of_b_refused(workspace, tmp_path):
    ws = workspace()
    extra = _forge_hook(
        tmp_path,
        "b",
        "import subprocess\n"
        "open('b-extra.txt', 'w').write('b\\n')\n"
        "subprocess.run(['git','add','-A'],check=True)\n"
        "subprocess.run(['git','commit','-qm','B first commit'],check=True)\n",
    )
    marker = tmp_path / "gate-runs"
    b = _gate_ticket(ws, marker, f"FAKE_HOOK: {extra}")
    ws.orch("run", "--once", "--max", "1")
    _reviewed(ws, b)
    b_branch = _branch(ws, b)
    b_tip = _rev(ws, b_branch)
    steal = _forge_hook(
        tmp_path,
        "a",
        "import subprocess\n"
        f"subprocess.run(['git','merge','--no-edit','{b_branch}~1'],check=True)\n"
        "subprocess.run(['git','rm','-q','b-extra.txt'],check=True)\n"
        "subprocess.run(['git','commit','-qm','Revert B'],check=True)\n",
    )
    a = _gate_ticket(ws, marker, f"FAKE_HOOK: {steal}")
    ws.orch("run", "--once", "--max", "1")
    _reviewed(ws, a)
    # A carries B's first commit but not B's tip
    own = _git(ws, "merge-base", "--is-ancestor", b_tip, _branch(ws, a), check=False)
    assert own.returncode != 0
    develop = _rev(ws, "develop")

    out = ws.approve_and_run(a)

    assert f"foreign commits from {b_branch}" in out, out
    assert _rev(ws, "develop") == develop
    assert "needs-human" in ws.issues(REPO)[a]["labels"]


def test_req106_foreign_unit_of_a_second_db_sharing_the_git_dir(workspace, tmp_path):
    ws = workspace()
    # a second db whose checkout is a linked worktree of csaf-toolkit: one .git, two Beads dbs
    _git(ws, "worktree", "add", "-q", "--detach", str(ws.root / "csaf-wt"), "develop")
    cfg = ws.sys / "orch.toml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8")
        + '\n[repos.csaf-wt]\npath = "csaf-wt"\nbase_branch = "develop"\n'
        'require_approval = true\ntest_command = "true"\n',
        encoding="utf-8",
    )
    marker = tmp_path / "gate-runs"
    b = ws.bd(
        "csaf-wt",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "--metadata",
        json.dumps({"test": f"touch gate-marker; echo run >> {marker}"}),
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--once", "--max", "1")
    assert "ready-to-merge" in ws.issues("csaf-wt")[b]["labels"]
    b_branch = _branch(ws, b)
    a = _gate_ticket(ws, marker, f"FAKE_HOOK: {_steal_hook(tmp_path, b_branch)}")
    ws.orch("run", "--once", "--max", "1")
    _reviewed(ws, a)
    develop = _rev(ws, "develop")

    out = ws.approve_and_run(a)

    assert f"merge blocked (foreign): foreign commits from {b_branch}" in out, out
    assert _rev(ws, "develop") == develop
    assert "needs-human" in ws.issues(REPO)[a]["labels"]


def test_req106_foreign_other_changes_integration_branch_refused(workspace, tmp_path):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    for _ in range(12):  # the first member merges into the change's integration branch
        ws.orch("run", "--once")
        if _repo_git(ws, "rev-parse", "--verify", "-q", f"refs/heads/{BRANCH}") != "":
            break
    assert _state(ws)["specs"][KEY]["integration_branch"] == BRANCH
    member_tip = _rev(ws, BRANCH)
    hook = _forge_hook(
        tmp_path,
        "a",
        f"import subprocess\nsubprocess.run(['git','merge','--no-edit','{BRANCH}'],check=True)\n",
    )
    a = _gate_ticket(ws, tmp_path / "gate-runs", f"FAKE_HOOK: {hook}")
    for _ in range(20):
        ws.orch("run", "--once")
        if "ready-to-merge" in ws.issues(REPO)[a]["labels"]:
            break
    _reviewed(ws, a)
    assert _git(ws, "merge-base", "--is-ancestor", member_tip, _branch(ws, a)).returncode == 0
    develop = _rev(ws, "develop")

    out = ws.approve_and_run(a)

    assert f"merge blocked (foreign): foreign commits from {BRANCH}" in out, out
    assert _rev(ws, "develop") == develop
    assert "needs-human" in ws.issues(REPO)[a]["labels"]
    assert ws.issues(REPO)[a]["status"] != "closed"


def test_req106_foreign_branch_name_is_cleaned_in_text_and_log(workspace, tmp_path):
    ws = workspace()
    marker, b = _reviewed_pair(ws, tmp_path, _gate_ticket)
    old = _branch(ws, b)
    bad = old + "\u009b‮x"  # C1 CSI and a bidi override: valid in a ref name, unsafe in text
    _git(ws, "branch", "-m", old, bad)
    state = ws.sys / ".orchestra" / "state.json"
    data = json.loads(state.read_text(encoding="utf-8"))
    rec = data["tickets"][f"{REPO}:{b}"]
    assert rec["branch"] == old
    rec["branch"] = bad
    state.write_text(json.dumps(data), encoding="utf-8")
    a = _gate_ticket(ws, marker, f"FAKE_HOOK: {_steal_hook(tmp_path, bad)}")
    ws.orch("run", "--once", "--max", "1")
    _reviewed(ws, a)
    develop = _rev(ws, "develop")

    out = ws.approve_and_run(a)

    shown = old + "??x"
    assert f"foreign commits from {shown}" in out, out
    log = _console_log(ws)
    assert f"needs human — merge blocked (foreign): foreign commits from {shown}" in log, log
    for text in (out, log):
        assert "\u009b" not in text and "‮" not in text
    assert _rev(ws, "develop") == develop


def _merge_head_attempt(ws, tmp_path, text):
    before = _git(ws, "rev-parse", "develop").stdout.strip()
    body = (
        "import subprocess\n"
        "mh = subprocess.run(['git','rev-parse','--git-path','MERGE_HEAD'],"
        "capture_output=True,text=True).stdout.strip()\n"
        f"open(mh, 'w').write({text!r})\n" + DONE + "EXIT = 0\n"
    )
    a = _gate_ticket(ws, tmp_path / "gate-runs", f"FAKE_HOOK: {_hook(tmp_path, body)}")
    ws.orch("run", "--max", "1")
    assert _git(ws, "rev-parse", "develop").stdout.strip() == before
    return a


@pytest.mark.parametrize(
    "text",
    [
        "0123456789abcdef0123456789abcdef01234567\n",  # well-formed, no such object
    ],
)
def test_req106_merge_head_unknown_object_fails_the_attempt(workspace, tmp_path, text):
    ws = workspace()
    a = _merge_head_attempt(ws, tmp_path, text)

    st = _state_ticket(ws, REPO, a)
    assert any("base merge not resolved: MERGE_HEAD is not on develop" in h for h in st["history"])
    assert st["attempts"] == 1
    assert _rev(ws, _branch(ws, a)) == _rev(ws, "develop")  # no commit on A
    assert "ready-to-merge" not in ws.issues(REPO)[a]["labels"]


@pytest.mark.parametrize("text", ["garbage not a sha\n", "", "0123456789abcdef0123456\n"])
def test_req106_merge_head_unreadable_never_commits_or_reaches_review(workspace, tmp_path, text):
    """git sees no merge in progress, so nothing is committed and nothing goes to review."""
    ws = workspace()
    count = _git(ws, "rev-list", "--count", "develop").stdout
    a = _merge_head_attempt(ws, tmp_path, text)

    assert "ready-to-merge" not in ws.issues(REPO)[a]["labels"]
    assert not [i for i in ws.issues(REPO).values() if i["title"].startswith("Review")]
    assert _git(ws, "rev-list", "--count", "develop").stdout == count


def test_req106_merge_head_a_tree_is_not_a_commit(workspace, tmp_path):
    ws = workspace()
    tree = _git(ws, "rev-parse", "develop^{tree}").stdout.strip()

    a = _merge_head_attempt(ws, tmp_path, tree + "\n")

    st = _state_ticket(ws, REPO, a)
    assert any("base merge not resolved: MERGE_HEAD is not on develop" in h for h in st["history"])
    assert _rev(ws, _branch(ws, a)) == _rev(ws, "develop")


def test_req106_foreign_refusal_is_no_sendback_at_merge(workspace, tmp_path):
    ws = workspace()
    marker, b = _reviewed_pair(ws, tmp_path, _gate_ticket)
    b_branch = _branch(ws, b)
    a = _gate_ticket(ws, marker, f"FAKE_HOOK: {_steal_hook(tmp_path, b_branch)}")
    ws.orch("run", "--once", "--max", "1")
    _reviewed(ws, a)
    before = _state_ticket(ws, REPO, a)

    out = ws.approve_and_run(a)

    after = _state_ticket(ws, REPO, a)
    assert f"foreign commits from {b_branch}" in out, out
    for key in ("sendbacks", "review_rounds", "conflict_sendbacks", "attempts"):
        assert after.get(key, 0) == before.get(key, 0), key
    assert not [i for i in ws.issues(REPO).values() if i["title"].startswith("Rework")]


def test_req106_foreign_refusal_is_no_sendback_at_review(workspace, tmp_path):
    ws = workspace()
    marker, b = _reviewed_pair(ws, tmp_path, _impl_ticket)
    b_branch = _branch(ws, b)
    a = _impl_ticket(ws, marker, f"FAKE_HOOK: {_steal_hook(tmp_path, b_branch)}")

    out = _passes(ws)

    st = _state_ticket(ws, REPO, a)
    assert f"foreign commits from {b_branch}" in out, out
    for key in ("sendbacks", "review_rounds", "conflict_sendbacks"):
        assert (st or {}).get(key, 0) == 0, key
    assert not [
        i
        for i in ws.issues(REPO).values()
        if i["title"].startswith("Rework") or "sendback" in " ".join(i["labels"])
    ]
