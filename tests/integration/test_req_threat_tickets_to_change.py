"""REQ-428: a threat from the security review of a change's ticket is filed below its epic.

Each case runs `orch run` with the fake agent and fake `bd`: a hook (the `FAKE_HOOK` line of the
review ticket) makes the fake security reviewer report the threat entry, and the tickets and
the change record are read back.
"""

from __future__ import annotations

import json

import pytest

from beads_orch.app import gitops
from beads_orch.platform.config import C, base_of
from tests.e2e.test_flow_change_integration import (
    KEY,
    REPO,
    _configure,
    _git,
    _plan,
    _state,
    _titled,
)
from tests.e2e.test_req_single_repo_followups import _threat_tickets

pytestmark = pytest.mark.component("change")

SECURITY = ("role:security-arch", "branch:docs", "change:add-json-export")
BRANCH = "feature/add-json-export"
THREAT_HOOK = (
    "import json, subprocess\n"
    "if 'security reviewer' in p.splitlines()[0]:\n"
    "    res = {'status': 'approved', 'findings': [], 'new_threats': json.loads(%r)}\n"
    "    subprocess.run(orch + ['result'], input=json.dumps(res), text=True, check=True)\n"
    "    EXIT = 0\n"
)


def _report(ws, tmp_path, entry):
    """From now on the fake security reviewers report `entry` as the new threat."""
    hook = tmp_path / "hook.py"
    hook.write_text(THREAT_HOOK % json.dumps([entry]))
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    old = 'exec agent -p \\"$1\\"'
    assert old in text
    toml.write_text(
        text.replace(old, f'exec agent -p \\"$1\\nFAKE_HOOK: {hook}\\"'), encoding="utf-8"
    )
    _git(ws, "commit", "-qam", "Report a threat", repo="sys")


def _edit_state(ws, **record):
    path = ws.sys / ".orchestra" / "state.json"
    st = json.loads(path.read_text(encoding="utf-8"))
    st["specs"][KEY].update(record)
    path.write_text(json.dumps(st), encoding="utf-8")


def _until_threat(ws, repo=REPO, rounds=30):
    """Passes until a threat ticket exists in `repo`; the ticket is not worked before it."""
    for _ in range(rounds):
        ws.orch("run", "--once", "--max", "1")
        if _threat_tickets(ws, repo):
            return _threat_tickets(ws, repo)
    raise AssertionError("no threat ticket was filed")


def _change_review(ws, tmp_path, entry, *, labels=None, **record):
    """A planned change whose members are done and whose security review reports `entry`.

    The record keys in `record` are set before the review is filed; `labels` replaces the
    epic's change label. Returns the epic.
    """
    _configure(ws)
    _report(ws, tmp_path, entry)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    _plan(ws)
    for _ in range(30):  # one ticket per pass, until the members are done
        ws.orch("run", "--once", "--max", "1")
        members = _titled(ws, "Implement spec task")
        if members and all(x["status"] == "closed" for x in members.values()):
            break
    assert not _titled(ws, "Security review of change")
    epic = _state(ws)["specs"][KEY]["epic"]
    if labels:
        ws.bd(REPO, "label", "remove", epic, "change:add-json-export")
        ws.bd(REPO, "label", "add", epic, labels)
    if record:
        _edit_state(ws, **record)
    return epic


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
def test_req428_threat_routing(workspace, tmp_path, threat, member, merge, expect):
    ws = workspace()
    if member:
        epic = _change_review(ws, tmp_path, threat, **({"change_merge": merge} if merge else {}))
    else:  # a security-sensitive ticket that is no member of a change
        _configure(ws)
        _report(ws, tmp_path, threat)
        C.__init__()
        C.load(ws.sys / "orch.toml")
        epic = None
        ws.bd(REPO, "create", "Other", "-l", "role:impl-simple,security-sensitive")
    _until_threat(ws, "sys" if expect == "system" else REPO)
    s = _state(ws)
    if expect == "system":
        (found,) = _threat_tickets(ws, "sys")
        assert "role:system-security-arch" in found["labels"]
        assert not _threat_tickets(ws, REPO)
    else:
        (found,) = _threat_tickets(ws, REPO)
    labels = set(found["labels"])
    assert "security-sensitive" not in labels
    if expect == "below":
        assert found["id"].startswith(f"{epic}.")
        assert labels == set(SECURITY)
        assert gitops.ticket_base(REPO, {"id": found["id"]}, s) == BRANCH
    else:
        assert not found["id"].startswith(f"{epic}.")
        assert not any(x.startswith("change:") for x in labels)
        if expect == "top":
            assert gitops.ticket_base(REPO, {"id": found["id"]}, s) == base_of(REPO)


def test_req428_change_merge_waits_for_threat_ticket(workspace, tmp_path):
    ws = workspace()
    epic = _change_review(ws, tmp_path, {"threat": "a"})
    (threat,) = _until_threat(ws)
    assert threat["id"].startswith(f"{epic}.")
    out = ws.orch("run", "--once", "--max", "1")  # the fake agent has no security architect
    assert f"waiting for open tickets below {epic}: {threat['id']}" in out
    rec = _state(ws)["specs"][KEY]
    assert rec["waiting_for"] == [threat["id"]]
    assert "archive_ticket" not in rec
    assert "change_merge" not in rec
    assert "ready-to-merge" not in ws.issues(REPO)[epic]["labels"]
    assert not _titled(ws, "Archive OpenSpec")
    ws.bd(REPO, "close", threat["id"])
    ws.orch("run", "--once", "--max", "1")
    rec = _state(ws)["specs"][KEY]
    (archive,) = _titled(ws, "Archive OpenSpec")
    assert rec["archive_ticket"] == archive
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
def test_req428_threat_edge_cases_stay_below_epic(workspace, tmp_path, entry, labels, extra):
    ws = workspace()
    epic = _change_review(ws, tmp_path, entry, **extra)
    (found,) = _until_threat(ws)
    assert found["id"].startswith(f"{epic}.")
    assert set(found["labels"]) == labels
    if not extra:  # a held change gives no base until it is released
        assert gitops.ticket_base(REPO, {"id": found["id"]}, _state(ws)) == BRANCH


def test_req428_bad_change_value_gives_no_change_label_but_stays_below_epic(workspace, tmp_path):
    ws = workspace()
    epic = _change_review(ws, tmp_path, {"threat": "a"}, labels="change:a b")
    (found,) = _until_threat(ws)
    assert found["id"].startswith(f"{epic}.")
    assert set(found["labels"]) == {"role:security-arch", "branch:docs"}
