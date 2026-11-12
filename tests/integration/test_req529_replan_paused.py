"""REQ-529: a replan refused on the all-paused path keeps the replanned work's ref (needs git)."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime, timedelta

from beads_orch import kinds
from beads_orch.adapters import git as agit
from beads_orch.adapters.git import ops
from beads_orch.app import gitops
from beads_orch.core import budget as core_budget
from beads_orch.platform.config import C

TOOLS = {"ta": {"cmd": ["x"], "provider": "pa", "context_tokens": 128000}}


def _boom(*a, **k):
    raise AssertionError("must not be reached")


def test_req529_replan_paused_refusal_keeps_the_ref(tmp_path, monkeypatch):
    def g(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    g("init", "-q", "-b", "develop")
    for k, v in (("user.name", "t"), ("user.email", "t@example.com")):
        g("config", k, v)
    g("commit", "-q", "--allow-empty", "-m", "base")
    g("checkout", "-q", "-b", "feature/x")
    g("commit", "-q", "--allow-empty", "-m", "work")
    monkeypatch.setattr("beads_orch.adapters.git.ops.ref_dir", lambda db: tmp_path)
    monkeypatch.setattr("beads_orch.app.gitops.ref_dir", lambda db: tmp_path)
    monkeypatch.setattr(agit, "ref_dir", lambda db: tmp_path)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    calls: list = []
    monkeypatch.setattr(C, "tools", TOOLS, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "snap", "/snap", raising=False)
    monkeypatch.setattr(kinds, "provider_of", lambda name: "pa")
    monkeypatch.setattr(core_budget, "core_tokens", lambda parts, tid: 15000)
    monkeypatch.setattr(kinds, "meta_prompt_parts", lambda *a, **k: [])
    monkeypatch.setattr(kinds, "needs_human", lambda db, tid, why: calls.append(("nh", why)))
    monkeypatch.setattr(kinds, "set_status", lambda db, tid, st: calls.append(("status", st)))
    monkeypatch.setattr(kinds, "ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr("beads_orch.adapters.specs.spec_ref", lambda *a, **k: None)
    for name in ("claimed", "run_agent"):
        monkeypatch.setattr(kinds, name, _boom)
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    s = {"paused": {"pa": {"until": until, "cls": "quota", "step": 0, "expired": False}}}
    s["tickets"] = {"db:t1": {"history": [], "branch": "feature/x"}}
    kinds.process_replan("db", {"id": "t1"}, "planner", {"kind": "replan", "tools": ["ta"]}, s)
    assert [c[0] for c in calls] == ["nh", "status"]
    assert "over the budget 50 KiB of tool ta" in calls[0][1]
    refs = ops.replanned_refs("db", "t1")
    assert [r for r, _ in refs] == ["refs/orch/replanned/t1/1"]  # kept, not lost with the refusal
    tip = gitops.git("rev-parse", "refs/heads/feature/x", cwd=tmp_path).stdout.strip()
    assert refs[0][1] == tip
