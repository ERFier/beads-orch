"""ADR-0018 Decisions 2 and 3: a conflicting base merge is left to the agent and checked after."""

from __future__ import annotations

import subprocess

from tests.e2e.test_flow import _state_ticket

NOTE = (
    "A merge of `develop` into your branch is in progress with conflicts in: README. "
    "Resolve them first: edit the files, remove the conflict markers, `git add` them. "
    "Do not commit and do not abort the merge; orch concludes it."
)


def _git(ws, *args, repo="csaf-toolkit", check=True):
    return subprocess.run(
        ["git", *args], cwd=ws.root / repo, check=check, capture_output=True, text=True
    )


def _branch(ws, tid):
    out = _git(ws, "branch", "--format=%(refname:short)").stdout.split()
    return next(b for b in out if tid in b)


def _head(ws, tid):
    return _git(ws, "rev-parse", _branch(ws, tid)).stdout.strip()


def _ticket(ws, extra="", title="Update readme", role="arch"):
    return ws.bd(
        "csaf-toolkit",
        "create",
        title,
        "-t",
        "docs",
        "-l",
        f"role:{role}",
        "-d",
        f"TEST: touch gate-marker\n{extra}",
        "-p",
        "1",
    )["id"]


def _conflicting(ws, tid):
    """First run commits README on the branch; develop then changes it; the ticket is reopened."""
    ws.orch("run", "--max", "1")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    (ws.root / "csaf-toolkit" / "README").write_text("changed on develop\n")
    _git(ws, "commit", "-qam", "Change readme on develop")
    ws.bd("csaf-toolkit", "label", "remove", tid, "ready-to-merge")
    ws.bd("csaf-toolkit", "update", tid, "--status", "open")
    for m in ws.root.rglob("gate-marker"):
        m.unlink()


def _hook(tmp_path, body):
    hook = tmp_path / "hook.py"
    hook.write_text(body)
    return hook


# Runs only while a merge is in progress; dumps what the agent saw, then acts as `act`.
def _merge_hook(tmp_path, act):
    return _hook(
        tmp_path,
        "import subprocess, os\n"
        "if os.path.exists(subprocess.run(['git','rev-parse','--git-path','MERGE_HEAD'],"
        "capture_output=True,text=True).stdout.strip()):\n"
        f"    open(os.environ.get('DUMP', '/dev/null'), 'w').write(p)\n{act}",
    )


def _markers(ws, name):
    return list(ws.root.rglob(name))


def test_conflict_at_start_is_left_to_the_agent(workspace, tmp_path):
    ws = workspace()
    dump = tmp_path / "prompt.txt"
    hook = _merge_hook(
        tmp_path,
        f"    open({str(dump)!r}, 'w').write(p)\n"
        "    open('merge-seen', 'w').write('1')\n"
        "    subprocess.run(['git','add','-A'])\n"
        "    subprocess.run(['git','checkout','--ours','README'])\n"
        "    subprocess.run(['git','add','README'])\n",
    )
    tid = _ticket(ws, f"FAKE_HOOK: {hook}")
    _conflicting(ws, tid)
    ws.orch("run", "--max", "1")
    prompt = dump.read_text()
    assert NOTE in prompt


def test_agent_ignored_the_conflict_fails_the_attempt(workspace, tmp_path):
    ws = workspace()
    hook = _merge_hook(
        tmp_path,
        "    open('.orch-result.json','w').write("
        '\'{"status":"done","summary":"x"}\')\n    EXIT = 0\n',
    )
    tid = _ticket(ws, f"FAKE_HOOK: {hook}")
    _conflicting(ws, tid)
    before = _head(ws, tid)
    ws.orch("run", "--max", "1")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st["attempts"] == 1
    assert any("base merge not resolved: README" in h for h in st["history"]), st["history"]
    assert not _markers(ws, "gate-marker")
    assert _head(ws, tid) == before
    assert not [i for i in ws.issues("csaf-toolkit").values() if i["title"].startswith("Review")]


def test_agent_resolved_the_conflict(workspace):
    ws = workspace()
    tid = _ticket(ws, "FAKE_RESOLVE: ours")
    _conflicting(ws, tid)
    ws.orch("run", "--max", "1")
    head = _head(ws, tid)
    assert len(_git(ws, "rev-list", "--parents", "-n1", head).stdout.split()) == 3
    assert _git(ws, "merge-base", "--is-ancestor", "develop", head, check=False).returncode == 0
    assert _markers(ws, "gate-marker")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 0


def test_clean_merge_happens_before_the_agent_starts(workspace):
    ws = workspace()
    tid = _ticket(ws)
    ws.orch("run", "--max", "1")
    (ws.root / "csaf-toolkit" / "other.txt").write_text("x\n")
    _git(ws, "add", "other.txt")
    _git(ws, "commit", "-qm", "Unrelated change on develop")
    ws.bd("csaf-toolkit", "label", "remove", tid, "ready-to-merge")
    ws.bd("csaf-toolkit", "update", tid, "--status", "open")
    ws.orch("run", "--max", "1")
    assert _git(ws, "merge-base", "--is-ancestor", "develop", _branch(ws, tid)).returncode == 0
    assert "A merge of" not in (_state_ticket(ws, "csaf-toolkit", tid).get("findings") or "")


def test_agent_aborting_the_merge_is_sent_back_without_attempt(workspace, tmp_path):
    ws = workspace()
    hook = _merge_hook(tmp_path, "    subprocess.run(['git','merge','--abort'])\n")
    tid = _ticket(ws, f"FAKE_HOOK: {hook}")
    _conflicting(ws, tid)
    ws.orch("run", "--max", "1")
    st = _state_ticket(ws, "csaf-toolkit", tid)
    assert st["sendbacks"] == 1
    assert st["attempts"] == 0
    assert "conflicts after your run in: README" in st["findings"]
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"
    assert not _markers(ws, "gate-marker")


def test_trailing_whitespace_without_merge_is_not_a_failure(workspace, tmp_path):
    ws = workspace()
    hook = _hook(tmp_path, "open('ws.txt', 'w').write('x  \\n')\n")
    tid = _ticket(ws, f"FAKE_HOOK: {hook}")
    ws.orch("run", "--max", "1")
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 0
    assert _markers(ws, "gate-marker")


def test_agent_commits_the_resolved_merge_itself(workspace, tmp_path):
    ws = workspace()
    hook = _merge_hook(
        tmp_path,
        "    subprocess.run(['git','checkout','--ours','README'])\n"
        "    subprocess.run(['git','add','README'])\n"
        "    subprocess.run(['git','commit','-qm','Resolve'])\n",
    )
    tid = _ticket(ws, f"FAKE_HOOK: {hook}")
    _conflicting(ws, tid)
    ws.orch("run", "--max", "1")
    assert _git(ws, "merge-base", "--is-ancestor", "develop", _branch(ws, tid)).returncode == 0
    assert _markers(ws, "gate-marker")
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 0


def test_setext_underline_without_merge_is_not_a_failure(workspace, tmp_path):
    ws = workspace()
    hook = _hook(tmp_path, "open('DOC.rst', 'w').write('Install\\n=======\\n')\n")
    tid = _ticket(ws, f"FAKE_HOOK: {hook}")
    ws.orch("run", "--max", "1")
    assert _state_ticket(ws, "csaf-toolkit", tid)["attempts"] == 0
    assert _markers(ws, "gate-marker")


def test_merge_gate_sees_base_despite_dirty_worktree(workspace):
    """The post-commit gate may leave artifacts; a dirty worktree is held, never gated unsynced."""
    ws = workspace()
    cfg = ws.root / "sys" / "orch.toml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            'require_approval = true\ntest_command = ""\nreuse_gate_results = false',
        ),
        encoding="utf-8",
    )
    stale = ws.root / "stale-gate"
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        f"TEST: touch gate-out; test -f other.txt || touch {stale}",
        "-p",
        "1",
    )["id"]
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    stale.unlink(missing_ok=True)
    (ws.root / "csaf-toolkit" / "other.txt").write_text("x\n")
    _git(ws, "add", "other.txt")
    _git(ws, "commit", "-qm", "Add other.txt on develop")
    base_tip = _git(ws, "rev-parse", "develop").stdout
    ws.approve_and_run(tid)
    labels = ws.issues("csaf-toolkit")[tid]["labels"]
    assert "ready-to-merge" in labels and "needs-human" in labels
    assert _git(ws, "rev-parse", "develop").stdout == base_tip
    assert not stale.exists(), "the merge gate ran although the worktree was dirty"
    (ws.root / ".orch-worktrees" / "csaf-toolkit" / tid / "gate-out").unlink()
    out = ws.approve_and_run(tid)
    assert "merged into" in out, out
    assert not stale.exists(), "the merge gate ran on a branch without the base"
