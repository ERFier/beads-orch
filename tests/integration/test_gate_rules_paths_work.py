"""REQ-31 (f): the attempt diff of `process_work` uses the full ref (home: dispatch).

Split from test_gate_rules_paths.py (REQ-761): the case drives `app.kinds.work.process_work`.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters.git import ops as git_ops
from beads_orch.app import gate as gates
from beads_orch.app.agents import Part
from beads_orch.app.gitops import C
from beads_orch.app.kinds import work
from tests.integration import test_gate_rules_paths as base
from tests.kinds_modules import patch_kinds

pytestmark = pytest.mark.component("dispatch")

env = base.env
g, ran, rule, ticket = base.g, base.ran, base.rule, base.ticket


@pytest.mark.req("REQ-31")
def test_req31_f_attempt_diff_uses_full_ref(env):
    """process_work commits the agent's change, then diffs against refs/heads/<merge_base>."""
    env.cmds["gate_rules"] = [rule("docs", ["docs/**"], f"echo docs >> {env.marker}")]
    ticket(env, "t2", ["docs/a.md"], checkout=True)
    g(env.repo, "tag", "develop", "HEAD")  # a short `develop` would name this tag, an empty diff
    mp, repo = env.mp, env.repo
    mp.setattr(C, "tools", {}, raising=False)
    seen: dict = {}

    def agent(*a, **k):
        (repo / "docs").mkdir(exist_ok=True)
        (repo / "docs" / "new.md").write_text("new\n")  # left uncommitted on purpose
        assert g(repo, "status", "--porcelain")
        return True, {"status": "done", "summary": "s"}, {"kind": "ok", "tool": "t"}

    real = git_ops.sh

    def spy(cmd, *a, **k):
        if list(cmd[:2]) == ["git", "diff"]:
            seen.setdefault("diffs", []).append(list(cmd))
            seen["head_has_file"] = g(repo, "ls-tree", "-r", "--name-only", "HEAD")
            seen["status"] = g(repo, "status", "--porcelain")
        return real(cmd, *a, **k)

    mp.setattr(gate_adapter, "sh", spy)
    from contextlib import nullcontext

    stubs = {
        "_select_tool": lambda *a, **k: "t",
        "ticket_worktree": lambda *a, **k: (repo, "feature/t2"),
        "set_status": lambda *a, **k: None,
        "claimed": lambda *a, **k: True,
        "ticket_base": lambda *a, **k: "develop",
        "resolution_of": lambda *a, **k: None,
        "base_of": lambda db: "develop",
        "sync_with_base": lambda *a, **k: True,
        "reference_lease": lambda *a, **k: nullcontext((None, [])),
        "render": lambda *a, **k: "p",
        "render_parts": lambda *a, **k: [Part("", "role-prompt", "p")],
        "ticket_context_parts": lambda *a, **k: [Part("", "ticket", "")],
        "ticket_context": lambda *a, **k: "",
        "_earlier_attempt": lambda *a, **k: "",
        "run_agent": agent,
        "note_run": lambda rec, meta: rec,
        "route_questions": lambda *a, **k: False,
        "handle_unavailable": lambda *a, **k: False,
        "_questions": lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
        "ensure_base": lambda *a, **k: ("ok", []),
        "_plan_mitigations": lambda *a, **k: None,
        "merge_or_hold": lambda *a, **k: seen.update(merged=True),
        "emit": lambda *a, **k: None,
        "log": lambda *a, **k: None,
    }
    for n, v in stubs.items():
        patch_kinds(mp, n, v)
    mp.setattr(gates, "note_gate_commit", lambda *a, **k: None)
    i = {"id": "t2", "title": "T", "description": "", "labels": []}
    work.process_work("db", i, "impl", {"run_tests": True, "review_role": ""}, env.s)
    assert seen.get("merged")
    assert any("refs/heads/develop...HEAD" in a for d in seen["diffs"] for a in d)
    assert not any(
        "develop...HEAD" in a and "refs/heads/" not in a for d in seen["diffs"] for a in d
    )
    assert "docs/new.md" in seen["head_has_file"].splitlines()  # committed before the diff
    assert seen["status"] == ""
    assert ran(env) == ["docs"]
    assert "t2: gate rules docs chosen for 2 changed paths" in env.lines
