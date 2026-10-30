"""The "Gates in other languages" documentation (ADR-0078, REQ-381)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUARDS = ("${ORCH_GATE_REPORT:+", '-n "${ORCH_GATE_REPORT:-}"', '-z "${ORCH_GATE_REPORT:-}"')


def gates_section() -> str:
    lines = (ROOT / "docs" / "extending.md").read_text().splitlines()
    start = lines.index("### Gates in other languages")
    out: list[str] = []
    fenced = False
    for line in lines[start:]:
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and out and re.match(r"#{1,3} ", line):
            break
        out.append(line)
    return "\n".join(out)


def fenced_lines(text: str) -> list[str]:
    result: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif fenced:
            result.append(line)
    return result


def test_req381_runners_named() -> None:
    text = gates_section()
    low = text.lower()
    for name in ("gotestsum", "vitest", "jest-junit", "cargo nextest", "surefire", "gradle"):
        assert name in low, name
    guarded = [ln for ln in fenced_lines(text) if "ORCH_GATE_REPORT" in ln]
    assert guarded
    for line in guarded:
        assert any(g in line for g in GUARDS), line
    assert "ORCH_GATE_CHANGED" in text
    assert "pytest summary" in text


def test_req381_readme_link() -> None:
    readme = (ROOT / "README.md").read_text()
    section = readme.split("\n## Gates\n", 1)[1].split("\n## ", 1)[0]
    assert "extending.md#gates-in-other-languages" in section
