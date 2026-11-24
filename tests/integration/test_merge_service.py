"""Ticket merges, the crash recovery and change merges on the merge service (REQ-620 to REQ-623).

`gitops.do_merge` hands a ticket to `app.merge` and a change epic to the change merge; both end
in the service's epilogue. Fake `bd` stand-ins and temporary git repositories, no real model.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters import git as adapters_git
from beads_orch.adapters.git import ops
from beads_orch.app import events as app_events
from beads_orch.app import gate as gates
from beads_orch.app import gitops, pool, specs
from beads_orch.app import merge as app_merge
from beads_orch.core.merge import MergeKind, MergeStep
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from beads_orch.ports.vcs import MergeOutcome
from beads_orch.store import merges as merge_store
from beads_orch.store import state as state_mod
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_change_merge import commit, replan, rev  # noqa: F401
from tests.integration.test_change_merge import env as change_env  # noqa: F401
from tests.integration.test_events_outbox import stored
from tests.integration.test_gitops import patch_vcs
from tests.integration.test_pipeline_release import env as release_env  # noqa: F401
from tests.integration.test_pipeline_release import start as release_start
from tests.integration.test_pipeline_release import tick as release_tick
from tests.integration.test_req_empty_branch import _noop, _workspace
from tests.integration.test_req_merge_mechanics import env, g, run_merge  # noqa: F401

pytestmark = pytest.mark.component("git")

REAL_RUN_GATE = gates.run_gate  # before any fixture stubs it


@pytest.fixture
def published(monkeypatch):
    """Every event the epilogue publishes (in order), still delivered to the real bus."""
    hooks.HOOKS.setdefault("merged", [])
    seen: list = []
    real = app_events.publish

    def publish(*events):
        seen.extend(events)
        return real(*events)

    monkeypatch.setattr(app_events, "publish", publish)
    return seen


@pytest.fixture
def merge_env(env, monkeypatch, published):  # noqa: F811
    """The mechanics env with a clean event bus and the merge hook recorded."""
    saved = {k: list(v) for k, v in hooks.HOOKS.items()}
    app_events.reset()
    env.delivered = []
    hooks.HOOKS["merged"] = [lambda **kw: env.delivered.append(kw)]
    env.published = published
    env.discards = []
    monkeypatch.setattr(C, "repos", {"db": {}, "other": {}}, raising=False)
    monkeypatch.setattr(
        gitops.journal, "append_gate_discarded", lambda **e: env.discards.append(e) or True
    )
    yield env
    hooks.HOOKS.clear()
    hooks.HOOKS.update(saved)
    app_events.reset()


def _record(e):
    return ticket_repo(e.s).ticket("db", "t-1")


def put_step(e, pinned=None, **over):
    """A stored merge step of t-1 (feature/x into develop), as the service saves it."""
    fields = {
        "unit": UnitRef(UnitKind.TICKET, "db", "t-1"),
        "kind": MergeKind.TICKET_INTO_BASE,
        "source": "feature/x",
        "target": "develop",
        "pinned": pinned or e.head,
        "at": "2026-11-07T00:00:00Z",
    }
    step = MergeStep(**{**fields, **over})
    if not hasattr(e.s, "_base"):  # a real loaded state, so that a drop is merged as a removal
        e.s = state_mod._State(e.s)
        e.s._base = {}
    merge_store.steps(e.s).put(step)
    state_mod.save_state(e.s)
    return step


def test_req620_ticket_merged_into_the_base(merge_env):
    e = merge_env
    assert run_merge(e) == (True, "", "")
    new = g(e.repo, "rev-parse", "develop")
    assert g(e.repo, "show", "-s", "--format=%P", new).split() == [e.old, e.head]
    assert e.log.closes == ["Merged into develop"]
    assert not (e.wt_root / "db" / "t-1").exists()


def test_req620_target_moved_during_the_gate(merge_env, monkeypatch):
    e = merge_env
    patch_vcs(
        monkeypatch,
        merge_into=lambda real, *a, **kw: MergeOutcome(False, "conflict", "develop moved"),
    )
    before = g(e.repo, "rev-parse", "develop")
    ok, _, kind = run_merge(e)
    assert (ok, kind) == (False, "moved")
    assert len(e.discards) == 2  # the first move retries, the second one waits
    assert g(e.repo, "rev-parse", "develop") == before and e.log.closes == []


@pytest.mark.parametrize(("approved", "kind"), [(True, "approval-moved"), (False, "moved")])
def test_req620_head_moved_after_the_approval(merge_env, monkeypatch, approved, kind):
    e = merge_env
    ran = []
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: ran.append(a) or (True, "", "code"))
    ok, why, got = gitops.do_merge("db", "t-1", e.s, decided="a" * 40, approved=approved)
    assert (ok, got) == (False, kind) and "moved after the approval" in why
    assert ran == [] and e.log.closes == []


def test_req620_failing_gate(merge_env, monkeypatch):
    e = merge_env
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (False, "red", "code"))
    before = g(e.repo, "rev-parse", "develop")
    assert run_merge(e) == (False, "After merging develop: red", "gate")
    assert g(e.repo, "rev-parse", "develop") == before and e.log.closes == []


@pytest.mark.req("REQ-693")
def test_req693_merge_service_gate(merge_env, monkeypatch):
    e = merge_env
    monkeypatch.setattr(gates, "run_gate", REAL_RUN_GATE)  # the env stubs it; TicketGate runs it
    monkeypatch.setitem(C.repos["db"], "test_command", "false")
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(
        gate_adapter, "stage_run", lambda *a, **k: (1, "boom: it is red", False, False)
    )
    before = g(e.repo, "rev-parse", "develop")
    ok, why, kind = run_merge(e)
    assert (ok, kind) == (False, "gate")
    assert why.startswith("After merging develop: ") and "boom: it is red" in why
    assert g(e.repo, "rev-parse", "develop") == before and e.log.closes == []


def test_req622_recovery_after_a_crash(merge_env):
    e = merge_env
    out = gitops.vcs("db").merge_into("feature/x", "develop", allowed=lambda b: True)
    assert out.ok and e.log.closes == []  # orch stopped before the close
    put_step(e)
    assert app_merge.resume_all(e.s, busy=set()) == {("db", "t-1")}  # the finished unit
    assert merge_store.steps(e.s).all() == ()
    assert e.log.closes == ["Merged into develop"]
    assert app_merge.resume_all(e.s, busy=set()) == set()  # nothing left: nothing finished
    merged = [e for e in e.published if e.NAME == "UnitMerged"]
    assert [e.unit.key for e in merged] == ["t-1"] and merged[0].commit == out.commit
    assert len(e.delivered) == 1


def test_req622_change_merge_epilogue(change_env, published):  # noqa: F811
    e = change_env
    hooks.HOOKS["merged"] = [lambda **kw: None]
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    assert e.closed == [("epic", "Change merged into develop")]
    assert {x.NAME: str(x.unit) for x in published} == {
        "UnitMerged": "change:db:x",
        "UnitClosed": "change:db:x",
        "UnitTransitioned": "change:db:x",  # `merged` of the engine: change-merge -> done
    }
    assert e.rec["done"] is True and e.rec["change_merge"] == "merged"


K = "db:openspec/changes/x"


def _folder(e):
    """The change of the env as a folder record whose tickets are all closed."""
    e.s["specs"] = {K: e.rec}
    e.rec["tickets"] = {"t-1": []}
    return K


def test_req639_change_merged(change_env, published):  # noqa: F811
    e = change_env
    _folder(e)
    old, tip = rev(e, "develop"), rev(e, "feature/x")
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    parents = gitops.git("rev-list", "--parents", "-n1", "develop", cwd=e.repo).stdout.split()
    assert parents[1:] == [old, tip]
    assert gitops.git("branch", "--list", "feature/x", cwd=e.repo).stdout.strip() == ""
    assert e.closed == [("epic", "Change merged into develop")]
    assert e.rec["done"] is True


def test_req641_change_merge_starts(change_env, monkeypatch):  # noqa: F811
    e = change_env
    k = _folder(e)
    del e.rec["change_merge"]
    started = []
    monkeypatch.setattr(
        "beads_orch.app.gitops.merge_or_hold", lambda db, i, s: started.append(i["id"])
    )
    app_merge.change_ready(e.s, "db", k)
    assert e.rec["change_merge"] == "pending" and started == ["epic"]
    assert ticket_repo(e.s).ticket("db", "epic").branch == "feature/x"
    assert f"{k}: all tickets merged into feature/x → change merge" in e.logs


def test_req641_failed_close_retried(change_env, published, monkeypatch):  # noqa: F811
    e = change_env
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    _folder(e)
    e.close_error = subprocess.CalledProcessError(1, "bd")
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    assert e.rec["change_merge"] == "merged" and "done" not in e.rec
    e.close_error = None
    app_merge.resume_all(e.s, busy=set())
    assert e.closed == [("epic", "Change merged into develop")]
    assert [x.NAME for x in published].count("UnitMerged") == 1
    assert [str(x.unit) for x in published if x.NAME == "UnitMerged"] == ["change:db:x"]
    assert e.rec["done"] is True
    assert gitops.git("branch", "--list", "feature/x", cwd=e.repo).stdout.strip() == ""


def test_req656_merged_change_left_alone_while_its_step_waits(
    change_env,  # noqa: F811
    published,
    monkeypatch,
):
    e = change_env
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    k = _folder(e)
    e.close_error = subprocess.CalledProcessError(1, "bd")
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    assert e.rec["change_merge"] == "merged"
    started = []
    monkeypatch.setattr(
        "beads_orch.app.gitops.merge_or_hold", lambda db, i, s: started.append(i["id"])
    )
    assert app_merge.resume_all(e.s, busy={pool.target_key("db", "develop")}) == set()  # busy
    app_merge.change_ready(e.s, "db", k)
    assert e.rec["change_merge"] == "merged" and started == [] and e.closed == []
    e.close_error = None
    app_merge.resume_all(e.s, busy=set())
    assert e.closed == [("epic", "Change merged into develop")]
    assert [x.NAME for x in published].count("UnitMerged") == 1


def test_req641_epic_closed_by_hand(change_env, published, monkeypatch):  # noqa: F811
    e = change_env
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    _folder(e)
    assert gitops.vcs("db").merge_into("feature/x", "develop", allowed=lambda b: True).ok
    e.rec["change_merge"] = "merged"
    put_step(
        e, rev(e, "feature/x"), unit=UnitRef(UnitKind.TICKET, "db", "epic"),
        kind=MergeKind.CHANGE_MERGE,
    )  # fmt: skip
    monkeypatch.setattr(
        "beads_orch.app.gitops.issue", lambda db, tid: {"id": tid, "status": "closed"}
    )
    app_merge.resume_all(e.s, busy=set())
    assert e.rec["done"] is True and e.closed == []
    assert gitops.git("branch", "--list", "feature/x", cwd=e.repo).stdout.strip() == ""
    # no merge or close event; the engine reports the move of the change
    assert [(x.NAME, x.before, x.after) for x in published] == [
        ("UnitTransitioned", "change-merge", "done")
    ]


def test_req641_repo_without_integration_branches(change_env, published, monkeypatch):  # noqa: F811
    e = change_env
    k = _folder(e)
    del e.rec["integration_branch"], e.rec["change_merge"]
    monkeypatch.setattr("beads_orch.app.specs._closed", lambda repo, tid: False)
    monkeypatch.setattr("beads_orch.app.specs.issue", lambda db, tid: {"id": tid, "status": "open"})
    monkeypatch.setattr(
        "beads_orch.adapters.specs.issue", lambda db, tid: {"id": tid, "status": "open"}
    )
    monkeypatch.setattr(
        "beads_orch.app.specs.bd_close", lambda db, tid, why: e.closed.append((tid, why))
    )
    merged = []
    monkeypatch.setattr(gitops, "merge_into", lambda *a, **kw: merged.append(a), raising=False)
    specs._finish(e.s, "db", k, "All tickets of the spec folder are merged")
    assert e.closed == [("epic", "All tickets of the spec folder are merged")]
    closed = [x for x in published if x.NAME == "UnitClosed"]
    assert [str(x.unit) for x in closed] == ["change:db:x"]
    assert closed[0].outcome == "finished" and merged == []
    assert e.rec["done"] is True


@pytest.fixture
def mini(change_env):  # noqa: F811
    """`x-7` replanned: its sub-tickets merged into fix/replan-x-7, x-7 on a branch off it."""
    e = change_env
    g(e.repo, "checkout", "-q", "develop")
    g(e.repo, "checkout", "-q", "-b", "fix/replan-x-7")
    commit(e.repo, "x-7.1.py", "one\n")
    g(e.repo, "checkout", "-q", "-b", "feature/x-7")
    commit(e.repo, "x-7.py", "own\n")
    g(e.repo, "checkout", "-q", "human")
    e.rec = {
        "format": "replan",
        "epic": "x-7",
        "integration": True,
        "integration_branch": "fix/replan-x-7",
        "tickets": {"x-7.1": []},
    }
    e.s = {
        "specs": {"db:replan/x-7": e.rec},
        "index": {},
        "tickets": {"db:x-7": {"branch": "feature/x-7"}},
    }
    return e


@pytest.mark.req("REQ-621")
def test_req621_replanned_ticket_of_a_mini_change(mini):
    e = mini
    assert gitops.do_merge("db", "x-7", e.s) == (True, "", "")
    assert e.rec["done"] is True
    assert gitops.git("branch", "--list", "fix/replan-x-7", cwd=e.repo).stdout.strip() == ""


def test_req623_change_merge_keeps_the_outbox_rule(change_env, published):  # noqa: F811
    e = change_env
    hooks.HOOKS["merged"] = [lambda **kw: None]
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    keys = set(stored())
    assert {"UnitMerged@change:db:x#1", "UnitClosed@change:db:x#1"} <= keys


def test_req585_ticket_merge(merge_env):
    e = merge_env
    assert run_merge(e) == (True, "", "")
    version = _record(e).version
    assert version > 1
    commit = g(e.repo, "rev-parse", "develop")
    keys = {e.key for e in e.published}
    assert {f"UnitMerged@ticket:db:t-1#{version}", f"UnitClosed@ticket:db:t-1#{version}"} <= keys
    merged = next(e for e in e.published if e.NAME == "UnitMerged")
    closed = next(e for e in e.published if e.NAME == "UnitClosed")
    assert (merged.target, merged.commit) == ("develop", commit)
    assert (closed.outcome, closed.target) == ("merged", "develop")
    # the history line is written once per merge
    assert _record(e).history.count(f"Merged into develop at {commit[:12]}") == 1


def test_req585_second_merge_of_a_reopened_ticket(merge_env):
    e = merge_env
    assert run_merge(e) == (True, "", "")
    first = _record(e).version
    first_commit = g(e.repo, "rev-parse", "develop")
    tree = g(e.repo, "rev-parse", "develop^{tree}")
    again = g(e.repo, "commit-tree", tree, "-p", "develop", "-m", "again")
    g(e.repo, "branch", "feature/x", again)  # the ticket is reopened with a new commit
    assert run_merge(e) == (True, "", "")
    second = _record(e).version
    assert second > first
    assert len(e.delivered) == 2  # the second events are delivered, not dropped as seen
    keys = {e.key for e in e.published}
    assert f"UnitMerged@ticket:db:t-1#{second}" in keys
    history = _record(e).history
    new_commit = g(e.repo, "rev-parse", "develop")
    assert history.count(f"Merged into develop at {first_commit[:12]}") == 1
    assert history.count(f"Merged into develop at {new_commit[:12]}") == 1


def test_req623_no_change_close(workspace):
    ws = _workspace(workspace)
    plugin = ws.sys / "plugins" / "hooks.py"
    plugin.write_text(plugin.read_text(encoding="utf-8") + PUBLISH_SPY, encoding="utf-8")
    tid = _noop(ws)
    ws.orch("run", "--once", "--max", "1")
    assert ws.issues("csaf-toolkit")[tid]["status"] == "closed"
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    version = state["tickets"][f"csaf-toolkit:{tid}"]["version"]
    seen = [
        json.loads(x)
        for x in (ws.sys / "plugins" / "keys.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    key = f"UnitClosed@ticket:csaf-toolkit:{tid}#{version}"
    (closed,) = [x for x in seen if x["key"] == key]
    assert closed["outcome"] == "unchanged"


PUBLISH_SPY = """

import json as _json
from pathlib import Path as _Path
from beads_orch.app import events as _app_events

_KEYS = _Path(__file__).with_name("keys.jsonl")
_real_publish = _app_events.publish


def _publish(*events):
    with open(_KEYS, "a", encoding="utf-8") as f:
        for e in events:
            f.write(_json.dumps({"name": e.NAME, "key": e.key,
                                 "outcome": getattr(e, "outcome", "")}) + "\\n")
    return _real_publish(*events)


_app_events.publish = _publish
"""


# --- security invariants of the change merge on the service (REQ-639, 640, 641) ---


def _remote(e, tmp_path):
    """A bare `origin` that has every branch; returns a function that snapshots its refs."""
    bare = tmp_path / "origin.git"
    gitops.git("init", "-q", "--bare", str(bare), cwd=tmp_path)
    gitops.git("remote", "add", "origin", str(bare), cwd=e.repo)
    gitops.git("push", "-q", "origin", "develop", "feature/x", cwd=e.repo)
    return lambda: gitops.git("for-each-ref", cwd=bare).stdout


def _tags(e):
    return gitops.git("tag", "--list", cwd=e.repo).stdout.strip()


def test_req639_detached_checkout_confined(change_env, tmp_path, monkeypatch):  # noqa: F811
    e = change_env
    root = gitops.C.wt_root / "db"
    outside = tmp_path / "outside"
    outside.mkdir()
    root.mkdir(parents=True)
    # a planted link at the checkout path leads out of the worktree root: refused before git runs
    (root / "_change-feature-link").symlink_to(outside, target_is_directory=True)
    adds = []
    real = adapters_git.git
    monkeypatch.setattr(adapters_git, "git", lambda *a, **k: adds.append(a) or real(*a, **k))
    with pytest.raises(ValueError):
        with gitops.vcs("db").detached("feature/link"):
            pytest.fail("the checkout must not be entered")
    assert adds == [] and list(outside.iterdir()) == []
    # `../` segments are flattened into the directory name, never a path outside the root
    for name in ("../../escape", "..", "../.."):
        p = ops._change_worktree("db", name)
        assert p.parent == root and p.resolve().is_relative_to(root.resolve())
    assert not (tmp_path / "escape").exists() and _tags(e) == ""


@pytest.mark.parametrize("failure", ["gate", "conflict", "moved_twice"])
def test_req639_failed_merge_keeps_integration_branch(
    change_env,  # noqa: F811
    monkeypatch,
    tmp_path,
    failure,
):
    e = change_env
    remote = _remote(e, tmp_path)
    refs = remote()
    tip, base = rev(e, "feature/x"), rev(e, "develop")
    if failure == "gate":
        e.gate = (False, "FAILED t", "code")
    elif failure == "conflict":
        monkeypatch.setattr("beads_orch.app.gitops.sync_integration", lambda *a: ("conflict", []))
    else:
        patch_vcs(
            monkeypatch,
            merge_into=lambda *a, **k: MergeOutcome(False, "conflict", "target moved"),
        )
    assert gitops.do_merge("db", "epic", e.s)[0] is False
    assert rev(e, "feature/x") == tip and rev(e, "develop") == base
    assert e.rec.get("done") is None and e.rec["change_merge"] != "merged"
    assert not ops._change_worktree("db", "feature/x").exists()
    assert "_change-" not in gitops.git("worktree", "list", "--porcelain", cwd=e.repo).stdout
    assert _tags(e) == "" and remote() == refs and e.closed == []


def test_req641_publish_error_does_not_stop_retried_epilogue(
    change_env,  # noqa: F811
    monkeypatch,
):
    e = change_env
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    _folder(e)
    e.close_error = subprocess.CalledProcessError(1, "bd")
    assert gitops.do_merge("db", "epic", e.s) == (True, "", "")
    assert e.rec["change_merge"] == "merged" and "done" not in e.rec
    e.close_error = None

    def boom(*events):
        raise RuntimeError("publish down")

    monkeypatch.setattr(app_events, "publish", boom)
    app_merge.resume_all(e.s, busy=set())
    assert e.closed == [("epic", "Change merged into develop")]
    assert e.rec["done"] is True
    assert gitops.git("branch", "--list", "feature/x", cwd=e.repo).stdout.strip() == ""
    assert any(isinstance(x, str) and "publish down" in x for x in e.logs)


def test_req640_branch_delete_failure_logged(change_env, monkeypatch):  # noqa: F811
    e = change_env
    real = gitops.git

    def git(*args, **kw):
        if args[:2] == ("branch", "-D"):
            return subprocess.CompletedProcess(args, 1, "", "ref is locked")
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", git)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", git)
    monkeypatch.setattr("beads_orch.app.gitops.git", git)
    assert gitops.do_merge("db", "epic", e.s)[0] is True
    assert "db:x: could not delete feature/x: ref is locked" in e.logs
    assert e.rec["done"] is True and rev(e, "feature/x")


def test_req639_merge_into_is_only_mover(change_env, monkeypatch, tmp_path):  # noqa: F811
    e = change_env
    remote = _remote(e, tmp_path)
    refs = remote()
    tip, base = rev(e, "feature/x"), rev(e, "develop")
    calls = []

    def spy(real, branch, target, **kw):
        calls.append((branch, target))
        return real.merge_into(branch, target, **kw)

    patch_vcs(monkeypatch, merge_into=spy)
    assert gitops.do_merge("db", "epic", e.s)[0] is True
    assert calls == [("feature/x", "develop")]
    parents = gitops.git("rev-list", "--parents", "-n1", "develop", cwd=e.repo).stdout.split()
    assert parents[1:] == [base, tip] and rev(e, "develop") != base
    assert _tags(e) == "" and remote() == refs


# --- the merge step in state.json (REQ-655) ---


def _steps_at_merge(monkeypatch, state):
    """Patch `merge_into` to copy the `merges` section of state.json as the target moves."""
    seen: list[dict] = []

    def on_disk(real, *a, **kw):
        doc = json.loads(C.state_file.read_text()) if C.state_file.exists() else {}
        seen.append(doc.get("merges", {}))
        return real.merge_into(*a, **kw)

    patch_vcs(monkeypatch, merge_into=on_disk)
    return seen


def _loaded(s, monkeypatch, tmp_path):
    """`s` as `load_state` returns it (with a merge base), so a drop is saved as a drop."""
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    s = state_mod._State(s)
    s._base = json.loads(json.dumps(dict(s)))
    return s


def _ticket_case(request, monkeypatch):
    e = request.getfixturevalue("merge_env")
    e.s = _loaded(e.s, monkeypatch, request.getfixturevalue("tmp_path"))
    seen = _steps_at_merge(monkeypatch, e.s)
    return e.s, seen, lambda: run_merge(e)[0], "ticket-into-base"


def _change_case(request, monkeypatch):
    e = request.getfixturevalue("change_env")
    e.s = _loaded(e.s, monkeypatch, request.getfixturevalue("tmp_path"))
    seen = _steps_at_merge(monkeypatch, e.s)
    return e.s, seen, lambda: gitops.do_merge("db", "epic", e.s)[0], "change-merge"


def _release_case(request, monkeypatch):
    e = request.getfixturevalue("release_env")
    s = _loaded(release_start(e), monkeypatch, request.getfixturevalue("tmp_path"))
    seen = _steps_at_merge(monkeypatch, s)
    return s, seen, lambda: release_tick(s)["state"] == "done", "release-into-release-branch"


CASES = {"ticket": _ticket_case, "change": _change_case, "release": _release_case}


@pytest.mark.parametrize("name", list(CASES))
def test_req655_step_saved_before_the_target_moves(name, request, monkeypatch):
    s, seen, do, kind = CASES[name](request, monkeypatch)
    assert do()
    assert seen and all(len(sec) == 1 for sec in seen), seen
    (step,) = seen[0].values()
    assert step["kind"] == kind and step["source"] and step["pinned"] and step["target"]


@pytest.mark.parametrize("name", list(CASES))
def test_req655_step_dropped_after_the_merge(name, request, monkeypatch):
    s, seen, do, kind = CASES[name](request, monkeypatch)
    assert do()
    assert s.get("merges", {}) == {}
    assert json.loads(C.state_file.read_text()).get("merges", {}) == {}


def test_req655_failing_step_save_is_logged_and_the_merge_goes_on(merge_env, monkeypatch):
    e = merge_env
    logs: list = []
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: logs.append(a[0]))
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda *a: logs.append(a[0]))
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: logs.append(a[0]))

    def boom(self, step):
        raise OSError("disk full")

    monkeypatch.setattr(merge_store.StateMergeSteps, "put", boom, raising=False)
    assert run_merge(e) == (True, "", "")
    assert "ticket:db:t-1: could not save the merge step: disk full" in logs


# --- the resume of stored steps (REQ-656) ---


def _unit_merged(e):
    return [x for x in e.published if x.NAME == "UnitMerged"]


def test_req656_crash_after_the_merge(merge_env, monkeypatch):
    e = merge_env
    logs: list = []
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: logs.append(a[0]))
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda *a: logs.append(a[0]))
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: logs.append(a[0]))
    out = gitops.vcs("db").merge_into("feature/x", "develop", allowed=lambda b: True)
    put_step(e)
    app_merge.resume_all(e.s, busy=set())
    assert e.log.closes == ["Merged into develop"]
    assert "t-1: recovered: merged into db/develop" in logs
    assert [x.commit for x in _unit_merged(e)] == [out.commit]
    assert merge_store.steps(e.s).all() == ()


def test_req656_crash_before_the_merge(merge_env, monkeypatch):
    e = merge_env
    put_step(e)  # the target never moved
    app_merge.resume_all(e.s, busy=set())
    assert merge_store.steps(e.s).all() == ()
    assert e.log.closes == [] and _unit_merged(e) == []


def test_req656_failed_close_retried_at_the_next_pass(merge_env, monkeypatch, tmp_path):
    e = merge_env
    e.s = _loaded(e.s, monkeypatch, tmp_path)
    monkeypatch.setattr("beads_orch.app.gitops.branch_name", lambda i: "feature/x")
    ok = gitops.bd_close

    def broken(db, tid, why):
        raise OSError("bd is down")

    monkeypatch.setattr("beads_orch.app.gitops.bd_close", broken)
    assert run_merge(e) == (True, "", "")
    assert len(merge_store.steps(e.s).all()) == 1  # kept: the close did not happen
    app_merge.resume_all(e.s, busy=set())  # still down: the step stays
    assert len(merge_store.steps(e.s).all()) == 1
    monkeypatch.setattr("beads_orch.app.gitops.bd_close", ok)
    app_merge.resume_all(e.s, busy=set())
    assert merge_store.steps(e.s).all() == () and e.log.closes == ["Merged into develop"]
    assert len(_unit_merged(e)) == 1


def test_req656_release_merge_resumed(request, monkeypatch):
    monkeypatch.setattr(C, "repos", {"sys": {}}, raising=False)
    e = request.getfixturevalue("release_env")
    s = release_start(e)
    seen = []
    monkeypatch.setattr(app_events, "publish", lambda *evs: seen.extend(evs))
    real = app_merge.ReleaseMergeEffects.after_close
    calls = []

    def crash(self, spec):  # the merge happened; orch dies before it records main_merge
        calls.append(spec.kind)
        raise OSError("killed")

    monkeypatch.setattr(app_merge.ReleaseMergeEffects, "after_close", crash)
    entry = release_tick(s)
    assert entry["state"] == "held" and "main_merge" not in (entry.get("release") or {})
    main = rev_of(e, "main")
    assert main != e.tip
    monkeypatch.setattr(app_merge.ReleaseMergeEffects, "after_close", real)
    app_merge.resume_all(s, busy=set())
    assert s["pipeline"]["sys"]["release"]["main_merge"] == main
    assert merge_store.steps(s).all() == ()
    entry = s["pipeline"]["sys"]
    entry["state"], entry["hold"] = "running", None
    entry = release_tick(s)
    assert entry["state"] == "done"
    assert rev_of(e, f"refs/tags/v{entry['release']['version']}^{{commit}}") == main
    assert [x.target for x in seen if x.NAME == "UnitMerged"].count("main") == 2  # event + resume
    assert len(calls) == 1  # the release was not merged a second time


def rev_of(e, ref):
    return g(e.repo, "rev-parse", ref)


def test_req656_target_busy(merge_env, monkeypatch):
    e = merge_env
    monkeypatch.setattr(pool, "_pool", pool.Pool())
    gitops.vcs("db").merge_into("feature/x", "develop", allowed=lambda b: True)
    put_step(e)
    app_merge.resume_all(e.s, busy={pool.target_key("db", "develop")})
    assert e.log.closes == [] and len(merge_store.steps(e.s).all()) == 1
    with pool.claim({pool.target_key("db", "develop")}, wait=False, stopping=lambda: False):
        app_merge.resume_all(e.s, busy=set())  # held by a job that is not in `busy`
    assert e.log.closes == [] and len(merge_store.steps(e.s).all()) == 1
    app_merge.resume_all(e.s, busy=set())
    assert e.log.closes == ["Merged into develop"]


def test_req656_state_of_an_older_orch(merge_env, monkeypatch, tmp_path):
    e = merge_env
    e.s = _loaded(e.s, monkeypatch, tmp_path)
    e.s._base = {}
    state_mod.save_state(e.s)  # the state of the older orch is on disk
    e.s.pop("merges", None)  # ... without a `merges` section
    gitops.vcs("db").merge_into("feature/x", "develop", allowed=lambda b: True)
    assert "merges" not in e.s
    app_merge.migrate_steps(e.s, [("db", "t-1")])
    state_mod.save_state(e.s)  # the loop saves it before `resume_all`
    assert [str(x.unit) for x in merge_store.steps(e.s).all()] == ["ticket:db:t-1"]
    app_merge.resume_all(e.s, busy=set())
    assert e.log.closes == ["Merged into develop"]
    assert e.s["merges"] == {}
    app_merge.migrate_steps(e.s, [("db", "t-1")])  # runs once: the section is there
    assert e.s["merges"] == {}


def test_req656_state_without_interrupted_units_gets_an_empty_section(merge_env):
    e = merge_env
    app_merge.migrate_steps(e.s, [])
    assert e.s["merges"] == {}


@pytest.mark.parametrize("pinned", ["", "abc", "HEAD", "--upload-pack=x", "g" * 40, "A" * 40])
def test_req656_malformed_pinned_is_dropped_without_a_git_call(merge_env, monkeypatch, pinned):
    e = merge_env
    put_step(e, pinned="a" * 40)
    merge_store.steps(e.s).put(
        MergeStep(
            UnitRef(UnitKind.TICKET, "db", "t-1"), MergeKind.TICKET_INTO_BASE,
            "feature/x", "develop", pinned, "2026-11-07T00:00:00Z",
        )
    )  # fmt: skip
    before = len(e.rec.calls)
    app_merge.resume_all(e.s, busy=set())
    assert merge_store.steps(e.s).all() == ()
    assert len(e.rec.calls) == before and e.log.closes == []


def test_req656_step_with_a_foreign_branch_is_dropped(merge_env):
    e = merge_env
    gitops.vcs("db").merge_into("feature/x", "develop", allowed=lambda b: True)
    put_step(e, source="refs/tags/v1")
    app_merge.resume_all(e.s, busy=set())
    assert merge_store.steps(e.s).all() == () and e.log.closes == []


def test_req656_snapshot_taken_mid_merge_does_not_run_the_epilogue_again(
    merge_env, monkeypatch, tmp_path
):
    """A pass whose state was loaded while a job merged must not finish the step a second time."""
    e = merge_env
    e.s = _loaded(e.s, monkeypatch, tmp_path)
    snap = []
    from beads_orch.store import merges as merges_mod

    real_put = merges_mod.StateMergeSteps.put

    def put(self, step):
        real_put(self, step)
        state_mod.save_state(self._s)
        snap.append(state_mod._State(json.loads(json.dumps(dict(self._s)))))

    monkeypatch.setattr(merges_mod.StateMergeSteps, "put", put)
    assert run_merge(e)[0] is True
    assert e.log.closes == ["Merged into develop"]
    assert merge_store.steps(e.s).all() == ()
    stale = snap[0]
    assert len(merge_store.steps(stale).all()) == 1  # the pass's copy still has the step
    app_merge.resume_all(stale, busy=set())
    assert e.log.closes == ["Merged into develop"] and len(_unit_merged(e)) == 1
