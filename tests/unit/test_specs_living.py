"""Every living OpenSpec spec under openspec/specs has a scenario for each requirement.

Same rule as `openspec validate --strict` ("Each requirement MUST include at least one
#### Scenario: block"), checked offline by reading the text only. Headings inside fenced
code are not headings, and a scenario counts only with body text under it, as OpenSpec does.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPECS = ROOT / "openspec" / "specs"
HEADING = re.compile(r"(#{1,6})(?:\s|$)")
FENCE = re.compile(r"(`{3,}|~{3,})")


def scenario_gaps(path: Path) -> list[str]:
    """`<file>: <requirement>` for each requirement with no scenario that has body text."""
    gaps: list[str] = []
    current: str | None = None
    scenario_open = False  # a `#### Scenario:` heading seen, body text not yet seen
    has_scenario = False
    fence: str | None = None  # the opening fence run, e.g. "````"
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if fence is not None:
            # A fence closes only on a run of the same character, at least as long as the opener.
            closing = FENCE.fullmatch(stripped)
            if closing and closing.group(1)[0] == fence[0] and len(closing.group(1)) >= len(fence):
                fence = None
            if stripped and scenario_open:
                has_scenario, scenario_open = True, False
            continue
        opening = FENCE.match(stripped)
        if opening:
            fence = opening.group(1)
            if scenario_open:
                has_scenario, scenario_open = True, False
            continue
        heading = HEADING.match(line)
        if heading:
            level = len(heading.group(1))
            if level <= 3:
                # A requirement or section heading ends the previous requirement.
                if current is not None and not has_scenario:
                    gaps.append(f"{path}: {current}")
                is_requirement = line.startswith("### Requirement:")
                current = line[len("### Requirement:") :].strip() if is_requirement else None
                scenario_open = has_scenario = False
            elif line.startswith("#### Scenario:") and current is not None:
                scenario_open = True
            else:
                # Any other heading ends an open scenario without giving it body text.
                scenario_open = False
        elif stripped and scenario_open:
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
        "### Requirement: scenario ended by a heading\n"
        "The text.\n"
        "\n"
        "#### Scenario: no body either\n"
        "\n"
        "#### Other\n"
        "Body text under a heading, not under the scenario.\n"
        "\n"
        "### Requirement: fake scenario in a longer fence\n"
        "The text.\n"
        "\n"
        "````md\n"
        "```\n"
        "#### Scenario: fake, still inside the four-backtick fence\n"
        "- **WHEN** x\n"
        "```\n"
        "````\n"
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
        f"{spec}: scenario ended by a heading",
        f"{spec}: fake scenario in a longer fence",
    ]
