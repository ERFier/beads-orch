"""REQ-463 adversarial cases: no branch name, ref or remote state makes orch publish more than
the unit's branch. Temporary repo, bare remote in tmp_path, no network."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters.git import ops
from beads_orch.platform import secrets

pytestmark = pytest.mark.component("git")

SECRET = "tok-SECRET-0123456789"  # noqa: S105 -- a fake token the wrapper must never see


def g(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name)
    g(repo, "add", name)
    g(repo, "commit", "-qm", name)
    return g(repo, "rev-parse", "HEAD")


def refs(remote: Path) -> dict[str, str]:
    out = g(remote, "for-each-ref", "--format=%(objectname) %(objecttype) %(refname)")
    return {
        ln.split(" ", 2)[2]: ln.rsplit(" ", 2)[0] + ln.split(" ", 2)[1] for ln in out.splitlines()
    }


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo, remote = tmp_path / "repo", tmp_path / "remote.git"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "develop")
    for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
        g(repo, "config", k, v)
    commit(repo, "base")
    base = g(repo, "rev-parse", "HEAD")
    g(tmp_path, "init", "-q", "--bare", "-b", "develop", str(remote))
    g(repo, "remote", "add", "origin", str(remote))
    g(repo, "push", "-q", "origin", "develop")
    cfg = SimpleNamespace(
        repos={"db": {"base_branch": "develop"}, "other": {}},
        general={"branch_prefixes": {"task": "feature"}},
        pipelines={"db": {"release_branch": "fix/release"}},
    )
    bases = {"db": "develop", "other": "chore/trunk"}
    monkeypatch.setattr("beads_orch.app.gitops.C", cfg)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", cfg)
    monkeypatch.setattr("beads_orch.app.gitops.C", cfg)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: bases[db])
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: bases[db])
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: bases[db])
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda msg: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda msg: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda msg: None)
    monkeypatch.setattr(
        "beads_orch.app.reviewreq.settings", lambda db, cfg=None: {"remote": "origin"}
    )
    monkeypatch.setattr(
        "beads_orch.adapters.reviewreq.settings", lambda db, cfg=None: {"remote": "origin"}
    )
    g(repo, "checkout", "-qb", "feature/x-1")
    tip = commit(repo, "work")
    return SimpleNamespace(repo=repo, remote=remote, tip=tip, base=base, tmp=tmp_path)


@pytest.mark.parametrize(
    "branch",
    [
        "+feature/x",
        "feature/x:refs/heads/develop",
        "refs/heads/develop",
        "--delete",
        "-feature/x",
        "hotfix/x",  # a prefix that is not in branch_prefixes
        "fix/release",  # the release branch
        "chore/trunk",  # another repo's base branch
        "develop",
    ],
)
def test_req463_hostile_branch_names_refused(env, branch):
    before = refs(env.remote)
    r = ops.push_review_branch("db", branch, env.tip)
    assert r == ops.PushResult(False, "branch refused")
    assert refs(env.remote) == before


def test_req463_dotdot_branch_does_not_move_base(env):
    before = refs(env.remote)
    r = ops.push_review_branch("db", "feature/../develop", env.tip)
    assert not r.ok
    assert refs(env.remote) == before


@pytest.mark.parametrize("tip", ["abc1234", "HEAD", "feature/x-1", "v1", "A" * 40, "", "-f"])
def test_req463_tip_must_be_a_full_object_id(env, tip):
    g(env.repo, "tag", "v1", env.tip)
    before = refs(env.remote)
    r = ops.push_review_branch("db", "feature/x-1", tip)
    assert r == ops.PushResult(False, "branch refused")
    assert refs(env.remote) == before


def test_req463_annotated_tags_never_reach_the_remote(env):
    g(env.repo, "tag", "-a", "-m", "m", "tip-tag", env.tip)
    g(env.repo, "tag", "-a", "-m", "m", "base-tag", env.base)
    before = refs(env.remote)
    assert ops.push_review_branch("db", "feature/x-1", env.tip).ok
    after = refs(env.remote)
    assert set(after) - set(before) == {"refs/heads/feature/x-1"}
    assert {k: v for k, v in after.items() if k in before} == before
    assert not any(k.startswith("refs/tags/") for k in after)


def test_req463_pre_push_hook_does_not_run(env):
    marker = env.tmp / "hook-ran"
    hook = env.repo / ".git" / "hooks" / "pre-push"
    hook.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    # sanity: the hook does fire for a plain push, so the check below is not vacuous
    probe = env.tmp / "probe.git"
    g(env.tmp, "init", "-q", "--bare", str(probe))
    subprocess.run(
        ["git", "push", "-q", str(probe), f"{env.tip}:refs/heads/probe"],
        cwd=env.repo,
        capture_output=True,
        check=False,
    )
    assert marker.exists()
    marker.unlink()
    before = refs(env.remote)
    assert ops.push_review_branch("db", "feature/x-1", env.tip).ok
    assert not marker.exists()
    assert refs(env.remote)["refs/heads/feature/x-1"].startswith(env.tip)
    assert set(refs(env.remote)) - set(before) == {"refs/heads/feature/x-1"}


def test_req463_push_env_has_no_prompt_and_no_token(env, monkeypatch):
    real = shutil.which("git")
    assert real
    bindir, log = env.tmp / "bin", env.tmp / "calls.log"
    bindir.mkdir()
    wrapper = bindir / "git"
    wrapper.write_text(
        "#!/bin/sh\n"
        f'{{ echo "ARGV $*"; echo "PROMPT=${{GIT_TERMINAL_PROMPT-unset}}"; env; }} >> \'{log}\'\n'
        f"exec '{real}' \"$@\"\n"
    )
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    # the provider token is configured as a secret reference; every place it can live is set
    data = {"repos": {"db": {"review_requests": {"token": {"secret": "rr", "env": "RR_TOKEN"}}}}}
    monkeypatch.setattr(secrets, "_provider", lambda: data)
    monkeypatch.setenv("RR_TOKEN", SECRET)
    monkeypatch.setenv(secrets.env_name("rr"), SECRET)
    assert ops.push_review_branch("db", "feature/x-1", env.tip).ok
    text = log.read_text()
    assert "ARGV push" in text and "ARGV ls-remote" in text
    assert SECRET not in text
    # every git call that talks to the remote runs without a credential prompt
    calls = [c for c in text.split("ARGV ")[1:] if c.startswith(("push", "ls-remote"))]
    assert len(calls) == 2
    assert all("\nPROMPT=0\n" in c for c in calls)
    for line in text.splitlines():
        if line.startswith("ARGV push"):
            assert line == (
                "ARGV push --porcelain --no-follow-tags --no-verify origin "
                f"{env.tip}:refs/heads/feature/x-1"
            )
