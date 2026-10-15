"""REQ-98 (ADR-0018 Decision 4): a review or the merge gate only runs on a branch that contains the base.

Cases (a)-(d) are offline flows on the `workspace` fixture, (e)-(g) are `ensure_base` on a temporary
git repo. Some are also proved in tests/test_req_base_check.py and tests/test_gitops.py; these
variants add the reviewer-start counter, the gate-skipped line and the rendered path text.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from beads_orch import gitops
from tests.test_flow import _state_ticket

REPO = "csaf-toolkit"


# ------------------------------------------------------------------ flow helpers


def _git(ws, *args, check=True):
    return subprocess.run(
        ["git", *args], cwd=ws.root / REPO, check=check, capture_output=True, text=True
    )


def _branch(ws, tid):
    return next(
        b for b in _git(ws, "branch", "--format=%(refname:short)").stdout.split() if tid in b
    )


def _commit_on_develop(ws, name, text, message):
    (ws.root / REPO / name).write_text(text)
    _git(ws, "add", name)
    _git(ws, "commit", "-qm", message)


def _reviews(ws):
    return {k: v for k, v in ws.issues(REPO).items() if v["title"].startswith("Review")}


def _reviewer_hook(tmp_path):
    """A FAKE_HOOK script: every reviewer start is counted and dumps `git log` of its cwd."""
    starts, dump, hook = (
        tmp_path / "reviewer-starts",
        tmp_path / "reviewer-log",
        tmp_path / "hook.py",
    )
    hook.write_text(
        "import subprocess\n"
        "if p.splitlines()[0].find('code reviewer') >= 0:\n"
        f"    open({str(starts)!r}, 'a').write('start\\n')\n"
        "    out = subprocess.run(['git', 'log', '--format=%s'], capture_output=True, text=True)\n"
        f"    open({str(dump)!r}, 'w').write(out.stdout)\n"
    )
    return starts, dump, hook


def _pending_review(ws, title, hook):
    tid = ws.bd(
        REPO,
        "create",
        title,
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        f"TEST: touch gate-marker\nFAKE_HOOK: {hook}",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--max", "1")
    assert "awaiting-review" in ws.issues(REPO)[tid]["labels"]
    return tid


def _approvable(ws, desc="TEST: touch gate-marker"):
    return ws.bd(
        REPO, "create", "Update readme", "-t", "docs", "-l", "role:arch", "-d", desc, "-p", "1"
    )["id"]


# ------------------------------------------------------------------ flow cases (a)-(d)


@pytest.mark.e2e
def test_req98_a_nonconflicting_base_move_is_in_head_when_the_reviewer_starts(workspace, tmp_path):
    ws = workspace()
    starts, dump, hook = _reviewer_hook(tmp_path)
    tid = _pending_review(ws, "Fix defect", hook)
    assert not starts.exists()
    _commit_on_develop(ws, "other.txt", "x\n", "Unrelated change on develop")
    ws.orch("run", "--max", "1")
    assert starts.read_text().count("start") == 1
    assert "Unrelated change on develop" in dump.read_text()
    assert _git(ws, "merge-base", "--is-ancestor", "develop", _branch(ws, tid)).returncode == 0
    assert not _state_ticket(ws, REPO, tid).get("sendbacks")


@pytest.mark.e2e
def test_req98_b_conflicting_base_move_supersedes_the_review_and_starts_no_reviewer(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    starts, dump, hook = _reviewer_hook(tmp_path)
    tid = _pending_review(ws, "Update readme", hook)
    (review,) = _reviews(ws)
    bd_log = tmp_path / "bd-calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(bd_log))
    _commit_on_develop(ws, "README", "changed on develop\n", "Change readme on develop")
    ws.orch("run", "--max", "1")
    assert not starts.exists() and not dump.exists()  # no reviewer start
    issues = ws.issues(REPO)
    assert issues[review]["status"] == "closed"
    closes = [json.loads(ln)["argv"] for ln in bd_log.read_text().splitlines()]
    assert any(
        a[:2] == ["close", review] and any(x.startswith("Superseded:") for x in a) for a in closes
    )
    assert issues[tid]["status"] == "open"
    assert "awaiting-review" not in issues[tid]["labels"]
    st = _state_ticket(ws, REPO, tid)
    assert "README" in st["findings"]
    assert st["sendbacks"] == 1
    assert st["review_rounds"] == 0
    wt = ws.root / ".orch-worktrees" / REPO / tid
    head = subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=wt)
    assert head.returncode != 0  # no merge left in progress


@pytest.mark.e2e
def test_req98_c_approved_ticket_conflicting_with_the_base_runs_no_merge_gate(workspace):
    ws = workspace()
    tid = _approvable(ws)
    ws.orch("run", "--max", "1")
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
    _commit_on_develop(ws, "README", "changed on develop\n", "Change readme on develop")
    for m in ws.root.rglob("gate-marker"):
        m.unlink()
    before = _git(ws, "rev-parse", "develop").stdout
    out = ws.orch("approve", tid)
    assert "merged into" not in out
    assert not list(ws.root.rglob("gate-marker"))  # merge gate never ran
    assert _git(ws, "rev-parse", "develop").stdout == before
    i = ws.issues(REPO)[tid]
    assert i["status"] == "open" and "ready-to-merge" not in i["labels"]
    st = _state_ticket(ws, REPO, tid)
    assert "README" in st["findings"]
    assert st["sendbacks"] == 1


@pytest.mark.e2e
def test_req98_d_nonconflicting_moved_base_runs_the_merge_gate_on_the_merged_tree(
    workspace, tmp_path
):
    ws = workspace()
    cfg = ws.root / "sys" / "orch.toml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            'require_approval = true\ntest_command = ""\nreuse_gate_results = false',
        ),
        encoding="utf-8",
    )
    runs, stale = tmp_path / "gate-runs", tmp_path / "stale-gate"
    tid = _approvable(ws, f"TEST: echo run >> {runs}; test -f other.txt || touch {stale}")
    ws.orch("run", "--max", "1")
    runs.unlink()
    stale.unlink(missing_ok=True)
    _commit_on_develop(ws, "other.txt", "x\n", "Add other.txt on develop")
    out = ws.orch("approve", tid)
    assert "merged into" in out, out
    assert "gate skipped" not in out
    assert runs.read_text().count("run") == 1  # the gate ran, on a tree with other.txt
    assert not stale.exists()
    assert ws.issues(REPO)[tid]["status"] == "closed"


# ------------------------------------------------------------------ ensure_base cases (e)-(g)


def _g(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def _commit(repo: Path, name: str, text: str, msg: str) -> None:
    (repo / name).write_text(text)
    _g(repo, "add", name)
    assert _g(repo, "commit", "-q", "-m", msg).returncode == 0


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    _g(r, "init", "-q", "-b", "develop")
    _g(r, "config", "user.email", "t@example.com")
    _g(r, "config", "user.name", "T")
    _g(r, "config", "commit.gpgsign", "false")
    _commit(r, "README.md", "one\n", "init")
    _g(r, "checkout", "-q", "-b", "feature/x")
    monkeypatch.setattr(gitops, "base_of", lambda db: "develop")
    return r


def _spy(monkeypatch, override=None):
    calls: list[tuple] = []
    real = gitops.git

    def wrapper(*args, **kw):
        calls.append(args)
        if override:
            res = override(args)
            if res is not None:
                return res
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", wrapper)
    return calls


def test_req98_e_is_ancestor_error_never_reports_ok(repo, monkeypatch):
    _g(repo, "checkout", "-q", "develop")
    _commit(repo, "b.txt", "b\n", "develop change")
    _g(repo, "checkout", "-q", "feature/x")

    def fail_check(args):
        if args[:2] == ("merge-base", "--is-ancestor"):
            return subprocess.CompletedProcess(args, 128, "", "fatal: boom")

    calls = _spy(monkeypatch, fail_check)
    assert gitops.ensure_base("db", str(repo)) == ("merged", [])
    assert any(a[:1] == ("merge",) and "--abort" not in a for a in calls)
    assert _g(repo, "merge-base", "--is-ancestor", "develop", "HEAD").returncode == 0


def test_req98_e_is_ancestor_error_on_a_contained_base_still_attempts_a_merge(repo, monkeypatch):
    def fail_check(args):
        if args[:2] == ("merge-base", "--is-ancestor"):
            return subprocess.CompletedProcess(args, 128, "", "fatal: boom")

    calls = _spy(monkeypatch, fail_check)
    state, _ = gitops.ensure_base("db", str(repo))
    assert state != "ok"
    assert any(a[:1] == ("merge",) for a in calls)


def test_req98_f_failed_merge_without_unmerged_paths_is_a_pathless_conflict(repo, monkeypatch):
    monkeypatch.setattr(gitops, "base_of", lambda db: "no-such-branch")
    calls = _spy(monkeypatch)
    state, paths = gitops.ensure_base("db", str(repo))
    assert (state, paths) == ("conflict", [])
    assert gitops.paths_text(paths) == "(no paths reported)"
    assert ("merge", "--abort") not in calls
    assert not any(a[:2] == ("merge", "--abort") for a in calls)


def test_req98_g_a_tag_named_like_the_base_does_not_fool_ensure_base(repo):
    _g(repo, "checkout", "-q", "--orphan", "other")
    _commit(repo, "o.txt", "o\n", "unrelated")
    _g(repo, "tag", "develop")  # now `develop` is ambiguous: a tag and a branch
    _g(repo, "checkout", "-q", "feature/x")
    _g(repo, "checkout", "-q", "develop")
    _commit(repo, "b.txt", "b\n", "develop change")
    _g(repo, "checkout", "-q", "feature/x")
    assert gitops.ensure_base("db", str(repo)) == ("merged", [])
    assert _g(repo, "merge-base", "--is-ancestor", "refs/heads/develop", "HEAD").returncode == 0
    assert _g(repo, "merge-base", "--is-ancestor", "refs/tags/develop", "HEAD").returncode != 0
