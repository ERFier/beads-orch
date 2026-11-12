from __future__ import annotations

import ast
from pathlib import Path

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import candidates
from beads_orch.core import candidates as core_candidates

from .ranking_view import record

WRITERS = {
    "bd_create",
    "set_parent",
    "label_add",
    "label_rm",
    "notes_append",
    "set_priority",
    "set_status",
    "set_role",
    "bd",
}
FORBIDDEN = {"--add-label", "--parent", "--status", "reopen"}
# request creates orch's own work ticket (ADR-0025 Decision 2), not a ranking write.
ALLOWED = {
    "_add_label": WRITERS,
    "_remove_label": WRITERS,
    "_set_priority": WRITERS,
    "_create_candidate": WRITERS,
    "_create_bug_batch_epic": {"bd_create"},
    "_set_parent": {"set_parent"},
    "request": {"bd_create"},
    # Existing housekeeping and batch writers; they never touch a role (ADR-0025 Decision 7).
    "_apply_batch": {"label_rm"},
    "_apply_merge": {"notes_append"},
    "_apply_split": {"notes_append"},
    "_apply_triage": {"notes_append"},
    "_stale": {"label_rm"},
}


def violations(src: str) -> list[str]:
    tree = ast.parse(src)
    out: list[str] = []

    def walk(node: ast.AST, fn: str | None) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn is None:
            fn = node.name
        if isinstance(node, ast.Call):
            f = node.func
            name = (
                f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            )
            if name in WRITERS and name not in ALLOWED.get(fn or "", set()):
                out.append(f"{name} in {fn} at line {node.lineno}")
        if isinstance(node, ast.Constant) and node.value in FORBIDDEN:
            out.append(f"constant {node.value!r} at line {node.lineno}")
        for child in ast.iter_child_nodes(node):
            walk(child, fn)

    walk(tree, None)
    return out


def test_req141_f_candidates_module_has_no_stray_write():
    assert violations(Path(candidates.__file__).read_text()) == []


def test_req141_f_walker_finds_stray_label_add_and_constants():
    assert violations("def f(db):\n    label_add(db, 't', 'role:x')\n")
    assert violations("def f(db):\n    beads.bd_create(db)\n")
    assert violations("def request(db):\n    label_add(db)\n")
    assert violations("X = '--parent'\n")
    assert violations("def f(db):\n    bd(db, 'update', 't', '--add-label', 'x')\n")
    assert violations("def request(db):\n    bd_create(db)\n") == []


def test_req503_walker_finds_stray_remove_note_and_priority_writes():
    assert violations("def f(db):\n    label_rm(db, 't', 'role:x')\n")
    assert violations("def f(db):\n    set_priority(db, 't', 1)\n")
    assert violations("def f(db):\n    notes_append(db, 't', 'x')\n")
    assert violations("def _set_priority(db):\n    set_priority(db, 't', 1)\n") == []


@pytest.fixture
def calls(monkeypatch):
    rec: list[tuple] = []
    monkeypatch.setattr(candidates, "label_add", lambda *a: rec.append(("label_add", *a)))
    monkeypatch.setattr(candidates, "label_rm", lambda *a: rec.append(("label_rm", *a)))
    monkeypatch.setattr(candidates, "set_priority", lambda *a: rec.append(("prio", *a)))
    monkeypatch.setattr(
        candidates, "bd_create", lambda *a: rec.append(("bd_create", *a)) or "new-1"
    )
    monkeypatch.setattr(beads, "open_issues", lambda db: [])
    return rec


@pytest.mark.parametrize("label", ["role:implementer", "batch:-x", "needs-human", "batch:A", ""])
def test_req141_a_add_label_rejects_non_batch(calls, label):
    with pytest.raises(ValueError):
        candidates._add_label("db", "t", label)
    assert calls == []


@pytest.mark.parametrize("label", ["role:worker", "backlog"])
def test_req503_add_label_rejects_role_and_backlog(calls, label):
    with pytest.raises(ValueError):
        candidates._add_label("db", "t", label)
    assert calls == []


def test_req503_add_label_accepts_candidate_and_batch(calls):
    candidates._add_label("db", "t", "openspec-candidate")
    candidates._add_label("db", "t", "batch:x")
    assert calls == [
        ("label_add", "db", "t", "openspec-candidate"),
        ("label_add", "db", "t", "batch:x"),
    ]


@pytest.mark.parametrize("label", ["openspec-candidate", "needs-human", "docs", "batch:-x"])
def test_req503_remove_label_rejects_others(calls, label):
    with pytest.raises(ValueError):
        candidates._remove_label("db", "t", label)
    assert calls == []


@pytest.mark.parametrize("label", ["role:worker", "backlog", "batch:x"])
def test_req503_remove_label_accepts_role_backlog_batch(calls, label):
    candidates._remove_label("db", "t", label)
    assert calls == [("label_rm", "db", "t", label)]


def test_req141_a_add_label_accepts_batch(calls):
    candidates._add_label("db", "t", "batch:doctor")
    assert calls == [("label_add", "db", "t", "batch:doctor")]


@pytest.mark.parametrize("title", ["-l role:x", "--labels=role:x", "a\nb", "", "x" * 73, "-"])
def test_req141_c_create_rejects_bad_title(calls, title):
    with pytest.raises(ValueError):
        candidates._create_candidate("db", title, "d", 3, "task")
    assert calls == []


def test_req141_c_create_passes_only_candidate_label(calls):
    assert candidates._create_candidate("db", "x" * 72, "d", 3, "feature") == "new-1"
    key = beads.key_part("x" * 72 + "\0" + "d")
    desc = f"d\n\norch-key: candidate:{key}"
    assert calls == [
        ("bd_create", "db", "x" * 72, desc, ["openspec-candidate"], 3, None, "feature")
    ]


# ---- REQ-140 (c), REQ-141 (a), (d) without a process ----


def _hk(typ):
    return {"type": typ, "ids": ["a"], "target": None, "parts": None, "reason": ""}


def test_req140_c_auto_keys_hold_only_batches_and_links():
    e = {
        "batches": [{"name": "one"}, {"name": "two"}],
        "housekeeping": [_hk(t) for t in ("close", "link", "merge", "split", "link")],
    }
    assert candidates.auto_keys(record(e)) == ["batch:one", "batch:two", "hk:1", "hk:4"]
    assert candidates.auto_keys(record({"batches": [], "housekeeping": [_hk("close")]})) == []


@pytest.fixture
def fake_beads(monkeypatch):
    rec: list[tuple] = []
    row = {
        "id": "c-1",
        "status": "open",
        "issue_type": "task",
        "labels": ["openspec-candidate", "batch:old", "docs", "security-sensitive"],
    }
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["db"])
    monkeypatch.setattr(candidates, "issue", lambda db, i: dict(row))
    monkeypatch.setattr(candidates, "label_rm", lambda *a: rec.append(("rm", *a)))
    monkeypatch.setattr(candidates, "label_add", lambda *a: rec.append(("add", *a)))
    return rec


def test_req141_a_batch_apply_removes_only_batch_labels_and_adds_a_batch_label(fake_beads):
    candidates._apply_batch("new", {"candidates": ["c-1"]}, {"c-1": "db"})
    assert fake_beads == [("rm", "db", "c-1", "batch:old"), ("add", "db", "c-1", "batch:new")]


@pytest.mark.parametrize("bad", ["-x", "--all", "a b", "x;y", "a\nb", "", "x" * 201, None, 7])
def test_req141_d_id_ok_rejects_unusable_ids(bad):
    assert not core_candidates.id_ok(bad)


@pytest.mark.parametrize("good", ["sys-41", "csaf-toolkit-001.2", "a:b/c"])
def test_req141_d_id_ok_accepts_usable_ids(good):
    assert core_candidates.id_ok(good)


@pytest.mark.parametrize("bad", ["-x", "--all", "-h", "a b", "x;y", "a\nb", "", "x" * 201])
def test_req141_d_live_recheck_skips_an_unusable_id_without_reading_it(monkeypatch, bad):
    seen: list = []
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["db"])
    monkeypatch.setattr(candidates, "issue", lambda db, i: seen.append(i) or {})
    with pytest.raises(core_candidates._Skip):
        candidates._live({bad: "db"}, [bad])
    assert seen == []


def test_req505_epic_create_only_in_its_function_and_without_labels(calls):
    assert violations("def f(db):\n    set_parent(db, 'a', 'e')\n")
    assert violations("def _create_bug_batch_epic(db):\n    bd_create(db)\n") == []
    assert violations("def _set_parent(db):\n    set_parent(db, 'a', 'e')\n") == []
    assert candidates._create_bug_batch_epic("db", "gate-bugs", 1) == "new-1"
    assert calls == [
        (
            "bd_create",
            "db",
            "Bug batch gate-bugs",
            "\n\norch-key: bug-batch:db:gate-bugs",
            [],
            1,
            None,
            "epic",
        )
    ]
    with pytest.raises(ValueError):
        candidates._create_bug_batch_epic("db", "-x", 1)
