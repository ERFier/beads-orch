"""REQ-463: the branch rule and the exact argument list of `gitops.push_review_branch`.

`gitops.sh` and `gitops.git` are stubbed; no process starts.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

import beads_orch
from beads_orch.adapters.git import ops
from beads_orch.app import gitops

TIP = "a" * 40
BASE_OID = "b" * 40


class Calls:
    def __init__(self):
        self.sh: list[list[str]] = []
        self.git: list[tuple[str, ...]] = []
        self.env: list[dict] = []


@pytest.fixture
def calls(monkeypatch):
    c = Calls()
    cfg = SimpleNamespace(
        repos={"db": {"base_branch": "develop"}, "other": {"base_branch": "trunk"}},
        general={"branch_prefixes": {"task": "feature", "bug": "fix"}},
        pipelines={"db": {"release_branch": "main", "steps": ["release"]}},
    )
    monkeypatch.setattr("beads_orch.app.gitops.C", cfg)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", cfg)
    monkeypatch.setattr("beads_orch.app.gitops.C", cfg)
    monkeypatch.setattr(
        "beads_orch.app.gitops.base_of", lambda db: cfg.repos[db].get("base_branch", "main")
    )
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.base_of", lambda db: cfg.repos[db].get("base_branch", "main")
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.base_of", lambda db: cfg.repos[db].get("base_branch", "main")
    )
    monkeypatch.setattr("beads_orch.adapters.git.ops.ref_dir", lambda db: Path("."))
    monkeypatch.setattr("beads_orch.app.gitops.ref_dir", lambda db: Path("."))
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda msg: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda msg: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda msg: None)
    monkeypatch.setattr(
        "beads_orch.app.reviewreq.settings", lambda db, cfg=None: {"remote": "origin"}
    )
    monkeypatch.setattr(
        "beads_orch.adapters.reviewreq.settings", lambda db, cfg=None: {"remote": "origin"}
    )

    def fake_sh(cmd, cwd, check=True, timeout=None, extra_env=None, **kw):
        c.sh.append(list(cmd))
        c.env.append(extra_env or {})
        if "ls-remote" in cmd:
            return SimpleNamespace(returncode=0, stdout=f"{BASE_OID}\trefs/heads/develop\n")
        ref = cmd[-1].split(":", 1)[1]
        return SimpleNamespace(returncode=0, stdout=f" \t{TIP}:{ref}\t[new branch]\nDone\n")

    def fake_git(*args, cwd, check=True, timeout=None, binary=False):
        c.git.append(args)
        return SimpleNamespace(returncode=0, stdout=f"{BASE_OID}\n", stderr="")

    monkeypatch.setattr("beads_orch.adapters.git.ops.sh", fake_sh)
    monkeypatch.setattr("beads_orch.app.gitops.git", fake_git)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", fake_git)
    monkeypatch.setattr("beads_orch.app.gitops.git", fake_git)
    return c


@pytest.mark.parametrize(
    "branch",
    [
        "develop",  # the base branch
        "main",  # the release branch
        "trunk",  # another repo's base branch
        "unprefixed",
        "-feature/x",
        "feature/",
        "feature/x y",
        "deploy/x",
        "release/x",
    ],
)
def test_req463_branch_rule_refuses_without_running_git(calls, branch):
    r = ops.push_review_branch("db", branch, TIP)
    assert r == ops.PushResult(False, "branch refused")
    assert calls.sh == [] and calls.git == []


def test_review_branch_refuses_release_branch_of_release_table_only_repo(calls):
    gitops.C.pipelines = {}
    gitops.C.releases = {"db": {"release_branch": "stable", "steps": ["release"]}}
    r = ops.push_review_branch("db", "stable", TIP)
    assert r == ops.PushResult(False, "branch refused")
    assert calls.sh == []
    assert gitops.release_movable("db", "stable")
    assert not gitops.release_movable("db", "develop")


def test_req463_refuses_a_tip_that_is_not_an_oid(calls):
    assert ops.push_review_branch("db", "feature/x", "HEAD").reason == "branch refused"
    assert calls.sh == []


def test_req463_label_prefixed_branch_is_accepted(calls):
    gitops.C.general["branch_prefixes"] = {"task": "feature", "docs": "documentation"}
    for branch in ("docs/x-1", "documentation/x-1"):
        calls.sh.clear()
        assert ops.push_review_branch("db", branch, TIP) == ops.PushResult(True, None)


def test_req463_exact_push_argument_list(calls):
    assert ops.push_review_branch("db", "feature/x-1", TIP).ok
    push = calls.sh[-1]
    assert push == [
        "git",
        "push",
        "--porcelain",
        "--no-follow-tags",
        "--no-verify",
        "origin",
        f"{TIP}:refs/heads/feature/x-1",
    ]
    assert calls.env[-1] == {"GIT_TERMINAL_PROMPT": "0"}
    assert not any(a.startswith("+") or a in {"-f", "--force", "--tags"} for a in push[2:])


def test_req463_push_only_in_push_review_branch():
    src = Path(beads_orch.__file__).parent
    # "push" as a git argument: right after "git" (or a git option list), not a dict key
    pattern = re.compile(r"""["']git["']\s*,\s*["']push["']""")
    hits = []
    for path in sorted(src.rglob("*.py")):
        text = path.read_text()
        for m in pattern.finditer(text):
            # the enclosing function: the last top-level `def` before the match
            defs = re.findall(r"^def (\w+)", text[: m.start()], re.M)
            hits.append((path.name, defs[-1] if defs else None))
    assert hits == [("ops.py", "push_review_branch")]
