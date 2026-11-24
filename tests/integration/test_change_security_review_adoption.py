"""Keyed ticket adoption of the change security review against hostile Beads rows (REQ-248 f, R-214).

A decoy is a ticket an agent with `bd` creates before orch files round 2, carrying the round's
orch-key line. Offline: fake bd, fake agent, temporary git repos.

Two paths act on a decoy. An open decoy whose id starts with `<epic>.` (any parent below the
epic) is caught by the late-children wait in `specs.sync_specs` before the adoption check runs:
the epic waits and logs, nothing is stored, and no hold is put. A decoy outside that prefix
reaches the adoption check, which does not store it and puts `needs-human` on the epic once.
"""

from __future__ import annotations

import pytest

from beads_orch.app import specs
from tests.integration.test_change_security_review import (  # noqa: F401
    REPO,
    ROLE,
    _run,
    _scene,
    _state,
    _titled,
)

pytestmark = [pytest.mark.usefixtures("orch_agent_on_path"), pytest.mark.component("change")]

TITLE = "Security review of change x (round 2)"
KEY = f"security-review:{REPO}:openspec/changes/x:2"


def _filing_scene(ws):
    """Round 1 asked for changes and its fix ticket is done: the next pass files round 2."""
    epic, rid, s, key = _scene(ws)
    plan = ws.bd(
        REPO, "create", "Plan fixes", "-t", "task", "--parent", epic, "-l", "role:plan,change:x"
    )["id"]
    ws.bd(REPO, "close", rid)
    ws.bd(REPO, "close", plan)
    s["specs"][key]["security_review"].update(plan=plan, status="changes_requested", rejected=1)
    return epic, rid, s, key


def _decoy(ws, parent, *, key=KEY, **over):
    spec = {"title": TITLE, "labels": f"role:{ROLE},change:x", **over}
    args = ["create", spec["title"], "-t", "task", "-d", f"x\n\norch-key: {key}"]
    if parent:
        args += ["--parent", parent]
    return ws.bd(REPO, *args, "-l", spec["labels"])["id"]


def _outside(ws, kind):
    """A decoy whose id is outside `<epic>.`: no parent, or the child of another ticket."""
    if kind == "no-parent":
        return _decoy(ws, None)
    return _decoy(ws, ws.bd(REPO, "create", "Other epic", "-t", "epic")["id"])


def _epic_held(ws, epic):
    return "needs-human" in ws.issues(REPO)[epic]["labels"]


def _keyed(ws):
    return [i for i, x in ws.issues(REPO).items() if f"orch-key: {KEY}" in x.get("description", "")]


def _untouched(ws, s, key, rid):
    """Round 2 was neither stored nor filed: the record still names round 1's review."""
    st = _state(s, key)
    assert st["ticket"] == rid and st["round"] == 1 and st["status"] == "changes_requested"
    assert s["specs"][key]["node"] == "security-review"


def _waits(ws, epic, decoy, capsys):
    out = capsys.readouterr().out
    assert f"waiting for open tickets below {epic}: {decoy}" in out
    assert not _epic_held(ws, epic) and "needs human" not in out


def _release(ws, epic, decoy):
    ws.bd(REPO, "close", decoy)
    ws.bd(REPO, "label", "remove", epic, "needs-human")


@pytest.mark.req("REQ-248")
@pytest.mark.parametrize(
    "case",
    [
        "child",
        "grandchild",
        "trailing-space",
        "other-round",
        "crlf",
        "needs-human",
        "security-sensitive",
        "branch:docs",
        "ready-to-merge",
        "change:other",
    ],
)
def test_req248_f_decoy_below_the_epic_waits_and_is_not_stored(workspace, capsys, case):
    """The late-children wait catches an in-epic decoy before the adoption check (no hold)."""
    ws = workspace()
    epic, rid, s, key = _filing_scene(ws)
    parent, over = epic, {}
    if case == "grandchild":
        parent = next(i for i in ws.issues(REPO) if i.startswith(epic + ".") and i.count(".") == 1)
    elif case == "trailing-space":
        over["title"] = TITLE + " "
    elif case == "other-round":
        over["title"] = "Security review of change x (round 1)"
    elif case == "crlf":
        over["title"] = "Security review of change x\r\n(round 2)"
    elif case != "child":
        over["labels"] = f"role:{ROLE},change:x,{case}"
    decoy = _decoy(ws, parent, **over)
    assert decoy.startswith(epic + ".") and (case == "grandchild") == (decoy.count(".") == 2)
    specs.sync_specs(s)
    _waits(ws, epic, decoy, capsys)
    _untouched(ws, s, key, rid)
    assert _keyed(ws) == [decoy]


@pytest.mark.req("REQ-248")
@pytest.mark.parametrize("kind", ["no-parent", "other-parent"])
def test_req248_f_decoy_outside_the_epic_is_held_not_stored(workspace, kind):
    ws = workspace()
    epic, rid, s, key = _filing_scene(ws)
    decoy = _outside(ws, kind)
    assert not decoy.startswith(epic + ".")
    specs.sync_specs(s)
    _untouched(ws, s, key, rid)
    assert _epic_held(ws, epic) and _keyed(ws) == [decoy]
    assert ws.issues(REPO)[decoy]["status"] == "open"


@pytest.mark.req("REQ-248")
def test_req248_f_two_decoys_one_closed(workspace):
    ws = workspace()
    epic, rid, s, key = _filing_scene(ws)
    closed = _decoy(ws, epic)  # closed rows are no open descendants
    ws.bd(REPO, "close", closed)
    open_ = _outside(ws, "no-parent")
    specs.sync_specs(s)
    _untouched(ws, s, key, rid)
    assert _epic_held(ws, epic)
    assert ws.issues(REPO)[closed]["status"] == "closed"
    assert ws.issues(REPO)[open_]["status"] == "open"


@pytest.mark.req("REQ-248")
def test_req248_f_hold_released_decoy_closed(workspace):
    ws = workspace()
    epic, rid, s, key = _filing_scene(ws)
    decoy = _outside(ws, "no-parent")
    specs.sync_specs(s)
    assert _epic_held(ws, epic) and _state(s, key)["ticket"] == rid
    _release(ws, epic, decoy)
    specs.sync_specs(s)
    mine = _state(s, key)["ticket"]
    assert mine not in (rid, decoy) and not _epic_held(ws, epic)
    row = ws.issues(REPO)[mine]
    assert row["title"] == TITLE and row.get("parent") == epic and row["status"] == "open"
    assert _state(s, key)["round"] == 2 and _state(s, key)["status"] == "open"


@pytest.mark.req("REQ-248")
def test_req248_f_closed_review_reopened(workspace, monkeypatch, capsys):
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    ws.bd(REPO, "close", rid)
    monkeypatch.setattr(specs.state_mod, "load_state", lambda: s)  # the fresh read of the step
    specs.sync_specs(s)  # closed while the record says open: held, nothing waits
    assert _epic_held(ws, epic)
    assert "closed without a result" in capsys.readouterr().out
    ws.bd(REPO, "reopen", rid)
    ws.bd(REPO, "label", "remove", epic, "needs-human")
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "1")
    _run(ws, rid, s)
    assert _state(s, key)["status"] == "changes_requested" and _state(s, key)["plan"]
    assert _titled(ws, "Plan fixes for the security findings")


@pytest.mark.req("REQ-248")
def test_req248_f_no_hold_spam(workspace, capsys):
    ws = workspace()
    epic, rid, s, key = _filing_scene(ws)
    _outside(ws, "no-parent")
    for _ in range(3):
        specs.sync_specs(s)
    assert _epic_held(ws, epic)
    assert ws.issues(REPO)[epic]["labels"].count("needs-human") == 1
    out = capsys.readouterr().out
    assert out.count(f"{epic}: needs human") == 1 and out.count("NOTIFY") == 1
