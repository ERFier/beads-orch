"""Two changes in flight end to end with the fakes (ADR-0075, REQ-368)."""

from __future__ import annotations

import itertools
import json
import subprocess

import pytest

from beads_orch import journal
from tests.e2e.test_flow_change_integration import _configure
from tests.e2e.test_pipeline_propose import ROLES, _candidate, _edit, _rank, _state

REPO = "csaf-toolkit"
STEPS = ["close-candidates", "release", "propose", "plan"]
PYPROJECT = '[tool.towncrier]\ndirectory = "changelog.d"\n'
FAKE_TOWNCRIER = """#!/bin/bash
# fake towncrier: build --yes --version X --date D
shift 2
version=$2
printf 'Release %s\\n' "$version" >> NEWS.rst
for f in changelog.d/*.md; do git rm -q "$f"; done
"""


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
    """Integration branches, autonomy 3, two slots and a release step with a fake towncrier."""
    ws = workspace(extra_roles=ROLES)
    tools = ws.root / "tools"
    tools.mkdir()
    (tools / "towncrier").write_text(FAKE_TOWNCRIER, encoding="utf-8")
    (tools / "towncrier").chmod(0o755)
    _configure(ws)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8").replace(
        'test_command = "true"\nadr_dir = "docs/adr"',
        f'test_command = "true"\ngate_setup = "export PATH={tools}:$PATH"\nadr_dir = "docs/adr"',
        1,
    )
    toml.write_text(
        text
        + "\n[candidates]\nautonomy = 3\n"
        + f"\n[repos.{REPO}.pipeline]\nsteps = {json.dumps(STEPS)}\n"
        + 'validate_command = "true {change}"\nrelease_branch = "main"\nmax_changes = 2\n',
        encoding="utf-8",
    )
    _git(ws, "-C", str(ws.sys), "add", ".")
    _git(ws, "-C", str(ws.sys), "commit", "-qm", "Configure the pipeline")
    repo = ws.root / REPO
    (repo / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (repo / "openspec").mkdir()
    (repo / "openspec" / "README.md").write_text("specs\n", encoding="utf-8")
    _git(ws, "add", "pyproject.toml", "openspec")
    _git(ws, "commit", "-qm", "Add openspec and towncrier")
    _git(ws, "tag", "-a", "v0.1.0", "-m", "old")
    # the checkout leaves develop, so every ref move is an update-ref
    _git(ws, "switch", "-q", "-c", "human-work")
    ws.orch("run", "--once")  # first sight: the pipeline primes its state
    return ws


def _land_fragment(ws, name):
    """The change's changelog fragment, as the merged change would bring it, on develop."""
    _git(ws, "switch", "-q", "develop")
    (ws.root / REPO / "changelog.d").mkdir(exist_ok=True)
    (ws.root / REPO / "changelog.d" / f"+{name}.added.md").write_text("A feature.\n")
    _git(ws, "add", "changelog.d")  # not the Beads database, which switching would remove
    _git(ws, "commit", "-qm", f"Fragment of {name}")
    _git(ws, "switch", "-q", "human-work")


def _request(ws, n, action, **kw):
    key = f"{REPO}:20261019T12000{n}000000Z:abcdef0{n}"
    req = {"db": REPO, "action": action, "batch": None, "step": None, "at": "2026-10-19T12:00:00Z"}
    _edit(ws, lambda s: s.setdefault("pipeline_requests", {}).__setitem__(key, req | kw))


def _entry(ws):
    return _state(ws)["pipeline"][REPO]


def _pump(ws, until, rounds=30):
    out = ""
    for _ in range(rounds):
        out += ws.orch("run", "--once")
        if until():
            return
    raise AssertionError(f"condition not reached; the pipeline is at {_entry(ws)}\n{out}")


def _proposal(ws, batch):
    found = [(i, x) for i, x in ws.issues(REPO).items() if x["title"] == f"Propose {batch}"]
    return found[0] if found else (None, None)


def _plan_batch(ws, batch):
    """Run passes until the proposal of `batch` is approved and its change is planned."""
    _pump(ws, lambda: _proposal(ws, batch)[0] is not None)
    tid = _proposal(ws, batch)[0]
    _pump(ws, lambda: "ready-to-merge" in (ws.issues(REPO)[tid].get("labels") or []))
    ws.approve_and_run(tid)
    _pump(ws, lambda: any(x["name"] == batch for x in _entry(ws)["in_flight"]))


def _merge(ws, change):
    """The change counts as merged and done, as a change merge records it."""
    _edit(ws, lambda s: s["specs"][f"{REPO}:openspec/changes/{change}"].update(done=True))


def _runs(ws):
    return [
        x
        for x in journal.read(ws.sys / ".orchestra" / journal.FILE_NAME)
        if x["type"] == "pipeline"
    ]


@pytest.mark.req("REQ-368")
def test_req368_interleaved_merges_one_release_each(workspace, monkeypatch, tmp_path):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = _setup(workspace)
    y, z, other = _candidate(ws, "for y"), _candidate(ws, "for z"), _candidate(ws, "for nobody")
    _rank(ws, ("y", [y]), ("z", [z]))

    # Two changes planned, in this order, with no change merge between them: the first run is
    # started by hand, the second is an early run.
    _request(ws, 1, "start")
    _plan_batch(ws, "y")
    _plan_batch(ws, "z")
    assert [x["name"] for x in _entry(ws)["in_flight"]] == ["y", "z"]
    first, early = (x["run"] for x in _entry(ws)["in_flight"])
    assert early != first and _entry(ws)["run"] == early and _entry(ws)["early"] is True

    # z merges first; its run closes only z's candidate and releases once.
    _land_fragment(ws, "z")
    _merge(ws, "z")
    _pump(ws, lambda: _entry(ws)["run"] not in (first, early))
    run_z = _entry(ws)["run"]
    _pump(
        ws,
        lambda: (
            _entry(ws)["steps"][_entry(ws)["index"]] == "propose"
            and _entry(ws)["state"] == "waiting"
        ),
    )
    assert _entry(ws)["name"] == "z"
    issues = ws.issues(REPO)
    assert (issues[z]["status"], issues[y]["status"]) == ("closed", "open")
    assert [x["name"] for x in _entry(ws)["in_flight"]] == ["y"]

    # y merges while the run of z is still active: it waits its turn, then its run starts when
    # the run of z has ended (no ranking batch is left, so the human skips propose and plan).
    _land_fragment(ws, "y")
    _merge(ws, "y")
    ws.orch("run", "--once")
    assert _entry(ws)["run"] == run_z and _entry(ws)["queue"] == [f"{REPO}:openspec/changes/y"]
    _request(ws, 1, "skip", step="propose")
    _request(ws, 2, "skip", step="plan")
    ws.orch("run", "--once")
    run_y = _entry(ws)["run"]
    assert run_y != run_z and _entry(ws)["name"] == "y"
    _pump(
        ws,
        lambda: (
            _entry(ws)["steps"][_entry(ws)["index"]] == "propose"
            and _entry(ws)["state"] == "waiting"
        ),
    )
    assert ws.issues(REPO)[y]["status"] == "closed"
    assert ws.issues(REPO)[other]["status"] == "open"
    _request(ws, 3, "skip", step="propose")
    _request(ws, 4, "skip", step="plan")
    ws.orch("run", "--once")
    ws.orch("run", "--once")

    e = _entry(ws)
    assert e["state"] == "done" and e["in_flight"] == [] and e["queue"] == []

    # Each change merge's run closed only its own candidates, one close each, with its run id.
    closes = [
        r["argv"]
        for r in map(json.loads, log.read_text(encoding="utf-8").splitlines())
        if r["argv"][:1] == ["close"] and r["argv"][1] in (y, z, other)
    ]
    assert [c[1] for c in closes] == [z, y]
    assert "change z, merged into develop at" in closes[0][3]
    assert f"change pipeline run {run_z})" in closes[0][3]
    assert "change y, merged into develop at" in closes[1][3]
    assert f"change pipeline run {run_y})" in closes[1][3]

    # Each run released once, one after the other: two releases, two tags, two release commits.
    lines = _runs(ws)
    releases = [x for x in lines if x["step"] == "release" and x["outcome"] == "done"]
    assert [x["run"] for x in releases] == [run_z, run_y]
    assert [x["change"] for x in releases] == [f"{REPO}:openspec/changes/{c}" for c in "zy"]
    tags = _git(ws, "tag", "--list", "v*").split()
    assert sorted(tags) == ["v0.1.0", "v0.2.0", "v0.3.0"]
    main_log = _git(ws, "log", "--format=%s", "main").splitlines()
    assert [m for m in main_log if m.startswith("Release ")] == ["Release 0.3.0", "Release 0.2.0"]

    # No two runs were active at once: the journal never goes back to an earlier run, and each
    # run's last row (by position, not by clock) comes before the next run's first row.
    order = [k for k, _ in itertools.groupby(x["run"] for x in lines)]
    assert order == [first, early, run_z, run_y]
    spans = [[(x["step"], x["outcome"]) for x in lines if x["run"] == r] for r in order]
    assert spans[0][-1] == ("plan", "done") and spans[1][-1] == ("plan", "done")
    assert spans[2][-1] == ("plan", "skip") and spans[3][0] == ("close-candidates", "done")
    for change_run in spans[2:]:
        steps = [s for s in change_run if s[0] in ("close-candidates", "release")]
        assert steps == [("close-candidates", "done"), ("release", "done")]
