"""REQ-729: orch's own size ratchet is part of the gate (ADR-0169).

The check runs in-process over the working tree: no process starts, no `bd`, no git.
"""

from __future__ import annotations

import dataclasses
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
    # A real entry of the repository budget, with its value moved by `delta` from the
    # file's measured count; every other entry stays as the repository has it.
    sizes = measure(ROOT)
    budget = sb.parse(BUDGET_FILE.read_text(encoding="utf-8"))
    path = sorted(budget.files)[0]
    size = sizes[path]
    entry = budget.files[path]
    tweaked = dataclasses.replace(
        budget, files={**budget.files, path: dataclasses.replace(entry, lines=size + delta)}
    )

    (violation,) = sb.check(sizes, tweaked)

    assert violation.kind == kind
    assert violation.path == path
    assert violation.lines == size
    assert violation.budget == size + delta
    if kind == "over":
        assert path in violation.message
        assert str(size) in violation.message
        assert str(size + delta) in violation.message
