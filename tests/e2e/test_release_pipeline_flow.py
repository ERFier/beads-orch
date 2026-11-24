"""A flagged merge releases while the change pipeline proposes, end to end (REQ-512, REQ-515)."""

from __future__ import annotations

import json
import subprocess

import pytest

from beads_orch.platform import journal
from tests.e2e.test_flow_change_integration import KEY as CHANGE_KEY
from tests.e2e.test_flow_change_integration import _configure, _drive_to_epic, _plan
from tests.e2e.test_pipeline_propose import ROLES, _candidate, _edit, _rank, _state

pytestmark = pytest.mark.component("change")

REPO = "csaf-toolkit"
PYPROJECT = '[tool.towncrier]\ndirectory = "changelog.d"\n'
FAKE_TOWNCRIER = """#!/bin/bash
# fake towncrier: build --yes --version X --date D
shift 2
version=$2
printf 'Release %s\\n' "$version" >> NEWS.rst
for f in changelog.d/*.md; do git rm -q "$f"; done
"""
# Test-local gate: logs each start with what exists at that moment (proposal ticket, tag).
GATE = """#!/bin/bash
echo "$PWD proposal=$(grep -c 'Propose role-routing' {db}) tag=$(git tag --list v0.2.0)" >> {log}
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
    gate = tools / "gate.sh"
    gate.write_text(
        GATE.format(db=ws.root / REPO / ".beads" / "db.json", log=ws.root / "gate.log"),
        encoding="utf-8",
    )
    gate.chmod(0o755)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8").replace(
        'test_command = "true"\nadr_dir = "docs/adr"',
        f'test_command = "{gate}"\ngate_setup = "export PATH={tools}:$PATH"\nadr_dir = "docs/adr"',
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


def _pass(ws, snaps):
    """One loop pass; records the pipeline state entries of both runs after it."""
    ws.orch("run", "--once")
    st = _state(ws)
    snaps.append((st.get("pipeline", {}).get(REPO), st.get("release_pipeline", {}).get(REPO)))


def _proposal(ws):
    found = [i for i, x in ws.issues(REPO).items() if x["title"] == "Propose role-routing"]
    return found[0] if found else None


@pytest.mark.req("REQ-512")
@pytest.mark.req("REQ-515")
def test_req515_flagged_merge_releases_while_change_pipeline_proposes(workspace):
    ws = _setup(workspace)
    snaps: list = []
    cand = _candidate(ws, "role routing")
    tid = ws.bd(
        REPO,
        "create",
        "Update readme",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "true"}',
    )["id"]
    out = ws.orch("release", "after", tid)
    assert tid in out
    assert ws.issues(REPO)[tid]["metadata"]["release_after_merge"] is True
    develop_before = _git(ws, "rev-parse", "develop")
    main_before = _git(ws, "rev-parse", "main")

    # the loop dispatches and gates the ticket; it waits for the human's approval
    for _ in range(6):
        _pass(ws, snaps)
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
    _pass(ws, snaps)  # merges the approved ticket and writes the trigger
    assert ws.issues(REPO)[tid]["status"] == "closed"
    for _ in range(12):
        _pass(ws, snaps)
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
    # Order by events. REQ-512: the change tick runs first in the same pass (proposal.md: the
    # release pipeline "runs in the same loop pass as the change pipeline"; design.md: the release
    # tick runs "after the change tick of the same pass"), so proposal-created < release-gate-start.
    starts = [
        x
        for x in (ws.root / "gate.log").read_text(encoding="utf-8").splitlines()
        if "release" in x.split()[0]
    ]
    assert len(starts) == 1, starts
    assert "proposal=1" in starts[0]  # the proposal existed when the release gate started
    assert starts[0].endswith("tag=")  # the tag did not exist yet: gate-start < tag < follow-up
    # neither run was held or paused by the other; the release ended without a human step
    assert run["state"] == "done" and run.get("hold") is None
    change = _state(ws)["pipeline"][REPO]
    assert change.get("hold") is None
    assert change["steps"] == ["close-candidates", "follow-up", "propose"]
    # The release run runs its steps within one pass (it ends "done" in the pass that merges the
    # ticket), so no end-of-pass snapshot shows it mid-run; the change run, at propose, is active
    # and unpaused in every pass in which the release run has its entry, and the release run
    # ran to done meanwhile.
    live = ("running", "waiting")
    both = [
        (c, r)
        for c, r in snaps
        if c
        and r
        and c["state"] in live
        and c["steps"][c["index"]] == "propose"
        and r["state"] == "done"
        and r["by"] == [tid]
    ]
    assert both, [(c and c["state"], r and r["state"]) for c, r in snaps]
    for c, r in both:
        assert not c["paused"] and not r["paused"]
        assert c["hold"] is None and r["hold"] is None
    for c, r in snaps:
        assert not (c and c["paused"]) and not (r and r["paused"])
        assert not (c and c["state"] == "held") and not (r and r["state"] == "held")
    # no hold ticket of either pipeline, open or closed
    assert not [
        i
        for i in ws.issues(REPO).values()
        if i["title"].startswith(("Pipeline of ", "Release pipeline of "))
        and " held at " in i["title"]
    ]


@pytest.mark.req("REQ-515")
def test_req515_flagged_change_epic_through_its_integration_branch_starts_a_release(workspace):
    ws = workspace()
    _configure(ws)  # integration_branches = true
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + f'\n[repos.{REPO}.release]\nsteps = ["release", "follow-up"]\nrelease_branch = "main"\n',
        encoding="utf-8",
    )
    subprocess.run(
        ["git", "commit", "-qam", "Add a release pipeline"],
        cwd=ws.sys, check=True, capture_output=True, encoding="utf-8",
    )  # fmt: skip
    _plan(ws)
    epic = _drive_to_epic(ws)
    eid = epic["id"]
    ws.orch("release", "after", eid)
    assert ws.issues(REPO)[eid]["metadata"]["release_after_merge"] is True
    assert _state(ws).get("release_triggers", {}) == {}

    ws.approve_and_run(eid)  # the change merge into develop; the loop then runs the release tick
    assert ws.issues(REPO)[eid]["status"] == "closed"
    assert _state(ws)["specs"][CHANGE_KEY]["change_merge"] == "merged"
    run = _state(ws)["release_pipeline"][REPO]
    assert run["by"] == [eid]


def _tagged(ws):
    return "v0.2.0" in _git(ws, "tag", "--list", "v*").split()


def _pending(ws, tid):
    return tid in ws.orch("pending")
