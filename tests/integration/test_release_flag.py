"""A merge of a ticket flagged `release_after_merge` writes one release trigger (REQ-515)."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.app import events as app_events
from beads_orch.app import gate as gates
from beads_orch.app import gitops, reactions, specs
from beads_orch.app import merge as app_merge
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform import hooks, statelock
from beads_orch.platform.config import C
from beads_orch.services.events import EventBus
from beads_orch.store import state
from beads_orch.store.tickets import tickets

pytestmark = pytest.mark.component("change")

NOW = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)
NEVER = {"started_at": NOW, "halt": lambda: None}
FLAG = {"release_after_merge": "true"}
CHANGE_KEY = "app:openspec/changes/x"


def set_branch(s, tid, branch):
    repo = tickets(s)
    repo.put(repo.ticket("app", tid).evolve(branch=branch))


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
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    monkeypatch.setattr(C, "repos", {"app": {"base_branch": "develop"}}, raising=False)
    app_events.reset()
    e.s = {"specs": {}, "index": {}, "tickets": {}}
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    _patched = SimpleNamespace(wt_root=tmp_path / "wt", repos=C.repos)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", _patched)
    monkeypatch.setattr("beads_orch.app.gitops.C", _patched)
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (True, "", "code"))
    monkeypatch.setattr(
        "beads_orch.app.gitops.bd_close", lambda db, tid, why: e.events.append(("close", tid))
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.issue", lambda db, tid: {"id": tid, "title": "t", "metadata": e.meta}
    )
    monkeypatch.setattr("beads_orch.app.gitops.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.gitops.label_rm", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.label_add", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.gitops.emit", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", e.logs.append)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", e.logs.append)
    monkeypatch.setattr("beads_orch.app.gitops.log", e.logs.append)
    # the release tick
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", e.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", e.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", e.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", e.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: None)
    monkeypatch.setattr(reactions.journal_log, "append_pipeline", lambda **kw: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["app"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["app"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["app"])
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.pipeline.run.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.notify_event", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_agent_hold", set())
    monkeypatch.setattr(pipeline, "_agent_step", set())
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    monkeypatch.setattr(C, "releases", {"app": {"steps": ["rel-a"]}}, raising=False)

    def step(ctx):
        e.calls.append(ctx.kind.name)
        return pipeline.Outcome("done", "ok")

    hooks.step_kind("rel-a")(step)
    yield e
    app_events.reset()


SECTIONS = ("release_triggers", "release_requested", "release_pipeline", "release_requests")


def pull(e):
    """What the pass's `save_state` does: adopt the sections the subscriber wrote to disk."""
    disk = statelock._read_state_doc("test")
    for sec in SECTIONS:
        e.s[sec] = dict(disk.get(sec) or {})


def push(e):
    """What the pass's `save_state` does: write the sections of the pass to disk."""
    statelock._rewrite_state(lambda d: {**d, **{k: e.s.get(k, {}) for k in SECTIONS}}, "test")


def seed(e, **sections):
    statelock._rewrite_state(lambda d: {**d, **sections}, "test")


def triggers(e):
    pull(e)
    return e.s["release_triggers"]


def ticket_branch(e, tid: str, base: str) -> None:
    """A branch of the ticket with one commit over `base`, recorded in the ticket state."""
    branch = f"feature/{tid}"
    g(e.repo, "branch", branch, base)
    wt = e.repo.parent / "tmp-wt"
    g(e.repo, "worktree", "add", "-q", str(wt), branch)
    commit(wt, f"{tid}.py")
    g(e.repo, "worktree", "remove", "--force", str(wt))
    set_branch(e.s, tid, branch)


def release_tick(e):
    pull(e)
    pipeline.tick(e.s, NOW, **NEVER)
    push(e)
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
    ((key, trig),) = triggers(env).items()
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
    assert triggers(env)["app:app-9.2"]["after"] == CHANGE_KEY
    assert release_tick(env).get("run") is None and env.calls == []
    env.s["specs"][CHANGE_KEY]["done"] = True
    e = release_tick(env)
    assert e["by"] == ["app-9.2"] and env.calls == ["release"]


@pytest.mark.req("REQ-515")
def test_req515_flagged_change_epic_merged_through_its_integration_branch(env, monkeypatch):
    env.meta.update(FLAG)
    add_change(env)
    rec = env.s["specs"][CHANGE_KEY]
    rec["change_merge"] = "pending"
    wt = env.repo.parent / "change-wt"
    g(env.repo, "worktree", "add", "-q", str(wt), "feature/x")
    commit(wt, "app-9.2.py")
    g(env.repo, "worktree", "remove", "--force", str(wt))
    closed = []

    def close(db, tid, why):
        closed.append((tid, "app:app-9" in triggers(env)))

    monkeypatch.setattr("beads_orch.app.gitops.bd_close", close)
    assert gitops.do_merge("app", "app-9", env.s) == (True, "", "")
    assert closed == [("app-9", False)]  # the subscriber writes it after the close
    assert triggers(env)["app:app-9"]["after"] is None
    assert rec["done"] is True
    e = release_tick(env)
    assert e["by"] == ["app-9"] and env.calls == ["release"]


@pytest.mark.req("REQ-671")
def test_req671_release_after_the_change_merge(env, monkeypatch):
    """The change ticket app-9 got the flag from candidate app-3; the change merge releases."""
    env.meta.update(FLAG)  # as carried over from app-3
    add_change(env)
    env.s["specs"][CHANGE_KEY]["change_merge"] = "pending"
    wt = env.repo.parent / "change-wt"
    g(env.repo, "worktree", "add", "-q", str(wt), "feature/x")
    commit(wt, "app-9.2.py")
    g(env.repo, "worktree", "remove", "--force", str(wt))
    monkeypatch.setattr(
        "beads_orch.app.gitops.bd_close", lambda db, tid, why: env.events.append(tid)
    )
    assert gitops.do_merge("app", "app-9", env.s) == (True, "", "")
    assert env.events == ["app-9"]
    assert triggers(env)["app:app-9"]["after"] is None
    e = release_tick(env)
    assert e["by"] == ["app-9"] and env.calls == ["release"]


@pytest.mark.req("REQ-515")
def test_req515_change_ticket(env, monkeypatch):
    env.meta.update(FLAG)
    monkeypatch.setattr(
        "beads_orch.app.specs.issue", lambda db, tid: {"id": tid, "metadata": env.meta}
    )
    monkeypatch.setattr(
        "beads_orch.adapters.specs.issue", lambda db, tid: {"id": tid, "metadata": env.meta}
    )
    monkeypatch.setattr("beads_orch.app.specs.log", env.logs.append)
    monkeypatch.setattr("beads_orch.adapters.specs.log", env.logs.append)

    def close(db, tid, why):
        env.events.append(("close", tid, "app:app-9" in triggers(env)))

    monkeypatch.setattr("beads_orch.app.specs.bd_close", close)
    rec = {"epic": "app-9"}
    env.s["specs"][CHANGE_KEY] = rec
    specs._finish(env.s, "app", CHANGE_KEY, "done")
    assert env.events == [("close", "app-9", False)]  # the subscriber writes it after the close
    assert triggers(env)["app:app-9"]["after"] is None and rec["done"] is True


@pytest.mark.req("REQ-515")
@pytest.mark.parametrize(
    "meta", [{}, {"release_after_merge": "True"}, {"release_after_merge": "1"},
             {"release_after_merge": "yes"}, {"release_after_merge": 1}]
)  # fmt: skip
def test_req515_merge_without_flag(env, meta):
    env.meta.update(meta)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert triggers(env) == {}


@pytest.mark.req("REQ-515")
def test_req515_a_ticket_requests_at_most_once(env):
    env.meta.update(FLAG)
    old = {"db": "app", "source": "app-7", "after": None, "at": "2026-11-01T00:00:00Z"}
    seed(env, release_triggers={"app:app-7": dict(old)})
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert triggers(env) == {"app:app-7": old}


@pytest.mark.req("REQ-515")
def test_req515_repo_without_release_table_drops_the_trigger(env, monkeypatch):
    monkeypatch.setattr(C, "releases", {})
    env.meta.update(FLAG)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert "app:app-7" in triggers(env)
    monkeypatch.setattr(C, "pipelines", {"app": {"steps": ["rel-a"]}})
    release_tick(env)
    assert env.s["release_triggers"] == {}
    assert "release app: flag of app-7 ignored: no release pipeline" in env.logs


MARK = "FLAG-MARK-7c1e"


def _recorded_argv(monkeypatch):
    calls: list[list[str]] = []
    real = subprocess.run

    def spy(cmd, *a, **k):
        calls.append([str(x) for x in cmd] if isinstance(cmd, (list, tuple)) else [str(cmd)])
        return real(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "run", spy)
    return calls


@pytest.mark.req("REQ-515")
@pytest.mark.parametrize(
    "meta",
    [
        json.dumps({"release_after_merge": "true"}) + "x",  # a JSON string that does not parse
        "not json",
        '["release_after_merge", "true"]',
        ["release_after_merge", "true"],
        None,
        42,
        {"release_after_merge": " true"},
        {"release_after_merge": "TRUE"},
        {"release_after_merge": "true "},
        {"release_after_merge": "true\n"},
        {"release_after_merge": 1},
        {"release_after_merge": ["true"]},
        {"release_after_merge": {"v": "true"}},
        {"release_after_merge": "true" + "e" * 100_000},
        {"release_after_merge": "x" * 1_000_000},
        {"RELEASE_AFTER_MERGE": "true"},
        {"release_after_merge ": "true"},
    ],
)
def test_req515_odd_flag_values_write_no_trigger(env, monkeypatch, meta):
    env.meta = meta
    calls = _recorded_argv(monkeypatch)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert triggers(env) == {}
    assert not any("release_after_merge" in x or "true" == x for c in calls for x in c)


@pytest.mark.req("REQ-515")
@pytest.mark.parametrize("wrap", [False, True])
@pytest.mark.parametrize("flag", [FLAG, {"release_after_merge": True}])
def test_req515_exact_true_triggers_also_as_a_json_string(env, monkeypatch, wrap, flag):
    env.meta = json.dumps(flag) if wrap else dict(flag)
    calls = _recorded_argv(monkeypatch)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert list(triggers(env)) == ["app:app-7"]
    assert not any("release_after_merge" in x for c in calls for x in c)


@pytest.mark.req("REQ-515")
def test_req515_flag_value_never_reaches_a_command_line(env, monkeypatch):
    env.meta = {"release_after_merge": "true", "other": f"--{MARK}", "note": f"$(touch {MARK})"}
    calls = _recorded_argv(monkeypatch)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    release_tick(env)
    assert env.calls == ["release"]
    assert not any(MARK in x for c in calls for x in c)
    assert MARK not in json.dumps(env.s) and not any(MARK in x for x in env.logs)


def reopen_branch(e, tid: str) -> None:
    """A new branch of the ticket with one new commit, as after a reopen."""
    branch = f"feature/{tid}"
    g(e.repo, "branch", branch, "develop")
    wt = e.repo.parent / "tmp-wt2"
    g(e.repo, "worktree", "add", "-q", str(wt), branch)
    commit(wt, f"{tid}-again.py")
    g(e.repo, "worktree", "remove", "--force", str(wt))
    set_branch(e.s, tid, branch)


@pytest.mark.req("REQ-515")
def test_req515_reopened_and_merged_again_keeps_one_trigger(env):
    env.meta.update(FLAG)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    (first,) = triggers(env).items()
    # reopened (the branch is recreated with a new commit) and merged again before any tick
    reopen_branch(env, "app-7")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert list(triggers(env).items()) == [first]
    e = release_tick(env)
    assert e["by"] == ["app-7"] and env.calls == ["release"]


@pytest.mark.req("REQ-515")
def test_req515_merged_while_the_release_is_held_leaves_one_pending_request(env):
    env.meta.update(FLAG)
    seed(env, release_pipeline={
        "app": {
            "v": 1, "run": "3f2a9c0d1e4b", "by": ["orch release start"],
            "started": "2026-11-03T10:00:00+00:00", "since": "2026-11-03T10:05:00+00:00",
            "steps": ["rel-a"], "index": 0, "state": "held",
            "hold": {"ticket": None, "step": "rel-a", "index": 0,
                     "since": "2026-11-03T10:05:00+00:00", "reason": "install failed"},
        }
    })  # fmt: skip
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    e = release_tick(env)
    assert e["state"] == "held" and e["pending"]["by"] == ["app-7"]
    assert env.s["release_triggers"] == {} and env.calls == []
    # a second tick under the hold neither doubles nor loses the request
    e = release_tick(env)
    assert e["pending"]["by"] == ["app-7"] and env.calls == []


@pytest.mark.req("REQ-515")
def test_req515_reopened_after_the_request_was_taken_writes_no_second_trigger(env):
    env.meta.update(FLAG)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    release_tick(env)  # the first request is taken into a run
    reopen_branch(env, "app-7")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert triggers(env) == {}


def _merge_kind(env, kind: str) -> tuple[str, str | None]:
    """Merge a flagged unit of the given kind; the trigger key and `after` it must get."""
    if kind == "change-branch":
        add_change(env)
        ticket_branch(env, "app-9.2", "feature/x")
        assert gitops.do_merge("app", "app-9.2", env.s, "feature/x")[0] is True
        return "app:app-9.2", CHANGE_KEY
    if kind == "change-merge":
        add_change(env)
        env.s["specs"][CHANGE_KEY]["change_merge"] = "pending"
        wt = env.repo.parent / "change-wt"
        g(env.repo, "worktree", "add", "-q", str(wt), "feature/x")
        commit(wt, "app-9.2.py")
        g(env.repo, "worktree", "remove", "--force", str(wt))
        assert gitops.do_merge("app", "app-9", env.s) == (True, "", "")
        return "app:app-9", None
    tid = {"ticket": "app-7", "change-ticket-into-base": "app-9.2", "resolution": "app-7.r1"}[kind]
    if (
        kind == "change-ticket-into-base"
    ):  # a change without an integration branch merges into the base
        env.s["specs"][CHANGE_KEY] = {"epic": "app-9", "tickets": {tid: {}}, "done": False}
    ticket_branch(env, tid, "develop")
    assert gitops.do_merge("app", tid, env.s)[0] is True
    return f"app:{tid}", None


@pytest.mark.req("REQ-599")
@pytest.mark.parametrize(
    "kind", ["ticket", "change-branch", "change-merge", "change-ticket-into-base", "resolution"]
)
def test_req599_every_merge_kind_writes_one_trigger(env, kind):
    env.meta.update(FLAG)
    key, after = _merge_kind(env, kind)
    ((got, trig),) = triggers(env).items()
    assert got == key and trig["after"] == after


@pytest.mark.req("REQ-599")
def test_req599_change_closed_without_a_change_merge(env, monkeypatch):
    env.meta.update(FLAG)
    monkeypatch.setattr(
        "beads_orch.app.specs.issue", lambda db, tid: {"id": tid, "metadata": env.meta}
    )
    monkeypatch.setattr(
        "beads_orch.adapters.specs.issue", lambda db, tid: {"id": tid, "metadata": env.meta}
    )
    monkeypatch.setattr("beads_orch.app.specs.log", env.logs.append)
    monkeypatch.setattr("beads_orch.adapters.specs.log", env.logs.append)
    monkeypatch.setattr(
        "beads_orch.app.specs.bd_close", lambda db, tid, why: env.events.append(("close", tid))
    )
    rec = {"epic": "app-9"}
    env.s["specs"][CHANGE_KEY] = rec
    specs._finish(env.s, "app", CHANGE_KEY, "done")
    assert env.events == [("close", "app-9")]
    ((key, trig),) = triggers(env).items()
    assert key == "app:app-9" and trig["after"] is None


@pytest.mark.req("REQ-599")
def test_req599_close_fails(env, monkeypatch):
    env.meta.update(FLAG)
    ok = gitops.bd_close

    def broken(db, tid, why):
        raise OSError("bd is down")

    monkeypatch.setattr("beads_orch.app.gitops.bd_close", broken)
    monkeypatch.setattr("beads_orch.adapters.git.ops.remove_worktree", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.remove_worktree", lambda *a: None)
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert triggers(env) == {}  # a merge whose ticket stays open writes no trigger
    monkeypatch.setattr("beads_orch.app.gitops.bd_close", ok)
    app_merge.resume_all(env.s, busy=set())  # the step the failed close left
    assert list(triggers(env)) == ["app:app-7"]


@pytest.mark.req("REQ-599")
def test_req599_delivered_after_a_restart(env, monkeypatch):
    env.meta.update(FLAG)

    ticket_branch(env, "app-7", "develop")
    with monkeypatch.context() as m:  # the process stops after the events are stored
        m.setattr(EventBus, "drain", lambda self: 0)
        assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert triggers(env) == {}  # the events are stored, the subscriber did not write
    app_events.reset()  # a new process
    assert app_events.drain() >= 1
    assert list(triggers(env)) == ["app:app-7"]


@pytest.mark.req("REQ-599")
def test_req599_a_failed_state_rewrite_is_caught_by_the_bus_and_the_merge_stays(env, monkeypatch):
    env.meta.update(FLAG)
    ticket_branch(env, "app-7", "develop")
    monkeypatch.setattr(app_events, "log", env.logs.append)

    def broken(fn, who):
        raise RuntimeError("state: cannot read state.json")

    with monkeypatch.context() as m:
        m.setattr(statelock, "_rewrite_state", broken)
        assert gitops.do_merge("app", "app-7", env.s)[0] is True  # no exception out of the merge
    assert ("close", "app-7") in env.events
    assert any("release-trigger failed" in x for x in env.logs)
    assert "app-7.py" in g(env.repo, "ls-tree", "--name-only", "develop")
    assert statelock._read_state_doc("test").get("release_triggers", {}) == {}


@pytest.mark.req("REQ-599")
def test_req599_the_passes_save_state_keeps_the_trigger_the_subscriber_wrote(env):
    env.meta.update(FLAG)
    ticket_branch(env, "app-7", "develop")
    s = env.s
    assert gitops.do_merge("app", "app-7", s)[0] is True
    assert list(statelock._read_state_doc("test")["release_triggers"]) == ["app:app-7"]
    state.save_state(s)  # the pass's in-memory state never saw the trigger
    assert list(statelock._read_state_doc("test")["release_triggers"]) == ["app:app-7"]
    assert list(s["release_triggers"]) == ["app:app-7"]
    assert release_tick(env)["by"] == ["app-7"] and env.calls == ["release"]


def bd_cli(e, *args):
    r = subprocess.run(["bd", *args, "--json"], cwd=e.repo, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout) if r.stdout.strip() else {}


@pytest.fixture
def fake_bd(env, monkeypatch, tmp_path):
    """The real bd adapter over the fake bd: tickets, flags and the pass cache are real."""
    from beads_orch.adapters.beads import bd as bd_adapter
    from tests.conftest import install_fakes

    install_fakes(tmp_path / "bin", fallback=True)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    monkeypatch.setenv("BEADS_DIR", str(env.repo / ".beads"))
    monkeypatch.setattr(bd_adapter, "repo_path", lambda db: env.repo)
    monkeypatch.setattr("beads_orch.app.gitops.issue", bd_adapter.issue)
    monkeypatch.setattr("beads_orch.app.gitops.bd_close", bd_adapter.bd_close)
    return env


@pytest.mark.req("REQ-599")
@pytest.mark.parametrize("kind", ["ticket", "change-merge"])
def test_req599_a_flag_set_after_the_merge_job_started_still_triggers(fake_bd, monkeypatch, kind):
    """The epilogue reads the ticket afresh: the row cached when the job started has no flag."""
    from beads_orch.adapters.beads import bd as bd_adapter

    env = fake_bd
    tid = bd_cli(env, "create", "t")["id"]

    def flag_during_the_gate(*a, **k):
        # another process (`orch release after`) writes it: this pass's cache is not cleared
        db = env.repo / ".beads" / "db.json"
        doc = json.loads(db.read_text())
        doc["i"][tid]["metadata"] = {"release_after_merge": True}
        db.write_text(json.dumps(doc))
        return True, "", "code"

    monkeypatch.setattr(gates, "run_gate", flag_during_the_gate)
    if kind == "change-merge":
        add_change(env)
        env.s["specs"][CHANGE_KEY]["epic"] = tid
        env.s["specs"][CHANGE_KEY]["change_merge"] = "pending"
        wt = env.repo.parent / "change-wt"
        g(env.repo, "worktree", "add", "-q", str(wt), "feature/x")
        commit(wt, "x.py")
        g(env.repo, "worktree", "remove", "--force", str(wt))
    else:
        ticket_branch(env, tid, "develop")
    with bd_adapter.pass_cache():
        assert not bd_adapter.issue("app", tid).get("metadata")  # cached before the flag exists
        assert gitops.do_merge("app", tid, env.s)[0] is True
    ((got, trig),) = triggers(env).items()
    assert got == f"app:{tid}" and trig["after"] is None
    e = release_tick(env)
    assert e["by"] == [tid] and env.calls == ["release"]
    assert any(f"run {e['run']} started by {tid}" in x for x in env.logs)


@pytest.mark.req("REQ-599")
@pytest.mark.parametrize("when", ["before-the-job", "during-the-gate"])
def test_req599_a_flagged_replanned_ticket_merging_through_its_mini_change_triggers_once(
    fake_bd, monkeypatch, when
):
    from beads_orch.adapters.beads import bd as bd_adapter

    env = fake_bd
    tid = bd_cli(env, "create", "t")["id"]
    member = f"{tid}.1"
    monkeypatch.setattr(C, "general", {"branch_prefixes": {"bug": "fix"}}, raising=False)
    monkeypatch.setattr(
        C, "roles", {"impl": {"kind": "work"}, "replan": {"kind": "replan"}}, raising=False
    )
    repos = {"app": {"base_branch": "develop", "integration_branches": True}}
    monkeypatch.setattr(C, "repos", repos, raising=False)
    patched = SimpleNamespace(
        wt_root=env.repo.parent / "wt", repos=repos, general=C.general, roles=C.roles
    )
    monkeypatch.setattr("beads_orch.app.gitops.C", patched)
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.C",
        patched,
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.open_issues",
        lambda db: [
            {"id": m, "status": "open", "labels": ["role:impl"]} for m in (member, f"{tid}.2")
        ],
    )

    def flag():
        db = env.repo / ".beads" / "db.json"
        doc = json.loads(db.read_text())
        doc["i"][tid]["metadata"] = {"release_after_merge": True}
        db.write_text(json.dumps(doc))

    key = f"app:replan/{tid}"
    parent = {"id": tid, "title": "Parent", "issue_type": "bug", "labels": []}
    assert gitops.open_replan_change("app", parent, env.s) == key
    rec = env.s["specs"][key]
    assert rec["format"] == "replan" and rec["integration"] is True and rec["epic"] == tid
    path, _ = gitops.ticket_worktree("app", {"id": member, "title": "one"}, env.s)
    commit(path, "member.py")
    monkeypatch.setattr("beads_orch.app.gitops.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.gitops.issue", lambda db, t: {"id": t, "metadata": {}})
    assert gitops.do_merge("app", member, env.s) == (True, "", "")
    monkeypatch.setattr("beads_orch.app.gitops.issue", bd_adapter.issue)
    assert triggers(env) == {}

    if when == "before-the-job":
        flag()
    else:

        def gate(*a, **k):
            flag()
            return True, "", "code"

        monkeypatch.setattr(gates, "run_gate", gate)
    path, _ = gitops.ticket_worktree("app", {"id": tid, "title": "Parent"}, env.s)
    commit(path, "own.py")
    with bd_adapter.pass_cache():
        assert bool(bd_adapter.issue("app", tid).get("metadata")) == (when == "before-the-job")
        assert gitops.do_merge("app", tid, env.s)[0] is True
    assert env.s["specs"][key]["done"] is True  # the mini-change effect ran
    assert f"fix/replan-{tid}" not in g(env.repo, "branch", "--format=%(refname:short)").split()
    files = g(env.repo, "ls-tree", "--name-only", "develop").split()
    assert {"member.py", "own.py"} <= set(files)
    ((got, trig),) = triggers(env).items()
    assert got == f"app:{tid}" and trig["after"] is None
    e = release_tick(env)
    assert e["by"] == [tid] and env.calls == ["release"]
    assert any(f"run {e['run']} started by {tid}" in x for x in env.logs)


@pytest.mark.req("REQ-599")
def test_req599_a_failed_fresh_read_is_retried_not_closed_with_a_stale_row(env, monkeypatch):
    from beads_orch.adapters.beads import bd as bd_adapter

    state_ = {"down": True}

    def issue(db, tid):
        if getattr(bd_adapter._fresh_local, "on", False) and state_["down"]:
            raise OSError("bd is down")
        return {"id": tid, "title": "t", "metadata": dict(FLAG)}

    monkeypatch.setattr("beads_orch.app.gitops.issue", issue)
    ticket_branch(env, "app-7", "develop")
    gitops.do_merge("app", "app-7", env.s)
    assert ("close", "app-7") not in env.events and triggers(env) == {}
    state_["down"] = False
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert ("close", "app-7") in env.events
    assert list(triggers(env)) == ["app:app-7"]


@pytest.mark.req("REQ-599")
def test_req599_a_flag_written_between_the_read_and_the_close_triggers(env, monkeypatch):
    flagged = {"on": False}

    def close(db, tid, why):
        flagged["on"] = True  # `orch release after` wrote it just before bd closed the ticket
        env.events.append(("close", tid))

    monkeypatch.setattr("beads_orch.app.gitops.bd_close", close)
    monkeypatch.setattr(
        "beads_orch.app.gitops.issue",
        lambda db, tid: {"id": tid, "title": "t", "metadata": dict(FLAG) if flagged["on"] else {}},
    )
    ticket_branch(env, "app-7", "develop")
    assert gitops.do_merge("app", "app-7", env.s)[0] is True
    assert list(triggers(env)) == ["app:app-7"]


@pytest.mark.req("REQ-599")
def test_req599_a_flag_written_before_the_close_survives_a_failed_post_close_read(env, monkeypatch):
    state_ = {"closed": False, "failed": False}

    def close(db, tid, why):
        state_["closed"] = True  # the flag lands just before bd closes the ticket
        env.events.append(("close", tid))

    def issue(db, tid):
        if state_["closed"] and not state_["failed"]:
            state_["failed"] = True
            raise OSError("bd is down")
        return {"id": tid, "title": "t", "metadata": dict(FLAG) if state_["closed"] else {}}

    monkeypatch.setattr("beads_orch.app.gitops.bd_close", close)
    monkeypatch.setattr("beads_orch.app.gitops.issue", issue)
    ticket_branch(env, "app-7", "develop")
    gitops.do_merge("app", "app-7", env.s)
    assert state_["failed"] and triggers(env) == {}
    from beads_orch.app import merge as app_merge

    assert app_merge.resume_all(env.s, busy=set())
    assert env.events.count(("close", "app-7")) == 1
    assert list(triggers(env)) == ["app:app-7"]
    e = release_tick(env)
    assert e["by"] == ["app-7"]
    assert any("started by app-7" in x for x in env.logs)
