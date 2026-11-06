"""AST guard for the event reactions boundary (REQ-607, spec openspec/changes/event-reactions).

Only `app/reactions.py` may call `write_release_trigger` or `append_pipeline`, or send the moved
events through `notify.event`. Definitions are not calls, so only `ast.Call` nodes count.
"""

from __future__ import annotations

import ast
from pathlib import Path

import beads_orch

MOVED = ("change-merged", "pipeline-started", "pipeline-step", "pipeline-finished", "released")
CALLEES = frozenset({"write_release_trigger", "append_pipeline"})
EVENT_CALLEES = frozenset({"event", "notify_event"})
ALLOWED = "app/reactions.py"


def inline_calls(source: str, where: str) -> list[str]:
    """Return `<where>:<lineno> <name>` for every call of a moved reaction in `source`."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")
        if name in CALLEES:
            found.append(f"{where}:{node.lineno} {name}")
        elif name in EVENT_CALLEES and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and arg.value in MOVED:
                found.append(f"{where}:{node.lineno} {name}")
    return found


def test_req607_inline_call_found():
    assert inline_calls(
        "from x import write_release_trigger\nwrite_release_trigger(s, 'db', 't', None)\n",
        "gitops.py",
    ) == ["gitops.py:2 write_release_trigger"]
    assert inline_calls("append_pipeline(journal, 'db', 't')\n", "m.py") == [
        "m.py:1 append_pipeline"
    ]
    assert inline_calls("notify.event('released', 't')\n", "m.py") == ["m.py:1 event"]
    assert inline_calls("notify_event('pipeline-step', 't')\n", "m.py") == ["m.py:1 notify_event"]
    assert inline_calls("notify_event('batch-chosen', 't')\n", "m.py") == []


def test_req607_tree_is_clean():
    root = Path(beads_orch.__file__).parent
    found = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel == ALLOWED:
            continue
        found.extend(inline_calls(path.read_text(encoding="utf-8"), rel))
    assert found == [], "inline reaction calls outside app/reactions.py: " + ", ".join(found)
