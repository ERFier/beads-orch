"""REQ-428: a threat from the security review of a change's ticket is filed below its epic."""

from __future__ import annotations

import pytest

from beads_orch import gitops, kinds
from beads_orch.config import C, base_of
from tests.e2e.test_flow_change_integration import _configure
from tests.e2e.test_req_single_repo_followups import _threat_tickets

REPO = "csaf-toolkit"
KEY = f"{REPO}:openspec/changes/x"
SECURITY = ("role:security-arch", "branch:docs", "change:x")


@pytest.mark.parametrize(
    ("threat", "member", "merge", "expect"),
    [
        ({"threat": "a"}, True, None, "below"),
        ({"threat": "a", "pre_existing": True}, True, None, "top"),
        ({"threat": "a", "pre_existing": "yes"}, True, None, "below"),
        ({"threat": "a"}, False, None, "top"),
        ({"threat": "a", "system": True}, True, None, "system"),
        ({"threat": "a"}, True, "pending", "top"),
    ],
    ids=["member", "pre-existing", "not-true", "outside", "system", "merge-started"],
)
def test_req428_threat_routing(workspace, threat, member, merge, expect):
    ws = workspace()
    _configure(ws)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    epic = ws.bd(REPO, "create", "Change x", "-t", "epic", "-l", "change:x,security-sensitive")[
        "id"
    ]
    below = ws.bd(REPO, "create", "Impl", "--parent", epic)["id"]
    tid = below if member else ws.bd(REPO, "create", "Other")["id"]
    rec = {"integration": True, "epic": epic, "tickets": {below: {}}}
    if merge:
        rec["change_merge"] = merge
    s = {"specs": {KEY: rec}}
    kinds._file_new_threats(REPO, "r1", tid, {"priority": 2}, {"new_threats": [threat]}, s)
    if expect == "system":
        (found,) = _threat_tickets(ws, "sys")
        assert "role:system-security-arch" in found["labels"]
        assert not [x for x in _threat_tickets(ws, REPO)]
    else:
        (found,) = _threat_tickets(ws, REPO)
    labels = set(found["labels"])
    assert "security-sensitive" not in labels
    if expect == "below":
        assert found["id"].startswith(f"{epic}.")
        assert labels == set(SECURITY)
        assert gitops.ticket_base(REPO, {"id": found["id"]}, s) == "feature/x"
    else:
        assert not found["id"].startswith(f"{epic}.")
        assert not any(x.startswith("change:") for x in labels)
        if expect == "top":
            assert gitops.ticket_base(REPO, {"id": found["id"]}, s) == base_of(REPO)
