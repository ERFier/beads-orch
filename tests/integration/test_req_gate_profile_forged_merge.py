"""REQ-337 (HJ5): merge-or-hold decides alike under both host names (home: dispatch).

Split from test_req_gate_profile_forged.py (REQ-761): the case drives the merge queue of
`app.loop.merges`.
"""

from __future__ import annotations

import pytest

from beads_orch.app import gitops
from beads_orch.app.loop import merges
from beads_orch.platform import schedule
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_req_approval_head import (
    DB as APPROVAL_DB,
)
from tests.integration.test_req_approval_head import (
    _commit_on_branch,
    _entry,
)
from tests.integration.test_req_approval_head import env as approval_env  # noqa: F401  (fixture)
from tests.integration.test_req_merge_mechanics import g

pytestmark = pytest.mark.component("dispatch")


@pytest.mark.req("REQ-337")
def test_req337_hj5_merge_or_hold_is_the_same_under_both_host_names(approval_env, monkeypatch):  # noqa: F811
    """The production merge-or-hold path decides alike whatever `[host] name` says."""
    ae = approval_env
    machine = ae.tmp / "machine.toml"
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    files = {"auto": "README", "human": "docs/adr/0099-x.md"}  # automatic merge, ADR hold

    def run(name):
        machine.write_text(f'[host]\nname = "{name}"\n', encoding="utf-8")
        schedule.reset()
        before = len(ae.merges)
        seen = {}
        for kind, path in files.items():
            tid = ae.ws.bd(
                APPROVAL_DB, "create", f"{kind} {name}", "-t", "task", "-l", "role:impl-simple"
            )["id"]
            branch = f"feature/{kind}-{name}"
            g(ae.repo, "branch", branch, "develop")
            _commit_on_branch(ae.repo, branch, ae.tmp / f"seed-{kind}-{name}", path, f"{name}\n")
            ticket_repo(ae.s).put(ticket_repo(ae.s).ticket(APPROVAL_DB, tid).evolve(branch=branch))
            gitops.merge_or_hold(APPROVAL_DB, gitops.issue(APPROVAL_DB, tid), ae.s)
            merges._merge_pending_ready(ae.s)  # merges happen only in the merge queue
            entry = _entry(ae, tid)
            seen[kind] = (
                "ready-to-merge" in gitops.issue(APPROVAL_DB, tid)["labels"],
                entry["human"],
                entry["score"],
                sorted(entry["rules"]),
                [m[0] for m in ae.merges[before:]].count(branch),
            )
        return seen

    try:
        alpha, beta = run("alpha"), run("beta")
    finally:
        schedule.reset()
    assert alpha == beta
    assert alpha["auto"][:2] == (False, False) and alpha["auto"][4] == 1  # merged
    assert alpha["human"][:2] == (True, True) and alpha["human"][4] == 0  # held for approval
