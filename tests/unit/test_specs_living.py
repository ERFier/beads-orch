"""Every living OpenSpec spec under openspec/specs has a scenario for each requirement.

Same rule as `openspec validate --strict` ("Each requirement MUST include at least one
#### Scenario: block"), checked offline by reading the text only.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPECS = ROOT / "openspec" / "specs"


def scenario_gaps(path: Path) -> list[str]:
    """`<file>: <requirement>` for each requirement heading with no `#### Scenario:` before
    the next requirement or `##` heading."""
    gaps: list[str] = []
    current: str | None = None
    has_scenario = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("### Requirement:") or line.startswith("## "):
            if current is not None and not has_scenario:
                gaps.append(f"{path}: {current}")
            current = line[len("### Requirement:") :].strip() if line.startswith("### ") else None
            has_scenario = False
        elif line.startswith("#### Scenario:") and current is not None:
            has_scenario = True
    if current is not None and not has_scenario:
        gaps.append(f"{path}: {current}")
    return gaps


def test_every_living_requirement_has_a_scenario():
    files = sorted(SPECS.glob("*/spec.md"))
    assert files, "no living specs found"
    gaps = [gap for path in files for gap in scenario_gaps(path)]
    assert gaps == []


def test_requirement_without_scenario_is_named(tmp_path):
    spec = tmp_path / "spec.md"
    spec.write_text(
        "## Requirements\n"
        "\n"
        "### Requirement: has one\n"
        "The text.\n"
        "\n"
        "#### Scenario: covered\n"
        "- **WHEN** x\n"
        "- **THEN** y\n"
        "\n"
        "### Requirement: has none\n"
        "The text.\n"
        "\n"
        "### Requirement: last one\n"
        "The text.\n"
        "\n"
        "#### Scenario: covered too\n"
        "- **WHEN** x\n"
        "- **THEN** y\n",
        encoding="utf-8",
    )
    assert scenario_gaps(spec) == [f"{spec}: has none"]
