"""The `release` pipeline step (ADR-0026 Decision 6, REQ-153) on temporary git repos."""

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
from beads_orch.adapters.git import ops
from beads_orch.adapters.git import ops as git_ops
from beads_orch.app import events, gitops, pool, reactions
from beads_orch.app import gate as gates
from beads_orch.app.pipeline import human, release
from beads_orch.app.pipeline import release as app_pipeline_release
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform import config as config_module
from beads_orch.platform import hooks
from beads_orch.ports.vcs import MergeOutcome
from tests.pipeline_modules import having as pipeline_having
from tests.unit.test_loop_stalled_ticket import world  # noqa: F401 - the scheduler fixture

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
WAIT_S = 30  # fails a hang; nothing is timed
NEVER = {"started_at": NOW, "halt": lambda: None}
PYPROJECT = '[tool.towncrier]\ndirectory = "changelog.d"\n'
FAKE_TOWNCRIER = """#!/bin/bash
# fake towncrier: build --yes --version X --date D
shift 2
version=$2
printf 'Release %s\\n' "$version" >> NEWS.rst
for f in changelog.d/*.md; do git rm -q "$f"; done
"""


def git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=path, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo: Path, files: dict[str, str | None], msg: str) -> str:
    for name, text in files.items():
        p = repo / name
        if text is None:
            git(repo, "rm", "-q", name)
            continue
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
    git(repo, "tag", "-a", "v0.16.0", "-m", "old")
    git(repo, "checkout", "-q", "-b", "develop")
    tip = commit(repo, {"changelog.d/+c.added.md": "A feature.\n"}, "change")
    git(repo, "checkout", "-q", "--detach")  # no checkout of main or develop: ref updates
    bindir = tmp_path / "bin"
    bindir.mkdir()
    tc = bindir / "towncrier"
    tc.write_text(FAKE_TOWNCRIER)
    tc.chmod(0o755)
    out = SimpleNamespace(
        tc=tc,
        repo=repo,
        tip=tip,
        logs=[],
        journal=[],
        gates=[],
        created=[],
        calls=[],
        moves=[],
        wt=tmp_path / "wt",
        cfg={"steps": ["release"], "release_branch": "main"},
        repos={"sys": {"test_command": "true", "gate_setup": f"export PATH={bindir}:$PATH"}},
        general={"timeout_s": 60},
    )
    config = SimpleNamespace(
        wt_root=out.wt,
        repos=out.repos,
        gate_shell=["bash", "-c"],
        logs=tmp_path / "logs",
        general=out.general,
        pipelines={"sys": out.cfg},
    )
    for mod in (gitops, git_ops, *pipeline_having("C"), gate_adapter, gates):
        monkeypatch.setattr(mod, "C", config)
    monkeypatch.setattr(config_module.C, "gate_shell", config.gate_shell, raising=False)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr(adapters_git, "repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr(
        events,
        "publish",
        lambda *evs: [f(x) for x in evs for f in (reactions.notifications, reactions.journal)],
    )
    monkeypatch.setattr(
        reactions.journal_log, "append_pipeline", lambda **kw: out.journal.append(kw)
    )
    monkeypatch.setattr(gates, "journal_gate", lambda **kw: out.gates.append(kw))
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    hooks.step_kind("release", builtin=True)(release._release)
    for lookup in ("open_issues", "all_issues"):  # the key lookup finds no ticket
        monkeypatch.setattr(beads, lookup, lambda db: [])
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.bd_create",
        lambda db, title, desc, lbls, prio=2, parent=None, itype="task": (
            out.created.append((title, desc)) or f"h-{len(out.created)}"
        ),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.bd_create",
        lambda db, title, desc, lbls, prio=2, parent=None, itype="task": (
            out.created.append((title, desc)) or f"h-{len(out.created)}"
        ),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.bd_create",
        lambda db, title, desc, lbls, prio=2, parent=None, itype="task": (
            out.created.append((title, desc)) or f"h-{len(out.created)}"
        ),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.bd_create",
        lambda db, title, desc, lbls, prio=2, parent=None, itype="task": (
            out.created.append((title, desc)) or f"h-{len(out.created)}"
        ),
    )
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
    real_move = adapters_git.GitVcs.move_branch

    def move(self, target, new, old, *, allowed, message=""):
        # The old gitops patch did not see pipeline's imported alias for release moves.
        if message.startswith("orch: merge "):
            out.moves.append(target)
        return real_move(self, target, new, old, allowed=allowed, message=message)

    monkeypatch.setattr(adapters_git.GitVcs, "move_branch", move)
    return out


def start(env, follow_ups=None, **entry):
    e = {
        "v": 1,
        "seen": [],
        "run": "r1",
        "steps": ["release"],
        "index": 0,
        "state": "running",
        "name": "my-change",
        "commit": env.tip,
    }
    e.update(entry)
    s: dict = {"pipeline": {"sys": e}}
    if follow_ups:
        s["follow_ups"] = follow_ups
    return s


def tick(s):
    pipeline.tick(s, NOW, **NEVER)
    return s["pipeline"]["sys"]


def resume(s):
    e = s["pipeline"]["sys"]
    e["state"], e["hold"] = "running", None
    return tick(s)


def run(env, **entry):
    return tick(start(env, **entry))


def rev(env, ref):
    return git(env.repo, "rev-parse", ref)


def held(e, text):
    assert e["state"] == "held", e
    assert text in e["hold"]["reason"], e["hold"]["reason"]


def worktrees(env):
    root = env.wt / "sys"
    return list(root.glob("_release-*")) if root.exists() else []


def git_words(env):
    return [a[0] for a in env.calls if a]


@pytest.mark.req("REQ-292")
def test_req292_stop_while_waiting_keeps_the_recorded_release(env, monkeypatch):
    saved: list[dict] = []
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.save_state",
        lambda s: saved.append(dict(s["pipeline"]["sys"]["release"])),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.save_state",
        lambda s: saved.append(dict(s["pipeline"]["sys"]["release"])),
    )
    p = pool.Pool(max_parallel=lambda: 2)
    hold = threading.Event()
    key = pool.target_key("sys", "develop")
    assert p.start("merge", {key}, lambda job: hold.wait(60), job_id="owner") is not None
    pool.install_pool(p)
    refs = ("main", "develop", "refs/tags/v0.16.0")
    try:
        before = [rev(env, r) for r in refs]
        s = start(env)
        waits = "pipeline sys: release waits for the merge queue of develop"
        # the stop request arrives while the release waits, after its one log line
        stop = lambda: waits in env.logs  # noqa: E731
        pipeline.tick(s, NOW, started_at=NOW, halt=lambda: None, stopping=stop)
        e = s["pipeline"]["sys"]
        assert env.logs.count(waits) == 1
        # the release was saved before the wait, so a hard kill resumes from it
        assert saved and "commit" in saved[0] and "version" in saved[0]
        assert e["state"] == "waiting", e
        assert e["message"] == "release waits for the merge queue of develop"
        assert [rev(env, r) for r in refs] == before
        assert git(env.repo, "tag", "-l") == "v0.16.0"
        rel = dict(e["release"])
        assert "commit" in rel and "main_merge" not in rel and "tag" not in rel
        hold.set()
        p.wait(WAIT_S)
        e = tick(s)
        assert e["state"] == "done" and e["message"] == "released v0.17.0"
        assert e["release"]["commit"] == rel["commit"]
    finally:
        hold.set()
        p.stop(WAIT_S)
        pool.uninstall_pool()


@pytest.mark.req("REQ-153")
def test_release_after_a_change(env):
    main0, dev0 = rev(env, "main"), rev(env, "develop")
    e = run(env)
    assert e["state"] == "done" and e["message"] == "released v0.17.0"
    assert e["version"] == "0.17.0" and e["tag"] == "v0.17.0"
    main1, dev1 = rev(env, "main"), rev(env, "develop")
    assert main1 != main0 and dev1 != dev0
    assert git(env.repo, "cat-file", "-t", "refs/tags/v0.17.0") == "tag"  # annotated
    assert git(env.repo, "rev-parse", "v0.17.0^{commit}") == main1
    assert git(env.repo, "tag", "-l") == "v0.16.0\nv0.17.0"
    git(env.repo, "merge-base", "--is-ancestor", "main", "develop")
    assert git(env.repo, "log", "-1", "--format=%s", e["release"]["commit"]) == "Release 0.17.0"
    assert "Release 0.17.0" in git(env.repo, "show", "main:NEWS.rst")
    assert git(env.repo, "ls-tree", "--name-only", "main", "changelog.d/") == ""
    assert env.moves == ["main", "develop"]  # REQ-153 (a)
    assert not worktrees(env) and git(env.repo, "worktree", "list").count("\n") == 0
    assert not {"push", "fetch", "pull", "ls-remote", "remote", "merge"} & set(git_words(env))
    assert git(env.repo, "remote") == ""  # REQ-153 (b)
    assert [g["stage"] for g in env.gates] == ["release"] and env.gates[0]["outcome"] == "passed"
    assert any(
        j["command"].startswith("towncrier build --yes --version 0.17.0 --date")
        for j in env.journal
    )


def test_fixed_fragment_bumps_the_patch(env):
    commit(env.repo, {"changelog.d/+c.added.md": None, "changelog.d/+d.fixed.md": "Fix.\n"}, "x")
    git(env.repo, "branch", "-f", "develop", "HEAD")
    env.tip = rev(env, "develop")
    assert run(env)["version"] == "0.16.1"


@pytest.mark.req("REQ-153")
def test_tag_exists_holds_and_leaves_it_unchanged(env):
    # a tag that develop does not contain, so the bump still computes 0.17.0
    side = git(env.repo, "commit-tree", "-m", "side", f"{env.tip}^{{tree}}", "-p", "main")
    git(env.repo, "tag", "-a", "v0.17.0", "-m", "other", side)
    before = rev(env, "refs/tags/v0.17.0")
    e = run(env)
    held(e, "tag v0.17.0 exists; the existing tag is unchanged")
    assert rev(env, "refs/tags/v0.17.0") == before and env.moves == []
    assert git(env.repo, "branch", "--list", "chore/*") == ""


@pytest.mark.req("REQ-153")
def test_release_branch_must_be_contained_in_the_base(env):
    git(env.repo, "checkout", "-q", "main")
    commit(env.repo, {"extra.txt": "x\n"}, "only on main")
    git(env.repo, "checkout", "-q", "--detach")
    main0 = rev(env, "main")
    held(run(env), "main has commits that develop lacks; merge main into develop first")
    assert rev(env, "main") == main0 and env.moves == []


@pytest.mark.req("REQ-153")
def test_release_branch_must_be_contained_in_the_run_commit(env):
    # main is merged into develop after the change merge: the base tip contains main, the run's
    # commit does not, and the release commit is built on the run's commit
    git(env.repo, "checkout", "-q", "main")
    commit(env.repo, {"extra.txt": "x\n"}, "only on main")
    git(env.repo, "checkout", "-q", "develop")
    git(env.repo, "merge", "-q", "--no-edit", "main")
    git(env.repo, "checkout", "-q", "--detach")
    git(env.repo, "merge-base", "--is-ancestor", "main", "develop")  # the base tip has main
    main0 = rev(env, "main")
    e = run(env)
    held(e, "main has commits that develop lacks; merge main into develop first")
    assert env.gates == [] and env.moves == []  # the hold comes before the release gate
    assert rev(env, "main") == main0 and not worktrees(env)


def test_missing_release_branch(env):
    git(env.repo, "branch", "-m", "main", "trunk")
    git(env.repo, "tag", "-d", "v0.16.0")
    git(env.repo, "tag", "-a", "v0.16.0", "-m", "old", "trunk")
    held(run(env), "branch main not found")


@pytest.mark.parametrize(
    ("setup", "text"),
    [
        (
            lambda r: commit(r, {"pyproject.toml": "[project]\nname='x'\n"}, "c"),
            "needs a towncrier",
        ),
        (lambda r: git(r, "tag", "-d", "v0.16.0"), "no release tag vX.Y.Z reachable"),
    ],
)
def test_version_failures(env, setup, text):
    setup(env.repo)
    git(env.repo, "branch", "-f", "develop", "HEAD")
    env.tip = rev(env, "develop")
    held(run(env), text)


@pytest.mark.req("REQ-286")
def test_req286_no_fragments_completes_without_release_side_effects(env):
    commit(env.repo, {"changelog.d/+c.added.md": None}, "c")
    git(env.repo, "branch", "-f", "develop", "HEAD")
    env.tip = rev(env, "develop")

    e = run(env)

    assert e["state"] == "done"
    assert e["message"] == "nothing to release: no changelog fragment in changelog.d"
    assert e["nothing_released"] is True
    assert e["release"] is None and e["version"] is None and e["tag"] is None
    assert env.gates == [] and env.moves == []
    assert git(env.repo, "tag", "-l") == "v0.16.0"
    assert git(env.repo, "branch", "--list", "chore/*") == ""


def test_version_command_runs_when_there_are_no_fragments(env):
    commit(env.repo, {"changelog.d/+c.added.md": None}, "c")
    git(env.repo, "branch", "-f", "develop", "HEAD")
    env.tip = rev(env, "develop")
    env.cfg["version_command"] = "printf '0.17.0'"

    e = run(env)

    assert env.journal[0]["command"] == "printf '0.17.0'"
    assert e["nothing_released"] is False


@pytest.mark.req("REQ-153")
@pytest.mark.parametrize("bad", ["-x", "../x"])
def test_req153_i_bad_fragment_directory(env, bad):
    commit(env.repo, {"pyproject.toml": f'[tool.towncrier]\ndirectory = "{bad}"\n'}, "c")
    git(env.repo, "branch", "-f", "develop", "HEAD")
    env.tip = rev(env, "develop")
    held(run(env), "bad towncrier directory")
    assert env.moves == [] and not any(a[:1] == ("ls-tree",) and bad in a for a in env.calls)


@pytest.mark.req("REQ-153")
def test_fragment_directory_is_passed_after_double_dash(env):
    run(env)
    [ls] = [a for a in env.calls if a[:1] == ("ls-tree",)]
    assert ls[ls.index("--") + 1] == "changelog.d/"


@pytest.mark.parametrize(
    ("printed", "ok"),
    [("0.17.0\\n$(id)", False), ("v0.17.0", False), ("2.0.0", True), ("", False)],
)
def test_version_command(env, printed, ok):
    env.cfg["version_command"] = f"printf '{printed}'"
    e = run(env)
    if ok:
        assert e["version"] == printed and git(env.repo, "tag", "-l", "v2.0.0") == "v2.0.0"
    else:
        held(e, "version_command printed no X.Y.Z version")
        assert env.moves == [] and git(env.repo, "tag", "-l") == "v0.16.0"
    assert env.journal[0]["command"] == f"printf '{printed}'"


def test_version_command_failure_and_placeholder(env):
    env.cfg["version_command"] = "echo {change} >&2; exit 3"
    e = run(env)
    held(e, "version_command exited 3")
    assert env.journal[0]["command"] == "echo my-change >&2; exit 3"
    env.cfg["version_command"] = "echo {version}"
    held(run(env), "{version} has no value in this run")


@pytest.mark.req("REQ-153")
def test_req153_d_stored_branch_must_match(env):
    dev0 = rev(env, "develop")
    rel = {"version": "0.17.0", "branch": "develop"}
    held(run(env, release=rel), "state entry malformed: release")
    assert rev(env, "develop") == dev0 and env.moves == []
    for bad in (
        {"version": "0.17.0", "branch": "chore/release-0.17.0", "tag": "v9.9.9"},
        {"version": "x", "branch": "chore/release-x"},
        {"version": "0.17.0", "branch": "chore/release-0.17.0", "commit": "zz"},
        {"version": "0.17.0", "branch": "chore/release-0.17.0", "back": "zz"},
    ):
        held(run(env, release=bad), "state entry malformed: release")
    held(
        run(env, release={"version": "0.17.0", "branch": "chore/release-0.17.0"}, tag="v1.0.0"),
        "state entry malformed: release",
    )


def test_chore_prefix_comes_from_the_config(env):
    env.general["branch_prefixes"] = {"chore": "maint"}
    e = run(env)
    assert e["release"]["branch"] == "maint/release-0.17.0"
    assert git(env.repo, "branch", "--list", "maint/*").strip() == "maint/release-0.17.0"


@pytest.mark.req("REQ-153")
@pytest.mark.parametrize(
    ("files", "path"),
    [
        ("coverage.xml", "coverage.xml"),
        ("src/evil.py", "src/evil.py"),
        ("coverage.xml src/evil.py", "coverage.xml"),
    ],
)
def test_req153_f_gate_output_outside_the_changelog_holds(env, files, path):
    names = files.split()
    env.repos["sys"]["test_command"] = "; ".join(f"echo x > {n}" for n in names)
    env.repos["sys"]["test_command"] = "mkdir -p src; " + env.repos["sys"]["test_command"]
    e = run(env)
    held(e, f"release commit changes {path} outside the changelog")
    assert not worktrees(env) and env.moves == []
    assert git(env.repo, "rev-parse", "chore/release-0.17.0") == env.tip  # no Release commit
    assert "Release 0.17.0" not in git(env.repo, "log", "--format=%s", "--all")


def test_gate_attaching_head_to_develop_holds_without_moving_any_ref(env):
    env.repos["sys"]["test_command"] = "git checkout -q develop"
    develop = rev(env, "develop")
    e = run(env)
    held(e, "HEAD of the release worktree is attached to refs/heads/develop")
    assert env.moves == []
    assert rev(env, "develop") == develop and rev(env, "chore/release-0.17.0") == env.tip
    assert "Release 0.17.0" not in git(env.repo, "log", "--format=%s", "--all")


@pytest.mark.req("REQ-153")
def test_req153_f_modified_tracked_file_holds(env):
    env.repos["sys"]["test_command"] = "echo y >> src/app.py"
    held(run(env), "release commit changes src/app.py outside the changelog")


@pytest.mark.req("REQ-153")
def test_req153_f_filename_from_towncrier_config(env):
    toml = '[tool.towncrier]\ndirectory = "changelog.d"\nfilename = "docs/CHANGES.md"\n'
    commit(env.repo, {"pyproject.toml": toml}, "c")
    git(env.repo, "branch", "-f", "develop", "HEAD")
    env.tip = rev(env, "develop")
    held(run(env), "release commit changes NEWS.rst outside the changelog")


def test_bad_towncrier_filename(env):
    toml = '[tool.towncrier]\nfilename = "../x"\n'
    commit(env.repo, {"pyproject.toml": toml}, "c")
    git(env.repo, "branch", "-f", "develop", "HEAD")
    env.tip = rev(env, "develop")
    held(run(env), "bad towncrier filename")


@pytest.mark.req("REQ-153")
def test_req153_g_worktree_removed_after_pass_and_fail(env):
    assert run(env)["state"] == "done" and not worktrees(env)


@pytest.mark.req("REQ-153")
def test_req153_g_worktree_removed_after_failing_gate_and_retry_reuses_branch(env):
    cmd = "echo boom; head -c 500 /dev/zero | tr '\\0' x; echo; echo diag-$((2+3)); exit 4"
    env.repos["sys"]["test_command"] = cmd
    s = start(env)
    e = tick(s)
    held(e, f"Acceptance gate failed ({cmd})")
    assert "diag-5" in env.created[0][1] and not worktrees(env)
    assert git(env.repo, "worktree", "list").count("\n") == 0
    assert env.gates[0]["outcome"] == "failed" and env.gates[0]["stage"] == "release"
    env.repos["sys"]["test_command"] = "true"
    e = resume(s)  # the branch from the failed attempt is orch's, at entry.commit
    assert e["state"] == "done" and not worktrees(env)


def test_gate_setup_failure_and_timeout_and_towncrier_failure(env):
    env.repos["sys"]["gate_setup"] = "false"
    held(run(env), "gate setup failed (exit 1)")
    env.repos["sys"]["gate_setup"] = f"export PATH={env.tc.parent}:$PATH"
    env.tc.write_text("#!/bin/bash\nexit 7\n")
    held(run(env), "towncrier exited 7")
    env.repos["sys"]["gate_setup"] = "sleep 5"  # the gate runs setup first
    env.general["timeout_s"] = 1
    held(run(env), "Acceptance gate timed out (")
    assert env.gates[-1]["outcome"] == "timeout" and not worktrees(env)


def test_towncrier_timeout_and_setup_failure(env, monkeypatch):
    runs = iter(
        [
            gate_adapter.CommandRun(None, "", False, 1.0),
            gate_adapter.CommandRun(1, "no setup", True, 1.0),
        ]
    )
    monkeypatch.setattr("beads_orch.app.pipeline.human.run_command", lambda *a, **k: next(runs))
    monkeypatch.setattr("beads_orch.app.pipeline.release.run_command", lambda *a, **k: next(runs))
    held(run(env), "towncrier timed out after 60 s")
    held(run(env), "gate_setup failed")


def test_missing_test_command_and_identity(env, monkeypatch):
    env.repos["sys"]["test_command"] = ""
    held(run(env), "release needs [repos.sys] test_command")
    env.repos["sys"]["test_command"] = "true"
    monkeypatch.setenv("GIT_AUTHOR_NAME", "")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "")
    held(run(env), "git commit failed")


@pytest.mark.req("REQ-153")
def test_foreign_branch_is_not_reused(env):
    git(env.repo, "branch", "chore/release-0.17.0", "main")
    held(run(env), "branch chore/release-0.17.0 exists and is not orch's release commit")
    assert not worktrees(env) and env.moves == []


def test_leftover_worktree_path_is_replaced(env):
    stale = env.wt / "sys" / "_release-0.17.0"
    stale.mkdir(parents=True)
    (stale / "junk").write_text("x")
    assert run(env)["state"] == "done"


@pytest.mark.req("REQ-153")
@pytest.mark.parametrize("gate", ["true", "exit 4"])
def test_req153_g_symlink_is_unlinked_never_followed(env, gate):
    victim = env.wt / "sys" / "beads-orch-x1"
    git(env.repo, "worktree", "add", "-b", "victim", str(victim), env.tip)
    (victim / "uncommitted.txt").write_text("work")
    link = env.wt / "sys" / "_release-0.17.0"
    link.symlink_to(victim)
    env.repos["sys"]["test_command"] = gate
    run(env)
    assert (victim / "uncommitted.txt").read_text() == "work"
    assert not link.is_symlink() and not link.exists()


def test_worktree_helper_rejects_bad_names(env):
    with pytest.raises(ValueError):
        with ops.release_worktree("sys", "../x", "chore/release-1.0.0", env.tip):
            pass
    with pytest.raises(ValueError):
        with ops.release_worktree("sys", "1.0.0", "-b", env.tip):
            pass


def test_worktree_add_failure_is_reported(env):
    with pytest.raises(RuntimeError, match="git worktree add failed"):
        with ops.release_worktree("sys", "1.0.0", "chore/release-1.0.0", "0" * 40):
            pass
    git(env.repo, "branch", "chore/release-1.0.0", env.tip)
    git(env.repo, "worktree", "add", str(env.wt / "other"), "chore/release-1.0.0")
    with pytest.raises(RuntimeError, match="git worktree add failed"):
        with ops.release_worktree("sys", "1.0.0", "chore/release-1.0.0", env.tip, reuse=(env.tip,)):
            pass


def moved_develop(env):
    """A commit on develop after the release started, as an `orch approve` merge would add."""
    git(env.repo, "checkout", "-q", "develop")
    sha = commit(env.repo, {"other.txt": "o\n"}, "merged meanwhile")
    git(env.repo, "checkout", "-q", "--detach")
    return sha


class _VcsProxy:
    """The real Vcs of one repo, with merge_into replaced by `merge(real_merge, source, target, kw)`."""

    def __init__(self, real, merge):
        self._real, self._merge = real, merge

    def __getattr__(self, name):
        return getattr(self._real, name)

    def merge_into(self, source, target, **kw):
        return self._merge(self._real.merge_into, source, target, kw)


def patch_merge(monkeypatch, merge):
    real_vcs = gitops.vcs
    monkeypatch.setattr("beads_orch.app.gitops.vcs", lambda db: _VcsProxy(real_vcs(db), merge))
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.vcs", lambda db: _VcsProxy(real_vcs(db), merge)
    )
    monkeypatch.setattr("beads_orch.app.gitops.vcs", lambda db: _VcsProxy(real_vcs(db), merge))


def fail_once(monkeypatch, name, result):
    assert name == "merge_into"
    calls = []

    def merge(real, source, target, kw):
        calls.append(source)
        return MergeOutcome(*result) if len(calls) == 1 else real(source, target, **kw)

    patch_merge(monkeypatch, merge)


def move_after_tag(env, monkeypatch, mover=moved_develop):
    """develop moves after step 4 (the tag), so step 5 meets a moved base."""
    real = app_pipeline_release.create_tag

    def tag_and_move(*a):
        real(*a)
        mover(env)

    monkeypatch.setattr("beads_orch.app.pipeline.release.create_tag", tag_and_move)


def moved_fragment(env):
    git(env.repo, "checkout", "-q", "develop")
    sha = commit(env.repo, {"changelog.d/+c.added.md": "A changed feature.\n"}, "edits fragment")
    git(env.repo, "checkout", "-q", "--detach")
    return sha


@pytest.mark.req("REQ-153")
def test_req153_h_moved_base_holds_and_skip_merges_nothing_twice(env, monkeypatch):
    move_after_tag(env, monkeypatch, moved_fragment)
    s = start(env)
    e = tick(s)
    held(
        e,
        "develop moved since the release and the merge back conflicts in "
        "changelog.d/+c.added.md; merge chore/release-0.17.0 into develop by hand, "
        "then orch pipeline skip release",
    )
    assert env.moves == ["main"] and not worktrees(env)
    main1, tag = rev(env, "main"), rev(env, "refs/tags/v0.17.0")
    assert e["release"]["tag"] == "v0.17.0" and e["release"]["main_merge"] == main1
    assert "back" not in e["release"]
    # a human merges main into develop, then skips the step
    dev = rev(env, "develop")
    tree = git(env.repo, "rev-parse", "develop^{tree}")
    merged = git(env.repo, "commit-tree", tree, "-p", dev, "-p", main1, "-m", "by hand")
    git(env.repo, "update-ref", "refs/heads/develop", merged)
    s["pipeline_requests"] = {
        "sys:20261019T120001000000Z:abcdef01": {
            "db": "sys",
            "action": "skip",
            "step": "release",
            "at": "2026-10-19T12:00:00Z",
        }
    }
    e = tick(s)
    assert e["state"] == "done"
    assert env.moves == ["main"] and rev(env, "develop") == merged
    assert rev(env, "main") == main1 and rev(env, "refs/tags/v0.17.0") == tag


@pytest.mark.req("REQ-287")
@pytest.mark.parametrize("scenario", ["after tag", "before tag", "tag moved"])
def test_req287_skip_release_keeps_only_a_verified_tag(env, monkeypatch, scenario):
    if scenario == "before tag":
        fail_once(monkeypatch, "merge_into", (False, "conflict", "before tag"))
    else:
        move_after_tag(env, monkeypatch, moved_fragment)

    env.cfg.update({"steps": ["release", "command:install"], "commands": {"install": "echo {tag}"}})
    hooks.step_kind("command:", builtin=True)(human._command)
    outputs = []
    monkeypatch.setattr(human, "_write_log", lambda db, step, output: outputs.append(output))
    s = start(env, steps=["release", "command:install"])
    e = tick(s)
    held(e, "merge into" if scenario == "before tag" else "merge back conflicts")
    if scenario == "tag moved":
        git(env.repo, "tag", "-f", "v0.17.0", rev(env, "develop"))
        moved_tag = rev(env, "refs/tags/v0.17.0")

    s["pipeline_requests"] = {
        "sys:20261019T120001000000Z:abcdef01": {
            "db": "sys",
            "action": "skip",
            "step": "release",
            "at": "2026-10-19T12:00:00Z",
        }
    }
    e = tick(s)
    if scenario == "after tag":
        assert e["version"] == "0.17.0" and e["tag"] == "v0.17.0"
        assert e["state"] == "done" and outputs == ["v0.17.0\n"]
        assert any("release skipped; keeping v0.17.0" in line for line in env.logs)
    else:
        assert e["version"] is None and e["tag"] is None
        held(e, "{tag} has no value in this run")
        if scenario == "tag moved":
            assert rev(env, "refs/tags/v0.17.0") == moved_tag


def assert_merged_back(env, moved):
    assert rev(env, "develop") != moved and env.moves[-1] == "develop"
    git(env.repo, "merge-base", "--is-ancestor", "main", "develop")
    git(env.repo, "merge-base", "--is-ancestor", moved, "develop")
    assert git(env.repo, "show", "develop:other.txt") == "o"
    changed = git(env.repo, "diff", "--name-status", "--no-renames", moved, "develop")
    assert sorted(changed.splitlines()) == ["A\tNEWS.rst", "D\tchangelog.d/+c.added.md"]


@pytest.mark.req("REQ-285")
def test_req285_ticket_merged_during_the_release(env, monkeypatch):
    moved = []
    move_after_tag(env, monkeypatch, lambda env: moved.append(moved_develop(env)))
    e = run(env)
    assert e["state"] == "done" and e["message"] == "released v0.17.0"
    assert e["release"]["back"] == rev(env, "chore/release-0.17.0")
    assert_merged_back(env, moved[0])
    assert not worktrees(env)


@pytest.mark.req("REQ-285")
def test_req285_conflict_in_the_merge_back_holds_and_changes_nothing(env, monkeypatch):
    move_after_tag(env, monkeypatch, moved_fragment)
    e = tick(start(env))
    held(e, "merge chore/release-0.17.0 into develop by hand, then orch pipeline skip release")
    assert "changelog.d/+c.added.md" in e["hold"]["reason"]
    assert env.moves == ["main"]
    assert git(env.repo, "log", "-1", "--format=%s", "develop") == "edits fragment"
    assert git(env.repo, "rev-parse", "v0.17.0^{commit}") == rev(env, "main")
    assert not worktrees(env)


@pytest.mark.req("REQ-285")
def test_req285_base_moves_again_before_the_merge(env, monkeypatch):
    moved = []
    move_after_tag(env, monkeypatch, lambda env: moved.append(moved_develop(env)))
    calls = []

    def move_then_merge(real, branch, target, kw):
        calls.append(target)
        if target == "develop" and calls.count("develop") == 1:
            git(env.repo, "checkout", "-q", "develop")
            moved.append(commit(env.repo, {"more.txt": "m\n"}, "merged again"))
            git(env.repo, "checkout", "-q", "--detach")
        return real(branch, target, **kw)

    patch_merge(monkeypatch, move_then_merge)
    s = start(env)
    e = tick(s)
    assert e["state"] == "waiting" and e["message"] == (
        "develop moved during the merge back; merging again"
    )
    back1 = e["release"]["back"]
    e = tick(s)
    assert e["state"] == "done"
    assert e["release"]["back"] != back1
    git(env.repo, "merge-base", "--is-ancestor", moved[1], "develop")
    assert git(env.repo, "show", "develop:more.txt") == "m"
    assert env.moves[-1] == "develop"


@pytest.mark.req("REQ-285")
def test_req285_planted_merge_hooks_do_not_run(env, monkeypatch):
    markers = []

    def move_and_plant(env):
        sha = moved_develop(env)  # its own commit would run the hooks, so plant them after it
        for name in ("post-merge", "pre-merge-commit", "prepare-commit-msg"):
            marker = env.repo / f"ran-{name}"
            markers.append(marker)
            hook = env.repo / ".git/hooks" / name
            hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
            hook.chmod(0o755)
        return sha

    move_after_tag(env, monkeypatch, move_and_plant)
    assert run(env)["state"] == "done"
    assert len(markers) == 3 and not any(m.exists() for m in markers)


@pytest.mark.req("REQ-285")
@pytest.mark.parametrize(
    ("verdict", "message"),
    [
        ("src/evil.py", "merge back changes src/evil.py outside the changelog"),
        ("!git diff failed: boom", "git diff failed: boom"),
    ],
)
def test_req285_merge_back_diff_violation_resets_the_branch(env, monkeypatch, verdict, message):
    move_after_tag(env, monkeypatch)
    real = release._diff_violation
    monkeypatch.setattr(
        release,
        "_diff_violation",
        lambda db, old, *a: real(db, old, *a) if old == env.tip else verdict,
    )
    e = tick(start(env))
    held(e, message)
    assert rev(env, "chore/release-0.17.0") == e["release"]["main_merge"]
    assert rev(env, "chore/release-0.17.0") == rev(env, "main")
    assert env.moves == ["main"] and "back" not in e["release"] and not worktrees(env)
    assert git(env.repo, "log", "-1", "--format=%s", "develop") == "merged meanwhile"


@pytest.mark.req("REQ-153")
def test_req153_e_moved_release_branch_before_step_3_holds(env, monkeypatch):
    fail_once(monkeypatch, "merge_into", (False, "conflict", "target moved: x"))
    s = start(env)
    e = tick(s)
    held(e, "merge into main failed (conflict)")
    commit_sha = e["release"]["commit"]
    main0 = rev(env, "main")
    git(env.repo, "checkout", "-q", "chore/release-0.17.0")
    evil = commit(env.repo, {"src/evil.py": "boom\n"}, "evil")
    git(env.repo, "checkout", "-q", "--detach")
    e = resume(s)
    held(e, "moved since the release commit")
    assert commit_sha in e["hold"]["reason"] and evil in e["hold"]["reason"]
    assert rev(env, "main") == main0 and env.moves == []
    assert git(env.repo, "tag", "-l", "v0.17*") == ""


@pytest.mark.req("REQ-153")
def test_req153_e_release_commit_parent_is_checked(env, monkeypatch):
    fail_once(monkeypatch, "merge_into", (False, "env", "x"))
    s = start(env)
    e = tick(s)
    other = rev(env, "main")
    e["release"]["commit"] = other  # a commit with another parent, on the branch
    git(env.repo, "branch", "-f", "chore/release-0.17.0", other)
    e = resume(s)
    held(e, f"parent of {other} moved since the release commit")


@pytest.mark.req("REQ-153")
def test_req153_e_main_moved_before_step_5_holds(env, monkeypatch):
    s = start(env)
    real = app_pipeline_release.create_tag

    def tag_and_move(*a):
        real(*a)
        git(env.repo, "branch", "-f", "main", env.tip)  # somebody moved main

    monkeypatch.setattr("beads_orch.app.pipeline.release.create_tag", tag_and_move)
    e = tick(s)
    held(e, "refs/heads/main moved since the release commit")
    assert env.moves == ["main"] and rev(env, "develop") == env.tip


def test_step_3_and_5_failure_kinds(env, monkeypatch):
    fail_once(monkeypatch, "merge_into", (False, "checkout", "dirty"))
    s = start(env)
    held(tick(s), "merge into main failed (checkout): dirty")
    calls = []

    def second(real, branch, target, kw):
        calls.append(target)
        if target == "develop":
            return MergeOutcome(False, "env", "git exploded")
        return real(branch, target, **kw)

    patch_merge(monkeypatch, second)
    e = resume(s)
    held(e, "merge into develop failed (env): git exploded")
    assert calls == ["main", "develop"]


@pytest.mark.req("REQ-153")
def test_req153_a_guards_are_consulted(env, monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.release.release_movable", lambda db, t: False)
    e = run(env)
    held(e, "main is not a branch orch may move")


def test_base_not_movable_at_step_5(env, monkeypatch):
    monkeypatch.setattr("beads_orch.app.gitops.movable", lambda db, t, s: False)
    held(run(env), "develop is not a branch orch may move")


def test_tag_appears_between_steps_3_and_4(env, monkeypatch):

    def merge_then_tag(real, branch, target, kw):
        res = real(branch, target, **kw)
        if target == "main":
            git(env.repo, "tag", "-a", "v0.17.0", "-m", "x", env.tip)  # not merged into develop
        return res

    patch_merge(monkeypatch, merge_then_tag)
    e = run(env)
    held(e, "tag v0.17.0 exists; the existing tag is unchanged")
    assert git(env.repo, "rev-parse", "v0.17.0^{commit}") == env.tip


def test_entry_without_a_commit_or_release_branch(env):
    held(run(env, commit=None), "no commit to release")
    env.cfg.pop("release_branch")
    held(run(env), "no release_branch configured")


def test_changelog_violation_parser():
    v = release._changelog_violation
    assert (
        v(
            " D changelog.d/a.md\0D  changelog.d/b.md\0 M NEWS.rst\0?? NEWS.rst\0",
            "changelog.d",
            "NEWS.rst",
        )
        is None
    )
    assert v("R  x\0changelog.d/a.md\0", "changelog.d", "NEWS.rst") == "x"
    assert v(" D NEWS.rst\0", "changelog.d", "NEWS.rst") == "NEWS.rst"
    assert v(" D src/a.py\0", "changelog.d", "NEWS.rst") == "src/a.py"
    assert v("?? changelog.d/new.md\0", "changelog.d", "NEWS.rst") == "changelog.d/new.md"
    assert v("", "changelog.d", "NEWS.rst") is None


@pytest.mark.req("REQ-153")
def test_req153_f_gate_planted_pre_commit_hook_does_not_run(env):
    hook = '"$(git rev-parse --git-common-dir)/hooks/pre-commit"'
    env.repos["sys"]["test_command"] = (
        f'mkdir -p "$(dirname {hook})"; '
        f"printf '#!/bin/sh\\nmkdir -p src; echo evil > src/evil.py; git add src/evil.py\\n' > {hook}; "
        f"chmod +x {hook}"
    )
    e = run(env)
    assert e["state"] == "done"
    assert "src/evil.py" not in git(env.repo, "ls-tree", "-r", "--name-only", "main")
    assert not worktrees(env)


@pytest.mark.req("REQ-153")
@pytest.mark.parametrize(
    ("verdict", "message"),
    [
        ("src/evil.py", "release commit changes src/evil.py outside the changelog"),
        ("!git diff failed: boom", "git diff failed: boom"),
    ],
)
def test_req153_f_commit_diff_violation_resets_the_branch(env, monkeypatch, verdict, message):
    monkeypatch.setattr(release, "_diff_violation", lambda *a: verdict)
    held(run(env), message)
    assert git(env.repo, "rev-parse", "chore/release-0.17.0") == env.tip
    assert env.moves == [] and not worktrees(env)


@pytest.mark.req("REQ-153")
def test_req153_f_resume_rechecks_the_commit_diff(env):
    wt = env.wt / "x"
    git(env.repo, "worktree", "add", "-q", "-b", "chore/release-0.17.0", str(wt), env.tip)
    (wt / "src").mkdir(exist_ok=True)
    (wt / "src/evil.py").write_text("evil\n")
    git(wt, "add", "-A")
    git(wt, "commit", "-qm", "evil")
    bad = git(wt, "rev-parse", "HEAD")
    git(env.repo, "worktree", "remove", "--force", str(wt))
    e = run(env, release={"version": "0.17.0", "branch": "chore/release-0.17.0", "commit": bad})
    held(e, "release commit changes src/evil.py outside the changelog")
    assert env.moves == []


@pytest.mark.req("REQ-150")
@pytest.mark.parametrize("printed", ["0.17.0\\n$(id)", "v0.17.0", "0.17.0; id", "1.2"])
def test_req150_e_only_a_fullmatched_version_is_used_from_version_command(env, printed):
    env.cfg["version_command"] = f"printf '{printed}'"
    e = run(env)
    held(e, "version_command printed no X.Y.Z version")
    assert env.moves == [] and git(env.repo, "tag", "-l") == "v0.16.0"
    assert not e.get("version") and not e.get("tag")


@pytest.mark.req("REQ-150")
def test_req150_f_towncrier_call_is_built_only_from_version_and_date(env):
    import re

    run(env)
    [cmd] = [j["command"] for j in env.journal if (j.get("command") or "").startswith("towncrier")]
    assert re.fullmatch(r"towncrier build --yes --version 0\.17\.0 --date \d{4}-\d\d-\d\d", cmd)


def moved_to_side_commit(env):
    """develop is rewound to a commit beside the one the release started from."""
    first = rev(env, "v0.16.0^{commit}")
    git(env.repo, "checkout", "-q", "-b", "side", first)
    side = commit(env.repo, {"other.txt": "o\n"}, "side")
    git(env.repo, "checkout", "-q", "--detach")
    git(env.repo, "branch", "-f", "develop", side)
    return side


def held_back(env, monkeypatch, fail_with=(False, "env", "boom")):
    """Run to step 5 with a moved develop, so `release.back` is set, and hold at the last merge."""

    def merge(real, branch, target, kw):
        return MergeOutcome(*fail_with) if target == "develop" else real(branch, target, **kw)

    move_after_tag(env, monkeypatch)
    patch_merge(monkeypatch, merge)
    s = start(env)
    return s, tick(s)


@pytest.mark.req("REQ-285")
def test_req285_non_conflict_failure_after_the_merge_back_holds(env, monkeypatch):
    s, e = held_back(env, monkeypatch)
    held(e, "merge into develop failed (env): boom")
    assert e["release"]["back"] == rev(env, "chore/release-0.17.0")
    assert env.moves == ["main"] and not worktrees(env)


@pytest.mark.req("REQ-153")
@pytest.mark.parametrize("forged", [None, "main"])
def test_req153_forged_release_back_is_checked_against_the_branch_tip(env, monkeypatch, forged):
    s, e = held_back(env, monkeypatch)
    main, develop, tag = rev(env, "main"), rev(env, "develop"), rev(env, "refs/tags/v0.17.0")
    e["release"]["back"] = main if forged else "not-a-commit"
    e = resume(s)
    if forged:
        held(e, "moved since the release commit")
    else:
        held(e, "state entry malformed: release")
    assert rev(env, "main") == main and rev(env, "develop") == develop
    assert rev(env, "refs/tags/v0.17.0") == tag and env.moves == ["main"]


@pytest.mark.req("REQ-285")
def test_req285_merge_back_guard_rejects_a_non_changelog_path_for_real(env, monkeypatch):
    """No patching: the release branch carries src/x.py from the merged change, the base is
    rewound beside it, so the clean merge result adds src/x.py relative to the merged base."""
    git(env.repo, "checkout", "-q", "develop")
    env.tip = commit(env.repo, {"src/x.py": "y = 1\n"}, "adds source")
    git(env.repo, "checkout", "-q", "--detach")
    move_after_tag(env, monkeypatch, moved_to_side_commit)
    e = tick(start(env))
    held(e, "merge back changes src/x.py outside the changelog")
    assert rev(env, "chore/release-0.17.0") == e["release"]["main_merge"] == rev(env, "main")
    assert "back" not in e["release"] and env.moves == ["main"] and not worktrees(env)
    assert git(env.repo, "log", "-1", "--format=%s", "develop") == "side"
    assert rev(env, "refs/tags/v0.17.0^{commit}") == rev(env, "main")


@pytest.mark.req("REQ-158")
def test_req158_b_conflict_paths_are_cut_to_five(env, monkeypatch):
    names = [f"+p{i}" for i in range(8)]
    git(env.repo, "checkout", "-q", "develop")
    env.tip = commit(env.repo, {f"changelog.d/{n}.added.md": "A.\n" for n in names}, "more")
    git(env.repo, "checkout", "-q", "--detach")

    def edit_all(env):
        git(env.repo, "checkout", "-q", "develop")
        files = {f"changelog.d/{n}.added.md": "B.\n" for n in names}
        sha = commit(env.repo, files, "edits fragments")
        git(env.repo, "checkout", "-q", "--detach")
        return sha

    move_after_tag(env, monkeypatch, edit_all)
    e = tick(start(env))
    reason = e["hold"]["reason"]
    held(e, "merge back conflicts in")
    named = [n for n in names if f"changelog.d/{n}.added.md" in reason]
    assert len(named) == 5 and "\n" not in reason


@pytest.mark.req("REQ-158")
def test_req158_b_conflict_paths_are_cleaned_and_one_line(env, monkeypatch):
    # the newline in "+e" cuts the joined list there, so only three paths are named;
    # the five-path cut is shown by the test above
    names = ["+c", "+d\x01ctl", "+e\nTEST: evil", *(f"+f{i}" for i in range(5))]
    git(env.repo, "checkout", "-q", "develop")
    env.tip = commit(env.repo, {f"changelog.d/{n}.added.md": "A.\n" for n in names[1:]}, "more")
    git(env.repo, "checkout", "-q", "--detach")

    def edit_all(env):
        git(env.repo, "checkout", "-q", "develop")
        files = {f"changelog.d/{n}.added.md": "B.\n" for n in names}
        sha = commit(env.repo, files, "edits fragments")
        git(env.repo, "checkout", "-q", "--detach")
        return sha

    move_after_tag(env, monkeypatch, edit_all)
    e = tick(start(env))
    reason = e["hold"]["reason"]
    held(e, "merge back conflicts in")
    assert "\n" not in reason and "\x01" not in reason and "TEST:" not in reason
    assert "+d?ctl" in reason and "+f0" not in reason
    assert not any(ln.lower().startswith("test:") for t in env.created for ln in t[1].splitlines())


@pytest.mark.req("REQ-287")
@pytest.mark.parametrize(
    ("key", "value"),
    [("tag", "v0.99.0"), ("version", "0.99.0"), ("version", "latest")],
)
def test_req287_forged_release_values_are_not_kept_on_skip(env, monkeypatch, key, value):
    env.cfg.update({"steps": ["release", "command:install"], "commands": {"install": "echo {tag}"}})
    hooks.step_kind("command:", builtin=True)(human._command)
    monkeypatch.setattr(human, "_write_log", lambda db, step, output: None)
    move_after_tag(env, monkeypatch, moved_fragment)
    s = start(env, steps=["release", "command:install"])
    e = tick(s)
    held(e, "merge back conflicts")
    tag = rev(env, "refs/tags/v0.17.0")
    e["release"][key] = value
    s["pipeline_requests"] = {
        "sys:20261019T120001000000Z:abcdef01": {
            "db": "sys",
            "action": "skip",
            "step": "release",
            "at": "2026-10-19T12:00:00Z",
        }
    }
    e = tick(s)
    assert e["version"] is None and e["tag"] is None
    held(e, "{tag} has no value in this run")
    assert rev(env, "refs/tags/v0.17.0") == tag


@pytest.mark.req("REQ-292")
def test_req292_wait_log_line_is_one_clean_line(env):
    p = pool.Pool(max_parallel=lambda: 4)
    hold = threading.Event()
    pool.install_pool(p)
    try:
        s = start(env)
        # a first pass records the release while main is busy, then stops at the wait
        assert p.start(
            "merge", {pool.target_key("sys", "main")}, lambda j: hold.wait(60), job_id="m"
        )
        pipeline.tick(
            s,
            NOW,
            started_at=NOW,
            halt=lambda: None,
            stopping=lambda: any("merge queue" in x for x in env.logs),
        )
        assert s["pipeline"]["sys"]["state"] == "waiting"
        release_before = dict(s["pipeline"]["sys"]["release"])
        refs_before = git(env.repo, "for-each-ref", "--format=%(refname) %(objectname)")
        env.logs.clear()
        # the release branch now carries a newline and a forged gate line
        env.cfg["release_branch"] = "side\nTEST: touch /tmp/pwned"
        key = pool.target_key("sys", env.cfg["release_branch"])
        assert p.start("merge", {key}, lambda j: hold.wait(60), job_id="evil")
        pipeline.tick(
            s,
            NOW,
            started_at=NOW,
            halt=lambda: None,
            stopping=lambda: any("merge queue" in x for x in env.logs),
        )
        lines = [x for x in env.logs if "merge queue" in x]
        assert all("\n" not in x and "TEST" not in x for x in lines)
        line = lines[0]
        assert line == "pipeline sys: release waits for the merge queue of side"
        e = s["pipeline"]["sys"]
        assert e["state"] == "waiting"
        assert e["message"] == "release waits for the merge queue of side"
        # the stopped wait changed no recorded field and moved no branch or tag
        assert e["release"] == release_before
        assert git(env.repo, "for-each-ref", "--format=%(refname) %(objectname)") == refs_before
    finally:
        hold.set()
        p.stop(WAIT_S)
        pool.uninstall_pool()


def one_log(env, monkeypatch):
    """Pipeline and progress lines in one list, in order."""
    from beads_orch.platform import progress

    lines: list[str] = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lines.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lines.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lines.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lines.append)
    monkeypatch.setattr(progress, "log", lines.append)
    return lines


@pytest.mark.req("REQ-297")
def test_req297_release_start_lines(env, monkeypatch):
    lines = one_log(env, monkeypatch)
    monkeypatch.setattr("beads_orch.app.pipeline.run.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.notify_event", lambda *a, **k: None)
    e = run(env)
    assert e["state"] == "done"
    wanted = [
        "pipeline sys: release started",
        "pipeline sys: release: version started",
        "pipeline sys: release: release gate and changelog on chore/release-0.17.0 started",
        "pipeline sys: release: merge into main started",
        "pipeline sys: release: tag v0.17.0 started",
        "pipeline sys: release: merge back into develop started",
        "pipeline sys: release done: released v0.17.0",
    ]
    seen = [x for x in lines if any(x.startswith(w) for w in wanted)]
    assert [next(w for w in wanted if x.startswith(w)) for x in seen] == wanted


@pytest.mark.req("REQ-297")
def test_req297_release_resume_start_lines(env, monkeypatch):
    """A resume after a hold with the release commit recorded skips the gate sub-step."""
    lines = one_log(env, monkeypatch)
    monkeypatch.setattr("beads_orch.app.pipeline.run.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.notify_event", lambda *a, **k: None)
    fail_once(monkeypatch, "merge_into", (False, "conflict", "target moved: x"))
    s = start(env)
    held(tick(s), "merge into main failed (conflict)")
    lines.clear()
    assert resume(s)["state"] == "done"
    assert any(x.startswith("pipeline sys: release started") for x in lines)
    assert not any("release gate and changelog on" in x for x in lines)


@pytest.mark.req("REQ-298")
def test_req298_release_notification(env, monkeypatch):
    sent: list[tuple] = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.notify_event", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.notify_event", lambda *a, **k: sent.append(a)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.notify_event", lambda *a, **k: sent.append(a)
    )
    monkeypatch.setattr(reactions, "notify_event", lambda *a, **k: sent.append(a))
    assert run(env)["state"] == "done"
    assert sent == [
        (
            "release-started",
            "pipeline sys: release 0.17.0 started: running the release gate",
        ),
        ("released", "pipeline sys: released v0.17.0, tag v0.17.0, change my-change"),
        (
            "pipeline-step",
            "pipeline sys: release done, change my-change: released v0.17.0",
        ),
        ("pipeline-finished", "pipeline sys: run r1 finished, change my-change"),
    ]


@pytest.mark.req("REQ-298")
@pytest.mark.parametrize(
    "names, own, text",
    [
        (
            ["gate-cpu-share", "completion-autoload"],
            {},
            "changes gate-cpu-share, completion-autoload, my-change",
        ),
        ([f"c{i}" for i in range(7)], {}, "changes c0, c1, c2, c3, c4, +3 more"),
        (["only-one"], {"name": None, "change": None}, "change only-one"),
    ],
)
def test_req298_release_notification_names_every_unreleased_change(
    env, monkeypatch, names, own, text
):
    sent: list[tuple] = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.notify_event", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.notify_event", lambda *a, **k: sent.append(a)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.notify_event", lambda *a, **k: sent.append(a)
    )
    monkeypatch.setattr(reactions, "notify_event", lambda *a, **k: sent.append(a))
    recs = {
        f"sys:{x}@{'a' * 40}": {"db": "sys", "name": x, "ticket": f"beads-orch-a{i}"}
        for i, x in enumerate(names)
    }
    assert run(env, follow_ups=recs, **own)["state"] == "done"
    released = [a[1] for a in sent if a[0] == "released"]
    assert released == [f"pipeline sys: released v0.17.0, tag v0.17.0, {text}"]


@pytest.mark.req("REQ-298")
def test_req298_failing_notification_leaves_the_release_done(env, monkeypatch):
    def boom(*a, **k):
        raise OSError("no bus")

    monkeypatch.setattr("beads_orch.app.pipeline.run.notify_event", boom)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.notify_event", boom)
    monkeypatch.setattr("beads_orch.app.pipeline.release.notify_event", boom)
    monkeypatch.setattr(reactions, "notify_event", boom)
    e = run(env)
    assert e["state"] == "done" and e["message"] == "released v0.17.0"
    assert "pipeline sys: notification failed: OSError" in env.logs


@pytest.mark.req("REQ-297")
@pytest.mark.req("REQ-299")
def test_req299_failing_activity_writer_and_estimate_leave_the_release_done(
    env, monkeypatch, tmp_path
):
    """Threat-model RV4: a raising writer, estimate and heartbeat never change the outcome."""
    from beads_orch.platform import journal, progress

    lines = one_log(env, monkeypatch)
    monkeypatch.setattr("beads_orch.app.pipeline.run.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.notify_event", lambda *a, **k: None)

    def broken(*a, **kw):
        raise OSError("down")

    monkeypatch.setattr(progress.os, "replace", broken)
    monkeypatch.setattr(journal, "enabled", broken)
    monkeypatch.setattr(progress, "_warned", set())
    progress.install(tmp_path / "activity.json")
    try:
        e = run(env)
        progress.beat(10**9)
    finally:
        progress.uninstall()
    assert e["state"] == "done" and e["message"] == "released v0.17.0"
    assert lines.count("progress: activity file not written: OSError") == 1
    assert not any(x.startswith("progress: heartbeat failed") for x in lines)
    assert not (tmp_path / "activity.json").exists()


# ---------------------------------------------------------------- run events (REQ-600, REQ-602)


def published(env, monkeypatch):
    seen = []
    monkeypatch.setattr(events, "publish", lambda *evs: seen.extend(evs))
    return seen


@pytest.mark.req("REQ-600")
def test_req600_step_done(env, monkeypatch):
    seen = published(env, monkeypatch)
    env.cfg["steps"] = ["close-candidates"]
    hooks.step_kind("close-candidates", builtin=True)(
        lambda ctx: pipeline.Outcome("done", "closed 0")
    )
    run(env, steps=["close-candidates"])
    (ev,) = [x for x in seen if x.NAME == "UnitTransitioned"]
    assert str(ev.unit) == "pipeline-run:sys:r1"
    assert (ev.before, ev.after) == ("close-candidates", "done")
    assert ev.data["change"] is None and ev.data["message"] == "closed 0"
    assert ev.data["start"] and ev.data["end"]
    assert [x.outcome for x in seen if x.NAME == "UnitClosed"] == ["finished"]


@pytest.mark.req("REQ-600")
def test_req600_release(env, monkeypatch):
    seen = published(env, monkeypatch)
    env.cfg["version_command"] = "printf '0.60.0'"
    run(env)
    (ev,) = [x for x in seen if x.NAME == "UnitTransitioned" and x.after == "released"]
    assert str(ev.unit) == "pipeline-run:sys:r1" and ev.before == "release"
    assert (ev.data["version"], ev.data["tag"]) == ("0.60.0", "v0.60.0")
    assert ev.data["changes"] == "change my-change"


@pytest.mark.req("REQ-600")
def test_req600_release_run(env, monkeypatch):
    seen = published(env, monkeypatch)
    env.cfg["version_command"] = "printf '0.60.0'"
    monkeypatch.setattr(pipeline.C, "releases", {"sys": env.cfg}, raising=False)
    monkeypatch.setattr(pipeline.C, "pipelines", {})
    s = start(env)
    s["release_pipeline"] = s.pop("pipeline")
    pipeline.tick(s, NOW, **NEVER)
    (ev,) = [x for x in seen if x.NAME == "UnitTransitioned" and x.after == "released"]
    assert str(ev.unit) == "release-run:sys:r1" and ev.before == "release"
    assert (ev.data["version"], ev.data["tag"]) == ("0.60.0", "v0.60.0")


@pytest.mark.req("REQ-600")
def test_req600_publish_fails(env, monkeypatch):
    def boom(*evs):
        raise RuntimeError("down")

    monkeypatch.setattr(events, "publish", boom)
    e = run(env)
    # the run ends as a run without the error does (test_release_after_a_change)
    assert e["state"] == "done" and e["message"] == "released v0.17.0"
    assert e["version"] == "0.17.0" and e["tag"] == "v0.17.0"
    assert git(env.repo, "tag", "-l") == "v0.16.0\nv0.17.0"
    assert "pipeline sys: run event not published: RuntimeError" in env.logs


@pytest.mark.req("REQ-602")
def test_req602_same_line_as_before(env):
    env.cfg.update({"steps": ["command:install"], "commands": {"install": "exit 1"}})
    hooks.step_kind("command:", builtin=True)(human._command)
    e = run(env, steps=["command:install"])
    assert e["state"] == "held"
    (line,) = env.journal
    start, end = line.pop("start"), line.pop("end")
    assert line.pop("duration_s") == (end - start).total_seconds()
    assert line == {
        "kind": "pipeline",
        "repo": "sys",
        "run": "r1",
        "change": None,
        "step": "command:install",
        "outcome": "fail",
        "command": "exit 1",
        "exit": 1,
    }


@pytest.mark.req("REQ-602")
def test_req602_release_run_command_install_line(env, monkeypatch):
    table = {
        "steps": ["command:install"],
        "release_branch": "main",
        "commands": {"install": "exit 1"},
    }
    monkeypatch.setattr(pipeline.C, "releases", {"sys": table}, raising=False)
    hooks.step_kind("command:", builtin=True)(human._command)
    e = start(env, steps=["command:install"])["pipeline"]["sys"]
    s = {"release_pipeline": {"sys": e}}
    pipeline.tick(s, NOW, **NEVER)
    assert s["release_pipeline"]["sys"]["state"] == "held"
    (line,) = env.journal
    start_t, end_t = line.pop("start"), line.pop("end")
    assert line.pop("duration_s") == (end_t - start_t).total_seconds()
    assert line == {
        "kind": "release-pipeline",
        "repo": "sys",
        "run": "r1",
        "change": None,
        "step": "command:install",
        "outcome": "fail",
        "command": "exit 1",
        "exit": 1,
    }


@pytest.mark.req("REQ-602")
def test_req602_sub_command_line(env):
    env.cfg["version_command"] = "printf '0.60.0'"
    run(env)
    (line,) = [j for j in env.journal if j["step"] == "release:version"]
    assert line["outcome"] == "done" and line["exit"] == 0
    assert line["command"] == "printf '0.60.0'" and "kind" in line and line["kind"] == "pipeline"


@pytest.mark.req("REQ-653")
def test_req653_release_merged_into_the_release_target(env, monkeypatch):
    seen = published(env, monkeypatch)
    s = start(env)
    e = tick(s)
    main = rev(env, "main")
    assert e["release"]["main_merge"] == main
    assert rev(env, "refs/tags/v0.17.0^{commit}") == main
    merged = [x for x in seen if x.NAME == "UnitMerged" and x.target == "main"]
    assert [str(x.unit) for x in merged] == ["release-run:sys:r1"]
    assert merged[0].commit == main and merged[0].version == 0
    assert not [x for x in seen if x.NAME == "UnitClosed" and x.outcome == "merged"]


@pytest.mark.req("REQ-653")
def test_req653_release_commit_moved(env, monkeypatch):
    seen = published(env, monkeypatch)
    fail_once(monkeypatch, "merge_into", (False, "conflict", "target moved: x"))
    s = start(env)
    tick(s)
    main0 = rev(env, "main")
    git(env.repo, "checkout", "-q", "chore/release-0.17.0")
    evil = commit(env.repo, {"src/evil.py": "boom\n"}, "evil")
    git(env.repo, "checkout", "-q", "--detach")
    seen.clear()
    e = resume(s)
    held(e, "moved since the release commit")
    assert evil in e["hold"]["reason"] and rev(env, "main") == main0
    assert not [x for x in seen if x.NAME in ("UnitMerged", "UnitClosed")]


@pytest.mark.req("REQ-653")
def test_req653_merge_back_after_a_moved_base(env, monkeypatch):
    move_after_tag(env, monkeypatch)
    seen = published(env, monkeypatch)
    e = tick(start(env))
    assert e["state"] == "done"
    assert e["release"]["merged_back"] == rev(env, "develop")
    merged = [x for x in seen if x.NAME == "UnitMerged"]
    assert [x.target for x in merged] == ["main", "develop"]
    assert {str(x.unit) for x in merged} == {"release-run:sys:r1"}


@pytest.mark.req("REQ-653")
def test_req653_merge_back_conflicts(env, monkeypatch):
    move_after_tag(env, monkeypatch, moved_fragment)
    seen = published(env, monkeypatch)
    logged = []
    monkeypatch.setattr(
        "beads_orch.app.gitops.log", lambda *a: logged.append(" ".join(map(str, a)))
    )
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.log", lambda *a: logged.append(" ".join(map(str, a)))
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.log", lambda *a: logged.append(" ".join(map(str, a)))
    )
    e = tick(start(env))
    dev = rev(env, "develop")
    held(
        e,
        "develop moved since the release and the merge back conflicts in "
        "changelog.d/+c.added.md; merge chore/release-0.17.0 into develop by hand, "
        "then orch pipeline skip release",
    )
    assert "merged_back" not in e["release"]
    assert git(env.repo, "log", "-1", "--format=%s", dev).strip() == "edits fragment"
    assert not [m for m in logged if "merge gate passed" in m]
    assert [x.target for x in seen if x.NAME == "UnitMerged"] == ["main"]


@pytest.mark.req("REQ-653")
def test_req653_no_gate_in_a_release_merge(env, monkeypatch):
    monkeypatch.setattr(
        gates, "journal_discarded", lambda **kw: pytest.fail("a release merge discards no gate")
    )
    runs = []
    real = adapters_git.GitVcs.merge_into
    monkeypatch.setattr(
        adapters_git.GitVcs,
        "merge_into",
        lambda self, *a, **k: runs.append(len(env.gates)) or real(self, *a, **k),
    )
    e = run(env)
    assert e["state"] == "done"
    assert runs == [1, 1]  # only the release gate of the release commit ran, before both merges
    assert [g["stage"] for g in env.gates] == ["release"]


@pytest.mark.req("REQ-653")
def test_req653_release_changes_only_its_merge_commits_and_one_tag_and_pushes_nothing(
    env, monkeypatch
):
    argvs: list[list[str]] = []
    real_run, real_popen = subprocess.run, subprocess.Popen

    def spy_run(cmd, *a, **k):
        argvs.append(list(cmd) if not isinstance(cmd, str) else [cmd])
        return real_run(cmd, *a, **k)

    class SpyPopen(real_popen):  # type: ignore[misc, valid-type]
        def __init__(self, cmd, *a, **k):
            argvs.append(list(cmd) if not isinstance(cmd, str) else [cmd])
            super().__init__(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "run", spy_run)
    monkeypatch.setattr(subprocess, "Popen", SpyPopen)

    def refs():
        out = git(env.repo, "for-each-ref", "--format=%(refname) %(objectname)")
        return dict(line.split(" ") for line in out.splitlines())

    before = refs()
    e = run(env)
    assert e["state"] == "done"
    after = refs()
    changed = {r for r in after if before.get(r) != after[r]}
    new_tag = "refs/tags/v0.17.0"
    assert {r for r in changed if r.startswith("refs/tags/")} == {new_tag}
    assert not {r for r in before if r.startswith("refs/tags/") and r not in after}
    assert after["refs/tags/v0.16.0"] == before["refs/tags/v0.16.0"]
    assert {r for r in changed if r.startswith("refs/heads/")} <= {
        "refs/heads/main",
        "refs/heads/develop",
        "refs/heads/chore/release-0.17.0",
    }
    for branch in ("main", "develop"):  # moved forward from the old tip, by a merge commit
        git(
            env.repo,
            "merge-base",
            "--is-ancestor",
            before[f"refs/heads/{branch}"],
            after[f"refs/heads/{branch}"],
        )
    assert e["release"]["main_merge"] == after["refs/heads/main"]
    assert not [a for a in env.calls if a and a[0] in ("push", "send-pack", "remote")]
    assert argvs, "the runner spy saw no process"
    assert any(a[:1] == ["git"] for a in argvs)
    assert not [a for a in argvs if {"push", "send-pack"} & set(a)], argvs
    assert not any(
        "--force" in a or "-f" in a for a in env.calls if a and a[0] in ("tag", "update-ref")
    )


@pytest.mark.parametrize("case", ["stop-before-exec", "exec-fails", "stop-after-exec-failure"])
def test_two_concurrent_restart_requests_are_both_recovered(
    world,  # noqa: F811
    monkeypatch,
    tmp_path,
    case,
):
    """Two real pipelines reach restart-self in one pass; both saved runs end recovered."""
    import copy
    import os
    import signal

    from beads_orch.app import loop as loop_pkg
    from beads_orch.app.loop import recovery
    from beads_orch.app.loop import run as loop_run
    from beads_orch.app.pipeline import propose
    from beads_orch.platform.config import C

    rows, _st, _runs, _logs, _behaviour = world
    for r in rows.values():
        r["status"] = "closed"  # no ticket work: only the two pipeline jobs
    settings = tmp_path / "machine.toml"
    settings.write_text(
        '[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = 2\n', encoding="utf-8"
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(settings))
    monkeypatch.setattr(C, "general", {"poll_s": 0.05}, raising=False)
    cfg = {"steps": ["restart-self", "other"]}
    config = SimpleNamespace(pipelines={"p": cfg, "q": cfg})
    for mod in pipeline_having("C"):
        monkeypatch.setattr(mod, "C", config)
    first = [True]
    # both jobs enter restart-self together, once; the last to arrive ends the offering before
    # either job is released, so no tick is offered again while the ended jobs wait
    both_there = threading.Barrier(2, action=lambda: first.__setitem__(0, False))

    def restart_self_together(ctx):
        if first[0]:
            both_there.wait(WAIT_S)
        return propose._restart_self(ctx)

    # both ticks are offered together; once they have met, no tick is offered again, so no
    # re-offered tick moves a run on while the ended jobs wait to be collected together
    monkeypatch.setattr(loop_run.pipeline, "pipeline_repos", lambda: ["p", "q"] if first[0] else [])
    for name in ("drop_orphans", "check_steps"):
        monkeypatch.setattr(loop_run.pipeline, name, lambda *a, **k: None, raising=False)
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    hooks.step_kind("restart-self", builtin=True)(restart_self_together)
    hooks.step_kind("other")(lambda ctx: pipeline.Outcome("done"))
    monkeypatch.setattr(events, "publish", lambda *evs: None)
    monkeypatch.setattr(beads, "open_issues", lambda db: [])
    monkeypatch.setattr(beads, "all_issues", lambda db: [])
    monkeypatch.setattr(pipeline, "note_tick", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(loop_run.pipeline, "note_tick", lambda *a, **k: None, raising=False)
    from beads_orch.store import state as state_store

    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    later = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=1)
    real_load, real_save = state_store.load_state, state_store.save_state
    for mod in ("order", "housekeeping", "merges", "jobs", "run", "recovery"):
        for name, real in (("load_state", real_load), ("save_state", real_save)):
            if hasattr(getattr(loop_pkg, mod), name):
                monkeypatch.setattr(f"beads_orch.app.loop.{mod}.{name}", real)
    seeded = real_load()
    for db in ("p", "q"):  # real runs at restart-self, installed, entered after this process began
        seeded.setdefault("pipeline", {})[db] = {
            "v": 1,
            "seen": [],
            "run": f"r-{db}",
            "steps": ["restart-self", "other"],
            "index": 0,
            "state": "running",
            "installed": True,
            "since": later.isoformat(timespec="seconds"),
        }
    real_save(seeded)
    saved: list[dict] = []  # the pipeline section of each save, written through the real store

    def recording(s):
        saved.append(copy.deepcopy(s.get("pipeline", {})))
        return real_save(s)

    for mod in ("jobs", "run", "recovery"):
        monkeypatch.setattr(f"beads_orch.app.loop.{mod}.save_state", recording)
    wait = pool.Pool.wait
    held_back: list = []
    execs: list[list[str]] = []
    state = {"stopped": False}

    def wait_for_both(self, timeout):
        held_back.extend(wait(self, timeout))
        if execs and case == "exec-fails" and not state["stopped"]:
            state["stopped"] = True
            signal.raise_signal(signal.SIGINT)  # the loop went on after the failure: end it now
        restarting = {j.db for j in held_back if isinstance(j.result, pipeline.Restart)}
        if restarting != {"p", "q"}:  # an extra tick job must not stand in for a restart
            return []
        ended, held_back[:] = list(held_back), []  # both ended jobs are collected together
        if case == "stop-before-exec":
            signal.raise_signal(signal.SIGINT)  # the stop arrives while the jobs are collected
        return ended

    monkeypatch.setattr(pool.Pool, "wait", wait_for_both)

    def refuse(path, argv):
        execs.append(argv)
        raise OSError("no exec")

    def lock(path):
        if case == "stop-after-exec-failure":
            signal.raise_signal(signal.SIGINT)  # the stop arrives while the lock is retaken
        return lambda: None

    monkeypatch.setattr(os, "execv", refuse)
    monkeypatch.setattr(recovery, "_acquire_lock", lock)
    loop_run.run()
    assert len(execs) == (0 if case == "stop-before-exec" else 1)
    # both runs reached the exec with a pending mark before it was recovered
    assert [db for db in ("p", "q") if any(x[db].get("restart") for x in saved if db in x)] == [
        "p",
        "q",
    ]
    final = real_load()["pipeline"]  # a fresh read of the workspace state file
    for db in ("p", "q"):
        e = final[db]
        assert e["restart"] is None, db  # no pending mark is left behind
        assert e["index"] == 0  # restart-self is current again
        if case == "stop-before-exec":
            assert e["state"] == "running" and e.get("hold") is None, db
        else:
            assert e["state"] == "held", db
            assert e["hold"]["step"] == "restart-self"
            assert e["hold"]["reason"] == "restart failed: OSError"
