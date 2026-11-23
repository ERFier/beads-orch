"""The release pipeline kind runs the `release` step family from `[repos.<db>.release]`.

ADR-0103 Decisions 2 and 4 (REQ-512, REQ-516) on temporary git repos with the fake `bd` calls
replaced by recorders.
"""

from __future__ import annotations

import subprocess
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters import git as adapters_git
from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.git import ops as git_ops
from beads_orch.app import events, gitops, pool, reactions
from beads_orch.app import gate as gates
from beads_orch.app.pipeline import human, propose, release
from beads_orch.app.pipeline import release as app_pipeline_release
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform import config as config_module
from beads_orch.platform import hooks
from tests.pipeline_modules import having as pipeline_having

pytestmark = pytest.mark.component("change")

NOW = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)
NEVER = {"started_at": NOW, "halt": lambda: None}
PYPROJECT = '[tool.towncrier]\ndirectory = "changelog.d"\n'
FAKE_TOWNCRIER = """#!/bin/bash
# fake towncrier: build --yes --version X --date D
shift 2
version=$2
printf 'Release %s\\n' "$version" >> NEWS.rst
for f in changelog.d/*.md; do git rm -q "$f"; done
"""
TRIGGER = {"sys:t-1": {"db": "sys", "source": "t-1", "after": None, "at": "2026-11-03T11:00:00Z"}}
REQ_KEY = "sys:20261103T120001000000Z:abcdef01"
FULL_STEPS = ["release", "command:install", "restart-self", "follow-up"]


def git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=path, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo: Path, files: dict[str, str | None], msg: str) -> str:
    for name, text in files.items():
        if text is None:
            git(repo, "rm", "-q", name)
            continue
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        git(repo, "add", name)
    git(repo, "commit", "-qm", msg)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "commit.gpgsign", "false")
    commit(repo, {"pyproject.toml": PYPROJECT, "src/app.py": "x = 1\n"}, "first")
    git(repo, "tag", "-a", "v0.48.0", "-m", "old")
    git(repo, "checkout", "-q", "-b", "develop")
    tip = commit(
        repo,
        {"changelog.d/+c.added.md": "A feature.\n", "changelog.d/+d.fixed.md": "A fix.\n"},
        "two merged changes",
    )
    git(repo, "checkout", "-q", "--detach")  # no checkout of main or develop: ref updates
    bindir = tmp_path / "bin"
    bindir.mkdir()
    tc = bindir / "towncrier"
    tc.write_text(FAKE_TOWNCRIER)
    tc.chmod(0o755)
    out = SimpleNamespace(
        repo=repo,
        tip=tip,
        logs=[],
        journal=[],
        created=[],
        closed=[],
        calls=[],
        steps=[],
        outputs=[],
        flag=tmp_path / "flag",
        release={},
        change={},
    )
    config = SimpleNamespace(
        wt_root=tmp_path / "wt",
        repos={"sys": {"test_command": "true", "gate_setup": f"export PATH={bindir}:$PATH"}},
        gate_shell=["bash", "-c"],
        logs=tmp_path / "logs",
        general={"timeout_s": 60},
        pipelines={},
        releases={"sys": out.release},
    )
    for mod in (gitops, git_ops, *pipeline_having("C"), gate_adapter, config_module, gates):
        monkeypatch.setattr(mod, "C", config)
    out.config = config
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    for mod in (gitops, git_ops, *pipeline_having("repo_path", "base_of")):
        monkeypatch.setattr(mod, "repo_path", lambda db: repo)
        monkeypatch.setattr(mod, "base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr(events, "publish", lambda *evs: [reactions.journal(x) for x in evs])
    monkeypatch.setattr(
        reactions.journal_log, "append_pipeline", lambda **kw: out.journal.append(kw)
    )
    monkeypatch.setattr("beads_orch.app.pipeline.human.install_fingerprint", lambda: (("a", 1),))
    monkeypatch.setattr(pipeline, "_agent_hold", set())
    monkeypatch.setattr(pipeline, "_agent_step", set())
    monkeypatch.setattr(gates, "journal_gate", lambda **kw: None)
    monkeypatch.setattr(human, "_write_log", lambda db, step, o: out.outputs.append(o))
    monkeypatch.setattr(pipeline, "hold_human", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.notify_event", lambda *a, **k: None)
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.bd_close", lambda db, tid, why: out.closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.bd_close", lambda db, tid, why: out.closed.append(tid)
    )
    for lookup in ("open_issues", "all_issues"):  # the key lookup finds no ticket
        monkeypatch.setattr(beads, lookup, lambda db: [])
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.bd_create",
        lambda db, title, desc, lbls, prio=2, parent=None, itype="task": (
            out.created.append(title) or f"h-{len(out.created)}"
        ),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.bd_create",
        lambda db, title, desc, lbls, prio=2, parent=None, itype="task": (
            out.created.append(title) or f"h-{len(out.created)}"
        ),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.bd_create",
        lambda db, title, desc, lbls, prio=2, parent=None, itype="task": (
            out.created.append(title) or f"h-{len(out.created)}"
        ),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.bd_create",
        lambda db, title, desc, lbls, prio=2, parent=None, itype="task": (
            out.created.append(title) or f"h-{len(out.created)}"
        ),
    )
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    for key, fn in (
        ("release", release._release),
        ("command:", human._command),
        ("restart-self", propose._restart_self),
        ("follow-up", release._follow_up),
    ):
        hooks.step_kind(key, builtin=True)(fn)

    def stub(name):
        def fn(ctx):
            out.steps.append((ctx.kind.name, name))
            return pipeline.Outcome("done", "ok")

        hooks.step_kind(name, builtin=True)(fn)

    stub("propose")
    stub("plan")
    for var, val in (("NAME", "Test"), ("EMAIL", "test@example.invalid")):
        monkeypatch.setenv(f"GIT_AUTHOR_{var}", val)
        monkeypatch.setenv(f"GIT_COMMITTER_{var}", val)
    real_git = gitops.git

    def spy(*args, **kw):
        out.calls.append(args)
        return real_git(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", spy)
    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr(adapters_git, "git", spy)
    monkeypatch.setattr("beads_orch.app.pipeline.run.git", spy)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.git", spy)
    monkeypatch.setattr("beads_orch.app.pipeline.release.git", spy)
    return out


def release_table(env, steps, **extra):
    env.release.update({"steps": steps, "release_branch": "main", **extra})


def run_entry(env, steps, **extra):
    e = {
        "v": 1,
        "seen": [],
        "run": "r1",
        "steps": steps,
        "index": 0,
        "state": "running",
        "commit": env.tip,
        "since": "2026-11-03T12:00:00Z",
    }
    e.update(extra)
    return e


def tick(s, **kw):
    return pipeline.tick(s, NOW, **{**NEVER, **kw})


def drive(s, passes):
    return [tick(s) for _ in range(passes)]


def rev(env, ref):
    return git(env.repo, "rev-parse", ref)


def request(s, action, step=None):
    s["release_requests"] = {
        REQ_KEY: {"db": "sys", "action": action, "step": step, "at": "2026-11-03T12:00:01Z"}
    }


def move_after_tag(env, monkeypatch):
    """develop moves after the tag, so the merge back meets a moved base."""
    real = app_pipeline_release.create_tag

    def tag_and_move(*a):
        real(*a)
        git(env.repo, "checkout", "-q", "develop")
        commit(env.repo, {"changelog.d/+c.added.md": "A changed feature.\n"}, "edits fragment")
        git(env.repo, "checkout", "-q", "--detach")

    monkeypatch.setattr("beads_orch.app.pipeline.release.create_tag", tag_and_move)


@pytest.mark.req("REQ-512")
def test_req512_release_of_merged_fragments(env):
    release_table(env, FULL_STEPS, commands={"install": "echo {tag}"})
    s = {"release_triggers": dict(TRIGGER)}
    main0 = rev(env, "main")
    results = drive(s, 3)
    e = s["release_pipeline"]["sys"]
    assert e["version"] == "0.49.0" and e["tag"] == "v0.49.0"
    assert e["last"]["tag"] == "v0.49.0" and e["last"]["version"] == "0.49.0"
    assert e["last"]["run"] == e["run"] and e["last"]["at"]
    assert rev(env, "main") != main0
    assert git(env.repo, "cat-file", "-t", "refs/tags/v0.49.0") == "tag"
    assert git(env.repo, "rev-parse", "v0.49.0^{commit}") == rev(env, "main")
    git(env.repo, "merge-base", "--is-ancestor", "main", "develop")
    assert env.outputs == ["v0.49.0\n"]  # command:install ran with the new tag
    assert results[:2] == [None, None]
    restart = results[2]
    assert isinstance(restart, pipeline.Restart) and restart.kind is pipeline.RELEASE
    assert git(env.repo, "remote") == "" and not git(env.repo, "for-each-ref", "refs/remotes")
    assert not {"push", "pull", "ls-remote"} & {a[0] for a in env.calls if a}
    # the next process continues with follow-up (note_start clears the mark at its start)
    pipeline.note_start(s)
    assert tick(s, started_at=NOW + timedelta(minutes=1)) is None
    assert s["release_pipeline"]["sys"]["state"] == "done"
    assert "pipeline" not in s


@pytest.mark.req("REQ-512")
def test_req512_nothing_to_release(env):
    commit(env.repo, {"changelog.d/+c.added.md": None, "changelog.d/+d.fixed.md": None}, "x")
    git(env.repo, "branch", "-f", "develop", "HEAD")
    env.tip = rev(env, "develop")
    release_table(env, FULL_STEPS[:3], commands={"install": "echo {tag}"})
    s = {"release_triggers": dict(TRIGGER)}
    tags, main0 = git(env.repo, "tag", "-l"), rev(env, "main")
    results = drive(s, 3)
    e = s["release_pipeline"]["sys"]
    assert e["state"] == "done" and e["nothing_released"] is True and e["last"] is None
    assert git(env.repo, "tag", "-l") == tags and rev(env, "main") == main0
    assert env.outputs == []  # `command:install` with {tag} did not run
    assert results == [None, None, None]  # no restart
    assert "pipeline sys: restart-self skipped: nothing installed in this run" in env.logs
    assert "pipeline sys: command:install skipped: nothing released in this run" in env.logs


@pytest.mark.req("REQ-512")
def test_req512_change_pipeline_runs_meanwhile(env, monkeypatch):
    release_table(env, ["release"])
    env.config.pipelines["sys"] = {"steps": ["propose", "plan"]}
    s = {
        "release_pipeline": {"sys": run_entry(env, ["release"])},
        "pipeline": {"sys": run_entry(env, ["propose", "plan"], name="chg")},
    }
    p = pool.Pool(max_parallel=lambda: 2)
    key = pool.target_key("sys", "develop")
    done = threading.Event()
    assert p.start("merge", {key}, lambda job: done.wait(60), job_id="owner") is not None
    pool.install_pool(p)
    try:
        stop = lambda: any("release waits for the merge queue" in x for x in env.logs)  # noqa: E731
        tick(s, stopping=stop)
    finally:
        done.set()
        p.stop(30)
        pool.uninstall_pool()
    assert s["release_pipeline"]["sys"]["state"] == "waiting"
    assert ("change", "propose") in env.steps
    assert s["pipeline"]["sys"]["index"] == 1


@pytest.mark.req("REQ-516")
def test_req516_release_held(env):
    release_table(env, ["command:install"], commands={"install": f"test -e {env.flag}"})
    env.config.pipelines["sys"] = {"steps": ["propose", "plan"]}
    s = {
        "release_pipeline": {"sys": run_entry(env, ["command:install"])},
        "pipeline": {"sys": run_entry(env, ["propose", "plan"], name="chg")},
    }
    tick(s)
    e = s["release_pipeline"]["sys"]
    assert e["state"] == "held" and e["hold"]["step"] == "command:install"
    assert env.created == ["Release pipeline of sys held at command:install"]
    tick(s)
    assert env.steps == [("change", "propose"), ("change", "plan")]
    assert s["pipeline"]["sys"]["state"] == "done"
    assert s["release_pipeline"]["sys"]["state"] == "held"
    env.flag.write_text("")
    request(s, "resume")
    tick(s)
    e = s["release_pipeline"]["sys"]
    assert e["state"] == "done" and e["hold"] is None
    assert env.closed == ["h-1"]
    assert env.created == ["Release pipeline of sys held at command:install"]


@pytest.mark.req("REQ-516")
def test_req516_skip_in_the_release_pipeline(env, monkeypatch):
    release_table(env, ["release", "command:install"], commands={"install": "echo {tag}"})
    move_after_tag(env, monkeypatch)
    s = {"release_pipeline": {"sys": run_entry(env, ["release", "command:install"])}}
    tick(s)
    e = s["release_pipeline"]["sys"]
    assert e["state"] == "held" and e["hold"]["step"] == "release"
    assert "merge back conflicts" in e["hold"]["reason"]
    assert env.created == ["Release pipeline of sys held at release"]
    assert git(env.repo, "tag", "-l") == "v0.48.0\nv0.49.0"
    request(s, "skip", "release")
    tick(s)
    e = s["release_pipeline"]["sys"]
    assert e["state"] == "done" and e["tag"] == "v0.49.0"
    assert env.outputs == ["v0.49.0\n"]


def refs(path: Path) -> dict[str, str]:
    out = git(path, "for-each-ref", "--format=%(refname) %(objectname)")
    return dict(line.split(" ") for line in out.splitlines())


def add_bare_remote(env, tmp_path):
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(env.repo, "remote", "add", "origin", str(bare))
    return bare


@pytest.mark.req("REQ-512")
def test_req512_release_run_writes_no_remote_ref_and_moves_no_tag(env, tmp_path):
    bare = add_bare_remote(env, tmp_path)
    git(env.repo, "tag", "-a", "v0.47.0", "-m", "older")
    release_table(env, FULL_STEPS[:2], commands={"install": "echo {tag}"})
    before, remote_before = refs(env.repo), refs(bare)
    s = {"release_triggers": dict(TRIGGER)}
    drive(s, 2)
    assert s["release_pipeline"]["sys"]["tag"] == "v0.49.0"
    after = refs(env.repo)
    changed = {r for r in after.keys() | before.keys() if after.get(r) != before.get(r)}
    assert changed == {
        "refs/heads/main",
        "refs/heads/develop",
        "refs/heads/chore/release-0.49.0",
        "refs/tags/v0.49.0",
    }
    for tag in ("refs/tags/v0.47.0", "refs/tags/v0.48.0"):
        assert after[tag] == before[tag]  # no existing tag moved
    assert not [r for r in after if r.startswith("refs/remotes/")]
    assert refs(bare) == remote_before == {}  # nothing reached the remote
    assert not {"push", "pull", "ls-remote"} & {a[0] for a in env.calls if a}
    assert not [a for a in env.calls if str(bare) in " ".join(a)]  # the remote was never named
    assert not [a for a in env.calls if a[0] == "remote" and a[1] != "remove"]


@pytest.mark.req("REQ-512")
def test_req512_held_release_run_writes_no_remote_ref_and_moves_no_tag(env, tmp_path, monkeypatch):
    bare = add_bare_remote(env, tmp_path)
    release_table(env, ["release", "command:install"], commands={"install": "echo {tag}"})
    move_after_tag(env, monkeypatch)  # the merge back conflicts: the run holds after the tag
    before = refs(env.repo)
    s = {"release_pipeline": {"sys": run_entry(env, ["release", "command:install"])}}
    tick(s)
    assert s["release_pipeline"]["sys"]["state"] == "held"
    after = refs(env.repo)
    assert after["refs/tags/v0.48.0"] == before["refs/tags/v0.48.0"]
    assert {r for r in after if r.startswith("refs/tags/")} == {
        "refs/tags/v0.48.0",
        "refs/tags/v0.49.0",
    }
    assert refs(bare) == {} and not [r for r in after if r.startswith("refs/remotes/")]
    request(s, "resume")
    tick(s)  # the resumed run never repeats the tag
    assert refs(env.repo)["refs/tags/v0.49.0"] == after["refs/tags/v0.49.0"]
    assert refs(bare) == {}


@pytest.mark.req("REQ-512")
def test_req512_existing_newer_tag_stays_and_the_release_takes_the_next_version(env):
    release_table(env, ["release"])
    s = {"release_pipeline": {"sys": run_entry(env, ["release"])}}
    git(env.repo, "tag", "-a", "v0.49.0", "-m", "taken", env.tip)
    before = refs(env.repo)
    tick(s)
    e = s["release_pipeline"]["sys"]
    assert e["state"] == "done" and e["tag"] == "v0.50.0"
    after = refs(env.repo)
    assert after["refs/tags/v0.49.0"] == before["refs/tags/v0.49.0"]
    assert after["refs/tags/v0.48.0"] == before["refs/tags/v0.48.0"]
    assert not [r for r in after if r.startswith("refs/remotes/")]
