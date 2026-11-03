"""A merge of a ticket flagged `release_after_merge` writes one release trigger (REQ-515)."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import gitops, hooks, pipeline, specs
from beads_orch.config import C

NOW = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)
NEVER = {"started_at": NOW, "halt": lambda: None}
FLAG = {"release_after_merge": "true"}
CHANGE_KEY = "app:openspec/changes/x"


def g(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo: Path, name: str) -> None:
    (repo / name).write_text(name)
    g(repo, "add", name)
    g(repo, "commit", "-qm", name)


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    commit(repo, "README.md")
    g(repo, "branch", "feature/x")
    e = SimpleNamespace(repo=repo, meta={}, events=[], logs=[], calls=[])
    e.s = {"specs": {}, "index": {}, "tickets": {}}
    monkeypatch.setattr(gitops, "base_of", lambda db: "develop")
    monkeypatch.setattr(gitops, "repo_path", lambda db: repo)
    monkeypatch.setattr(gitops, "C", SimpleNamespace(wt_root=tmp_path / "wt"))
    monkeypatch.setattr(gitops, "run_gate", lambda *a, **k: (True, "", "code"))
    monkeypatch.setattr(gitops, "bd_close", lambda db, tid, why: e.events.append(("close", tid)))
    monkeypatch.setattr(
        gitops, "issue", lambda db, tid: {"id": tid, "title": "t", "metadata": e.meta}
    )
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "label_rm", lambda *a: None)
    monkeypatch.setattr(gitops, "label_add", lambda *a: None)
    monkeypatch.setattr(gitops, "notify_event", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "emit", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "log", e.logs.append)
    # the release tick
    monkeypatch.setattr(pipeline, "log", e.logs.append)
    monkeypatch.setattr(pipeline, "save_state", lambda s: None)
    monkeypatch.setattr(pipeline, "append_pipeline", lambda **kw: None)
    monkeypatch.setattr(pipeline, "all_dbs", lambda: ["app"])
    monkeypatch.setattr(pipeline, "base_of", lambda db: "develop")
    monkeypatch.setattr(pipeline, "repo_path", lambda db: repo)
    monkeypatch.setattr(pipeline, "notify_event", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_agent_hold", set())
    monkeypatch.setattr(pipeline, "_agent_step", set())
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    monkeypatch.setattr(C, "releases", {"app": {"steps": ["rel-a"]}}, raising=False)

    def step(ctx):
        e.calls.append(ctx.kind.name)
        return pipeline.Outcome("done", "ok")

    hooks.step_kind("rel-a")(step)
    return e


def ticket_branch(e, tid: str, base: str) -> None:
    """A branch of the ticket with one commit over `base`, recorded in the ticket state."""
    branch = f"feature/{tid}"
    g(e.repo, "branch", branch, base)
    wt = e.repo.parent / "tmp-wt"
    g(e.repo, "worktree", "add", "-q", str(wt), branch)
    commit(wt, f"{tid}.py")
    g(e.repo, "worktree", "remove", "--force", str(wt))
    gitops.tstate(e.s, "app", tid)["branch"] = branch


def release_tick(e):
    pipeline.tick(e.s, NOW, **NEVER)
    return (e.s.get("release_pipeline") or {}).get("app", {})


def add_change(e, done=False):
    e.s["specs"][CHANGE_KEY] = {
        "epic": "app-9",
        "integration": True,
        "integration_branch": "feature/x",
        "tickets": {"app-9.2": {}},
        "done": done,
    }


@pytest.mark.req("REQ-515")
def test_req515_direct_ticket(env):
    env.meta.update(FLAG)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s) == (True, "", "")
    ((key, trig),) = env.s["release_triggers"].items()
    assert key == "app:app-7" and trig["after"] is None
    assert (trig["db"], trig["source"]) == ("app", "app-7")
    e = release_tick(env)
    assert e["by"] == ["app-7"] and env.calls == ["release"]
    assert env.s["release_triggers"] == {}


@pytest.mark.req("REQ-515")
def test_req515_work_ticket_of_a_change(env):
    env.meta.update(FLAG)
    add_change(env)
    ticket_branch(env, "app-9.2", "feature/x")
    assert gitops.do_merge("app", "app-9.2", env.s, "feature/x")[0] is True
    assert env.s["release_triggers"]["app:app-9.2"]["after"] == CHANGE_KEY
    assert release_tick(env).get("run") is None and env.calls == []
    env.s["specs"][CHANGE_KEY]["done"] = True
    e = release_tick(env)
    assert e["by"] == ["app-9.2"] and env.calls == ["release"]


@pytest.mark.req("REQ-515")
def test_req515_change_ticket(env, monkeypatch):
    env.meta.update(FLAG)
    monkeypatch.setattr(specs, "issue", lambda db, tid: {"id": tid, "metadata": env.meta})
    monkeypatch.setattr(specs, "log", env.logs.append)

    def close(db, tid, why):
        env.events.append(("close", tid, "app:app-9" in env.s["release_triggers"]))

    monkeypatch.setattr(specs, "bd_close", close)
    rec = {"epic": "app-9"}
    env.s["specs"][CHANGE_KEY] = rec
    specs._finish(env.s, "app", CHANGE_KEY, rec, "done")
    assert env.events == [("close", "app-9", True)]  # the trigger exists before the close
    assert env.s["release_triggers"]["app:app-9"]["after"] is None and rec["done"] is True


@pytest.mark.req("REQ-515")
@pytest.mark.parametrize(
    "meta", [{}, {"release_after_merge": "True"}, {"release_after_merge": "1"},
             {"release_after_merge": "yes"}, {"release_after_merge": True}]
)  # fmt: skip
def test_req515_merge_without_flag(env, meta):
    env.meta.update(meta)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert not env.s.get("release_triggers")


@pytest.mark.req("REQ-515")
def test_req515_a_ticket_requests_at_most_once(env):
    env.meta.update(FLAG)
    old = {"db": "app", "source": "app-7", "after": None, "at": "2026-11-01T00:00:00Z"}
    env.s["release_triggers"] = {"app:app-7": dict(old)}
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert env.s["release_triggers"] == {"app:app-7": old}


@pytest.mark.req("REQ-515")
def test_req515_repo_without_release_table_drops_the_trigger(env, monkeypatch):
    monkeypatch.setattr(C, "releases", {})
    env.meta.update(FLAG)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert "app:app-7" in env.s["release_triggers"]
    monkeypatch.setattr(C, "pipelines", {"app": {"steps": ["rel-a"]}})
    release_tick(env)
    assert env.s["release_triggers"] == {}
    assert "release app: flag of app-7 ignored: no release pipeline" in env.logs


def reopen_branch(e, tid: str) -> None:
    """A new branch of the ticket with one new commit, as after a reopen."""
    branch = f"feature/{tid}"
    g(e.repo, "branch", branch, "develop")
    wt = e.repo.parent / "tmp-wt2"
    g(e.repo, "worktree", "add", "-q", str(wt), branch)
    commit(wt, f"{tid}-again.py")
    g(e.repo, "worktree", "remove", "--force", str(wt))
    gitops.tstate(e.s, "app", tid)["branch"] = branch


@pytest.mark.req("REQ-515")
def test_req515_reopened_after_the_request_was_taken_writes_no_second_trigger(env):
    env.meta.update(FLAG)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    release_tick(env)  # the first request is taken into a run
    reopen_branch(env, "app-7")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert env.s["release_triggers"] == {}
