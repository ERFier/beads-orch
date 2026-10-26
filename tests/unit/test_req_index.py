"""Keep requirement tags resolvable through the threat model and living specs."""

from __future__ import annotations

import re
from pathlib import Path

import pytest


def problems(model: str, test_sources: dict[str, str], spec_dirs: set[str]) -> list[str]:
    """Return failures by id, reading Markdown and Python as text only."""
    section = re.search(r"^## Security requirements\s*\n(.*?)(?=^## |\Z)", model, re.M | re.S)
    requirements = section.group(1) if section else ""
    rows = set(re.findall(r"^\| \*\*(REQ-\d+)\*\*", requirements, re.M))
    index_section = re.search(
        r"^### Requirement index\s*\n(.*?)(?=^#{1,3} |\Z)", requirements, re.M | re.S
    )
    index = re.findall(
        r"^\| (REQ-\d+) \| (security|spec|merged|obsolete) \| ([^\n|]+) \|$",
        index_section.group(1) if index_section else "",
        re.M,
    )
    indexed = {rid for rid, _, _ in index}
    failures = []
    for rid, kind, where in index:
        if kind == "merged":
            target = re.match(r"into (REQ-\d+), case \([a-z]\)", where)
            if target is None or target.group(1) not in rows:
                failures.append(f"{rid}: merged index line has no target row: {where}")
        elif kind == "spec":
            capability = where.partition(":")[0].strip()
            if capability not in spec_dirs:
                failures.append(f"{rid}: spec index line has no spec file: {where}")

    referenced = set()
    for source in test_sources.values():
        referenced.update(
            f"REQ-{number}"
            for number in re.findall(r"^\s*(?:async\s+)?def test_req(\d+)", source, re.M)
        )
        referenced.update(re.findall(r"\breq\(\s*['\"](REQ-\d+)['\"]\s*\)", source))
    for rid in sorted(referenced - rows - indexed, key=lambda rid: int(rid[4:])):
        failures.append(f"{rid}: test id has neither a requirement row nor an index line")
    return failures


def spec_dirs(root: Path) -> set[str]:
    """Return living and open-change capability names."""
    living = {path.parent.name for path in (root / "openspec/specs").glob("*/spec.md")}
    open_changes = {
        path.parent.name for path in (root / "openspec/changes").glob("*/specs/*/spec.md")
    }
    return living | open_changes


def test_req_index_resolves_in_this_repo():
    root = Path(__file__).resolve().parents[2]
    model = (root / "docs/security/threat-model.md").read_text(encoding="utf-8")
    sources = {
        str(path.relative_to(root)): path.read_text(encoding="utf-8")
        for path in (root / "tests").rglob("*.py")
    }
    assert problems(model, sources, spec_dirs(root)) == []


def test_spec_dirs_include_open_changes(tmp_path):
    for relative in (
        "openspec/specs/a/spec.md",
        "openspec/changes/c1/specs/b/spec.md",
        "openspec/changes/archive/old/specs/z/spec.md",
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    assert spec_dirs(tmp_path) == {"a", "b"}


@pytest.mark.parametrize(
    ("index_line", "source", "spec_dirs", "offending_id"),
    [
        pytest.param("", "def test_req999_x(): pass", set(), "REQ-999", id="missing-name"),
        # Split the synthetic marker so the repo scan does not treat it as a real tag.
        pytest.param("", '@pytest.mark.req("' + 'REQ-999")', set(), "REQ-999", id="missing-marker"),
        pytest.param(
            "| REQ-7 | spec | instance-lock: Single instance |",
            'def test_req7_x(): pass\n@pytest.mark.req("REQ-7")',
            {"instance-lock"},
            None,
            id="moved-id",
        ),
        pytest.param(
            "| REQ-9 | merged | into REQ-500, case (b) |",
            "",
            set(),
            "REQ-9",
            id="missing-merged-target",
        ),
        pytest.param("| REQ-9 | spec | nosuch: x |", "", set(), "REQ-9", id="missing-spec-target"),
    ],
)
def test_index_resolution_scenarios(index_line, source, spec_dirs, offending_id):
    model = (
        "## Security requirements\n\n### Requirement index\n\n"
        "| ID | class | where |\n|---|---|---|\n"
        f"{index_line}\n"
        "\n| ID | Requirement | Security test case | Blocks release |\n"
        "|---|---|---|---|\n"
        "\n## Risk register\n"
    )
    found = problems(model, {"tests/test_example.py": source}, spec_dirs)
    if offending_id is None:
        assert found == []
    else:
        assert len(found) == 1
        assert found[0].startswith(f"{offending_id}:")
