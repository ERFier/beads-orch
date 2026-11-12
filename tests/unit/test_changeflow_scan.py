"""No inline change-level record transition outside a registered effect (ADR-0161 Decision 4)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import beads_orch

SRC = Path(beads_orch.__file__).parent
MODULES = (
    "app/specs.py",
    "adapters/specs.py",
    "app/archive.py",
    "app/gitops.py",
    "app/merge.py",
    "app/admission.py",
    "app/candidates.py",
    "app/pipeline/run.py",
    "app/pipeline/human.py",
    "app/pipeline/propose.py",
    "app/pipeline/release.py",
)
#: Record transitions of a change-level unit. Data writes of stays and holds are not listed.
TRANSITIONS = frozenset({"finished", "merged", "merge_pending", "archive_filed", "reopened"})

#: (module, enclosing function) pairs that call a transition without being a registered effect.
ALLOWED = {
    # Helpers that only registered effects call; the effect owns the edge.
    ("app/specs.py", "_finish"): "called by the effects of tickets>done:done and archive>done",
    ("app/gitops.py", "_finish_closed_replan"): "called by the effect of tickets>done:epic closed",
    # A plan write on the same node: the stay of a revised folder, not an edge.
    ("app/specs.py", "record_plan"): "reopened keeps the node; the plan edges are effects",
    # The change_merge budget marker written while the merge ticket closes; no node move.
    ("app/merge.py", "before_close"): "merged marks the budget measurement, not an edge",
    # Pipeline and release run records are the pipeline level, not an engine-run level.
    ("app/pipeline/run.py", "_start_condition"): "pipeline run record",
    ("app/pipeline/run.py", "_tick_repo"): "pipeline run record",
}


def scan(source: str, module: str) -> list[tuple[str, str, int]]:
    """(enclosing function, transition, line) of every transition call outside an effect."""
    found: list[tuple[str, str, int]] = []

    def is_effect(fn: ast.AST) -> bool:
        return isinstance(fn, ast.FunctionDef) and any(
            isinstance(d, ast.Call) and "effect" in ast.unparse(d.func) for d in fn.decorator_list
        )

    def walk(node: ast.AST, names: list[str], inside_effect: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                walk(child, [*names, child.name], inside_effect or is_effect(child))
                continue
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and child.func.attr in TRANSITIONS
                and not inside_effect
            ):
                found.append((names[-1] if names else "<module>", child.func.attr, child.lineno))
            walk(child, names, inside_effect)

    walk(ast.parse(source), [], False)
    return found


def test_the_scan_finds_a_planted_transition():
    planted = "def sneaky(s, rec):\n    return rec.finished()\n"
    assert scan(planted, "specs.py") == [("sneaky", "finished", 2)]
    effect = "@changeflow.effect('change', 'a>b:c')\ndef fx(s, ref, t):\n    rec.finished()\n"
    assert scan(effect, "specs.py") == []


@pytest.mark.parametrize("module", MODULES)
def test_no_inline_change_level_transition(module):
    source = (SRC / module).read_text("utf-8")
    unknown = [
        (fn, attr, line) for fn, attr, line in scan(source, module) if (module, fn) not in ALLOWED
    ]
    assert unknown == [], f"{module}: transition outside a registered effect"
