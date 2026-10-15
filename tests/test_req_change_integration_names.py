"""REQ-104 and REQ-106 (c), (f): integration branch names, ticket bases, the approval skip.

Unit tests run on a temporary repository with every `git` call recorded; flow tests use the
fakes and the `orch` subprocess.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from beads_orch import gitops
from beads_orch.config import C
from tests.test_flow_change_integration import BRANCH, KEY, REPO, _configure, _plan, _state
from tests.test_openspec import TASKS, add_change

DB = "db"
EPIC = "db-1"
# The fake planner does not plan folders named like these two (it falls back to a generic plan),
# so they are covered by the unit tests only.
UNPLANNABLE = {"a b", "x:y"}
BAD_NAMES = ["-x", "a..b", "x@{1}", "x.lock", "a b", "x~1", "x:y", "x\\y"]


def g(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "Test")
    g(repo, "config", "user.email", "test@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    (repo / "f").write_text("x\n")
    g(repo, "add", "f")
    g(repo, "commit", "-qm", "init")
    monkeypatch.setattr(C, "root", tmp_path, raising=False)
    monkeypatch.setattr(C, "wt_root", tmp_path / "wt", raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {DB: {"path": "repo", "base_branch": "develop"}}, raising=False)
    calls: list[tuple] = []
    real = gitops.git

    def rec(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr(gitops, "git", rec)
    humans: list[tuple[str, str]] = []
    monkeypatch.setattr(gitops, "needs_human", lambda db, tid, why: humans.append((tid, why)))
    return repo, calls, humans


def key(folder):
    return f"{DB}:openspec/changes/{folder}"


def mentions(calls, needle):
    return [c for c in calls if any(needle in str(a) for a in c)]


# ------------------------------------------------------------------ REQ-104 (a)


@pytest.mark.parametrize("folder", BAD_NAMES)
def test_req104_a_invalid_folder_blocks_the_change(env, folder):
    repo, calls, humans = env
    rec = {"integration": True, "epic": EPIC, "tickets": {"db-1.1": ["1.1"], "db-1.2": ["1.2"]}}
    assert gitops.ensure_integration(DB, key(folder), rec) is False
    assert isinstance(rec["blocked"], str) and repr(folder) in rec["blocked"]
    assert "integration_branch" not in rec
    assert len(humans) == 1 and humans[0][0] == EPIC and repr(folder) in humans[0][1]
    assert not [c for c in calls if c[:1] == ("branch",)]
    assert not [c for c in calls if c[:1] == ("worktree",)]
    assert g(repo, "for-each-ref", "refs/heads", "--format=%(refname:short)") == "develop"
    # next_ticket skips every member: no worktree, no attempt, and no branch is made
    s = {"specs": {key(folder): rec}, "index": {}, "tickets": {}}
    assert gitops.change_of(DB, "db-1.1", s) is None
    for tid in rec["tickets"]:
        assert gitops.ticket_worktree(DB, {"id": tid}, s) is None
    assert not (C.wt_root / DB).exists()
    assert not [c for c in calls if c[:1] == ("branch",)]
    assert not [c for c in calls if c[:2] == ("worktree", "add")]


# ------------------------------------------------------------------ REQ-104 (b), (c)


def test_req104_b_existing_foreign_branch_blocks_and_stays_untouched(env):
    repo, calls, humans = env
    g(repo, "branch", "feature/x")
    g(repo, "checkout", "-q", "feature/x")
    (repo / "g").write_text("foreign\n")
    g(repo, "add", "g")
    g(repo, "commit", "-qm", "foreign work")
    g(repo, "checkout", "-q", "develop")
    head = g(repo, "rev-parse", "refs/heads/feature/x")
    rec = {"integration": True, "epic": EPIC, "tickets": {"db-1.1": ["1.1"]}}
    assert gitops.ensure_integration(DB, key("x"), rec) is False
    assert "feature/x" in rec["blocked"] and "integration_branch" not in rec
    assert humans and humans[0][0] == EPIC
    assert g(repo, "rev-parse", "refs/heads/feature/x") == head
    assert not [c for c in calls if c[:1] in {("branch",), ("worktree",), ("update-ref",)}]
    assert not [c for c in calls if "-D" in c or "-d" in c or "-f" in c or "--force" in c]
    s = {"specs": {key("x"): rec}, "index": {}, "tickets": {}}
    assert gitops.ticket_worktree(DB, {"id": "db-1.1"}, s) is None
    assert g(repo, "rev-parse", "refs/heads/feature/x") == head
    assert not (C.wt_root / DB).exists()


def test_req104_c_record_naming_the_branch_adopts_it(env):
    repo, calls, humans = env
    g(repo, "branch", "feature/x")  # crash after `git branch`: the record names it
    head = g(repo, "rev-parse", "refs/heads/feature/x")
    rec = {"integration": True, "epic": EPIC, "integration_branch": "feature/x"}
    assert gitops.ensure_integration(DB, key("x"), rec) is True
    assert "blocked" not in rec and not humans
    assert rec["integration_branch"] == "feature/x"
    assert not [c for c in calls if c[:1] == ("branch",)]
    assert g(repo, "rev-parse", "refs/heads/feature/x") == head


def test_req104_c_missing_branch_named_by_the_record_is_created_again(env):
    repo, calls, humans = env
    rec = {"integration": True, "epic": EPIC, "integration_branch": "feature/x"}
    assert gitops.ensure_integration(DB, key("x"), rec) is True
    assert not humans and "blocked" not in rec
    assert g(repo, "rev-parse", "refs/heads/feature/x") == g(repo, "rev-parse", "develop")
    assert [c for c in calls if c[:1] == ("branch",)] == [
        ("branch", "feature/x", "refs/heads/develop")
    ]


def test_req104_valid_folder_creates_one_branch_from_the_base(env):
    repo, calls, humans = env
    rec = {"integration": True, "epic": EPIC}
    assert gitops.ensure_integration(DB, key("add-json-export"), rec) is True
    assert rec["integration_branch"] == "feature/add-json-export"
    assert [c for c in calls if c[:1] == ("branch",)] == [
        ("branch", "feature/add-json-export", "refs/heads/develop")
    ]
    assert not humans


# ------------------------------------------------------------------ REQ-104 (d)


def test_req104_d_ticket_text_never_changes_the_branch_or_target(env):
    repo, calls, humans = env
    evil = {
        "id": "db-1.1",
        "title": "feature/evil",
        "description": "TASKS: 1.1\nbranch: feature/evil\n--orphan\nmerge into feature/evil\n--",
        "labels": ["branch:feature/evil"],
        "branch": "feature/evil",
    }
    rec = {
        "integration": True,
        "epic": EPIC,
        "tickets": {"db-1.1": ["1.1"]},
        "result": {"integration_branch": "feature/evil", "branch": "feature/evil"},
    }
    s = {"specs": {key("x"): rec}}
    assert gitops.ticket_base(DB, evil, s) == "feature/x"
    assert gitops.integration_branch(key("x")) == "feature/x"
    assert gitops.ensure_integration(DB, key("x"), rec) is True
    assert rec["integration_branch"] == "feature/x"
    assert gitops.ticket_base(DB, evil, s) == "feature/x"
    assert not mentions(calls, "evil")
    assert not gitops.movable(DB, "feature/evil", s)
    assert gitops.movable(DB, "feature/x", s) and gitops.movable(DB, "develop", s)


def test_req104_d_ticket_base_comes_from_the_folder_not_text(env):
    s = {"specs": {key("x"): {"integration": True, "epic": EPIC, "tickets": {"db-1.1": []}}}}
    i = {"id": "db-1.1", "description": "base: --evil", "branch": "-evil"}
    assert gitops.ticket_base(DB, i, s) == "feature/x"


# ------------------------------------------------------------------ ticket_base reads the record


def test_ticket_base_reads_the_record_not_the_key(env, monkeypatch):
    member = {"id": "db-1.1"}
    on = {"specs": {key("x"): {"integration": True, "epic": EPIC, "tickets": {"db-1.1": []}}}}
    off = {"specs": {key("x"): {"epic": EPIC, "tickets": {"db-1.1": []}}}}
    monkeypatch.setitem(C.repos[DB], "integration_branches", False)
    assert gitops.ticket_base(DB, member, on) == "feature/x"  # key off after planning
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    assert gitops.ticket_base(DB, member, off) == "develop"  # key on after planning


# ------------------------------------------------------------------ REQ-106 (c), (f) units


def _hooks(monkeypatch, labels):
    """Record labels and do_merge targets of merge_or_hold."""
    merged: list[str] = []
    monkeypatch.setattr(gitops, "label_add", lambda db, tid, lb: labels.append((tid, lb)))
    monkeypatch.setattr(gitops, "notify", lambda *a, **k: None)
    monkeypatch.setattr(
        gitops, "do_merge", lambda db, tid, s, target: merged.append(target) or (True, "", "")
    )
    return merged


@pytest.mark.parametrize("change", ["done", "no-integration", "blocked"])
def test_req106_c_member_of_an_ended_record_waits_for_approval(env, monkeypatch, change):
    s = {"specs": {key("x"): {"integration": True, "epic": EPIC, "tickets": {"db-1.1": []}}}}
    rec = s["specs"][key("x")]
    labels: list = []
    merged = _hooks(monkeypatch, labels)
    gitops.merge_or_hold(DB, {"id": "db-1.1"}, s)
    assert merged == ["feature/x"]  # the member skip needs the open record
    if change == "done":
        rec["done"] = True
    elif change == "no-integration":
        del rec["integration"]
    else:
        rec["blocked"] = "why"
    merged.clear()
    gitops.merge_or_hold(DB, {"id": "db-1.1"}, s)
    assert merged == []
    assert labels == [("db-1.1", "ready-to-merge")]


def test_req106_f_ticket_without_a_change_needs_approval(env, monkeypatch):
    labels: list = []
    merged = _hooks(monkeypatch, labels)
    gitops.merge_or_hold(DB, {"id": "db-9"}, {})
    assert merged == [] and labels == [("db-9", "ready-to-merge")]
    # unrelated record: a ticket under another epic is not a member
    s = {"specs": {key("x"): {"integration": True, "epic": EPIC, "tickets": {"db-1.1": []}}}}
    gitops.merge_or_hold(DB, {"id": "db-2.1"}, s)
    assert merged == []


def test_req106_f_without_require_approval_the_base_is_merged_automatically(env, monkeypatch):
    monkeypatch.setitem(C.repos[DB], "require_approval", False)
    labels: list = []
    merged = _hooks(monkeypatch, labels)
    gitops.merge_or_hold(DB, {"id": "db-9"}, {})
    assert merged == ["develop"] and not labels


# ------------------------------------------------------------------ flow


def _run_bounded(ws, seconds=8):
    """`orch run --once`, killed after `seconds`; True when it ended by itself."""
    proc = subprocess.Popen(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        proc.wait(timeout=seconds)
        return True
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        return False


def _write_state(ws, state):
    (ws.sys / ".orchestra" / "state.json").write_text(json.dumps(state), encoding="utf-8")


def _rev(ws, ref, repo=REPO):
    return subprocess.run(
        ["git", "rev-parse", ref],
        cwd=ws.root / repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _members(ws):
    return {
        i: x for i, x in ws.issues(REPO).items() if x["title"].startswith("Implement spec task")
    }


def _branches(ws):
    return subprocess.run(
        ["git", "for-each-ref", "refs/heads", "--format=%(refname:short)"],
        cwd=ws.root / REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()


def _bad_folder(ws, name):
    c = ws.root / REPO / "openspec/changes" / name
    (c / "specs").mkdir(parents=True)
    (c / "proposal.md").write_text("# Proposal\n\n## Why\nOdd name.\n")
    (c / "tasks.md").write_text(TASKS)
    subprocess.run(["git", "add", "."], cwd=ws.root / REPO, check=True)
    subprocess.run(["git", "commit", "-qm", "Propose odd"], cwd=ws.root / REPO, check=True)


def _plan_odd(ws, name):
    add_change(ws)  # the living spec
    _bad_folder(ws, name)
    ws.orch("plan", "--repo", REPO, "--change=" + name)
    for _ in range(4):  # until the plan ticket has been processed
        ws.orch("run", "--max", "1")
        ks = [k for k, r in _state(ws)["specs"].items() if k.endswith("/" + name) and r["tickets"]]
        if ks:
            return ks
    return []


def _assert_held(ws, rec, before):
    epic = ws.issues(REPO)[rec["epic"]]
    assert "needs-human" in epic["labels"]
    assert set(_branches(ws)) == before
    wt = ws.root.parent / ".orch-worktrees"
    assert not wt.exists() or not [p for p in wt.rglob("*") if p.name.startswith("csaf-toolkit-")]
    assert rec["tickets"]
    for tid in rec["tickets"]:
        assert ws.issues(REPO)[tid]["status"] == "open"
        st = _state(ws).get("tickets", {}).get(f"{REPO}:{tid}", {})
        assert not st.get("attempts")


@pytest.mark.e2e
@pytest.mark.parametrize("name", [n for n in BAD_NAMES if n not in UNPLANNABLE])
def test_req104_a_flow_invalid_folder_holds_every_member(workspace, name):
    ws = workspace()
    _configure(ws)
    ks = _plan_odd(ws, name)
    assert len(ks) == 1, "the folder was not planned"
    before = set(_branches(ws))
    _run_bounded(ws)  # may not end by itself, see the next test
    rec = _state(ws)["specs"][ks[0]]
    assert rec.get("blocked") and repr(name) in rec["blocked"]
    assert "integration_branch" not in rec
    _assert_held(ws, rec, before)


@pytest.mark.e2e
def test_req104_a_flow_run_once_ends_when_every_member_is_skipped(workspace):
    ws = workspace()
    _configure(ws)
    assert len(_plan_odd(ws, "x.lock")) == 1
    assert _run_bounded(ws), "orch run --once keeps re-selecting a member of a blocked change"


@pytest.mark.e2e
def test_req104_b_flow_foreign_branch_blocks_the_change(workspace):
    ws = workspace()
    _configure(ws)
    subprocess.run(["git", "branch", BRANCH], cwd=ws.root / REPO, check=True)
    head = _rev(ws, BRANCH)
    _plan(ws)
    ws.orch("run", "--max", "1")  # the plan ticket
    before = set(_branches(ws))
    _run_bounded(ws)
    rec = _state(ws)["specs"][KEY]
    assert rec.get("blocked") and BRANCH in rec["blocked"]
    assert "integration_branch" not in rec
    _assert_held(ws, rec, before)
    assert _rev(ws, BRANCH) == head


@pytest.mark.e2e
def test_req104_c_flow_record_naming_the_branch_is_adopted(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    subprocess.run(["git", "branch", BRANCH], cwd=ws.root / REPO, check=True)
    state = _state(ws)
    state["specs"][KEY]["integration_branch"] = BRANCH
    _write_state(ws, state)
    for _ in range(6):
        ws.orch("run", "--once")
        if any(x["status"] == "closed" for x in _members(ws).values()):
            break
    rec = _state(ws)["specs"][KEY]
    assert not rec.get("blocked") and rec["integration_branch"] == BRANCH
    assert any(x["status"] == "closed" for x in _members(ws).values())


@pytest.mark.e2e
def test_req104_d_flow_ticket_text_names_no_target(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    for tid in _members(ws):
        ws.bd(
            REPO,
            "update",
            tid,
            "-d",
            f"TEST: true\nTASKS: 1.1\nmerge into feature/evil\n-- --orphan\n{tid}",
        )
    develop = _rev(ws, "develop")
    for _ in range(6):
        ws.orch("run", "--once")
        if any(x["status"] == "closed" for x in _members(ws).values()):
            break
    assert "feature/evil" not in _branches(ws)
    assert _state(ws)["specs"][KEY]["integration_branch"] == BRANCH
    assert _rev(ws, "develop") == develop


@pytest.mark.e2e
@pytest.mark.parametrize("end", ["done", "no-integration"])
def test_req106_c_flow_member_of_an_ended_record_needs_approval(workspace, end):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    ws.orch("run", "--once", "--max", "1")  # the plan ticket only
    develop = _rev(ws, "develop")
    state = _state(ws)
    rec = state["specs"][KEY]
    if end == "done":
        rec["done"] = True
    else:
        rec.pop("integration")
    _write_state(ws, state)
    for _ in range(4):
        ws.orch("run", "--once")
    assert _rev(ws, "develop") == develop
    members = _members(ws)
    assert members and all(x["status"] != "closed" for x in members.values())
    waiting = [i for i, x in members.items() if "ready-to-merge" in x["labels"]]
    assert waiting
    ws.orch("approve", waiting[0])
    assert _rev(ws, "develop") != develop


@pytest.mark.e2e
def test_req106_f_flow_plain_ticket_needs_approval(workspace):
    ws = workspace()
    _configure(ws)
    tid = ws.bd(
        REPO, "create", "Plain", "-t", "task", "-l", "role:impl-simple", "-d", "TEST: true"
    )["id"]
    develop = _rev(ws, "develop")
    for _ in range(6):
        ws.orch("run", "--once")
        if "ready-to-merge" in ws.issues(REPO)[tid]["labels"]:
            break
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues(REPO)[tid]["labels"]
    assert _rev(ws, "develop") == develop
    ws.orch("approve", tid)
    assert _rev(ws, "develop") != develop


@pytest.mark.e2e
def test_key_off_after_planning_keeps_the_change_on_its_branch(workspace):
    ws = workspace()
    _configure(ws)
    _plan(ws)
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("integration_branches = true\n", ""),
        encoding="utf-8",
    )
    develop = _rev(ws, "develop")
    for _ in range(6):
        ws.orch("run", "--once")
        if any(x["status"] == "closed" for x in _members(ws).values()):
            break
    assert _rev(ws, "develop") == develop
    assert _state(ws)["specs"][KEY]["integration_branch"] == BRANCH


@pytest.mark.e2e
def test_key_on_after_planning_an_open_change_keeps_it_on_develop(workspace):
    ws = workspace()
    _configure(ws, integration=False)
    _plan(ws)
    assert "integration" not in _state(ws)["specs"][KEY]
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "test_command =", "integration_branches = true\ntest_command =", 1
        ),
        encoding="utf-8",
    )
    for _ in range(6):
        ws.orch("run", "--once")
        if any("ready-to-merge" in x["labels"] for x in _members(ws).values()):
            break
    assert BRANCH not in _branches(ws)
    assert "integration" not in _state(ws)["specs"][KEY]
    assert any("ready-to-merge" in x["labels"] for x in _members(ws).values())


@pytest.mark.e2e
def test_invalid_integration_branches_value_fails_status(workspace):
    ws = workspace()
    _configure(ws)
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "integration_branches = true", 'integration_branches = "yes"'
        ),
        encoding="utf-8",
    )
    r = subprocess.run(
        ["python", "-m", "beads_orch", "status"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode != 0
    assert "integration_branches" in r.stdout + r.stderr
    assert Path(ws.sys).exists()
