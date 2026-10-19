"""The propose, approve-proposal and plan steps end to end with the fakes (REQ-155 to REQ-157)."""

from __future__ import annotations

import json
import subprocess

import pytest

pytestmark = [pytest.mark.req(r) for r in ("REQ-155", "REQ-156", "REQ-157")]

REPO = "csaf-toolkit"
STEPS = ["propose", "approve-proposal", "plan"]
ROLES = """
[roles.propose]
level = "repo"
kind = "work"
tool = "fake"
prompt = "proposer.md"
review_role = "review"

[roles.rank]
level = "system"
kind = "rank"
tool = "fake"
prompt = "ranker.md"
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


def _setup(workspace, steps=STEPS, autonomy=0, repo_extra=""):
    ws = workspace(extra_roles=ROLES)
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + f"\n[candidates]\nautonomy = {autonomy}\n"
        + f"\n[repos.{REPO}.pipeline]\nsteps = {json.dumps(steps)}\nvalidate_command = "
        + '"true {change}"\n'
        + repo_extra,
        encoding="utf-8",
    )
    (ws.root / REPO / "openspec").mkdir()
    (ws.root / REPO / "openspec" / "README.md").write_text("specs\n", encoding="utf-8")
    _git(ws, "add", ".")
    _git(ws, "commit", "-qm", "Add openspec")
    ws.orch("run", "--once")  # first sight: the pipeline primes its state
    return ws


def _state(ws):
    return json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))


def _edit(ws, fn):
    s = _state(ws)
    fn(s)
    (ws.sys / ".orchestra" / "state.json").write_text(json.dumps(s), encoding="utf-8")


def _candidate(ws, title, *labels):
    lbls = ",".join(("openspec-candidate", *labels))
    return ws.bd(REPO, "create", title, "-t", "task", "-d", "d", "-p", "2", "-l", lbls)["id"]


def _rank(ws, *batches):
    def put(s):
        s["candidates"] = {
            "v": 1,
            "ticket": "rank-1",
            "batches": [
                {"name": n, "candidates": ids, "size": "M", "blocked_by": [], "reason": ""}
                for n, ids in batches
            ],
            "where": {i: REPO for _, ids in batches for i in ids},
        }

    _edit(ws, put)


def _request(ws, n, batch=None):
    key = f"{REPO}:20261019T12000{n}000000Z:abcdef0{n}"
    req = {
        "db": REPO,
        "action": "start",
        "batch": batch,
        "step": None,
        "at": "2026-10-19T12:00:00Z",
    }
    _edit(ws, lambda s: s.setdefault("pipeline_requests", {}).__setitem__(key, req))


def _bd_log(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def _titled(ws, prefix):
    return {i: x for i, x in ws.issues(REPO).items() if x["title"].startswith(prefix)}


def _proposal(ws):
    found = _titled(ws, "Propose ")
    return next(iter(found.items())) if found else (None, None)


def _pump(ws, until, rounds=12):
    for _ in range(rounds):
        ws.orch("run", "--once")
        if until():
            return
    raise AssertionError("condition not reached")


def _labels(ws, tid):
    return ws.issues(REPO)[tid].get("labels") or []


def _entry(ws):
    return _state(ws)["pipeline"][REPO]


def test_human_chooses_the_batch_then_proposal_waits_for_approve_then_plan(
    workspace, monkeypatch, tmp_path
):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = _setup(workspace)
    a, b = _candidate(ws, "first"), _candidate(ws, "second")
    _rank(ws, ("role-routing", [a, b]))
    ws.orch("run", "--once")
    _request(ws, 1)
    ws.orch("run", "--once")
    assert _entry(ws)["message"] == "waiting for orch pipeline start <batch>"
    assert _proposal(ws)[0] is None

    _request(ws, 2, "role-routing")
    ws.orch("run", "--once")
    tid, t = _proposal(ws)
    assert t["title"] == "Propose role-routing"
    assert {"role:propose", "branch:docs"} <= set(t["labels"])
    created = [r["argv"] for r in _bd_log(log) if r["argv"][:2] == ["create", t["title"]]]
    assert [x[x.index("-l") + 1] for x in created] == ["role:propose,branch:docs"]
    assert t["priority"] == 2
    assert _entry(ws)["proposal"]["candidates"] == [a, b]
    assert _state(ws)["tickets"][f"{REPO}:{tid}"]["human_approval"] == "approve-proposal"

    _pump(ws, lambda: "ready-to-merge" in _labels(ws, tid))
    ws.orch("run", "--once")
    assert not any(x["title"].startswith("Plan:") for x in ws.issues(REPO).values())
    assert _entry(ws)["steps"][_entry(ws)["index"]] == "approve-proposal"
    assert _entry(ws)["message"] == f"waiting for orch approve {tid}"
    folder = "openspec/changes/role-routing"
    assert _git(ws, "ls-tree", "--name-only", "develop", "--", folder) == ""

    ws.bd(REPO, "label", "add", b, "role:x")
    ws.orch("approve", tid)
    _pump(ws, lambda: _titled(ws, "Plan:"))
    assert _git(ws, "ls-tree", "--name-only", "develop", "--", folder) == folder
    plan_id = next(iter(_titled(ws, "Plan:")))
    notes = {i: x.get("notes") or "" for i, x in ws.issues(REPO).items()}
    assert f"Planned in {folder}: plan ticket {plan_id}" in notes[a]
    assert "Planned in" not in notes[b]
    assert _entry(ws)["plan"] == plan_id
    assert _entry(ws)["proposed"][0]["change"] == "role-routing"


def test_level_3_proposes_the_top_batch_without_a_request(workspace):
    ws = _setup(workspace, autonomy=3)
    a, b = _candidate(ws, "first"), _candidate(ws, "second")
    _rank(ws, ("top", [a]), ("later", [b]))
    ws.orch("run", "--once")
    _request(ws, 1)
    ws.orch("run", "--once")
    ws.orch("run", "--once")
    _, t = _proposal(ws)
    assert t["title"] == "Propose top"
    assert _entry(ws)["batch"] == "top"


def test_level_3_without_batch_waits_with_the_reason(workspace):
    ws = _setup(workspace, autonomy=3)
    ws.orch("run", "--once")
    _request(ws, 1)
    ws.orch("run", "--once")
    assert _entry(ws)["message"] == "no candidate ranking yet"


def test_req156_d_a_ready_label_by_someone_else_does_not_approve(workspace):
    ws = _setup(workspace)
    a = _candidate(ws, "first")
    _rank(ws, ("b", [a]))
    ws.orch("run", "--once")
    _request(ws, 1, "b")
    ws.orch("run", "--once")
    tid, _ = _proposal(ws)
    ws.bd(REPO, "label", "add", tid, "ready-to-merge")
    for _ in range(4):
        ws.orch("run", "--once")
    assert _entry(ws)["steps"][_entry(ws)["index"]] in ("propose", "approve-proposal")
    assert _git(ws, "ls-tree", "--name-only", "develop", "--", "openspec/changes/b") == ""
    assert not _titled(ws, "Plan:")


def test_req156_c_a_proposal_closed_by_hand_holds(workspace):
    ws = _setup(workspace)
    a = _candidate(ws, "first")
    _rank(ws, ("b", [a]))
    ws.orch("run", "--once")
    _request(ws, 1, "b")
    ws.orch("run", "--once")
    tid, _ = _proposal(ws)
    ws.bd(REPO, "close", tid, "--reason", "by hand")
    ws.orch("run", "--once")
    e = _entry(ws)
    assert e["state"] == "held"
    assert e["hold"]["reason"] == f"proposal {tid} closed, but openspec/changes/b is not on develop"


def test_req156_e_a_planted_ticket_is_not_the_proposal(workspace):
    ws = _setup(workspace)
    a = _candidate(ws, "first")
    _rank(ws, ("b", [a]))
    planted = ws.bd(
        REPO, "create", "Propose b", "-t", "task", "-d", "x", "-p", "2", "-l", "role:propose"
    )["id"]
    ws.bd(REPO, "close", planted, "--reason", "closed")
    ws.orch("run", "--once")
    _request(ws, 1, "b")
    ws.orch("run", "--once")
    assert _entry(ws)["proposal"]["ticket"] != planted


def test_req156_f_changes_outside_the_folder_need_a_human(workspace, monkeypatch):
    monkeypatch.setenv("FAKE_PROPOSE_EXTRA", "src/x.py")
    ws = _setup(workspace, steps=["propose", "plan"])
    a = _candidate(ws, "first")
    _rank(ws, ("b", [a]))
    base = _git(ws, "rev-parse", "develop")
    ws.orch("run", "--once")
    _request(ws, 1, "b")
    ws.orch("run", "--once")
    tid, _ = _proposal(ws)
    _pump(ws, lambda: "ready-to-merge" in _labels(ws, tid))
    out = ws.orch("approve", tid, check=False) + ws.orch("run", "--once")
    assert "needs-human" in _labels(ws, tid)
    assert _git(ws, "rev-parse", "develop") == base
    assert "proposal changes src/x.py outside openspec/changes/b" in out


def test_without_approve_proposal_propose_waits_for_the_merge_itself(workspace):
    ws = _setup(workspace, steps=["propose", "plan"])
    a = _candidate(ws, "first")
    _rank(ws, ("b", [a]))
    ws.orch("run", "--once")
    _request(ws, 1, "b")
    ws.orch("run", "--once")
    tid, _ = _proposal(ws)
    assert "human_approval" not in _state(ws)["tickets"].get(f"{REPO}:{tid}", {})
    _pump(ws, lambda: "ready-to-merge" in _labels(ws, tid))
    assert _entry(ws)["steps"][_entry(ws)["index"]] == "propose"
    ws.orch("approve", tid)
    _pump(ws, lambda: _titled(ws, "Plan:"))


def test_the_proposal_runs_before_new_work_under_the_wip_limit(workspace):
    from beads_orch import flow

    s = {"pipeline": {REPO: {"state": "running", "proposal": {"ticket": "p-1"}}}}
    assert flow.active_proposal(s, REPO)["ticket"] == "p-1"
    s["pipeline"][REPO]["proposal"] = {"ticket": "--all"}
    assert flow.active_proposal(s, REPO) is None


def test_an_existing_folder_holds_the_run_and_creates_no_ticket(workspace):
    ws = _setup(workspace)
    (ws.root / REPO / "openspec" / "changes" / "b").mkdir(parents=True)
    (ws.root / REPO / "openspec" / "changes" / "b" / "proposal.md").write_text("x\n")
    _git(ws, "add", ".")
    _git(ws, "commit", "-qm", "Add change b")
    a = _candidate(ws, "first")
    _rank(ws, ("b", [a]))
    _request(ws, 1, "b")
    ws.orch("run", "--once")
    assert _entry(ws)["hold"]["reason"] == "openspec/changes/b exists on develop"
    assert _proposal(ws)[0] is None


def test_a_repo_without_a_spec_layout_holds_the_run(workspace):
    ws = _setup(workspace)
    _git(ws, "rm", "-rq", "openspec")
    _git(ws, "commit", "-qm", "Drop openspec")
    a = _candidate(ws, "first")
    _rank(ws, ("b", [a]))
    _request(ws, 1, "b")
    ws.orch("run", "--once")
    assert _entry(ws)["hold"]["reason"] == f"no OpenSpec or Spec Kit layout in {REPO}"


def test_a_spec_kit_repo_needs_a_validate_command(workspace):
    ws = _setup(workspace)
    _git(ws, "rm", "-rq", "openspec")
    (ws.root / REPO / ".specify").mkdir()
    (ws.root / REPO / ".specify" / "x").write_text("x\n")
    _git(ws, "add", ".")
    _git(ws, "commit", "-qm", "Spec Kit")
    toml = ws.sys / "orch.toml"
    toml.write_text(toml.read_text().replace('validate_command = "true {change}"\n', ""))
    a = _candidate(ws, "first")
    _rank(ws, ("b", [a]))
    _request(ws, 1, "b")
    ws.orch("run", "--once")
    assert _entry(ws)["hold"]["reason"] == "validate_command is needed for Spec Kit proposals"
