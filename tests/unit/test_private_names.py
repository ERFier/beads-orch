"""orch's own private-name budget (ADR-0170, REQ-735): the gate walks the working tree."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from beads_orch.services import boundaries as b

REPO = Path(__file__).resolve().parents[2]
BUDGET = REPO / "boundary-budget.toml"


def _files(root: Path, roots) -> dict[str, str]:
    files: dict[str, str] = {}
    for r in roots:
        for path in sorted((root / r).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            files[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8")
    return files


def sources(root: Path, roots) -> dict[str, str]:
    """Module name -> source text of every `.py` under the roots."""
    return b.index(_files(root, roots), roots)[0]


def found_in_tree() -> b.Found:
    budget = b.parse(BUDGET.read_text(encoding="utf-8"))
    modules, packages = b.index(_files(REPO, budget.roots), budget.roots)
    return b.crossings(modules, packages)


def test_sources_keys_modules_and_skips_pycache(tmp_path):
    (tmp_path / "src" / "p" / "__pycache__").mkdir(parents=True)
    (tmp_path / "src" / "p" / "__init__.py").write_text("")
    (tmp_path / "src" / "p" / "m.py").write_text("x = 1")
    (tmp_path / "src" / "p" / "__pycache__" / "z.py").write_text("x = 1")
    assert sources(tmp_path, ["src"]) == {"p": "", "p.m": "x = 1"}


def report(violations: list[b.Violation], skipped: tuple[str, ...] = ()) -> str:
    """The gate's failure text: every violation with its kind, then skipped modules."""
    lines = [f"{v.kind}: {v.message}" for v in violations]
    lines += [f"{m} does not parse and was skipped" for m in skipped]
    return "\n".join(lines)


def test_req735_private_name_budget_holds():
    budget = b.parse(BUDGET.read_text(encoding="utf-8"))
    found = found_in_tree()
    problems = report(b.check(found.crossings, budget), found.skipped)
    assert not problems, problems


def _without_a_name(budget: b.Budget) -> tuple[b.Budget, b.Crossing]:
    first = budget.allows[0]
    crossing = b.Crossing(first.module, first.owner, first.names[0])
    allows = (dataclasses.replace(first, names=first.names[1:]), *budget.allows[1:])
    if not first.names[1:]:
        allows = budget.allows[1:]
    return dataclasses.replace(budget, allows=allows), crossing


def _with_an_unused_name(budget: b.Budget) -> tuple[b.Budget, b.Crossing]:
    first = budget.allows[0]
    crossing = b.Crossing(first.module, first.owner, "_never_crossed_name")
    allows = (dataclasses.replace(first, names=(*first.names, crossing.name)), *budget.allows[1:])
    return dataclasses.replace(budget, allows=allows), crossing


@pytest.mark.parametrize(
    ("change", "kind"),
    [(_without_a_name, "new"), (_with_an_unused_name, "stale")],
    ids=["a change uses another module's private name", "budget kept tight"],
)
def test_req735_budget_drift_is_reported(change, kind):
    budget, crossing = change(b.parse(BUDGET.read_text(encoding="utf-8")))
    violations = b.check(found_in_tree().crossings, budget)
    assert [(v.kind, v.module, v.owner, v.name) for v in violations] == [
        (kind, crossing.module, crossing.owner, crossing.name)
    ]
    assert crossing.module in violations[0].message
    assert crossing.owner in violations[0].message
    assert crossing.name in violations[0].message
    text = report(violations)
    assert text.startswith(f"{kind}: ")
    assert crossing.name in text
