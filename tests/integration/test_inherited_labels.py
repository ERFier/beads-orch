"""kinds._drop_inherited_labels never releases a foreign held ticket (beads-orch-f4b5.5)."""

from __future__ import annotations

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import plan as kinds_plan
from beads_orch.platform import config as platform_config
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("tracker")

DB = "csaf-toolkit"
HOLD = ["needs-human", "ready-to-merge", "awaiting-repo", "awaiting-review"]


@pytest.fixture
def env(workspace, monkeypatch):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    logs: list[str] = []
    monkeypatch.setattr("beads_orch.app.kinds.common.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", logs.append)
    ws.logs = logs
    return ws


def _create(ws, title, *args, labels=()):
    extra = ["-l", ",".join(labels)] if labels else []
    return ws.bd(DB, "create", title, "-t", "task", *args, *extra)["id"]


def _labels(ws, tid):
    return set(ws.issues(DB)[tid].get("labels") or [])


def _snapshot(ws):
    return set(ws.issues(DB))


def _removed(ws):
    return [x for x in ws.logs if "removed inherited" in x]


def test_hold_labels_constant_is_the_four_labels():
    assert set(HOLD) <= set(beads.HOLD_LABELS)
    assert "human-task" not in beads.HOLD_LABELS


def test_snapshot_failed_keeps_listed_held_tickets(env):
    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    plan = _create(ws, "Plan", "--parent", epic)
    sibling = _create(ws, "Sibling", "--parent", epic, labels=["needs-human"])
    desc = _create(ws, "Desc", "--parent", plan, labels=["awaiting-review"])
    kinds_plan._drop_inherited_labels(DB, plan, "plan", {"created": [sibling, desc]}, None, epic)
    assert "needs-human" in _labels(ws, sibling)
    assert "awaiting-review" in _labels(ws, desc)
    note = f"{plan}: inherited hold labels not checked, pre-run ticket list unavailable"
    assert ws.logs.count(note) == 1
    assert not _removed(ws)


def test_listed_id_in_snapshot_keeps_label(env):
    ws = env
    plan = _create(ws, "Plan")
    old = _create(ws, "Old", "--parent", plan, labels=["needs-human"])
    kinds_plan._drop_inherited_labels(DB, plan, "plan", {"created": [old]}, _snapshot(ws))
    assert "needs-human" in _labels(ws, old)
    assert not _removed(ws)


def test_ids_outside_the_subtree_keep_labels(env):
    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    plan = _create(ws, "Plan", "--parent", epic, labels=["needs-human"])
    other = _create(ws, "Other", labels=["needs-human"])
    ws.bd(DB, "label", "add", epic, "needs-human")
    before = _snapshot(ws)
    res = {"created": [other, plan, epic]}
    kinds_plan._drop_inherited_labels(DB, plan, "plan", res, before, epic)
    for x in (other, plan, epic):
        assert "needs-human" in _labels(ws, x)
    assert not _removed(ws)


def test_new_child_loses_hold_labels_but_keeps_human_task(env):
    ws = env
    plan = _create(ws, "Plan")
    before = _snapshot(ws)
    kid = _create(ws, "Kid", "--parent", plan, labels=[*HOLD, "human-task"])
    kinds_plan._drop_inherited_labels(DB, plan, "plan", {"created": [kid]}, before)
    assert _labels(ws, kid) & set(HOLD) == set()
    assert "human-task" in _labels(ws, kid)
    lines = _removed(ws)
    assert len(lines) == 4
    for lb in HOLD:
        assert f"{plan}: removed inherited {lb} from {kid}" in lines


@pytest.mark.parametrize("bad", [None, 7, "", "a b\n", "-rf", {"id": "x"}, "../x"], ids=repr)
def test_hostile_created_values_change_nothing(env, bad):
    ws = env
    plan = _create(ws, "Plan")
    old = _create(ws, "Old", "--parent", plan, labels=["needs-human"])
    before = _snapshot(ws)
    state = {k: set(v.get("labels") or []) for k, v in ws.issues(DB).items()}
    kinds_plan._drop_inherited_labels(DB, plan, "plan", {"created": [bad]}, before)
    kinds_plan._drop_inherited_labels(DB, plan, "plan", {"created": bad}, before)
    assert {k: set(v.get("labels") or []) for k, v in ws.issues(DB).items()} == state
    assert _labels(ws, old) == {"needs-human"}
    assert not _removed(ws)


def test_plan_keeps_role_replan_on_new_child(env):
    ws = env
    plan = _create(ws, "Plan")
    before = _snapshot(ws)
    kid = _create(ws, "Kid", "--parent", plan, labels=["role:replan", "role:test"])
    kinds_plan._drop_inherited_labels(DB, plan, "plan", {"created": [kid]}, before)
    assert {"role:replan", "role:test"} <= _labels(ws, kid)


def test_label_rm_failure_is_logged_and_cleanup_continues(env, monkeypatch):
    ws = env
    plan = _create(ws, "Plan")
    before = _snapshot(ws)
    a = _create(ws, "A", "--parent", plan, labels=["needs-human"])
    b = _create(ws, "B", "--parent", plan, labels=["needs-human"])
    seen: list[str] = []

    def boom(db, x, lb):
        seen.append(x)
        raise RuntimeError("bd failed")

    monkeypatch.setattr("beads_orch.app.kinds.review.label_rm", boom)
    monkeypatch.setattr("beads_orch.app.kinds.plan.label_rm", boom)
    kinds_plan._drop_inherited_labels(DB, plan, "plan", {"created": [a, b]}, before)
    assert sorted(seen) == sorted([a, b])
    for x in (a, b):
        assert any(f"could not check labels of {x}" in line for line in ws.logs)


def test_new_ticket_orch_holds_itself_keeps_hold_label(env):
    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    plan = _create(ws, "Plan", "--parent", epic)
    before = _snapshot(ws)
    held = {epic: {"needs-human"}}
    mine = _create(ws, "Mine", "--parent", epic, labels=["needs-human"])
    other = _create(ws, "Other", "--parent", epic, labels=["awaiting-review"])
    s = {"tickets": {platform_config.key(DB, mine): {}}, "reviews": {}}
    kinds_plan._drop_inherited_labels(DB, plan, "plan", {}, before, epic, held, s)
    assert "needs-human" in _labels(ws, mine)  # orch has a record of it
    assert "awaiting-review" in _labels(ws, other)  # the epic did not carry it


def test_hold_label_kept_when_listed_id_resolves_to_another_ticket(env, monkeypatch):
    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    plan = _create(ws, "Plan", "--parent", epic)
    before = _snapshot(ws)
    other = _create(ws, "Other", "--parent", plan, labels=["needs-human"])
    real = kinds.issue
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, x: real(db, other))
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, x: real(db, other))
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, x: real(db, other))
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, x: real(db, other))
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, x: real(db, other))
    kinds_plan._drop_inherited_labels(
        DB,
        plan,
        "plan",
        {"created": [plan + ".99"]},
        before | {other},
        epic,
        {plan: {"needs-human"}},
    )
    monkeypatch.undo()
    assert "needs-human" in _labels(ws, other)
    assert any("resolves to" in line for line in ws.logs)
