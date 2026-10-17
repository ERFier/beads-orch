"""Integration branches end to end (ADR-0019): tickets of a change run on feature/<name>."""

from __future__ import annotations

import json
import subprocess

from tests.e2e.test_openspec import CHANGE, add_change

REPO = "csaf-toolkit"
BRANCH = "feature/add-json-export"
KEY = f"{REPO}:{CHANGE}"


def _git(ws, *args, repo=REPO):
    return subprocess.run(
        ["git", *args],
        cwd=ws.root / repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def _rev(ws, ref):
    return _git(ws, "rev-parse", ref)


def _configure(ws, *, integration=True, approval=True, gate="true"):
    """integration_branches on, and the fake agent wrapped to save each prompt it receives."""
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    key = "integration_branches = true\n" if integration else ""
    text = text.replace(
        'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"',
        f"require_approval = {str(approval).lower()}\n{key}test_command = {json.dumps(gate)}\n"
        'adr_dir = "docs/adr"',
        1,
    )
    prompts = ws.root / "prompts"
    prompts.mkdir(exist_ok=True)
    script = f'printf %s "$1" > "{prompts}/$$.txt"; exec agent -p "$1"'
    for tool in ("fake", "qwen"):
        text = text.replace(
            f'[tools.{tool}]\ncmd = ["agent", "-p", "{{prompt}}"]',
            f'[tools.{tool}]\ncmd = ["sh", "-c", {json.dumps(script)}, "wrap", "{{prompt}}"]',
        )
    path.write_text(text, encoding="utf-8")
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Configure", repo="sys")


def _state(ws):
    return json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))


def _titled(ws, prefix):
    return {i: x for i, x in ws.issues(REPO).items() if x["title"].startswith(prefix)}


def _plan(ws):
    add_change(ws)
    ws.orch("plan", "--repo", REPO, "--change", "add-json-export")


def _develop_commits(ws):
    return _git(ws, "rev-list", "--count", "develop")


def _drive(ws, rounds=12):
    """Run passes until the first Implement ticket is closed; never approve."""
    out = ""
    for _ in range(rounds):
        out += ws.orch("run", "--once")
        if any(x["status"] == "closed" for x in _titled(ws, "Implement spec task").values()):
            return out
    raise AssertionError("no member ticket was merged")


def test_member_runs_on_integration_branch_and_merges_without_approval(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    develop = _rev(ws, "develop")
    out = _drive(ws)

    assert f"merged into {REPO}/{BRANCH}" in out
    assert _rev(ws, "develop") == develop
    assert _git(ws, "rev-parse", "--verify", f"refs/heads/{BRANCH}")
    assert _git(ws, "merge-base", "--is-ancestor", develop, BRANCH) == ""
    assert _rev(ws, BRANCH) != develop
    closed = [x for x in _titled(ws, "Implement spec task").values() if x["status"] == "closed"]
    assert closed
    assert "ready-to-merge" not in json.dumps(closed)
    assert _state(ws)["specs"][KEY]["integration_branch"] == BRANCH
    # the first member's branch started from the integration branch (fork point on it)
    log = _git(ws, "log", "--first-parent", "--format=%s", BRANCH)
    assert "Merge branch 'feature/" in log and f"into {BRANCH}" in log


def test_worker_prompt_names_the_integration_branch_as_base(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    ws.orch("run", "--once")
    texts = [p.read_text(encoding="utf-8") for p in (ws.root / "prompts").glob("*.txt")]
    assert texts
    assert any(BRANCH in t for t in texts)
    assert not any(
        "`develop`" in t and "base branch" in t.lower() and BRANCH not in t for t in texts
    )


def test_ticket_without_a_change_waits_for_approval_and_merges_into_develop(workspace):
    ws = workspace()
    _configure(ws)
    tid = ws.bd(
        REPO, "create", "Plain task", "-t", "task", "-l", "role:impl-simple", "-d", "TEST: true"
    )["id"]
    develop = _rev(ws, "develop")
    for _ in range(6):
        ws.orch("run", "--once")
        if "ready-to-merge" in ws.issues(REPO)[tid]["labels"]:
            break
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
    assert _rev(ws, "develop") == develop
    out = ws.orch("approve", tid)
    assert f"merged into {REPO}/develop" in out
    assert _rev(ws, "develop") != develop
    assert ws.issues(REPO)[tid]["status"] == "closed"


def test_turning_the_key_off_keeps_the_change_on_its_branch(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    develop = _rev(ws, "develop")
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("integration_branches = true\n", ""),
        encoding="utf-8",
    )
    _drive(ws)
    assert _rev(ws, "develop") == develop
    assert _rev(ws, BRANCH) != develop


def test_member_of_a_done_record_is_not_merged_into_develop_without_approval(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    ws.orch("run", "--once", "--max", "1")  # planning only
    develop = _rev(ws, "develop")
    state = _state(ws)
    state["specs"][KEY]["done"] = True
    (ws.sys / ".orchestra" / "state.json").write_text(json.dumps(state), encoding="utf-8")
    for _ in range(4):
        ws.orch("run", "--once")
    assert _rev(ws, "develop") == develop
    members = _titled(ws, "Implement spec task")
    assert members
    assert all(x["status"] != "closed" for x in members.values())
    assert any("ready-to-merge" in x["labels"] for x in members.values())


def _drive_one_member(ws, rounds=20):
    """One ticket per pass, until the first Implement ticket is closed; never approve."""
    for _ in range(rounds):
        ws.orch("run", "--once", "--max", "1")
        if any(x["status"] == "closed" for x in _titled(ws, "Implement spec task").values()):
            return
    raise AssertionError("no member ticket was merged")


def _land_on_develop(ws, *names):
    """A commit on develop (as another change landing); the same file name as a member's
    work makes it conflict."""
    for name in names:
        (ws.root / REPO / name).write_text("landed\n", encoding="utf-8")
    _git(ws, "add", ".")
    _git(ws, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "Landed")


def _contains_develop(ws):
    r = subprocess.run(
        ["git", "merge-base", "--is-ancestor", "develop", BRANCH],
        cwd=ws.root / REPO,
        capture_output=True,
        check=False,
    )
    return r.returncode == 0


def _member_states(ws):
    return {i: x["status"] for i, x in _titled(ws, "Implement spec task").items()}


def test_integration_branch_follows_a_base_that_moved(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    _drive_one_member(ws)
    _land_on_develop(ws, "landed.txt")
    assert not _contains_develop(ws)
    before = len([x for x in _states(ws) if x == "closed"])
    for _ in range(8):
        ws.orch("run", "--once")
        if len([x for x in _states(ws) if x == "closed"]) > before:
            break
    assert _contains_develop(ws)
    assert (_git(ws, "show", f"{BRANCH}:landed.txt")) == "landed"
    assert "conflict" not in _state(ws)["specs"][KEY]


def _attempts(ws):
    """Attempts of the member tickets that were attempted, by ticket (a state entry with
    0 attempts only means the loop looked at the ticket, which the dispatch order may do)."""
    ids = set(_member_states(ws))
    return {
        k: v["attempts"]
        for k, v in _state(ws)["tickets"].items()
        if k.split(":")[-1] in ids and v["attempts"]
    }


def _states(ws):
    return list(_member_states(ws).values())


def test_conflicting_base_holds_the_change_until_the_human_merges_it(workspace, tmp_path):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    _drive_one_member(ws)
    _land_on_develop(ws, "1.1.py", "1.2.py", "2.1.py")
    members, branch = _member_states(ws), _rev(ws, BRANCH)
    attempts = _attempts(ws)
    out = ""
    for _ in range(4):
        out += ws.orch("run", "--once")

    rec = _state(ws)["specs"][KEY]
    assert rec["conflict"] and all(p.endswith(".py") for p in rec["conflict"])
    assert _member_states(ws) == members
    assert _attempts(ws) == attempts
    assert _rev(ws, BRANCH) == branch
    assert "needs-human" in ws.issues(REPO)[rec["epic"]]["labels"]
    assert "held by change" in out and rec["conflict"][0] in out

    manual = tmp_path / "manual"
    _git(ws, "worktree", "add", "-q", "--detach", str(manual), BRANCH)
    merge = subprocess.run(
        [
            "git",
            "-c",
            "user.name=T",
            "-c",
            "user.email=t@example.com",
            "merge",
            "-X",
            "ours",
            "--no-edit",
            "develop",
        ],
        cwd=manual,
        capture_output=True,
        text=True,
        check=True,
    )
    assert merge.returncode == 0
    _git(
        ws,
        "branch",
        "-f",
        BRANCH,
        subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=manual, capture_output=True, text=True, check=True
        ).stdout.strip(),
    )
    _git(ws, "worktree", "remove", "--force", str(manual))

    for _ in range(8):
        ws.orch("run", "--once")
        if _state(ws)["specs"][KEY].get("conflict") is None and (
            len([x for x in _states(ws) if x == "closed"]) > 1
        ):
            break
    rec = _state(ws)["specs"][KEY]
    assert "conflict" not in rec
    assert "needs-human" not in ws.issues(REPO)[rec["epic"]]["labels"]
    assert len([x for x in _states(ws) if x == "closed"]) > 1


def _epic(ws):
    return _state(ws)["specs"][KEY]["epic"]


def _drive_to_epic(ws, rounds=30):
    """Run passes until the epic waits with ready-to-merge (or is closed)."""
    for _ in range(rounds):
        ws.orch("run", "--once")
        epic = ws.issues(REPO).get(_state(ws)["specs"][KEY].get("epic") or "")
        if epic and ("ready-to-merge" in epic["labels"] or epic["status"] == "closed"):
            return epic
    raise AssertionError("the change never reached its change merge")


def _parents(ws, ref):
    return _git(ws, "rev-list", "--parents", "-n", "1", ref).split()[1:]


def test_one_approval_merges_the_whole_change_and_closes_the_epic(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    develop = _rev(ws, "develop")
    epic = _drive_to_epic(ws)
    eid = epic["id"]

    assert "ready-to-merge" in epic["labels"] and epic["status"] != "closed"
    assert _rev(ws, "develop") == develop
    work = [x for x in ws.issues(REPO).values() if x["id"] != eid]
    assert work and all(x["status"] == "closed" for x in work)
    assert any(x["title"].startswith("Archive") for x in work)
    rec = _state(ws)["specs"][KEY]
    assert rec["change_merge"] == "pending" and not rec.get("done")
    branch = _rev(ws, BRANCH)

    out = ws.orch("approve", eid)
    assert f"merged into {REPO}/develop" in out
    assert _git(ws, "rev-list", "--count", "--first-parent", f"{develop}..develop") == "1"
    assert _parents(ws, "develop") == [develop, branch]
    assert _git(ws, "branch", "--list", BRANCH) == ""
    closed = ws.issues(REPO)[eid]
    assert closed["status"] == "closed" and "ready-to-merge" not in closed["labels"]
    ws.orch("run", "--once")
    assert _state(ws)["specs"][KEY]["done"] is True


def test_failing_change_merge_gate_holds_the_epic_without_reopening_tickets(workspace):
    ws = workspace()
    flagfile = ws.root / "fail-change-gate"
    gate = f'if [ -e "{flagfile}" ]; then echo "FAILED tests/test_export.py::test_json"; exit 1; fi'
    _configure(ws, gate=gate)
    _plan(ws)
    develop = _rev(ws, "develop")
    epic = _drive_to_epic(ws)
    eid = epic["id"]
    tickets = {i: x["status"] for i, x in ws.issues(REPO).items() if i != eid}
    flagfile.write_text("x", encoding="utf-8")

    out = ws.orch("approve", eid)
    after = ws.issues(REPO)
    assert _rev(ws, "develop") == develop
    assert {"ready-to-merge", "needs-human"} <= set(after[eid]["labels"])
    assert after[eid]["status"] != "closed"
    assert "test_export.py::test_json" in out + json.dumps(after)
    assert {i: x["status"] for i, x in after.items() if i != eid} == tickets
    assert _git(ws, "branch", "--list", BRANCH)


def test_change_merges_automatically_without_required_approval(workspace):
    ws = workspace()
    _configure(ws, approval=False)
    _plan(ws)
    develop = _rev(ws, "develop")
    for _ in range(30):
        ws.orch("run", "--once")
        if _state(ws)["specs"][KEY].get("done"):
            break
    assert _state(ws)["specs"][KEY]["done"] is True
    assert ws.issues(REPO)[_epic(ws)]["status"] == "closed"
    assert _git(ws, "rev-list", "--count", "--first-parent", f"{develop}..develop") == "1"
    assert len(_parents(ws, "develop")) == 2 and _parents(ws, "develop")[0] == develop
    assert _git(ws, "branch", "--list", BRANCH) == ""
