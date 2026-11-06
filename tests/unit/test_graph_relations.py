"""Selection and relations of the orch graph instance layer (REQ-430, REQ-433)."""

from __future__ import annotations

import json

import pytest

from beads_orch.graph import Mode, closure, relations, select


def row(tid, status="open", labels=(), **kwargs):
    return {"id": tid, "title": tid, "status": status, "labels": list(labels), **kwargs}


def ids(selected):
    return sorted(f"{db}:{r['id']}" for db, rows in selected.items() for r in rows)


def rel(frm, to, kind):
    return {"from": frm, "to": to, "rel": kind}


def rels(selected, rows_by_db, *, state=None, questions=(), system="sys"):
    return relations(selected, rows_by_db, state=state or {}, questions=questions, system=system)


def full(rows_by_db, **kw):
    return rels(rows_by_db, rows_by_db, **kw)


def test_req430_live_work():
    rows = {
        "app": [
            row("app-1"),
            row("app-2", "closed", ["ready-to-merge"]),
            row("app-3", "closed"),
        ]
    }
    assert ids(select(rows, Mode())) == ["app:app-1", "app:app-2"]


def test_req430_one_ticket_tree():
    rows = {
        "app": [
            row("app-4"),
            row("app-4.1", "closed"),
            row("app-4.2"),
            row("app-9"),
        ]
    }
    picked = select(rows, Mode(ticket="app-4.2"), root_db="app")
    assert ids(picked) == ["app:app-4", "app:app-4.1", "app:app-4.2"]
    with pytest.raises(LookupError):
        select(rows, Mode(ticket="zzz-1"), root_db="app")


def test_req430_far_end_added():
    rows = {
        "app": [
            row("app-4"),
            row(
                "app-4.2",
                dependencies=[{"id": "app-7", "dependency_type": "blocks"}],
            ),
            row("app-7", "closed"),
            row("app-8", dependencies=[{"id": "app-7", "dependency_type": "blocks"}]),
        ]
    }
    picked = select(rows, Mode(ticket="app-4"), root_db="app")
    sel, rs = closure(picked, rows, state={}, questions=(), system="sys")
    assert ids(sel) == ["app:app-4", "app:app-4.2", "app:app-7"]
    assert rel("app:app-4.2", "app:app-7", "blocks") in rs
    assert all(r["from"] != "app:app-8" for r in rs)


def test_req430_change_across_repos():
    rows = {
        "sys": [row("sys-1", labels=["change:export"]), row("sys-2")],
        "app": [
            row("app-5", "closed", ["change:export"]),
            row("app-5.1", "closed"),
            row("app-6"),
        ],
    }
    assert ids(select(rows, Mode(change="export"))) == ["app:app-5", "app:app-5.1", "sys:sys-1"]
    for bad in ("nope", "a b"):
        with pytest.raises(LookupError):
            select(rows, Mode(change=bad))


def test_req433_backlog_finding():
    rows = {
        "app": [
            row("app-1"),
            row("app-2", dependencies=[{"id": "app-1", "dependency_type": "discovered-from"}]),
        ]
    }
    assert full(rows) == [rel("app:app-2", "app:app-1", "discovered-from")]


def test_req433_review_mapping_from_beads():
    rows = {"app": [row("app-1"), row("app-1.1"), row("app-1.2")]}
    rows["app"][1]["description"] = "```json\n"
    state = {"reviews": {"app:app-1.1": "app-1"}}
    out = full(rows, state=state)
    assert rel("app:app-1.1", "app:app-1", "reviews") in out
    assert rel("app:app-1.1", "app:app-1", "parent") in out


def test_req433_delegated_work_package():
    rows = {"sys": [row("sys-3")], "app": [row("app-9")]}
    state = {"wps": {"sys-3": {"db": "app", "epic": "app-9"}}}
    assert full(rows, state=state) == [rel("sys:sys-3", "app:app-9", "delegates")]


def test_req635_broken_entry_skipped():
    rows = {"sys": [row("sys-2"), row("sys-3")], "app": [row("app-9")]}
    state = {"wps": {"sys-2": "app", "sys-3": {"db": "app", "epic": "app-9"}}}
    assert full(rows, state=state) == [rel("sys:sys-3", "app:app-9", "delegates")]


def test_req433_question_blocks_ticket():
    rows = {"app": [row("app-1"), row("app-2")], "sys": [row("sys-8")]}
    qs = [{"id": "app-2", "db": "app", "blocks": "app-1", "mirror": {"db": "sys", "id": "sys-8"}}]
    assert full(rows, questions=qs) == [
        rel("app:app-2", "app:app-1", "asks"),
        rel("sys:sys-8", "app:app-2", "mirrors"),
    ]


def test_plans_relation_from_spec_record():
    rows = {"app": [row("app-4"), row("app-4.1")]}
    state = {
        "specs": {
            "app:openspec/changes/x": {"change_ticket": "app-4", "tickets": {"app-4.1": ["1.1"]}}
        }
    }
    assert rel("app:app-4", "app:app-4.1", "plans") in full(rows, state=state)


def test_review_of_not_parent_gives_no_reviews_relation():
    rec = "<!-- orch:" + json.dumps({"review_of": "app-5"}) + " -->"
    rows = {"app": [row("app-5"), row("app-1.1", description=rec), row("app-1")]}
    assert not [r for r in full(rows) if r["rel"] == "reviews"]


def test_row_parent_failing_id_check_falls_back_to_dotted_id():
    rows = {"app": [row("app-1"), row("app-1.2", parent="bad id")]}
    assert full(rows) == [rel("app:app-1.2", "app:app-1", "parent")]
    rows = {"app": [row("app-1"), row("app-1.2", parent="app-1")]}
    assert full(rows) == [rel("app:app-1.2", "app:app-1", "parent")]


def test_dependency_filtering_and_type_cut():
    deps = [
        {"id": "app-1", "dependency_type": "parent-child"},
        {"id": "-x", "dependency_type": "blocks"},
        {"id": "a b", "dependency_type": "blocks"},
        {"id": "app-1", "dependency_type": "x" * 60 + "\nrm -rf"},
    ]
    rows = {"app": [row("app-1"), row("app-2", dependencies=deps)]}
    out = full(rows)
    assert out == [rel("app:app-2", "app:app-1", "x" * 40)]


def test_equal_inputs_in_any_order_give_equal_relations():
    base = [
        row("app-1"),
        row("app-1.1", dependencies=[{"id": "app-2", "dependency_type": "blocks"}]),
        row("app-1.2", dependencies=[{"id": "app-2", "dependency_type": "related"}]),
        row("app-2"),
    ]
    shuffled = base[::-1]
    assert full({"app": base}) == full({"app": shuffled})
    assert full({"app": base}) == sorted(
        full({"app": base}), key=lambda r: (r["from"], r["rel"], r["to"])
    )
