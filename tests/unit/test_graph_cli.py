"""orch graph: collection, selection errors, read-only guarantee (ADR-0085, Decision 9)."""

from __future__ import annotations

import json
import sys

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import flowdef
from beads_orch.app.cli import main
from beads_orch.core import flowdef as core_flowdef
from beads_orch.platform import util
from beads_orch.platform.config import Config

TOML = """
[workspace]
root = "."
system_repo = "s"
[tools.fake]
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Fake <fake@example.invalid>"
[repos.s]
path = "s"
level = "system"
base_branch = "main"
[repos.app]
path = "app"
base_branch = "develop"
[repos.b]
path = "b"
base_branch = "develop"
[roles.worker]
level = "repo"
kind = "work"
tool = "fake"
prompt = "worker.md"
review_role = ""
"""

ALLOWED = {"list", "show", "ready"}


def row(tid, title="T", status="open", labels=("role:worker",), **more):
    return {"id": tid, "title": title, "status": status, "issue_type": "task",
            "labels": list(labels), "priority": 2, **more}  # fmt: skip


@pytest.fixture
def ws(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    c = Config().load(tmp_path / "orch.toml")
    for mod in list(sys.modules.values()):
        if getattr(mod, "__name__", "").startswith("beads_orch") and hasattr(mod, "C"):
            monkeypatch.setattr(mod, "C", c, raising=False)
    c.rows = {"s": [], "app": [row("app-1"), row("app-2")], "b": [row("b-1")]}
    c.calls = []
    c.fail = set()

    def fake_bd(db, *args, js=False, check=True):
        c.calls.append((db, args))
        assert args[0] in ALLOWED, f"graph must not call bd {args[0]}"
        if args[0] == "show":
            return [r for r in c.rows[db] if r["id"] in args[1:]]
        if db in c.fail and args[0] == "list":
            raise RuntimeError("bd list: database unreachable")
        return list(c.rows[db])

    monkeypatch.setattr(beads, "bd", fake_bd)
    return c


def graph(capsys, ws, *args):
    try:
        main.main(["--config", str(ws.path), "graph", *args])
        rc = 0
    except SystemExit as e:
        rc = e.code
    out = capsys.readouterr()
    return rc, out.out, out.err


def test_req430_unknown_ticket(ws, capsys):
    rc, out, err = graph(capsys, ws, "app-99")
    assert rc == 2 and out == "" and "app-99" in err
    rc, out, err = graph(capsys, ws, "--change", "nope")
    assert rc == 2 and out == "" and "nope" in err
    rc, _, err = graph(capsys, ws, "--change", "a,b")
    assert rc == 2 and "a,b" in err


def test_req401_filled_instance_layer(ws, capsys):
    rc, out, _ = graph(capsys, ws, "--format", "json")
    doc = json.loads(out)
    base = flowdef.build(ws, "s")
    assert rc == 0
    assert doc["schema"] == "orch-flow" and doc["v"] == 1 and doc["repo"] == "s"
    assert [lv["level"] for lv in doc["levels"]] == [lv["level"] for lv in base["levels"]]
    assert [i["id"] for i in doc["instances"]] == ["app:app-1", "app:app-2", "b:b-1"]
    assert core_flowdef.validate(doc) == []


def test_req437_while_orch_run_runs(ws, capsys, monkeypatch):
    ws.data.mkdir(parents=True, exist_ok=True)
    (ws.data / "orch.lock").write_text("12345")
    ws.state_file.write_text('{"tickets": {}}')

    def listing():
        return sorted((str(p.relative_to(ws.data)), p.read_bytes()) for p in ws.data.rglob("*"))

    def boom(*args, **kwargs):
        raise AssertionError("graph must start no process")

    monkeypatch.setattr(util, "sh", boom)
    before = listing()
    rc, out, _ = graph(capsys, ws)
    assert rc == 0 and "app-1" in out
    assert listing() == before
    assert {args[0] for _, args in ws.calls} <= ALLOWED


def test_req437_one_repo_fails(ws, capsys):
    ws.fail.add("b")
    rc, out, err = graph(capsys, ws, "--format", "json")
    assert rc == 1
    assert [i["id"] for i in json.loads(out)["instances"]] == ["app:app-1", "app:app-2"]
    lines = [x for x in err.splitlines() if x]
    assert len(lines) == 1 and lines[0].startswith("graph: b: ")


def test_req437_stdout_is_only_output(ws, capsys):
    ws.rows["app"][0]["metadata"] = {"orch": "{not json"}
    ws.rows["app"][0]["description"] = "orch:\n```json\n{broken"
    rc, out, _ = graph(capsys, ws, "--format", "json")
    assert rc == 0
    assert json.loads(out)["schema"] == "orch-flow"


@pytest.mark.parametrize("target", ["--help", "--all", "a b", "app 1", "-x"])
def test_req437_hostile_dependency_id(ws, capsys, target):
    ws.rows["app"][0]["dependencies"] = [
        {"id": target, "dependency_type": "blocks"},
        {"id": "app-2", "dependency_type": "blocks"},
    ]
    ws.rows["app"][1]["id"] = "app-2"
    rc, out, _ = graph(capsys, ws, "--format", "json")
    assert rc == 0
    assert json.loads(out)["relations"] == [
        {"from": "app:app-1", "to": "app:app-2", "rel": "blocks"}
    ]
    shown = [i for _, args in ws.calls if args[0] == "show" for i in args[1:]]
    assert target not in shown


def test_req437_dependencies_from_show_only_for_safe_ids(ws, capsys):
    ws.rows["app"][1]["id"] = "app-2 --x"
    ws.rows["app"][0]["dependencies"] = []
    rc, _, _ = graph(capsys, ws)
    assert rc == 0
    assert [args[1:] for _, args in ws.calls if args[0] == "show"] == [("b-1",)]


def test_req437_dependencies_in_one_show_call_per_repo(ws, capsys):
    rc, _, _ = graph(capsys, ws)
    assert rc == 0
    shows = [(db, args[1:]) for db, args in ws.calls if args[0] == "show"]
    assert sorted(shows) == [("app", ("app-1", "app-2")), ("b", ("b-1",))]
    lists = [(db, args) for db, args in ws.calls if args[0] == "list" and "--all" in args]
    assert sorted(db for db, _ in lists) == ["app", "b", "s"]
    assert len([1 for db, args in ws.calls if db == "app" and args[0] == "show"]) == 1


def test_req437_one_show_call_for_more_than_100_ids(ws, capsys):
    ids = [f"app-{n}" for n in range(3, 253)]
    ws.rows["app"] += [row(i) for i in ids]
    rc, _, _ = graph(capsys, ws)
    assert rc == 0
    shows = [args[1:] for db, args in ws.calls if db == "app" and args[0] == "show"]
    assert shows == [("app-1", "app-2", *ids)]


HOSTILE = 'x"];y[z' + "\n" + "<y>"


@pytest.mark.parametrize("fmt", ["text", "mermaid", "dot", "bpmn", "json"])
def test_req437_hostile_label_and_close_reason(ws, capsys, fmt):
    ws.rows["app"][0]["labels"] = ["role:worker", "change:" + HOSTILE, HOSTILE]
    ws.rows["app"][1].update(
        status="closed", labels=["awaiting-review"], close_reason=HOSTILE, title=HOSTILE
    )
    rc, out, _ = graph(capsys, ws, "--format", fmt)
    assert rc == 0
    assert HOSTILE not in out
    if fmt == "json":
        assert core_flowdef.validate(json.loads(out)) == []
        assert "close_reason" not in out
    if fmt == "bpmn":
        import xml.etree.ElementTree as ET

        ET.fromstring(out)  # noqa: S314 - our own output


def test_req437_invalid_change_name_makes_no_bd_call(ws, capsys):
    for name in ("a,b", 'x"];y[z\nq', "a b", ""):
        rc, out, err = graph(capsys, ws, "--change", name)
        assert rc == 2 and out == "" and "\n" not in err.rstrip("\n")
    assert ws.calls == []


def test_req437_malformed_question_file_keeps_stdout_json(ws, capsys):
    ws.qdir.mkdir(parents=True, exist_ok=True)
    (ws.qdir / "q-bad.json").write_text("{not json")
    (ws.qdir / "q-list.json").write_text("[1, 2]")
    (ws.qdir / "q-odd.json").write_text(json.dumps({"id": 5, "db": ["x"], "blocks": {}}))
    rc, out, _ = graph(capsys, ws, "--format", "json")
    assert rc in (0, 1)
    assert core_flowdef.validate(json.loads(out)) == []


def test_req437_show_failure_for_one_repo_reports_and_continues(ws, capsys, monkeypatch):
    orig = beads.bd

    def flaky(db, *args, js=False, check=True):
        if args[0] == "show" and db == "app":
            ws.calls.append((db, args))
            raise RuntimeError("bd show: boom\nsecond line")
        return orig(db, *args, js=js, check=check)

    monkeypatch.setattr(beads, "bd", flaky)
    rc, out, err = graph(capsys, ws, "--format", "json")
    assert rc == 1
    doc = json.loads(out)
    assert {i["id"] for i in doc["instances"]} == {"app:app-1", "app:app-2", "b:b-1"}
    lines = [x for x in err.splitlines() if x]
    assert len(lines) == 1 and lines[0].startswith("graph: app: ")
    assert [a for d, a in ws.calls if a[0] == "show" and d == "app"] == [("show", "app-1", "app-2")]


@pytest.mark.parametrize("fmt", ["text", "json"])
def test_req437_hostile_text_stays_data_and_is_cut(ws, capsys, fmt):
    hostile = "-" + "\x1b[31m\x07" + "A" * 1000 + "\nsecond line"
    ws.rows["app"][0].update(
        title=hostile,
        status="closed",
        close_reason="x" * 1000 + " Merged into develop",
        dependencies=[{"id": "app-2", "dependency_type": "-" + "\x07T\n" + "y" * 1000}],
    )
    ws.rows["app"][1]["title"] = "-" + "B" * 1000
    rc, out, _ = graph(capsys, ws, "--format", fmt)
    assert rc == 0
    assert "\x1b" not in out and "\x07" not in out and "second line" not in out
    assert "A" * 100 not in out and "y" * 100 not in out and "B" * 100 not in out
    if fmt == "json":
        doc = json.loads(out)
        assert core_flowdef.validate(doc) == []
        by_id = {i["id"]: i for i in doc["instances"]}
        assert len(by_id["app:app-1"]["title"]) <= 80
        assert by_id["app:app-1"]["step"] != "ticket:merged"
        assert [(r["from"], r["to"]) for r in doc["relations"]] == [("app:app-1", "app:app-2")]
        assert len(doc["relations"][0]["rel"]) <= 40


def test_req437_hostile_parent_and_question_ids_reach_no_show_and_no_relation(ws, capsys):
    ws.rows["app"][0]["parent"] = "-evil"
    ws.rows["app"].append(row("-evil", parent="app-1"))
    ws.qdir.mkdir(parents=True, exist_ok=True)
    (ws.qdir / "q1.json").write_text(
        json.dumps(
            {"id": "app-2", "db": "app", "blocks": "-evil", "mirror": {"db": "app", "id": "--all"}}
        )
    )
    rc, out, _ = graph(capsys, ws, "--format", "json")
    assert rc == 0
    assert json.loads(out)["relations"] == []
    shown = [i for _, args in ws.calls if args[0] == "show" for i in args[1:]]
    assert shown and not [i for i in shown if i.startswith("-")]
