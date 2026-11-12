"""REQ-729: orch's own size ratchet is part of the gate (ADR-0169).

The check runs in-process over the working tree: no process starts, no `bd`, no git.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from beads_orch.services import sizebudget as sb

ROOT = Path(__file__).resolve().parents[2]
BUDGET_FILE = ROOT / "size-budget.toml"
GROUP_DIRS = ("src", "tests")


def measure(root: Path) -> dict[str, int]:
    """Physical line counts of the `*.py` files under `src/` and `tests/`, keyed by POSIX path."""
    sizes: dict[str, int] = {}
    for name in GROUP_DIRS:
        for path in sorted((root / name).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            sizes[path.relative_to(root).as_posix()] = sb.count_lines(path.read_bytes())
    return sizes


def test_req729_size_budget_holds() -> None:
    budget = sb.parse(BUDGET_FILE.read_text(encoding="utf-8"))
    violations = sb.check(measure(ROOT), budget)
    assert not violations, "\n".join(v.message for v in violations)


@pytest.mark.parametrize(
    ("delta", "kind"),
    [
        # A change grows a large module: the entry is one line below the file's count.
        pytest.param(-1, "over", id="grows-past-entry"),
        # Budget kept tight: the entry is 51 lines above the file, beyond the slack of 50.
        pytest.param(51, "loose", id="shrunk-beyond-slack"),
    ],
)
def test_req729_budget_scenarios(delta: int, kind: str) -> None:
    sizes = measure(ROOT)
    path = "src/beads_orch/app/agents.py"
    budget = sb.parse(BUDGET_FILE.read_text(encoding="utf-8"))
    entry = budget.files[path]
    assert entry.lines == sizes[path]
    entries = dict(budget.files)
    entries[path] = sb.Entry(path, sizes[path] + delta, entry.reason)
    copied = replace(budget, files=entries)

    (violation,) = sb.check(sizes, copied)

    assert violation.kind == kind
    assert violation.path == path
    assert violation.lines == sizes[path]
    assert violation.budget == sizes[path] + delta
    if kind == "over":
        assert path in violation.message
        assert str(sizes[path]) in violation.message
        assert str(sizes[path] + delta) in violation.message
