"""A flagged merge releases while the change pipeline proposes, end to end (REQ-512, REQ-515)."""

from __future__ import annotations

import json
import subprocess

import pytest

from beads_orch import journal
from tests.e2e.test_pipeline_propose import ROLES, _candidate, _edit, _rank, _state

REPO = "csaf-toolkit"
PYPROJECT = '[tool.towncrier]\ndirectory = "changelog.d"\n'
FAKE_TOWNCRIER = """#!/bin/bash
# fake towncrier: build --yes --version X --date D
shift 2
version=$2
printf 'Release %s\\n' "$version" >> NEWS.rst
for f in changelog.d/*.md; do git rm -q "$f"; done
"""
# The fake implementer of "Update readme" writes no fragment: this wrapper adds the `added`
# fragment for the implementer role only (the first prompt line names the role).
WRAPPER = (
    'case "$(printf %s "$1" | head -n 1)" in *implementer*) mkdir -p changelog.d; '
    'echo "A flagged feature." > changelog.d/+flagged.added.md;; esac; exec agent -p "$1"'
)


def _git(ws, *args):
    return subprocess.run(
        ["git", *args],
        cwd=ws.root / REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def _setup(workspace):
    ws = workspace(extra_roles=ROLES)
    tools = ws.root / "tools"
    tools.mkdir()
    (tools / "towncrier").write_text(FAKE_TOWNCRIER, encoding="utf-8")
    (tools / "towncrier").chmod(0o755)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8").replace(
        'test_command = "true"\nadr_dir = "docs/adr"',
        f'test_command = "true"\ngate_setup = "export PATH={tools}:$PATH"\nadr_dir = "docs/adr"',
        1,
    )
    for tool in ("fake", "qwen"):
        old = f'[tools.{tool}]\ncmd = ["agent", "-p", "{{prompt}}"]'
        assert old in text
        text = text.replace(
            old, f'[tools.{tool}]\ncmd = ["sh", "-c", {json.dumps(WRAPPER)}, "wrap", "{{prompt}}"]'
        )
    toml.write_text(
        text
        + "\n[candidates]\nautonomy = 0\n"
        + f'\n[repos.{REPO}.pipeline]\nsteps = ["close-candidates", "follow-up", "propose"]\n'
        + 'validate_command = "true {change}"\n'
        + f'\n[repos.{REPO}.release]\nsteps = ["release", "follow-up"]\nrelease_branch = "main"\n',
        encoding="utf-8",
    )
    for args in (("add", "."), ("commit", "-qm", "Configure both pipelines")):
        subprocess.run(
            ["git", *args], cwd=ws.sys, check=True, capture_output=True, encoding="utf-8"
        )
    repo = ws.root / REPO
    (repo / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (repo / "openspec").mkdir()
    (repo / "openspec" / "README.md").write_text("specs\n", encoding="utf-8")
    _git(ws, "add", "pyproject.toml", "openspec")
    _git(ws, "commit", "-qm", "Add openspec and towncrier")
    _git(ws, "tag", "-a", "v0.1.0", "-m", "old")
    _git(ws, "switch", "-q", "-c", "human-work")  # no checkout of develop or main: ref updates
    ws.orch("run", "--once")  # first sight: the change pipeline primes its state
    return ws


def _events(ws):
    """The journal's pipeline lines, in order, as (type, step, outcome)."""
    rows = journal.read(ws.sys / ".orchestra" / journal.FILE_NAME)
    return [
        (x["type"], x["step"], x["outcome"])
        for x in rows
        if x["type"] in ("pipeline", "release-pipeline")
    ]


def _proposal(ws):
    found = [i for i, x in ws.issues(REPO).items() if x["title"] == "Propose role-routing"]
    return found[0] if found else None


@pytest.mark.req("REQ-512")
@pytest.mark.req("REQ-515")
def test_req515_flagged_merge_releases_while_change_pipeline_proposes(workspace):
    ws = _setup(workspace)
    cand = _candidate(ws, "role routing")
    tid = ws.bd(
        REPO, "create", "Update readme", "-t", "task", "-l", "role:impl-simple", "-d", "TEST: true"
    )["id"]
    out = ws.orch("release", "after", tid)
    assert tid in out
    assert ws.issues(REPO)[tid]["metadata"]["release_after_merge"] == "true"
    develop_before = _git(ws, "rev-parse", "develop")
    main_before = _git(ws, "rev-parse", "main")

    # the loop dispatches and gates the ticket; it waits for the human's approval
    for _ in range(6):
        ws.orch("run", "--once")
        if "ready-to-merge" in (ws.issues(REPO)[tid].get("labels") or []) or _pending(ws, tid):
            break
    assert ws.issues(REPO)[tid]["status"] != "closed"
    assert _state(ws).get("release_triggers", {}) == {}
    assert _git(ws, "rev-parse", "develop") == develop_before

    # the change pipeline gets its batch to propose in the same passes as the release run
    _rank(ws, ("role-routing", [cand]))
    key = f"{REPO}:20261019T120001000000Z:abcdef01"
    req = {
        "db": REPO,
        "action": "start",
        "batch": "role-routing",
        "step": None,
        "at": "2026-10-19T12:00:00Z",
    }
    _edit(ws, lambda s: s.setdefault("pipeline_requests", {}).__setitem__(key, req))

    ws.orch("approve", tid)
    ws.orch("run", "--once")  # merges the approved ticket and writes the trigger
    assert ws.issues(REPO)[tid]["status"] == "closed"
    for _ in range(12):
        ws.orch("run", "--once")
        done = _tagged(ws) and _proposal(ws) is not None
        if done and not _state(ws).get("release_triggers"):
            break
    assert _tagged(ws), _events(ws)
    assert _proposal(ws) is not None, _events(ws)

    # the tag is on the release branch; develop holds the release branch; nothing is pushed
    assert _git(ws, "tag", "--list", "v*").split() == ["v0.1.0", "v0.2.0"]
    assert _git(ws, "rev-parse", "v0.2.0^{commit}") == _git(ws, "rev-parse", "main")
    assert _git(ws, "rev-parse", "main") != main_before
    contained = subprocess.run(
        ["git", "merge-base", "--is-ancestor", "main", "develop"],
        cwd=ws.root / REPO,
        capture_output=True,
        check=False,
    )
    assert contained.returncode == 0
    # the fragment was released: the release commit removed it from both branches
    for branch in ("main", "develop"):
        assert "+flagged.added.md" not in _git(ws, "ls-tree", "-r", "--name-only", branch)
    assert _git(ws, "remote") == ""
    assert not (ws.root / REPO / ".git" / "refs" / "remotes").exists() or not any(
        (ws.root / REPO / ".git" / "refs" / "remotes").rglob("*")
    )

    # the release run names the ticket; its steps ran in order, and the change pipeline proposed
    run = _state(ws)["release_pipeline"][REPO]
    assert run["by"] == [tid] and run["tag"] == "v0.2.0"
    events = _events(ws)
    release_done = events.index(("release-pipeline", "release", "done"))
    follow_done = events.index(("release-pipeline", "follow-up", "done"))
    assert release_done < follow_done
    assert ("pipeline", "release", "done") not in events  # the change pipeline did not release
    assert _state(ws)["pipeline"][REPO]["steps"] == ["close-candidates", "follow-up", "propose"]


def _tagged(ws):
    return "v0.2.0" in _git(ws, "tag", "--list", "v*").split()


def _pending(ws, tid):
    return tid in ws.orch("pending")
