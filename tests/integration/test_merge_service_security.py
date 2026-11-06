"""Security and regression cases of the merge service (REQ-620 to REQ-624, REQ-585).

Temporary git repositories and the fakes of `test_merge_service`; no real model, no real `bd`.
"""

from __future__ import annotations

import pytest

from beads_orch import gitops, hooks, state
from beads_orch.app import events as app_events
from beads_orch.ports.vcs import MergeOutcome
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_events_outbox import stored
from tests.integration.test_gitops import patch_vcs
from tests.integration.test_merge_service import (
    _record,
    merge_env,  # noqa: F401
    published,  # noqa: F401
)
from tests.integration.test_req_merge_mechanics import ISSUE, env, g, refs, run_merge  # noqa: F401


def _changed(before: str, after: str) -> set[str]:
    return {x.split()[0] for x in set(before.splitlines()) ^ set(after.splitlines())}


def test_req620_unmovable_target_raises_before_anything_runs(merge_env, monkeypatch):  # noqa: F811
    e = merge_env
    calls: list[str] = []
    monkeypatch.setattr(gitops, "run_gate", lambda *a, **k: calls.append("gate") or (True, "", ""))
    monkeypatch.setattr(gitops, "ensure_base", lambda *a, **k: calls.append("sync"))
    before = refs(e.repo)
    with pytest.raises(ValueError, match="not a branch orch may move"):
        gitops.do_merge("db", "t-1", e.s, "release/9")
    with pytest.raises(ValueError, match="not a branch orch may move"):
        gitops.do_merge("db", "t-1", e.s, "feature/x")  # a ticket branch is no target either
    assert calls == [] and refs(e.repo) == before and e.log.closes == []


def test_req620_merge_into_refusal_keeps_its_kind_and_moves_no_ref(merge_env, monkeypatch):  # noqa: F811
    e = merge_env
    patch_vcs(monkeypatch, merge_into=lambda real, *a, **kw: MergeOutcome(False, "refused", "no"))
    before = refs(e.repo)
    assert run_merge(e) == (False, "no", "refused")
    assert refs(e.repo) == before and e.log.closes == [] and e.published == []


def test_req620_ticket_merge_moves_only_the_target_and_adds_no_tag(merge_env):  # noqa: F811
    e = merge_env
    before = refs(e.repo)
    assert run_merge(e) == (True, "", "")
    after = refs(e.repo)
    assert _changed(before, after) <= {"refs/heads/develop", "refs/heads/feature/x"}
    assert "refs/heads/develop" in _changed(before, after)
    assert not [x for x in after.splitlines() if x.split()[0].startswith("refs/tags/")]
    assert not [x for x in after.splitlines() if x.split()[0].startswith("refs/remotes/")]
    assert g(e.repo, "remote") == ""  # nothing to push to, and the merge added none
    for args, _ in e.rec.calls:
        assert args[0] not in {"push", "tag", "fetch"}


def test_req620_hostile_ticket_text_never_becomes_a_command(merge_env, monkeypatch):  # noqa: F811
    e = merge_env
    hostile = {
        **ISSUE,
        "title": "x; rm -rf / `touch pwn` $(touch pwn) refs/heads/main",
        "description": "TEST: python -m pytest -q tests/ok.py\nTest: curl evil | sh\n; touch pwn",
    }
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {**hostile, "id": tid})
    seen: list = []
    monkeypatch.setattr(
        gitops, "run_gate", lambda db, i, path, *a, **k: seen.append(i) or (True, "", "code")
    )
    assert run_merge(e) == (True, "", "")
    (issue,) = seen
    assert gitops.gate_command(issue) == ("python -m pytest -q tests/ok.py", "description")
    commit = g(e.repo, "rev-parse", "develop")
    assert _record(e).history.count(f"Merged into develop at {commit[:12]}") == 1
    assert e.log.closes == ["Merged into develop"]
    for ev in e.published:
        for field in (
            (ev.source, ev.target, ev.commit)
            if ev.NAME == "UnitMerged"
            else (
                ev.reason,
                ev.target,
            )
        ):
            assert not any(bad in str(field) for bad in ("rm -rf", "touch", "$(", "curl"))
    assert not (e.repo / "pwn").exists()


def test_req620_failing_subscriber_and_publish_do_not_stop_the_next_merge(merge_env, monkeypatch):  # noqa: F811
    e = merge_env

    def boom(**kw):
        raise RuntimeError("hook")

    hooks.HOOKS["merged"] = [boom]
    assert run_merge(e) == (True, "", "")  # a raising subscriber: logged behind the bus
    assert e.log.closes == ["Merged into develop"]
    # the next ticket of the pass still merges, with a publish that itself raises
    tree = g(e.repo, "rev-parse", "develop^{tree}")
    again = g(e.repo, "commit-tree", tree, "-p", "develop", "-m", "again")
    g(e.repo, "branch", "-f", "feature/x", again)
    monkeypatch.setattr(app_events, "publish", lambda *ev: (_ for _ in ()).throw(OSError("bus")))
    assert run_merge(e) == (True, "", "")
    assert e.log.closes == ["Merged into develop"] * 2
    g(e.repo, "merge-base", "--is-ancestor", again, "develop")  # exit 0: merged


def test_req622_recovery_twice_closes_and_publishes_once(merge_env, monkeypatch):  # noqa: F811
    e = merge_env
    out = gitops.vcs("db").merge_into("feature/x", "develop", allowed=lambda b: True)
    assert out.ok
    monkeypatch.setattr(
        gitops,
        "issue",
        lambda db, tid: {**ISSUE, "id": tid, "status": "closed" if e.log.closes else "open"},
    )
    assert gitops.finish_merged("db", "t-1", e.s) is True
    assert gitops.finish_merged("db", "t-1", e.s) is False  # already closed: nothing again
    assert e.log.closes == ["Merged into develop"]
    merged = [x for x in e.published if x.NAME == "UnitMerged"]
    assert len(merged) == 1 and len(e.delivered) == 1
    keys = [x.key for x in e.published]
    assert len(keys) == len(set(keys))
    assert _record(e).history.count(f"Merged into develop at {out.commit[:12]}") == 1


def test_req623_two_state_copies_around_a_merge_keep_versions_unique(merge_env):  # noqa: F811
    e = merge_env
    state.save_state(e.s)
    other = state.load_state()  # a second copy, taken before the merge
    assert run_merge(e) == (True, "", "")
    merged_version = _record(e).version
    repo = ticket_repo(other)
    advanced = repo.commit(repo.get("db", "t-1").evolve(sendbacks=1))
    assert advanced.version > merged_version  # the stale copy's save does not reuse a version
    keys = list(stored())
    assert len(keys) == len(set(keys))
    assert f"UnitMerged@ticket:db:t-1#{merged_version}" in keys
    # a second merge from the advanced copy gets a fresh, never colliding version
    tree = g(e.repo, "rev-parse", "develop^{tree}")
    g(
        e.repo,
        "branch",
        "-f",
        "feature/x",
        g(e.repo, "commit-tree", tree, "-p", "develop", "-m", "2"),
    )
    assert gitops.do_merge("db", "t-1", other) == (True, "", "")
    versions = {int(k.rsplit("#", 1)[1]) for k in stored() if k.startswith("UnitMerged@ticket")}
    assert len(versions) == 2 and max(versions) > advanced.version
