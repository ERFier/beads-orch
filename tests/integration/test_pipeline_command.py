"""The `command:<name>` pipeline step (ADR-0026 Decision 5): values, confinement, journal."""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.git import ops as git_ops
from beads_orch.app import events, gitops, reactions
from beads_orch.app.pipeline import human
from beads_orch.app.pipeline import human as app_pipeline_human
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform import config as config_module
from beads_orch.platform import hooks
from tests.pipeline_modules import having as pipeline_having

pytestmark = pytest.mark.component("change")

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
NEVER = {"started_at": NOW, "halt": lambda: None}
GATE_SHELL = ["bash", "-c"]


def git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=path, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "develop")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "commit.gpgsign", "false")
    git(repo, "commit", "--allow-empty", "-qm", "first")
    git(repo, "tag", "v0.0.1")
    git(repo, "commit", "--allow-empty", "-qm", "second")
    out = SimpleNamespace(
        repo=repo,
        tip=git(repo, "rev-parse", "HEAD"),
        logs=[],
        journal=[],
        created=[],
        popen=[],
        fingerprint=[("a", 1)],
        wt=tmp_path / "wt",
        cfg={},
    )
    config = SimpleNamespace(
        wt_root=out.wt,
        repos={"sys": {}},
        gate_shell=GATE_SHELL,
        logs=tmp_path / "logs",
        general={"timeout_s": 60},
        pipelines={"sys": out.cfg},
    )
    for mod in (gitops, git_ops, *pipeline_having("C"), gate_adapter, config_module):
        monkeypatch.setattr(mod, "C", config)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "develop")
    monkeypatch.setattr(events, "publish", lambda *evs: [reactions.journal(x) for x in evs])
    monkeypatch.setattr(
        reactions.journal_log, "append_pipeline", lambda **kw: out.journal.append(kw)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.install_fingerprint", lambda: tuple(out.fingerprint)
    )
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    monkeypatch.setattr(pipeline, "_install_changed", False)  # in-process, restored afterwards
    monkeypatch.setattr(pipeline, "_agent_hold", set())
    hooks.step_kind("command:", builtin=True)(human._command)

    def bd_create(db, title, desc, lbls, prio=2, parent=None, itype="task"):
        out.created.append((title, desc, lbls))
        return f"h-{len(out.created)}"

    for lookup in ("open_issues", "all_issues"):  # the key lookup finds no ticket
        monkeypatch.setattr(beads, lookup, lambda db: [])
    monkeypatch.setattr("beads_orch.app.pipeline.run.bd_create", bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.human.bd_create", bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.bd_create", bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.release.bd_create", bd_create)
    for var, val in (("NAME", "Test"), ("EMAIL", "test@example.invalid")):
        monkeypatch.setenv(f"GIT_AUTHOR_{var}", val)
        monkeypatch.setenv(f"GIT_COMMITTER_{var}", val)

    real_popen = subprocess.Popen

    class Spy(real_popen):
        def __init__(self, args, *a, **kw):
            out.popen.append((args, kw))
            super().__init__(args, *a, **kw)

    monkeypatch.setattr(subprocess, "Popen", Spy)
    return out


def run(env, template, *, state=None, **entry):
    """One tick of a one-step pipeline `command:x`; returns the dispatcher state."""
    env.cfg.clear()
    env.cfg.update({"steps": ["command:x"], "commands": {"x": template}})
    env.cfg.update(env.extra if hasattr(env, "extra") else {})
    e = {
        "v": 1,
        "seen": [],
        "run": "r1",
        "steps": ["command:x"],
        "index": 0,
        "state": "running",
        "name": "my-change",
        "commit": env.tip,
        "version": "0.17.0",
        "tag": "v0.17.0",
    }
    e.update(entry)
    s = state or {}
    s["pipeline"] = {"sys": e}
    pipeline.tick(s, NOW, **NEVER)
    return s["pipeline"]["sys"]


def gate_calls(env):
    return [a for a, _ in env.popen if isinstance(a, list) and a[1:2] == GATE_SHELL[1:]]


def clone_paths(env):
    root = env.wt / "sys"
    return list(root.glob("_pipeline-*")) if root.exists() else []


@pytest.mark.req("REQ-150")
def test_placeholders_are_substituted_and_nothing_else(env, tmp_path):
    seen = tmp_path / "seen"
    e = run(env, f"echo {{repo}} {{tag}} {{version}} {{change}} > {seen}")
    assert e["state"] == "done" and e["index"] == 1
    assert seen.read_text().split() == [str(env.repo), "v0.17.0", "0.17.0", "my-change"]
    [call] = gate_calls(env)  # REQ-150 (d): one element after the gate shell
    assert (
        call[1:2] == GATE_SHELL[1:]
        and len(call) == len(GATE_SHELL) + 1
        and call[-1].startswith("echo ")
    )
    assert call[-1].endswith(str(seen)) and "{" not in call[-1]
    assert [j["outcome"] for j in env.journal] == ["done"]
    assert env.journal[0]["command"] == call[-1] and env.journal[0]["exit"] == 0
    assert not any(kw.get("shell") for _, kw in env.popen)


@pytest.mark.req("REQ-286")
@pytest.mark.parametrize("template", ["echo {tag}", "echo {version}"])
def test_release_value_command_is_skipped_when_nothing_was_released(env, template):
    e = run(env, template, nothing_released=True)
    message = "command:x skipped: nothing released in this run"
    assert e["state"] == "done" and e["index"] == 1 and e["message"] == message
    assert gate_calls(env) == [] and len(env.journal) == 1
    assert env.journal[0]["outcome"] == "done" and env.journal[0]["command"] is None
    assert f"pipeline sys: {message}" in env.logs


@pytest.mark.req("REQ-286")
@pytest.mark.parametrize("forged", ["true", 1])
def test_req286_forged_nothing_released_does_not_skip_a_tag_command(env, forged):
    e = run(env, "echo {tag}", nothing_released=forged)
    assert (
        e["state"] == "done" and e["message"] != "command:x skipped: nothing released in this run"
    )
    assert len(gate_calls(env)) == 1 and env.journal[-1]["command"].endswith("echo v0.17.0")


@pytest.mark.req("REQ-286")
@pytest.mark.parametrize("forged", ["true", 1])
def test_req286_forged_nothing_released_without_a_tag_still_holds(env, forged):
    e = run(env, "echo {tag}", nothing_released=forged, tag=None, version=None)
    assert e["state"] == "held" and "{tag} has no value in this run" in e["message"]
    assert gate_calls(env) == []


@pytest.mark.req("REQ-286")
def test_command_without_release_values_runs_when_nothing_was_released(env):
    e = run(env, "echo {change}", nothing_released=True)
    assert e["state"] == "done" and e["index"] == 1
    assert len(gate_calls(env)) == 1
    assert env.journal[-1]["outcome"] == "done"
    assert env.journal[-1]["command"].endswith("echo my-change")


@pytest.mark.req("REQ-150")
def test_ticket_and_candidate_text_never_reaches_the_command(env, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "out"
    e = run(
        env,
        f"echo {{change}} {{tag}} > {out}",
        proposed=[{"change": "$(touch pwned)", "title": "x; touch pwned2"}],
    )
    assert e["state"] == "done"
    assert out.read_text().split() == ["my-change", "v0.17.0"]
    assert not list(tmp_path.glob("pwned*")) and not list(env.repo.glob("pwned*"))


@pytest.mark.req("REQ-150")
@pytest.mark.parametrize(
    "entry,template,message",
    [
        ({"version": "1.0.0; touch pwned"}, "echo {version}", "{version} value is unsafe"),
        ({"name": "a b"}, "echo {change}", "{change} value is unsafe"),
        ({"tag": None}, "echo {tag}", "{tag} has no value in this run"),
        ({"version": "1.0.0", "tag": "v2.0.0"}, "echo {tag}", "{tag} value is unsafe"),
    ],
)
def test_unsafe_or_missing_value_holds_without_running(env, entry, template, message):
    e = run(env, template, **entry)
    assert e["state"] == "held" and message in e["message"]
    assert gate_calls(env) == [] and clone_paths(env) == []
    assert [j["outcome"] for j in env.journal] == ["fail"] and env.journal[0]["command"] is None


@pytest.mark.req("REQ-150")
def test_repo_path_with_a_space_holds(env, tmp_path, monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: tmp_path / "a b")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: tmp_path / "a b")
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: tmp_path / "a b")
    e = run(env, "echo {repo}")
    assert e["state"] == "held" and "unsafe in a command" in e["message"]
    assert gate_calls(env) == []


@pytest.mark.req("REQ-150")
@pytest.mark.parametrize("template", ["{repo.__class__}", "{0}", "{tag!r}", "{tag:>9}", "{nope}"])
def test_renderer_refuses_lookups(env, template):
    with pytest.raises(ValueError):
        pipeline.render(template, {"version": "0.17.0", "tag": "v0.17.0", "repo": "/r"})
    e = run(env, template)
    assert e["state"] == "held" and gate_calls(env) == []


def test_unconfigured_command_holds(env):
    e = run(env, "true")
    e2 = {**e, "state": "running", "index": 0, "hold": None, "steps": ["command:y"]}
    env.cfg["steps"] = ["command:y"]
    s = {"pipeline": {"sys": e2}}
    pipeline.tick(s, NOW, **NEVER)
    assert s["pipeline"]["sys"]["state"] == "held"
    assert "no command y configured" in s["pipeline"]["sys"]["message"]


@pytest.mark.req("REQ-151")
def test_command_fails_holds_with_output_tail(env):
    e = run(env, "echo some-output; exit 3")
    assert e["state"] == "held" and e["message"] == "command:x exited 3" and e["index"] == 0
    [(title, desc, labels)] = env.created
    assert "needs-human" in labels and "some-output" in desc
    assert env.journal[-1]["outcome"] == "fail" and env.journal[-1]["exit"] == 3
    assert clone_paths(env) == []


@pytest.mark.req("REQ-151")
def test_commit_tip_is_used_and_repo_is_untouched(env):
    refs = git(env.repo, "show-ref")
    marker = env.repo.parent / "head"
    e = run(
        env,
        "git branch -f develop HEAD~1 && git tag -f v0.0.1 && "
        f"git commit --allow-empty -qm x && git rev-parse HEAD~1 > {marker}",
    )
    assert e["state"] == "done"
    assert marker.read_text().strip() == env.tip
    assert git(env.repo, "show-ref") == refs and git(env.repo, "rev-parse", "HEAD") == env.tip
    assert clone_paths(env) == []


@pytest.mark.req("REQ-151")
def test_release_main_merge_is_the_tip(env):
    git(env.repo, "commit", "--allow-empty", "-qm", "third")
    merge = git(env.repo, "rev-parse", "HEAD")
    marker = env.repo.parent / "head"
    e = run(env, f"git rev-parse HEAD > {marker}", release={"main_merge": merge})
    assert e["state"] == "done" and marker.read_text().strip() == merge


@pytest.mark.req("REQ-151")
def test_no_commit_holds(env):
    e = run(env, "true", commit=None)
    assert e["state"] == "held" and "no commit" in e["message"] and gate_calls(env) == []


@pytest.mark.req("REQ-151")
def test_symlink_at_clone_path_is_unlinked_not_followed(env, tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "marker").write_text("keep")
    link = env.wt / "sys" / "_pipeline-x"
    link.parent.mkdir(parents=True)
    link.symlink_to(target)
    e = run(env, "true")
    assert e["state"] == "done"
    assert (target / "marker").read_text() == "keep" and not link.exists()


@pytest.mark.req("REQ-151")
def test_timeout_kills_the_group_and_holds(env, tmp_path):
    pidfile = tmp_path / "pid"
    env.extra = {"timeout_s": 1}
    e = run(env, f"echo $$ > {pidfile}; sleep 30")
    assert e["state"] == "held" and e["message"] == "timed out after 1 s"
    assert "timed out after" in env.logs[-2] or any("timed out" in x for x in env.logs)
    pid = int(pidfile.read_text())
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("child still running")
    assert clone_paths(env) == [] and env.journal[-1]["exit"] is None


@pytest.mark.req("REQ-151")
def test_gate_setup_failure_holds_and_cleans_up(env):
    C_repos = pipeline.C.repos
    C_repos["sys"]["gate_setup"] = "false"
    e = run(env, "true")
    assert e["state"] == "held" and e["message"] == "gate_setup failed"
    assert any("setup failed" in x for x in env.logs) and clone_paths(env) == []


@pytest.mark.req("REQ-151")
def test_exception_in_the_run_cleans_up(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr("beads_orch.app.pipeline.human.run_command", boom)
    monkeypatch.setattr("beads_orch.app.pipeline.release.run_command", boom)
    e = run(env, "true")
    assert e["state"] == "held" and "RuntimeError" in e["message"] and clone_paths(env) == []


@pytest.mark.req("REQ-151")
@pytest.mark.req("REQ-152")
def test_output_goes_to_a_private_log_not_to_journal_or_orch_log(env, capfd, monkeypatch):
    monkeypatch.setenv("TOKEN", "tok-123456")
    e = run(env, 'echo SECRET-"OUT"; exit 2')
    assert e["state"] == "held"
    [logfile] = list(pipeline.C.logs.glob("pipeline-sys-command-x-*.log"))
    assert "SECRET-OUT" in logfile.read_text()
    if os.name == "posix":
        assert logfile.stat().st_mode & 0o777 == 0o600
    assert "SECRET-OUT" not in capfd.readouterr().out
    line = json.dumps(env.journal, default=str)
    assert '"exit": 2' in line and "SECRET-OUT" not in line and "tok-123456" not in line
    assert "SECRET-OUT" not in "\n".join(env.logs)
    assert any(x.startswith("pipeline sys: command:x exited 2 in ") for x in env.logs)


def test_log_write_failure_is_logged_not_raised(env, tmp_path):
    pipeline.C.logs = tmp_path / "file"
    (tmp_path / "file").write_text("not a dir")
    e = run(env, "true")
    assert e["state"] == "done" and any("output log not written" in x for x in env.logs)


@pytest.mark.req("REQ-154")
def test_installation_change_sets_installed(env):
    e = run(env, "true")
    assert e["installed"] is False
    env.logs.clear()
    changing = iter([[("a", 1)], [("a", 2)]])
    app_pipeline_human.install_fingerprint = lambda: tuple(next(changing))
    e = run(env, "true")
    assert e["installed"] is True
    assert "pipeline sys: command:x changed orch's installation" in env.logs


@pytest.mark.req("REQ-154")
def test_unreadable_installation_counts_as_changed(env, monkeypatch):
    def broken():
        raise OSError("x")

    monkeypatch.setattr("beads_orch.app.pipeline.human.install_fingerprint", broken)
    e = run(env, "true")
    assert e["installed"] is True


@pytest.mark.req("REQ-297")
def test_req297_command_step_start_line(env, monkeypatch):
    from beads_orch.platform import progress

    lines: list[str] = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lines.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lines.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lines.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lines.append)
    monkeypatch.setattr(progress, "log", lines.append)
    waits = [3]

    def slow(ctx):
        if waits[0]:
            waits[0] -= 1
            return pipeline.Outcome("wait", "not yet")
        return human._command(ctx)

    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    hooks.step_kind("command:", builtin=True)(slow)
    s: dict = {"specs": {}}  # non-empty, so `run` keeps it
    assert run(env, "true", state=s)["state"] == "waiting"
    for _ in range(3):  # later ticks of the waiting step do not announce it again
        pipeline.tick(s, NOW, **NEVER)
    assert s["pipeline"]["sys"]["state"] == "done" and waits == [0]
    starts = [i for i, x in enumerate(lines) if x.startswith("pipeline sys: command:x started")]
    exited = next(
        i for i, x in enumerate(lines) if x.startswith("pipeline sys: command:x exited 0")
    )
    assert len(starts) == 1 and starts[0] < exited
