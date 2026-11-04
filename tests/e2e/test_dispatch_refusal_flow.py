"""A stale agent hold never keeps a ready ticket from starting (ae84).

The hold lives in process memory, so both passes run in this process (`loop.run(once=True)`; a
`run --once` subprocess would forget it). What is real: the `command:gate` step sets the hold
through `_agent_hold_wait`, the ready ticket is dispatched by the loop, `plan` really waits for a
change slot (both slots hold a change ticket, one needs-human), and `release_agent_hold` is NOT
disabled.

What is seeded: pass 1 patches `pool.agent_jobs_running` to 1, because one pass offers the
pipeline tick before ticket jobs and a once-pass drains all jobs, so no real agent run is going
when the command step ticks. The normal command->plan move releases the hold in `_tick_repo`, so
the leak (a pipeline that reached plan with no tick releasing its hold) is made by editing the
entry's step index between the passes. The only thing then dropping the hold is
`sweep_agent_holds`, so the test FAILS (no log line) when that is monkeypatched to
`lambda s, owned: []` (verified by hand; the failing variant is not committed).
"""

from __future__ import annotations

import json

from beads_orch import loop, pipeline, pool
from beads_orch.config import C
from tests.e2e.test_pipeline_parallel import REPO, _entry, _git, _setup
from tests.e2e.test_pipeline_propose import _edit

STEPS = ["command:gate", "propose", "plan"]


def _changes(ws):
    """Two planned changes in flight with a real change ticket each; the first needs a human."""
    tickets = [ws.bd(REPO, "create", f"Change {n}", "-t", "task", "-d", "d")["id"] for n in "ab"]
    ws.bd(REPO, "update", tickets[0], "--status", "blocked")
    ws.bd(REPO, "label", "add", tickets[0], "needs-human")
    folder = ws.root / REPO / "openspec" / "changes" / "y"
    folder.mkdir(parents=True)
    (folder / "proposal.md").write_text("y\n", encoding="utf-8")
    _git(ws, "add", "openspec")
    _git(ws, "commit", "-qm", "Propose y")
    _git(ws, "update-ref", "refs/heads/develop", "HEAD")  # the proposal is merged
    proposal = ws.bd(REPO, "create", "Proposal", "-t", "task", "-d", "d")["id"]
    ws.bd(REPO, "close", proposal)

    def put(s):
        s["specs"] = {f"{REPO}:openspec/changes/{n}": {"done": False, "tickets": {}} for n in "ab"}
        e = s["pipeline"][REPO]
        e["steps"], e["index"], e["state"], e["early"] = STEPS, 0, "running", True
        e["proposal"] = {
            "change": "y",
            "folder": "openspec/changes/y",
            "batch": "y",
            "candidates": [],
            "ticket": proposal,
        }
        e["in_flight"] = [
            {
                "name": n,
                "key": f"{REPO}:openspec/changes/{n}",
                "change_ticket": t,
                "plan": f"{REPO}-9{n}",
                "run": "abcdef012345",
            }
            for n, t in zip("ab", tickets, strict=True)
        ]

    _edit(ws, put)
    return tickets


def test_dispatch_stale_hold_of_a_plan_step_does_not_stop_a_ready_ticket(
    workspace, monkeypatch, capsys
):
    ws = _setup(workspace)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8").replace(
        'steps = ["close-candidates", "release", "propose", "plan"]',
        f"steps = {json.dumps(STEPS)}",
    )
    toml.write_text(
        text + '\n[repos.csaf-toolkit.pipeline.commands]\ngate = "true"\n', encoding="utf-8"
    )
    C.__init__()
    C.load(toml)
    monkeypatch.chdir(ws.sys)
    monkeypatch.setattr(loop, "all_dbs", lambda: [REPO])
    monkeypatch.setattr(pipeline, "all_dbs", lambda: [REPO])
    pipeline.release_agent_hold()
    blocked, _ = tickets = _changes(ws)
    tid = ws.bd(
        REPO, "create", "Ready", "-t", "task", "-l", "role:impl-simple", "-d", "TEST: true"
    )["id"]
    refusal = C.data / "dispatch-refusal.json"

    # pass 1: the command step must wait for a running agent run, so it sets the hold
    with monkeypatch.context() as m:
        m.setattr(pool, "agent_jobs_running", lambda: 1)
        loop.run(once=True)
    assert (REPO, pipeline.CHANGE) in pipeline._agent_hold
    assert _entry(ws)["state"] == "waiting"
    assert ws.issues(REPO)[tid]["status"] == "open"
    assert json.loads(refusal.read_text())["ticket"] == tid

    # the pipeline reaches plan without a tick of its own releasing the hold (the leak)
    def to_plan(s):
        e = s["pipeline"][REPO]
        e["index"], e["state"], e["message"] = 2, "running", ""

    _edit(ws, to_plan)

    # pass 2: the sweep drops the hold before the pipeline tick; the ready ticket starts
    capsys.readouterr()
    loop.run(once=True)
    out = capsys.readouterr().out
    assert "dispatch: dropped a stale agent block: hold of csaf-toolkit" in out
    assert ws.issues(REPO)[tid]["status"] != "open"  # it was started
    assert "needs-human" in ws.issues(REPO)[blocked]["labels"]
    assert "waiting for a change slot: 2 of 2 in flight" in str(_entry(ws).get("message"))
    assert not refusal.exists()
    assert pipeline.agent_block_reason() is None
    assert all(ws.issues(REPO)[t]["status"] != "closed" for t in tickets)
