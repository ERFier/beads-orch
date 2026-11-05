"""Two changes in flight end to end with the fakes (ADR-0075, REQ-368)."""

from __future__ import annotations

import itertools
import json
import re
import subprocess
from datetime import timedelta

import pytest

from beads_orch import journal
from beads_orch.util import parse_time, utc_z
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


def _setup(workspace, *, max_changes=2, wip=None, steps=None, on_change_merged=False):
    """Integration branches, autonomy 3, `max_changes` slots and a release step with a fake towncrier."""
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
    if wip is not None:
        text = text.replace("[general]\n", f"[general]\nwip_limit = {wip}\n", 1)
    toml.write_text(
        text
        + "\n[candidates]\nautonomy = 3\n"
        + ("on_change_merged = true\n" if on_change_merged else "")
        + f"\n[repos.{REPO}.pipeline]\nsteps = {json.dumps(steps or STEPS)}\n"
        + 'validate_command = "true {change}"\nrelease_branch = "main"\n'
        + f"max_changes = {max_changes}\n",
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


def _fragment(ws, name, candidate=None):
    """The change's changelog fragment, committed on its integration branch before it merges."""
    branch = _state(ws)["specs"][f"{REPO}:openspec/changes/{name}"]["integration_branch"]
    work = ws.root / "frag-work"
    _git(ws, "worktree", "add", "-q", "--detach", str(work), branch)
    (work / "changelog.d").mkdir(exist_ok=True)
    (work / "changelog.d" / f"+{name}.added.md").write_text("A feature.\n", encoding="utf-8")
    if candidate:  # the archived proposal declares full coverage (decision beads-orch-bsw2)
        arch = work / "openspec" / "changes" / "archive" / f"2026-11-04-{name}"
        arch.mkdir(parents=True, exist_ok=True)
        (arch / "proposal.md").write_text(f"# {name}\n\nCoverage: {candidate} full\n", "utf-8")
    for args in (("add", "changelog.d", "openspec"), ("commit", "-qm", f"Fragment of {name}")):
        subprocess.run(
            ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
            cwd=work,
            check=True,
            capture_output=True,
        )
    new = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=work, check=True, capture_output=True, text=True
    ).stdout.strip()
    _git(ws, "worktree", "remove", "--force", str(work))
    _git(ws, "update-ref", f"refs/heads/{branch}", new)


def _epic(ws, change):
    return _state(ws)["specs"][f"{REPO}:openspec/changes/{change}"]["epic"]


def _ready(ws, change):
    return "ready-to-merge" in (ws.issues(REPO)[_epic(ws, change)].get("labels") or [])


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

    # Both changes are implemented through the loop; only the approval of the epics is held.
    _pump(ws, lambda: _ready(ws, "y") and _ready(ws, "z"))
    _fragment(ws, "y", y)
    _fragment(ws, "z", z)
    develop = _git(ws, "rev-parse", "develop")

    # z is approved first and merges first; its run closes only z's candidate and releases once.
    ws.approve_and_run(_epic(ws, "z"))
    assert ws.issues(REPO)[_epic(ws, "z")]["status"] == "closed"
    assert ws.issues(REPO)[_epic(ws, "y")]["status"] != "closed"
    assert _git(ws, "rev-parse", "develop") != develop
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
    ws.approve_and_run(_epic(ws, "y"))
    assert ws.issues(REPO)[_epic(ws, "y")]["status"] == "closed"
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

    # The changes merged in the opposite order of planning.
    merges = _git(ws, "log", "--first-parent", "--format=%s", "develop").splitlines()
    names = [c for m in reversed(merges) for c in "yz" if f"feature/{c}'" in m]
    assert names == ["z", "y"]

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


def _pump_logged(ws, seen, until, rounds=30):
    """`_pump`, collecting the output of every pass (the loop's log lines) in `seen`."""
    for _ in range(rounds):
        seen.append(ws.orch("run", "--once"))
        if until():
            return
    raise AssertionError(f"condition not reached; the pipeline is at {_entry(ws)}\n{seen[-1]}")


def _mini_change(ws, name="gate-fix", labels=None):
    """A mini change (`replan` record, work-limits REQ-574) that holds a slot; returns its epic."""
    extra = ["-l", labels] if labels else []
    epic = ws.bd(REPO, "create", f"Mini change {name}", "-t", "bug", "-p", "2", *extra)["id"]

    def put(s):
        s["specs"][f"{REPO}:replan/{epic}"] = {
            "format": "replan",
            "tickets": {},
            "tasks": {},
            "epic": epic,
            "integration": True,
        }

    _edit(ws, put)
    return epic


def _finish_mini_change(ws, epic):
    """The mini change merged: its epic is closed and its record is done, so its slot is free."""
    ws.bd(REPO, "close", epic)

    def done(s):
        s["specs"][f"{REPO}:replan/{epic}"]["done"] = True

    _edit(ws, done)


@pytest.mark.req("REQ-552", "REQ-553", "REQ-554", "REQ-555")
def test_req554_expedited_batch_is_planned_before_the_parked_one(workspace, monkeypatch, tmp_path):
    ws = _setup(workspace, max_changes=1, wip=1)
    seen: list[str] = []

    def go(until, rounds=30):
        _pump_logged(ws, seen, until, rounds)

    def logged(text):
        return "".join(seen).count(text)

    y, p, n = _candidate(ws, "for y"), _candidate(ws, "for p"), _candidate(ws, "expedited")
    _rank(ws, ("y", [y]), ("p", [p]))
    _request(ws, 1, "start")
    _plan_batch(ws, "y")
    go(lambda: _ready(ws, "y"))
    _fragment(ws, "y", y)
    seen.append(ws.approve_and_run(_epic(ws, "y")) or "")
    assert ws.issues(REPO)[_epic(ws, "y")]["status"] == "closed"

    # The run of p proposes at 0 of 1 in flight; a mini change then takes the only slot, and its
    # ticket in review makes the WIP limit of 1 hold new work.
    go(lambda: _proposal(ws, "p")[0] is not None)
    tid_p = _proposal(ws, "p")[0]
    mini = _mini_change(ws, labels="awaiting-review")
    held = ws.bd(  # ready work that the WIP hold keeps waiting
        REPO, "create", "Held work", "-t", "task", "-p", "2", "-l", "backlog,role:impl-simple"
    )["id"]
    go(lambda: "ready-to-merge" in (ws.issues(REPO)[tid_p].get("labels") or []))
    seen.append(ws.approve_and_run(tid_p) or "")
    go(lambda: _entry(ws)["message"].startswith("waiting for a change slot"))
    assert _entry(ws)["in_flight"] == []
    assert "1 of 1 in flight" in _entry(ws)["message"]
    assert _entry(ws)["parked"] == [] and _entry(ws)["proposal"]["change"] == "p"

    # An expedited candidate that no ranking holds: a ranking ticket starts despite the hold.
    result = tmp_path / "rank.json"
    batches = [
        {"name": "x", "candidates": [n], "size": "S", "blocked_by": [], "reason": "r"},
        {"name": "p", "candidates": [p], "size": "S", "blocked_by": [], "reason": "r"},
    ]
    result.write_text(
        json.dumps({"status": "done", "batches": batches, "housekeeping": []}), encoding="utf-8"
    )
    monkeypatch.setenv("FAKE_RANK_RESULT", str(result))
    assert f"Expedited {n}" in ws.orch("expedite", n)
    go(lambda: logged(f"expedited {n}, not in the ranking") > 0)
    assert (
        logged("new work waits: 1 in review, 0 queued")
        + logged("new work waits: 0 in review, 1 queued")
        > 0
    )

    # The ranking is stored, the run of p parks for the batch x, and x is proposed.
    go(lambda: _entry(ws)["parked"])
    assert logged("parked: batch p yields to expedited batch x") == 1
    assert [x["batch"] for x in _entry(ws)["parked"]] == ["p"]
    run_p = _entry(ws)["parked"][0]["run"]
    go(lambda: _proposal(ws, "x")[0] is not None)
    assert _entry(ws)["in_flight"] == []

    # x is planned over the limit (REQ-575) while the mini change holds the slot; p stays parked.
    tid_x = _proposal(ws, "x")[0]
    go(lambda: "ready-to-merge" in (ws.issues(REPO)[tid_x].get("labels") or []))
    seen.append(ws.approve_and_run(tid_x) or "")
    go(lambda: [x["name"] for x in _entry(ws)["in_flight"]] == ["x"])
    ws.bd(REPO, "close", held)
    _finish_mini_change(ws, mini)
    # p does not take the slot ahead of x: it is still parked, or its resumed run waits at plan
    entry = _entry(ws)
    assert [x["name"] for x in entry["in_flight"]] == ["x"]
    resumed = logged(f"resumed parked proposal {tid_p}")
    assert (resumed == 0) == ([x["batch"] for x in entry["parked"]] == ["p"])
    assert not [i for i, x in ws.issues(REPO).items() if x["title"].startswith("Plan p")]
    assert not [r for r in _runs(ws) if r["run"] == run_p and r["step"] == "plan"]
    if resumed:  # the resumed run waits at plan and names x as the in-flight change
        go(lambda: _entry(ws)["message"].startswith("waiting for a change slot"))
        entry = _entry(ws)
        assert [x["name"] for x in entry["in_flight"]] == ["x"]
        assert not [i for i, x in ws.issues(REPO).items() if x["title"].startswith("Plan p")]
        assert not [r for r in _runs(ws) if r["run"] == run_p and r["step"] == "plan"]
        assert entry["steps"][entry["index"]] == "plan"
        assert entry["message"].startswith("waiting for a change slot") and "x" in entry["message"]
    assert [x["title"] for x in ws.issues(REPO).values()].count("Propose p") == 1

    # After x merges, p resumes from its parked proposal and is planned.
    go(lambda: _ready(ws, "x"))
    _fragment(ws, "x", n)
    seen.append(ws.approve_and_run(_epic(ws, "x")) or "")
    go(lambda: [x["name"] for x in _entry(ws)["in_flight"]] == ["p"])
    assert logged(f"resumed parked proposal {tid_p}") >= 1
    assert _entry(ws)["parked"] == []


@pytest.fixture
def _python_bd(monkeypatch):
    """Only the Python fake `bd` reparents with `update --parent` (the Go fake cannot)."""
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")


@pytest.mark.req("REQ-572")
def test_req572_bug_batch_gets_the_freed_slot_end_to_end(workspace, _python_bd):
    ws = _setup(workspace, max_changes=1)
    seen: list[str] = []

    def go(until, rounds=30):
        _pump_logged(ws, seen, until, rounds)

    def logged(text):
        return "".join(seen).count(text)

    y, z = _candidate(ws, "for y"), _candidate(ws, "for z")
    _rank(ws, ("y", [y]), ("z", [z]))
    _request(ws, 1, "start")
    _plan_batch(ws, "y")

    # y merges; the run of z proposes at 0 of 1 in flight, then a mini change takes the only slot
    # and the plan (P2) waits for it.
    go(lambda: _ready(ws, "y"))
    _fragment(ws, "y", y)
    seen.append(ws.approve_and_run(_epic(ws, "y")) or "")
    assert ws.issues(REPO)[_epic(ws, "y")]["status"] == "closed"
    go(lambda: _proposal(ws, "z")[0] is not None)
    tid_z = _proposal(ws, "z")[0]
    mini = _mini_change(ws)
    go(lambda: "ready-to-merge" in (ws.issues(REPO)[tid_z].get("labels") or []))
    seen.append(ws.approve_and_run(tid_z) or "")
    go(lambda: _entry(ws)["message"].startswith("waiting for a change slot"))
    assert _entry(ws)["in_flight"] == []

    # A P1 bug batch with two members waits since later, as a stored bug-batch plan record.
    epic = ws.bd(REPO, "create", "Bug batch gate-output", "-t", "epic", "-p", "1")["id"]
    bugs = [
        ws.bd(
            REPO,
            "create",
            f"Gate output bug {n}",
            "-t",
            "bug",
            "-p",
            "1",
            "-l",
            "backlog,role:impl-simple",
            "-d",
            "Found while working on y.",
        )["id"]
        for n in ("one", "two")
    ]
    for b in bugs:
        ws.bd(REPO, "update", b, "--parent", epic)

    # The bug batch waits strictly later than z, so only priority can put it first.
    z_since = parse_time(_entry(ws)["slot_wait"]["since"])
    bug_since = utc_z(z_since + timedelta(seconds=1))
    assert parse_time(bug_since) > z_since

    def put(s):
        s["specs"][f"{REPO}:bug-batch/gate-output"] = {
            "format": "bugs",
            "tickets": {b: [] for b in bugs},
            "tasks": {},
            "epic": epic,
            "integration": True,
            "slot": "waiting",
            "slot_since": bug_since,
        }

    _edit(ws, put)
    seen.append(ws.orch("run", "--once"))
    for b in bugs:  # held while it waits
        assert not _state(ws)["tickets"].get(f"{REPO}:{b}", {}).get("branch")

    # The mini change merges: the next pass gives the slot to the P1 bug batch, not to the P2 plan.
    _finish_mini_change(ws, mini)
    go(lambda: logged("bug-batch/gate-output: change slot granted (1 of 1)") > 0)
    assert logged("bug-batch/gate-output: change slot granted (1 of 1)") == 1

    # The members start and build on the fix branch; z's plan keeps waiting.
    go(lambda: all(_state(ws)["tickets"].get(f"{REPO}:{b}", {}).get("branch") for b in bugs))
    assert _entry(ws)["steps"][_entry(ws)["index"]] == "plan"
    assert "waiting for a change slot: 1 of 1 in flight (bugs-gate-output)" in _entry(ws)["message"]
    assert not [i for i, x in ws.issues(REPO).items() if x["title"].startswith("Plan z")]

    # Only after the bug batch merges is z planned.
    go(lambda: "ready-to-merge" in ws.issues(REPO)[epic]["labels"])
    fix_log = _git(ws, "log", "--first-parent", "--format=%s", "fix/bugs-gate-output")
    assert fix_log.count("into fix/bugs-gate-output") == 2  # both members built on the fix branch
    assert not [i for i, x in ws.issues(REPO).items() if x["title"].startswith("Plan z")]
    ws.approve_and_run(epic)
    assert ws.issues(REPO)[epic]["status"] == "closed"
    go(lambda: any(x["name"] == "z" for x in _entry(ws)["in_flight"]))


def _plan_batch_logged(ws, seen, batch):
    """`_plan_batch`, collecting the log of every pass in `seen`."""
    _pump_logged(ws, seen, lambda: _proposal(ws, batch)[0] is not None)
    tid = _proposal(ws, batch)[0]
    _pump_logged(ws, seen, lambda: "ready-to-merge" in (ws.issues(REPO)[tid].get("labels") or []))
    seen.append(ws.approve_and_run(tid) or "")
    _pump_logged(ws, seen, lambda: any(x["name"] == batch for x in _entry(ws)["in_flight"]))


@pytest.mark.req("REQ-577", "REQ-368")
def test_req577_skipped_propose_then_free_slot_run(workspace, monkeypatch, tmp_path):
    ws = _setup(workspace, on_change_merged=True)
    seen: list[str] = []

    def logged(text):  # runs that logged `text` (a line may show up more than once per run)
        return len(set(re.findall(rf"run (\S+) {re.escape(text)}", "".join(seen))))

    y, z, w = (_candidate(ws, f"for {n}") for n in "yzw")
    v = _candidate(ws, "for v")
    _rank(ws, ("y", [y]), ("z", [z]), ("w", [w]))
    # the newer ranking (stored when y merges) puts v ahead of w
    batches = [
        {"name": n, "candidates": [c], "size": "S", "blocked_by": [], "reason": "r"}
        for n, c in (("v", v), ("w", w), ("z", z))
    ]
    result = tmp_path / "rank.json"
    result.write_text(
        json.dumps({"status": "done", "batches": batches, "housekeeping": []}), encoding="utf-8"
    )
    monkeypatch.setenv("FAKE_RANK_RESULT", str(result))
    _request(ws, 1, "start")
    _plan_batch_logged(ws, seen, "y")
    _plan_batch_logged(ws, seen, "z")
    assert [x["name"] for x in _entry(ws)["in_flight"]] == ["y", "z"]
    _pump_logged(ws, seen, lambda: _ready(ws, "y"))
    _fragment(ws, "y", y)
    mini = _mini_change(ws)  # opened over the limit: 3 units, max_changes = 2
    early_before = logged("started for a free change slot")

    # y merges: 2 of 2 changes in flight (z and the mini change), so its run skips propose.
    seen.append(ws.approve_and_run(_epic(ws, "y")) or "")
    assert ws.issues(REPO)[_epic(ws, "y")]["status"] == "closed"
    _pump_logged(ws, seen, lambda: _entry(ws)["state"] == "done" and not _entry(ws)["queue"])
    assert logged("skips propose: 2 of 2 changes in flight (") == 1
    assert _entry(ws)["skipped_propose"] is True
    assert _proposal(ws, "w")[0] is None

    # The ranking changes while the mini change holds the slot; wait until it is stored.
    _pump_logged(
        ws,
        seen,
        lambda: [b["name"] for b in _state(ws)["candidates"].get("batches", [])][:1] == ["v"],
    )
    assert _proposal(ws, "v")[0] is None and _proposal(ws, "w")[0] is None

    # Nothing starts at full slots, however many passes run.
    for _ in range(3):
        seen.append(ws.orch("run", "--once"))
    assert logged("started for a free change slot") == early_before
    assert _proposal(ws, "w")[0] is None

    # The mini change ends: a run for the free slot starts and proposes from the ranking.
    _finish_mini_change(ws, mini)
    _pump_logged(ws, seen, lambda: _proposal(ws, "v")[0] is not None)
    assert logged("started for a free change slot: 1 of 2") == early_before + 1
    titles = [x["title"] for x in ws.issues(REPO).values()]
    assert titles.count("Propose v") == 1 and "Propose w" not in titles
    _plan_batch_logged(ws, seen, "v")
    assert sorted(x["name"] for x in _entry(ws)["in_flight"]) == ["v", "z"]


@pytest.mark.req("REQ-580")
def test_req580_free_slot_run_does_not_release(workspace):
    ws = _setup(workspace, steps=["close-candidates", "propose", "plan", "release"])
    seen: list[str] = []
    y, z, w = (_candidate(ws, f"for {n}") for n in "yzw")
    _rank(ws, ("y", [y]), ("z", [z]), ("w", [w]))
    main = _git(ws, "rev-parse", "main")
    _request(ws, 1, "start")
    _plan_batch_logged(ws, seen, "y")
    _plan_batch_logged(ws, seen, "z")  # the run for a free slot plans z
    first, early = (x["run"] for x in _entry(ws)["in_flight"])
    assert _entry(ws)["early"] is True and _entry(ws)["run"] == early
    _pump_logged(ws, seen, lambda: _entry(ws)["state"] == "done")
    text = "".join(seen)
    assert f"run {early} skips release: no change merge in this run" in text
    assert _git(ws, "tag", "--list", "v*").split() == ["v0.1.0"]
    assert _git(ws, "rev-parse", "main") == main

    # The next change merge's run releases as before.
    _pump_logged(ws, seen, lambda: _ready(ws, "y"))
    _fragment(ws, "y", y)
    seen.append(ws.approve_and_run(_epic(ws, "y")) or "")
    _plan_batch_logged(ws, seen, "w")
    run_y = next(x["run"] for x in _entry(ws)["in_flight"] if x["name"] == "w")
    _pump_logged(ws, seen, lambda: _entry(ws)["state"] == "done")
    assert f"run {run_y} skips release" not in "".join(seen)
    releases = [x for x in _runs(ws) if x["step"] == "release" and x["outcome"] == "done"]
    assert run_y in [x["run"] for x in releases]
    assert _git(ws, "tag", "--list", "v*").split() == ["v0.1.0", "v0.2.0"]
    assert _git(ws, "rev-parse", "main") != main
