"""Ticket store boundary (REQ-592, ADR-0124).

Only `store/state.py`, the shared record (`store/shared.py`, `app/shared.py`) and `store/tickets.py` may read or write the `tickets`, `reviews`,
`pending_reviews` and `index` sections of the state document. Every other module goes through
the ticket repository. The check is syntactic: a subscript or a `get`, `setdefault` or `pop`
call with one of those literal keys on a receiver that is the state (a name `s`, `state`,
`fresh`, `work`, `disk` or `doc`, an attribute `.s`, or a call of `load_state()`). A change
record's member map (`rec.get("tickets")`) has another receiver and is not flagged.

The `specs` section (REQ-613, ADR-0131) is a second group: only `store/state.py` and
`store/changes.py` may touch it. `"specs"` as a folder name is not a state access.

The questions group (REQ-638, ADR-0136) adds three checks: the section `wps` only in `store/state.py`
and `store/work_packages.py`, the attribute `.qdir` only in `platform/config.py` and
`store/questions.py`, no definition or call of a removed question helper, and no call of `put`,
`update` or `claim` of the question store inside a `with state_lock():` body.

The seven run sections (REQ-631) are a third group: only `store/state.py`, `store/runs.py` and
`store/ranking.py` may touch them, and the old readers `pipeline.entry`, `candidates.entry`,
`pipeline._put`, `pipeline._view`, `write_release_trigger`, `Kind.section` and `Kind.requests`
are gone. `"pipeline"` as a job kind or CLI command and `b["candidates"]` are not state accesses.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "beads_orch"
STATE_NAMES = {"s", "state", "fresh", "work", "disk", "doc"}
METHODS = {"get", "setdefault", "pop"}
# Section groups: (sections, modules exempt from the check).
TICKETS_GROUP = (
    frozenset({"tickets", "reviews", "pending_reviews", "index"}),
    frozenset({"store/state.py", "store/shared.py", "app/shared.py", "store/tickets.py"}),
)
SPECS_GROUP = (frozenset({"specs"}), frozenset({"store/state.py", "store/changes.py"}))
QUESTIONS_GROUP = (
    frozenset({"wps"}),
    frozenset({"store/state.py", "store/work_packages.py"}),
)
QDIR_EXEMPT = frozenset({"platform/config.py", "store/questions.py"})
REMOVED_HELPERS = frozenset(
    {
        "q_save", "q_all", "q_file", "q_open_for", "q_by_ticket", "q_by_any_id",
        "question_total", "questions_since_replan", "reusable_answer", "triage_question",
        "record_answer", "set_notify_deferred", "claim_deferred", "notify_deferred",
    }
)  # fmt: skip
STORE_WRITES = {"put", "update", "claim"}
STORE_NAMES = {"questions", "question_store", "qstore"}
RUNS_GROUP = (
    frozenset(
        {
            "pipeline",
            "release_pipeline",
            "pipeline_requests",
            "release_requests",
            "release_triggers",
            "release_requested",
            "candidates",
        }
    ),
    frozenset({"store/state.py", "store/runs.py", "store/ranking.py"}),
)
SECTIONS, EXEMPT = TICKETS_GROUP


def _is_state(node: ast.expr) -> bool:
    if isinstance(node, ast.Name):
        return node.id in STATE_NAMES
    if isinstance(node, ast.Attribute):
        return node.attr == "s"
    if isinstance(node, ast.Call):
        f = node.func
        return (isinstance(f, ast.Name) and f.id == "load_state") or (
            isinstance(f, ast.Attribute) and f.attr == "load_state"
        )
    return False


def _literal(node: ast.expr, sections: frozenset[str]) -> str | None:
    if isinstance(node, ast.Constant) and node.value in sections:
        return str(node.value)
    return None


def _bound_names(node: ast.AST) -> list[str]:
    """Every identifier a node uses, defines or binds, including aliases and parameters."""
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Attribute):
        return [node.attr]
    if isinstance(node, ast.alias):
        return [node.name.rsplit(".", 1)[-1], node.asname or ""]
    if isinstance(node, ast.arg):
        return [node.arg]
    if isinstance(node, ast.keyword):
        return [node.arg or ""]
    if isinstance(node, ast.ExceptHandler):
        return [node.name or ""]
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        return list(node.names)
    if isinstance(node, (ast.MatchAs, ast.MatchStar)):
        return [node.name or ""]
    if isinstance(node, ast.MatchMapping):
        return [node.rest or ""]
    return []


def violations(
    source: str,
    module: str = "<snippet>",
    group: tuple[frozenset[str], frozenset[str]] = TICKETS_GROUP,
) -> list[str]:
    """Raw accesses and `tstate` uses in a source string, as `module:line: what` lines."""
    sections = group[0]
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        where = f"{module}:{getattr(node, 'lineno', 0)}"
        if isinstance(node, ast.Subscript) and _is_state(node.value):
            key = _literal(node.slice, sections)
            if key:
                found.append(f"{where}: raw access to the {key!r} section")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in METHODS
            and _is_state(node.func.value)
            and node.args
        ):
            key = _literal(node.args[0], sections)
            if key:
                found.append(f"{where}: raw {node.func.attr}() of the {key!r} section")
        if "tstate" in _bound_names(node):
            found.append(f"{where}: tstate is removed")
    return found


def test_req592_tree_has_no_raw_access():
    found: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel in EXEMPT:
            continue
        found += violations(path.read_text(encoding="utf-8"), rel)
    assert not found, "raw ticket store access outside the repository:\n" + "\n".join(found)


def test_req592_raw_access_found():
    for snippet in (
        's["reviews"][k] = tid',
        'state.get("tickets")',
        'load_state()["tickets"]',
        'ctx.s.get("index")',
    ):
        found = violations("x = 1\n" + snippet + "\n", "mod.py")
        assert found and found[0].startswith("mod.py:2:"), snippet


def test_req592_change_record_member_map_allowed():
    assert violations('rec.get("tickets")\n') == []


def test_req592_no_tstate():
    for snippet in (
        "def tstate(s, db, tid): ...",
        "from beads_orch.store.state import tstate",
        'tstate(s, "r", "t")',
        "class tstate: pass",
        "def f(tstate): pass",
        "def f(*, tstate=1): pass",
        "import state as tstate",
        "from x import y as tstate",
        "tstate = 1",
        "f(tstate=1)",
        "try:\n    pass\nexcept E as tstate:\n    pass",
        "def f():\n    global tstate",
    ):
        found = violations(snippet, "mod.py")
        assert found and found[0].startswith("mod.py:"), snippet


def test_req613_tree_has_no_raw_access():
    found: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel in SPECS_GROUP[1]:
            continue
        found += [
            v
            for v in violations(path.read_text(encoding="utf-8"), rel, SPECS_GROUP)
            if "tstate" not in v
        ]
    assert not found, "raw specs access outside the change repository:\n" + "\n".join(found)


def test_req613_raw_access_found():
    for snippet in ('s["specs"][k]["done"] = True', 'ctx.s.get("specs")'):
        found = violations("x = 1\n" + snippet + "\n", "mod.py", SPECS_GROUP)
        assert found and found[0].startswith("mod.py:2:"), snippet


def test_req613_folder_names_allowed():
    for snippet in (
        'p = folder / "specs"',
        'TEST_DIRS = ("tests", "specs")',
        '_SPEC_GLOB_DIR = "specs"',
    ):
        assert violations(snippet + "\n", "mod.py", SPECS_GROUP) == [], snippet


def _is_question_store(node: ast.expr) -> bool:
    if isinstance(node, ast.Name):
        return node.id in STORE_NAMES
    if isinstance(node, ast.Attribute):
        return node.attr in STORE_NAMES
    if isinstance(node, ast.Call):
        f = node.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
        return name in {"FileQuestions", "questions"}
    return False


def _holds_state_lock(node: ast.With) -> bool:
    for item in node.items:
        f = item.context_expr
        if isinstance(f, ast.Call):
            fn = f.func
            name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")
            if name == "state_lock":
                return True
    return False


def question_violations(source: str, module: str = "<snippet>", qdir_ok: bool = False) -> list[str]:
    """`.qdir` uses, removed helpers and question store writes under the state lock."""
    found: list[str] = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        where = f"{module}:{getattr(node, 'lineno', 0)}"
        if isinstance(node, ast.Attribute) and node.attr == "qdir" and not qdir_ok:
            found.append(f"{where}: raw use of .qdir")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in REMOVED_HELPERS:
                found.append(f"{where}: removed helper {node.name} is defined")
        elif isinstance(node, ast.Call):
            f = node.func
            name = (
                f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            )
            if name in REMOVED_HELPERS:
                found.append(f"{where}: removed helper {name} is called")
        elif isinstance(node, ast.With) and _holds_state_lock(node):
            for stmt in node.body:
                for sub in ast.walk(stmt):
                    if (
                        isinstance(sub, ast.Call)
                        and isinstance(sub.func, ast.Attribute)
                        and sub.func.attr in STORE_WRITES
                        and _is_question_store(sub.func.value)
                    ):
                        found.append(
                            f"{module}:{sub.lineno}: question store {sub.func.attr}() "
                            "under the state lock"
                        )
    return found


def _tree_violations() -> list[str]:
    found: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        text = path.read_text(encoding="utf-8")
        if rel not in QUESTIONS_GROUP[1]:
            found += [v for v in violations(text, rel, QUESTIONS_GROUP) if "tstate" not in v]
        found += question_violations(text, rel, qdir_ok=rel in QDIR_EXEMPT)
    return found


def test_req638_tree_has_no_raw_access():
    found = _tree_violations()
    assert not found, "raw question or work package access:\n" + "\n".join(found)


def test_req638_raw_access_found():
    for snippet, check in (
        ('s["wps"][tid] = {}', lambda t: violations(t, "mod.py", QUESTIONS_GROUP)),
        ('C.qdir.glob("*.json")', lambda t: question_violations(t, "mod.py")),
        ("def q_save(q): ...", lambda t: question_violations(t, "mod.py")),
        ("q_all(db)", lambda t: question_violations(t, "mod.py")),
    ):
        found = check("x = 1\n" + snippet + "\n")
        assert found and found[0].startswith("mod.py:2:"), snippet


def test_req638_store_write_under_the_state_lock():
    src = "x = 1\nwith state_lock():\n    questions().update(db, qid, fn)\n"
    found = question_violations(src, "mod.py")
    assert found and found[0].startswith("mod.py:3:")


def test_req638_other_uses_of_the_names_allowed():
    for snippet in (
        'sub = "questions"',
        'hooks.emit("x", question=q)',
        'label = "question"',
        'notify("question", q)',
        "with state_lock():\n    journal.write(x)",
        "questions().put(rec)",
    ):
        assert question_violations(snippet + "\n", "mod.py") == [], snippet
        assert violations(snippet + "\n", "mod.py", QUESTIONS_GROUP) == [], snippet


OLD_READER_ATTRS = {
    "pipeline": {"entry", "_put", "_view"},
    "candidates": {"entry"},
    "Kind": {"section", "requests"},
}


def old_readers(source: str, module: str = "<snippet>") -> list[str]:
    """Definitions or uses of the removed run readers, as `module:line: what` lines."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        where = f"{module}:{getattr(node, 'lineno', 0)}"
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.attr in OLD_READER_ATTRS.get(node.value.id, ())
        ):
            found.append(f"{where}: {node.value.id}.{node.attr} is removed")
        elif isinstance(node, ast.ClassDef) and node.name == "Kind":
            for item in node.body:
                names = (
                    [item.name]
                    if isinstance(item, ast.FunctionDef)
                    else [item.target.id]
                    if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
                    else [t.id for t in item.targets if isinstance(t, ast.Name)]
                    if isinstance(item, ast.Assign)
                    else []
                )
                found += [
                    f"{where}: Kind.{n} is removed" for n in names if n in {"section", "requests"}
                ]
        elif (
            isinstance(node, ast.FunctionDef)
            and module in {"pipeline.py", "candidates.py"}
            and node.name in {"entry", "_put", "_view"}
        ):
            found.append(f"{where}: {module} defines {node.name}")
        if "write_release_trigger" in _bound_names(node):
            found.append(f"{where}: write_release_trigger is removed")
    return found


def test_req631_tree_has_no_raw_run_access():
    found: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel in RUNS_GROUP[1]:
            continue
        text = path.read_text(encoding="utf-8")
        found += [v for v in violations(text, rel, RUNS_GROUP) if "tstate" not in v]
        found += old_readers(text, rel)
    assert not found, "raw run store access outside the stores:\n" + "\n".join(found)


def test_req631_raw_access_found():
    for snippet in ('s["pipeline"][db]["paused"] = True', 'ctx.s.get("release_triggers")'):
        found = violations("x = 1\n" + snippet + "\n", "mod.py", RUNS_GROUP)
        assert found and found[0].startswith("mod.py:2:"), snippet


def test_req631_other_uses_of_the_names_allowed():
    for snippet in (
        'job = {"kind": "pipeline"}',
        'sub.add_parser("pipeline")',
        'rows = b["candidates"]',
        'cfg.get("candidates")',
    ):
        assert violations(snippet + "\n", "mod.py", RUNS_GROUP) == [], snippet


def test_req631_old_readers_removed():
    for snippet, module in (
        ("e = pipeline.entry(s, db)", "mod.py"),
        ("candidates.entry(s, db)", "mod.py"),
        ("pipeline._put(s, db, e)", "mod.py"),
        ("pipeline._view(s)", "mod.py"),
        ("def entry(s, db): ...", "pipeline.py"),
        ("def entry(s, db): ...", "candidates.py"),
        ("def write_release_trigger(s, db): ...", "mod.py"),
        ("write_release_trigger(s, db, t)", "mod.py"),
        ("from beads_orch.store.state import write_release_trigger", "mod.py"),
        ("class Kind:\n    section: str\n", "mod.py"),
        ("class Kind:\n    def requests(self): ...\n", "mod.py"),
        ("x = Kind.section", "mod.py"),
    ):
        found = old_readers("x = 1\n" + snippet + "\n", module)
        assert found and found[0].startswith(f"{module}:"), snippet
