"""REQ-428: a threat from the security review of a change's ticket is filed below its epic."""

from __future__ import annotations

import pytest

from beads_orch.app import gitops, specs
from beads_orch.app.kinds import review
from beads_orch.platform.config import C, base_of
from tests.e2e.test_flow_change_integration import _configure
from tests.e2e.test_req_single_repo_followups import _threat_tickets

pytestmark = pytest.mark.component("change")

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
    review._file_new_threats(REPO, "r1", tid, {"priority": 2}, {"new_threats": [threat]}, s)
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


def _change(ws, *, labels="change:x", **extra):
    """A change record of change x with a closed planned ticket; (epic, member, s)."""
    ws = ws
    _configure(ws)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    epic = ws.bd(REPO, "create", "Change x", "-t", "epic", "-l", labels)["id"]
    member = ws.bd(REPO, "create", "Impl", "--parent", epic)["id"]
    ws.bd(REPO, "close", member)
    rec = {"integration": True, "format": "openspec", "epic": epic, "tickets": {member: {}}}
    rec.update(extra)
    return epic, member, {"specs": {KEY: rec}}


def _file(s, member, *entries):
    res = {"new_threats": list(entries)}
    review._file_new_threats(REPO, "r1", member, {"priority": 2}, res, s)


def test_req428_change_merge_waits_for_threat_ticket(workspace, capsys):
    ws = workspace()
    epic, member, s = _change(ws)
    _file(s, member, {"threat": "a"})
    (threat,) = _threat_tickets(ws, REPO)
    assert threat["id"].startswith(f"{epic}.")
    specs.sync_specs(s)
    assert f"waiting for open tickets below {epic}: {threat['id']}" in capsys.readouterr().out
    rec = s["specs"][KEY]
    assert rec["waiting_for"] == [threat["id"]]
    assert "archive_ticket" not in rec
    assert "change_merge" not in rec
    assert "ready-to-merge" not in ws.issues(REPO)[epic]["labels"]
    assert not [x for x in ws.issues(REPO).values() if x["title"].startswith("Archive OpenSpec")]
    ws.bd(REPO, "close", threat["id"])
    specs.sync_specs(s)
    archive = [x for x in ws.issues(REPO).values() if x["title"].startswith("Archive OpenSpec")]
    assert len(archive) == 1
    assert rec["archive_ticket"] == archive[0]["id"]
    assert "waiting_for" not in rec


@pytest.mark.parametrize(
    ("entry", "labels", "extra"),
    [
        ("a string threat", set(SECURITY), {}),
        ({"threat": "a", "pre_existing": 1}, set(SECURITY), {}),
        ({"threat": "a", "pre_existing": "True"}, set(SECURITY), {}),
        ({"threat": "a"}, set(SECURITY), {"blocked": True}),
        ({"threat": "a", "parent": "zzz-1", "epic": "zzz-1"}, set(SECURITY), {}),
    ],
    ids=["string", "int-pre-existing", "str-pre-existing", "held", "parent-key"],
)
def test_req428_threat_edge_cases_stay_below_epic(workspace, entry, labels, extra):
    ws = workspace()
    epic, member, s = _change(ws, **extra)
    _file(s, member, entry)
    (found,) = _threat_tickets(ws, REPO)
    assert found["id"].startswith(f"{epic}.")
    assert set(found["labels"]) == labels
    if not extra:  # a held change gives no base until it is released
        assert gitops.ticket_base(REPO, {"id": found["id"]}, s) == "feature/x"


def test_req428_bad_change_value_gives_no_change_label_but_stays_below_epic(workspace):
    ws = workspace()
    epic, member, s = _change(ws, labels="change:a b")
    _file(s, member, {"threat": "a"})
    (found,) = _threat_tickets(ws, REPO)
    assert found["id"].startswith(f"{epic}.")
    assert set(found["labels"]) == {"role:security-arch", "branch:docs"}
