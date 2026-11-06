"""Ticket merges, the crash recovery and change merges on the merge service (REQ-620 to REQ-623).

`gitops.do_merge` hands a ticket to `app.merge` and a change epic to the change merge; both end
in the service's epilogue. Fake `bd` stand-ins and temporary git repositories, no real model.
"""

from __future__ import annotations

import json

import pytest

from beads_orch import gitops, hooks
from beads_orch.app import events as app_events
from beads_orch.ports.vcs import MergeOutcome
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_change_merge import env as change_env  # noqa: F401
from tests.integration.test_events_outbox import stored
from tests.integration.test_gitops import patch_vcs
from tests.integration.test_req_empty_branch import _noop, _workspace
from tests.integration.test_req_merge_mechanics import env, g, run_merge  # noqa: F401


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
    monkeypatch.setattr(
        gitops.journal, "append_gate_discarded", lambda **e: env.discards.append(e) or True
    )
    yield env
    hooks.HOOKS.clear()
    hooks.HOOKS.update(saved)
    app_events.reset()


def _record(e):
    return ticket_repo(e.s).ticket("db", "t-1")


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
    gates = []
    monkeypatch.setattr(gitops, "run_gate", lambda *a, **k: gates.append(a) or (True, "", "code"))
    ok, why, got = gitops.do_merge("db", "t-1", e.s, decided="a" * 40, approved=approved)
    assert (ok, got) == (False, kind) and "moved after the approval" in why
    assert gates == [] and e.log.closes == []


def test_req620_failing_gate(merge_env, monkeypatch):
    e = merge_env
    monkeypatch.setattr(gitops, "run_gate", lambda *a, **k: (False, "red", "code"))
    before = g(e.repo, "rev-parse", "develop")
    assert run_merge(e) == (False, "After merging develop: red", "gate")
    assert g(e.repo, "rev-parse", "develop") == before and e.log.closes == []


def test_req622_recovery_after_a_crash(merge_env):
    e = merge_env
    out = gitops.vcs("db").merge_into("feature/x", "develop", allowed=lambda b: True)
    assert out.ok and e.log.closes == []  # orch stopped before the close
    assert gitops.finish_merged("db", "t-1", e.s) is True
    assert e.log.closes == ["Merged into develop"]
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
    }
    assert e.rec["done"] is True and e.rec["change_merge"] == "merged"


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
