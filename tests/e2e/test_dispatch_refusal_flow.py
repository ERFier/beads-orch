"""A stale agent hold never keeps a ready ticket from starting (ae84).

The hold lives in process memory, so the sequence runs in this process with `loop.run(once=True)`
passes (a `run --once` subprocess would forget it). Pass 1: the pipeline is at a `command:` step
while an agent run is going (`pool.agent_jobs_running` is 1), so the real `_agent_hold_wait` sets
the hold. Then the pipeline moves on to `plan`, which waits for a change slot (every slot in
flight) while another change ticket is needs-human. Pass 2 must start the ready ticket, log the
dropped hold and leave no dispatch-refusal.json.

Verified by hand to FAIL when `pipeline.sweep_agent_holds` is monkeypatched to return [] before
pass 2 (no "dropped a stale agent block" line, the hold is only released later by the plan tick);
that variant is not committed.
"""

from __future__ import annotations

from beads_orch import loop, pipeline, pool
from beads_orch.config import C
from tests.e2e.test_pipeline_parallel import REPO, _entry, _setup
from tests.e2e.test_pipeline_propose import _edit

STEPS = ["command:gate", "propose", "plan"]


def _seed_plan_waiting(s):
    s["specs"] = {f"{REPO}:openspec/changes/{n}": {"done": False, "tickets": {}} for n in "ab"}
    e = s["pipeline"][REPO]
    e["index"], e["state"], e["early"] = 2, "running", True
    e["proposal"] = {
        "change": "y",
        "folder": "openspec/changes/y",
        "batch": "y",
        "candidates": [],
        "ticket": "t",
    }
    e["in_flight"] = [
        {
            "name": n,
            "key": f"{REPO}:openspec/changes/{n}",
            "change_ticket": None,
            "plan": f"{REPO}-9{n}",
            "run": "abcdef012345",
        }
        for n in "ab"
    ]


def test_dispatch_stale_hold_of_a_plan_step_does_not_stop_a_ready_ticket(
    workspace, monkeypatch, capsys
):
    ws = _setup(workspace)
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8").replace(
        'steps = ["close-candidates", "release", "propose", "plan"]',
        f"steps = {STEPS!r}".replace("'", '"'),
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

    # pass 1: the command step must wait for a running agent run, which sets the hold
    _edit(ws, lambda s: s["pipeline"][REPO].update(steps=STEPS, index=0, state="running"))
    with monkeypatch.context() as m:
        m.setattr(pool, "agent_jobs_running", lambda: 1)
        loop.run(once=True)
    assert (REPO, pipeline.CHANGE) in pipeline._agent_hold
    assert _entry(ws)["state"] == "waiting"

    # the pipeline now waits at plan for a change slot, another change ticket needs a human
    blocked = ws.bd(REPO, "create", "Blocked", "-t", "task", "-l", "role:impl-simple", "-d", "d")
    ws.bd(REPO, "update", blocked["id"], "--status", "blocked", "-l", "needs-human")
    tid = ws.bd(
        REPO, "create", "Ready", "-t", "task", "-l", "role:impl-simple", "-d", "TEST: true"
    )["id"]
    _edit(ws, _seed_plan_waiting)
    capsys.readouterr()

    # pass 2
    loop.run(once=True)
    out = capsys.readouterr().out
    assert "waiting for a change slot" in str(_entry(ws).get("message"))
    assert "dispatch: dropped a stale agent block" in out
    assert ws.issues(REPO)[tid]["status"] != "open"  # it was started
    assert not (C.data / "dispatch-refusal.json").exists()
    assert pipeline.agent_block_reason() is None
