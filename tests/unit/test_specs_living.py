"""Every living OpenSpec spec under openspec/specs has a scenario for each requirement.

Same rule as `openspec validate --strict` ("Each requirement MUST include at least one
#### Scenario: block"), checked offline by reading the text only. Headings inside fenced
code are not headings, and a scenario counts only with body text under it, as OpenSpec does.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPECS = ROOT / "openspec" / "specs"
FENCES = ("```", "~~~")


def scenario_gaps(path: Path) -> list[str]:
    """`<file>: <requirement>` for each requirement with no scenario that has body text."""
    gaps: list[str] = []
    current: str | None = None
    scenario_open = False  # a `#### Scenario:` heading seen, body text not yet seen
    has_scenario = False
    fence: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if fence is not None:
            if stripped.startswith(fence):
                fence = None
            if stripped and scenario_open:
                has_scenario, scenario_open = True, False
            continue
        if stripped.startswith(FENCES):
            fence = stripped[:3]
            if scenario_open:
                has_scenario, scenario_open = True, False
            continue
        if line.startswith("### Requirement:") or line.startswith("## "):
            if current is not None and not has_scenario:
                gaps.append(f"{path}: {current}")
            current = line[len("### Requirement:") :].strip() if line.startswith("### ") else None
            scenario_open = has_scenario = False
        elif line.startswith("#### Scenario:") and current is not None:
            scenario_open = True
        elif stripped and not stripped.startswith("#") and scenario_open:
            has_scenario, scenario_open = True, False
    if current is not None and not has_scenario:
        gaps.append(f"{path}: {current}")
    return gaps


def test_every_living_requirement_has_a_scenario() -> None:
    files = sorted(SPECS.glob("*/spec.md"))
    assert files, "no living specs found"
    gaps = [gap for path in files for gap in scenario_gaps(path)]
    assert gaps == []


def test_requirement_without_scenario_is_named(tmp_path: Path) -> None:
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
        "### Requirement: fenced only\n"
        "The text.\n"
        "\n"
        "```md\n"
        "#### Scenario: inside a code example\n"
        "- **WHEN** x\n"
        "```\n"
        "\n"
        "### Requirement: empty scenario\n"
        "The text.\n"
        "\n"
        "#### Scenario: no body\n"
        "\n"
        "### Requirement: last one\n"
        "The text.\n"
        "\n"
        "#### Scenario: covered too\n"
        "- **WHEN** x\n"
        "- **THEN** y\n",
        encoding="utf-8",
    )
    assert scenario_gaps(spec) == [
        f"{spec}: has none",
        f"{spec}: fenced only",
        f"{spec}: empty scenario",
    ]
