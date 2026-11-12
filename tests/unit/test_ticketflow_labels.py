"""The flow's labels are changed only by effects and holds (design Decision 3)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import beads_orch

SRC = Path(beads_orch.__file__).parent
FILES = (
    *(
        f"app/kinds/{m}.py"
        for m in ("common", "work", "review", "plan", "answer", "rank", "delegate", "summary")
    ),
    "app/gitops.py",
    "app/loop/common.py",
    "app/loop/order.py",
    "app/loop/housekeeping.py",
    "app/loop/recovery.py",
    "app/loop/merges.py",
    "app/loop/jobs.py",
    "app/loop/run.py",
    "app/cli/common.py",
    "app/cli/main.py",
    "app/cli/parser.py",
    "app/cli/checks.py",
    "app/cli/show.py",
    "app/cli/pipeline.py",
    "app/cli/candidates.py",
    "app/cli/control.py",
    "app/cli/metrics.py",
    "app/cli/status.py",
    "app/cli/approve.py",
    "app/cli/questions.py",
    "app/cli/work.py",
    "app/cli/setup.py",
    "app/cli/agent.py",
    "app/merge.py",
)
LABELS = ("awaiting-review", "ready-to-merge", "needs-human")


WRITES = ("label_add", "label_rm")
#: The hold functions of design Decision 5, by function name.
HOLDS = frozenset({"hold_human", "needs_human", "hold_after_env_fault", "cmd_approve"})
#: Label writes that still sit outside a registered effect (file, function). Each is a stay or
#: a flow step the engine does not run yet; the list may only shrink.
REMAINING = frozenset(
    {
        ("app/kinds/review.py", "_process_review"),
        ("app/gitops.py", "merge_or_hold"),
        ("app/gitops.py", "route_merge_failure"),
        ("app/gitops.py", "apply_send_back"),
        ("app/gitops.py", "reopen_after_merge_failure"),
        ("app/gitops.py", "sync_integration"),
        ("app/gitops.py", "check_changes"),
        ("app/loop/recovery.py", "_recover_review"),
    }
)


def _is_effect(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(
        getattr(d.func if isinstance(d, ast.Call) else d, "attr", "") == "effect"
        for d in fn.decorator_list
    )


def _stray_writes(name: str, tree: ast.AST) -> set[str]:
    """Names of the functions that write a flow label and are no effect and no hold."""
    out: set[str] = set()
    for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)):
        if _is_effect(fn) or fn.name in HOLDS or fn.name.startswith("hold_"):
            continue
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, "attr", getattr(node.func, "id", "")) not in WRITES:
                continue
            if any(isinstance(a, ast.Constant) and a.value in LABELS for a in node.args):
                out.add(fn.name)
    return out


@pytest.mark.parametrize("name", FILES)
def test_labels_change_only_in_effects_and_holds(name):
    tree = ast.parse((SRC / name).read_text(encoding="utf-8"))
    known = {fn for f, fn in REMAINING if f == name}
    stray = _stray_writes(name, tree)
    assert stray <= known, f"{name}: label write outside effects and holds: {sorted(stray - known)}"
    assert known <= stray, f"{name}: remove from REMAINING: {sorted(known - stray)}"
