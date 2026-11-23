"""An expedited unit goes first in its target's merge queue (real repo, fake `bd`)."""

from __future__ import annotations

import pytest

from beads_orch.adapters.beads.bd import label_add
from beads_orch.app.loop import merges
from beads_orch.platform.config import C
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_req_approval_head import (
    DB,
    _commit_on_branch,
    env,  # noqa: F401
    g,
)

pytestmark = pytest.mark.component("dispatch")


def _unit(e, priority, name):
    tid = e.ws.bd(DB, "create", name, "-t", "task", "-l", "role:impl-simple", "-p", str(priority))[
        "id"
    ]
    branch = f"feature/{name}"
    g(e.repo, "branch", branch, "develop")
    _commit_on_branch(e.repo, branch, e.tmp / f"seed-{name}", f"{name}.txt", name)
    ticket_repo(e.s).put(ticket_repo(e.s).ticket(DB, tid).evolve(branch=branch))
    label_add(DB, tid, "ready-to-merge")
    return tid, branch


@pytest.mark.parametrize("expedite", [False, True], ids=["bd-order", "expedited-first"])
def test_merge_pass_merges_the_expedited_p2_before_the_older_p1(env, expedite):  # noqa: F811
    C.repos[DB]["require_approval"] = False
    _, older = _unit(env, 1, "older")
    late, expedited = _unit(env, 2, "late")
    if expedite:
        env.s["expedited"] = [{"db": DB, "kind": "ticket", "id": late, "since": "x"}]
    merges._merge_pending_ready(env.s)
    order = [b for b, _ in env.merges]
    assert order == ([expedited, older] if expedite else [older, expedited])
