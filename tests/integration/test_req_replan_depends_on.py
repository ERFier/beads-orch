"""A replan result can make the ticket wait for an existing ticket (ADR-0033, REQ-38 (f)-(h))."""

from __future__ import annotations

import contextlib
import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app import gate as gates
from beads_orch.app import specs
from beads_orch.app.agents import Part
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import plan, work
from beads_orch.platform.config import C
from tests.e2e.test_flow import _state_ticket

pytestmark = pytest.mark.component("change")

DB = "csaf-toolkit"


def _create(ws, title, *args):
    return ws.bd(DB, "create", title, "-t", "task", *args)["id"]


@pytest.fixture
def env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    logs: list[str] = []
    monkeypatch.setattr("beads_orch.app.kinds.common.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", logs.append)
    monkeypatch.setattr("beads_orch.app.specs.log", logs.append)
    monkeypatch.setattr("beads_orch.adapters.specs.log", logs.append)
    ws.bdlog, ws.logs = log, logs
    return ws


def dep_adds(ws):
    if not ws.bdlog.exists():
        return []
    rows = [json.loads(x)["argv"] for x in ws.bdlog.read_text().splitlines()]
    return [r for r in rows if r[:2] == ["dep", "add"]]


def writes(ws):
    if not ws.bdlog.exists():
        return []
    rows = [json.loads(x)["argv"] for x in ws.bdlog.read_text().splitlines()]
    return [r for r in rows if r[0] != "show"]


def replan(ws, tid, res):
    st = {"history": []}
    acc = plan._replan_depends_on(DB, ws.bd(DB, "show", tid)[0], st, res)
    return acc, st


@pytest.mark.parametrize("epic_scope", [False, True], ids=["change-label", "epic-no-label"])
def test_replan_reuses_the_fix_ticket(workspace, monkeypatch, epic_scope):
    ws = workspace()
    if epic_scope:
        epic = ws.bd(DB, "create", "Epic", "-t", "epic")["id"]
        fix = _create(ws, "Fix", "--parent", epic)
        tid = _create(
            ws,
            "Work",
            "-l",
            "role:impl-simple",
            "--parent",
            epic,
            "--metadata",
            '{"test": "false"}',
        )
    else:
        fix = _create(ws, "Fix", "-l", "change:x")
        tid = _create(
            ws, "Work", "-l", "role:impl-simple,change:x", "--metadata", '{"test": "false"}'
        )
    monkeypatch.setenv("FAKE_REPLAN_DEPENDS_ON", json.dumps([fix]))
    out = ""
    for _ in range(6):
        out += ws.orch("run", "--once")
        if f"waits for {fix}" in out:
            break
    assert f"{tid}: waits for {fix} (depends_on)" in out
    assert _state_ticket(ws, DB, tid)["replans"] == 1
    assert ws.issues(DB)[tid]["deps"] == [fix]
    before = _state_ticket(ws, DB, tid)
    ws.orch("run", "--once")
    assert _state_ticket(ws, DB, tid) == before


def test_invalid_ids_are_rejected(env):
    ws = env
    other = _create(ws, "Other change", "-l", "change:y")
    closed = _create(ws, "Closed", "-l", "change:x")
    ws.bd(DB, "close", closed)
    root = _create(ws, "Root", "-l", "change:x")
    tid = _create(ws, "Work", "-l", "change:x", "--parent", root)
    child = _create(ws, "Child", "-l", "change:x", "--parent", tid)
    cyc = _create(ws, "Cycle", "-l", "change:x")
    ws.bd(DB, "dep", "add", cyc, tid)
    ws.bdlog.unlink(missing_ok=True)
    ids = [other, closed, tid, child, root, "nope-1", cyc]
    acc, st = replan(ws, tid, {"depends_on": ids})
    assert acc == [] and st["history"] == []
    reasons = [
        "not in change x",
        "closed",
        "the ticket itself",
        "a descendant",
        "an ancestor",
        "show failed",
        f"would close a dependency cycle (chain {cyc} -> {tid})",
    ]
    for x, why in zip(ids, reasons, strict=True):
        assert f"{tid}: depends_on {x!r} rejected: {why}" in ws.logs
    assert dep_adds(ws) == []


def test_ticket_without_change_label_rejects_every_id(env):
    ws = env
    tid = _create(ws, "Work")
    fix = _create(ws, "Fix", "-l", "change:x")
    acc, _ = replan(ws, tid, {"depends_on": [fix]})
    assert acc == []
    assert f"{tid}: depends_on {fix!r} rejected: the ticket has no change label" in ws.logs
    assert dep_adds(ws) == []


def _epic(ws, title="Epic"):
    return ws.bd(DB, "create", title, "-t", "epic")["id"]


def test_ticket_of_an_epic_without_change_label_waits_for_a_sibling(env):
    ws = env
    epic = _epic(ws)
    tid = _create(ws, "Work", "--parent", epic)
    sibling = _create(ws, "Sibling", "--parent", epic)
    outside = _create(ws, "Outside")
    acc, st = replan(ws, tid, {"depends_on": [sibling, outside]})
    assert acc == [sibling]
    assert st["history"] == [f"Replan: waits for {sibling}"]
    assert dep_adds(ws) == [["dep", "add", tid, sibling, "--type", "blocks"]]
    assert f"{tid}: depends_on {outside!r} rejected: not a child of epic {epic}" in ws.logs


def test_epic_fallback_needs_an_epic_parent_and_an_immediate_sibling(env):
    ws = env
    epic = _epic(ws)
    tid = _create(ws, "Work", "--parent", epic)
    sibling = _create(ws, "Sibling", "--parent", epic)
    deeper = _create(ws, "Deeper", "--parent", sibling)
    acc, _ = replan(ws, tid, {"depends_on": [deeper]})
    assert acc == []
    assert f"{tid}: depends_on {deeper!r} rejected: not a child of epic {epic}" in ws.logs
    task = _create(ws, "Parent task")
    child = _create(ws, "Child", "--parent", task)
    other = _create(ws, "Other child", "--parent", task)
    acc, _ = replan(ws, child, {"depends_on": [other]})
    assert acc == []
    assert f"{child}: depends_on {other!r} rejected: the ticket has no change label" in ws.logs
    assert dep_adds(ws) == []


def test_invalid_change_label_does_not_use_the_epic_fallback(env):
    ws = env
    epic = _epic(ws)
    tid = _create(ws, "Work", "-l", "change:a b", "--parent", epic)
    sibling = _create(ws, "Sibling", "--parent", epic)
    acc, _ = replan(ws, tid, {"depends_on": [sibling]})
    assert acc == []
    assert f"{tid}: depends_on {sibling!r} rejected: the ticket has no change label" in ws.logs
    assert dep_adds(ws) == []


def test_accepted_id_gets_the_dependency_and_history(env):
    ws = env
    tid = _create(ws, "Work", "-l", "change:x")
    fix = _create(ws, "Fix", "-l", "change:x")
    acc, st = replan(ws, tid, {"depends_on": [fix, fix]})
    assert acc == [fix]
    assert st["history"] == [f"Replan: waits for {fix}"]
    assert dep_adds(ws) == [["dep", "add", tid, fix, "--type", "blocks"]]
    assert f"{tid}: waits for {fix} (depends_on)" in ws.logs


def test_result_without_the_field_changes_nothing(env):
    ws = env
    tid = _create(ws, "Work", "-l", "change:x")
    ws.bdlog.unlink(missing_ok=True)
    acc, st = replan(ws, tid, {"created": []})
    assert acc == [] and st["history"] == []
    assert ws.logs == []
    assert writes(ws) == []


@pytest.mark.parametrize("value", ["a", 1, {"a": 1}, {"id": "x"}])
@pytest.mark.parametrize("unlabelled", [False, True], ids=["change-label", "epic-no-label"])
def test_non_list_value_is_ignored_with_one_line(env, value, unlabelled):
    ws = env
    if unlabelled:
        tid = _create(ws, "Work", "--parent", _epic(ws))
    else:
        tid = _create(ws, "Work", "-l", "change:x")
    ws.bdlog.unlink(missing_ok=True)
    acc, _ = replan(ws, tid, {"depends_on": value})
    assert acc == []
    assert ws.logs == [f"{tid}: depends_on ignored: not a list"]
    assert writes(ws) == []
    # Only the helper's own `show` of the ticket: no parent lookup for a non-list value.
    assert [json.loads(x)["argv"] for x in ws.bdlog.read_text().splitlines()] == [["show", tid]]


def test_only_the_first_20_ids_are_checked(env):
    ws = env
    tid = _create(ws, "Work", "-l", "change:x")
    ids = [f"zz-{n}" for n in range(25)]
    acc, _ = replan(ws, tid, {"depends_on": ids})
    assert acc == []
    assert sum("rejected: more than 20 ids" in x for x in ws.logs) == 5
    assert sum("rejected: show failed" in x for x in ws.logs) == 20


def test_req38_f_option_like_and_mixed_entries_never_reach_bd(env):
    ws = env
    tid = _create(ws, "Work", "-l", "change:x")
    ws.bdlog.unlink(missing_ok=True)
    value = ["--help", "a b", 7]
    acc, st = replan(ws, tid, {"depends_on": value})
    assert acc == [] and st["history"] == []
    assert sum("depends_on entry" in x and "not a ticket id" in x for x in ws.logs) == 3
    assert writes(ws) == []
    argv = [a for row in map(json.loads, ws.bdlog.read_text().splitlines()) for a in row["argv"]]
    assert not {"--help", "a b", 7} & set(argv)


@pytest.mark.parametrize("kind", ["plan", "work"])
def test_req38_h_other_kinds_ignore_depends_on(env, monkeypatch, kind):
    ws = env
    other = _create(ws, "Other", "-l", "change:x")
    tid = _create(ws, "Work", "-l", "change:x")
    ws.bdlog.unlink(missing_ok=True)
    res = {"status": "done", "created": [], "depends_on": [other], "summary": "s"}
    meta = {"kind": "ok", "tool": "fake"}
    monkeypatch.setattr("beads_orch.app.kinds.common._select_tool", lambda *a, **k: "fake")
    monkeypatch.setattr("beads_orch.app.kinds.rank._select_tool", lambda *a, **k: "fake")
    ran = []

    def run_agent(*a, **k):
        ran.append(a)
        return True, dict(res), dict(meta)

    monkeypatch.setattr("beads_orch.app.kinds.common.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.review.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.answer.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.summary.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.common.render", lambda *a, **k: "")
    monkeypatch.setattr("beads_orch.app.kinds.rank.render", lambda *a, **k: "")
    monkeypatch.setattr("beads_orch.app.kinds.summary.render", lambda *a, **k: "")
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.snapshot_lease", lambda *a, **k: nullcontext(Path("/snap"))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.snapshot_lease", lambda *a, **k: nullcontext(Path("/snap"))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.snapshot_lease", lambda *a, **k: nullcontext(Path("/snap"))
    )
    monkeypatch.setattr(kinds, "ticket_context", lambda *a, **k: "")
    monkeypatch.setattr(
        "beads_orch.app.kinds.common._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.review.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.plan.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.answer.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.rank.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.save_state", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.save_state", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.specs", specs)
    s = {"tickets": {}, "index": {}, "paused": {}}
    i = ws.bd(DB, "show", tid)[0]
    if kind == "plan":
        plan._process_meta(DB, i, "plan", {"kind": "plan"}, s, "plan")
        assert f"{tid}: plan done, created []" in ws.logs
    else:
        monkeypatch.setattr(
            "beads_orch.app.kinds.work.ticket_worktree", lambda *a: (str(ws.sys), "b")
        )
        monkeypatch.setattr("beads_orch.app.kinds.work.ticket_base", lambda *a: "main")
        monkeypatch.setattr("beads_orch.app.kinds.review.ticket_base", lambda *a: "main")
        monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_base", lambda *a: "main")
        monkeypatch.setattr("beads_orch.app.kinds.work.sync_with_base", lambda *a, **k: True)
        monkeypatch.setattr(
            "beads_orch.app.kinds.work.reference_lease", lambda *a, **k: nullcontext(("/snap", []))
        )
        monkeypatch.setattr(
            "beads_orch.app.kinds.review.reference_lease",
            lambda *a, **k: nullcontext(("/snap", [])),
        )
        monkeypatch.setattr(
            "beads_orch.app.kinds.summary.reference_lease",
            lambda *a, **k: nullcontext(("/snap", [])),
        )
        monkeypatch.setattr("beads_orch.app.kinds.work.commit_all", lambda *a, **k: None)
        monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (False, ""), raising=False)
        with contextlib.suppress(Exception):  # only the dep and log lines matter after the run
            work.process_work(DB, i, "w", {"kind": "work"}, s)
    assert len(ran) == 1
    assert dep_adds(ws) == []
    assert not any("depends_on" in x for x in ws.logs)
