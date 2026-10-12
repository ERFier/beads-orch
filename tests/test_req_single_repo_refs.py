"""REQ-61 (delegate targets) and REQ-62 (reference directories), offline with the fakes."""

from __future__ import annotations

import json
import subprocess

import pytest

from beads_orch import gitops
from beads_orch.config import C


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def _creates(log):
    if not log.exists():
        return []
    rows = [json.loads(x)["argv"] for x in log.read_text().splitlines()]
    return [a for a in rows if a and a[0] == "create"]


def _delegate(ws, tmp_path, monkeypatch, labels, *run_args):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    first = _creates(log)
    assert first == []
    ws.bd("sys", "create", "WP", "-t", "feature", "-l", labels, "-d", "x")
    n_setup = len(_creates(log))
    ws.orch("run", "--once", *run_args)
    return _creates(log)[n_setup:]


def _needs_human(ws):
    return [x for x in ws.issues("sys").values() if "needs-human" in x["labels"]]


def _no_epics(ws, repos=("sys", "csaf-toolkit", "csaf-pipeline")):
    for repo in repos:
        assert [x for x in ws.issues(repo).values() if x["issue_type"] == "epic"] == [], repo


@pytest.mark.e2e
def test_req61_a_system_repo_target_rejected(workspace, tmp_path, monkeypatch):
    ws = workspace()
    created = _delegate(ws, tmp_path, monkeypatch, "role:delegate,repo:sys")
    assert _needs_human(ws)
    assert created == []
    _no_epics(ws)
    assert ws.issues("csaf-toolkit") == {} and ws.issues("csaf-pipeline") == {}


@pytest.mark.e2e
@pytest.mark.parametrize("target", ["nope", "../b"])
def test_req61_b_unknown_or_traversal_target_rejected(workspace, tmp_path, monkeypatch, target):
    ws = workspace()
    created = _delegate(ws, tmp_path, monkeypatch, f"role:delegate,repo:{target}")
    assert _needs_human(ws)
    assert created == []
    _no_epics(ws)
    assert not (ws.root.parent / "b").exists()


@pytest.mark.e2e
def test_req61_c_missing_repo_label_rejected(workspace, tmp_path, monkeypatch):
    ws = workspace()
    created = _delegate(ws, tmp_path, monkeypatch, "role:delegate")
    assert _needs_human(ws)
    assert created == []
    _no_epics(ws)


@pytest.mark.e2e
def test_req61_d_second_system_repo_rejected(workspace, tmp_path, monkeypatch):
    ws = workspace()
    sys2 = ws.root / "sys2"
    sys2.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=sys2, check=True)
    cfg = ws.sys / "orch.toml"
    cfg.write_text(
        cfg.read_text() + '\n[repos.sys2]\npath = "sys2"\nlevel = "system"\nbase_branch = "main"\n'
    )
    created = _delegate(ws, tmp_path, monkeypatch, "role:delegate,repo:sys2")
    assert _needs_human(ws)
    assert created == []
    _no_epics(ws, ("sys", "sys2", "csaf-toolkit", "csaf-pipeline"))


@pytest.mark.e2e
def test_req61_e_repo_level_target_gets_epic_and_plan(workspace, tmp_path, monkeypatch):
    ws = workspace()
    created = _delegate(ws, tmp_path, monkeypatch, "role:delegate,repo:csaf-toolkit", "--max", "1")
    assert len(created) == 2
    issues = list(ws.issues("csaf-toolkit").values())
    assert len([x for x in issues if x["issue_type"] == "epic"]) == 1
    assert len([x for x in issues if "role:plan" in x["labels"]]) == 1
    assert _needs_human(ws) == []
    assert ws.issues("csaf-pipeline") == {}


@pytest.mark.e2e
@pytest.mark.parametrize("opts", ['reference = "system"', ""])
def test_req62_a_single_repo_system_reference_is_empty(workspace, opts):
    extra = f'\n[roles.refrole]\nlevel = "repo"\nkind = "work"\ntool = "fake"\nprompt = "worker.md"\n{opts}\n'
    ws = workspace(single=True, extra_roles=extra)
    _load(ws)
    rc = C.roles["refrole"]
    assert rc.get("reference", "system") == "system"
    assert gitops.reference_dirs(rc, "app") == []
    ws.bd("app", "create", "Impl", "-t", "task", "-l", "role:refrole", "-d", "TEST: true")
    ws.orch("run", "--once")
    assert not (ws.root / ".orch-snapshot" / "app").exists()


def test_req62_b_single_repo_reference_all_snapshots_only_app(workspace):
    ws = workspace(single=True)
    _load(ws)
    dirs = gitops.reference_dirs({"reference": "all"}, "app")
    assert dirs == [C.snap / "app"]
    assert C.snap == ws.root / ".orch-snapshot"
    assert sorted(p.name for p in C.snap.iterdir()) == ["app"]


def test_req62_c_multi_repo_system_reference_is_exactly_sys(workspace):
    ws = workspace()
    _load(ws)
    assert gitops.reference_dirs({"reference": "system"}, "csaf-toolkit") == [C.snap / "sys"]
    assert sorted(p.name for p in C.snap.iterdir()) == ["sys"]
    assert gitops.reference_dirs({"reference": "system"}, "sys") == []
