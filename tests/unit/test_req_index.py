"""Keep requirement tags resolvable through the threat model and living specs."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from beads_orch.core import itemdocs

ROW_PATTERN = r"^\| \*\*(REQ-\d+)\*\*"
INDEX_PATTERN = r"^\| (REQ-\d+) \| (security|functional|spec|merged|obsolete) \|"
REGISTER_PATTERN = r"^\| (REQ-\d+) \| (security|functional|spec|merged|obsolete) \| ([^\n]+) \|$"


def problems(
    register: str, files: set[str], test_sources: dict[str, str], spec_dirs: set[str]
) -> list[str]:
    """Return failures by id, reading the register, file names and Python as text only."""
    index = re.findall(REGISTER_PATTERN, register, re.M)
    indexed = {rid for rid, _, _ in index}
    failures = []
    for rid, kind, where in index:
        if kind == "merged":
            target = re.match(r"into (REQ-\d+), case \([a-z]\)", where)
            if target is None or f"{target.group(1)}.md" not in files:
                failures.append(f"{rid}: merged register line has no target file: {where}")
        elif kind == "spec":
            capability = where.partition(":")[0].strip()
            if capability not in spec_dirs:
                failures.append(f"{rid}: spec register line has no spec file: {where}")

    referenced = set()
    for source in test_sources.values():
        referenced.update(
            f"REQ-{number}"
            for number in re.findall(r"^\s*(?:async\s+)?def test_req(\d+)", source, re.M)
        )
        referenced.update(re.findall(r"\breq\(\s*['\"](REQ-\d+)['\"]\s*\)", source))
    for rid in sorted(referenced - indexed, key=lambda rid: int(rid[4:])):
        failures.append(f"{rid}: test id has no register line")
    return failures


def misplaced(security_dir: Path) -> list[str]:
    """Return the other Markdown files directly in the directory that hold REQ rows or lines."""
    found = []
    for path in sorted(security_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        if re.search(ROW_PATTERN, text, re.M) or re.search(INDEX_PATTERN, text, re.M):
            found.append(f"{path.name}: holds REQ rows or register lines")
    return found


def spec_dirs(root: Path) -> set[str]:
    """Return living and open-change capability names."""
    living = {path.parent.name for path in (root / "openspec/specs").glob("*/spec.md")}
    open_changes = {
        path.parent.name for path in (root / "openspec/changes").glob("*/specs/*/spec.md")
    }
    return living | open_changes


def test_req_index_resolves_in_this_repo():
    root = Path(__file__).resolve().parents[2]
    folder = root / "docs/security/requirements"
    register = (folder / "README.md").read_text(encoding="utf-8")
    files = {path.name for path in folder.glob("REQ-*.md")}
    sources = {
        str(path.relative_to(root)): path.read_text(encoding="utf-8")
        for path in (root / "tests").rglob("*.py")
    }
    assert problems(register, files, sources, spec_dirs(root)) == []
    assert misplaced(root / "docs/security") == []
    items = {
        name: itemdocs.parse_item(itemdocs.REQ, (folder / name).read_text(encoding="utf-8"))
        for name in sorted(files)
    }
    risks = (root / "docs/security/risk-register.md").read_text(encoding="utf-8")
    assert itemdocs.check(itemdocs.REQ, items, register.splitlines(), risks) == []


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
    register = f"| ID | class | where |\n|---|---|---|\n{index_line}\n"
    found = problems(register, {"REQ-1.md"}, {"tests/test_example.py": source}, spec_dirs)
    if offending_id is None:
        assert found == []
    else:
        assert len(found) == 1
        assert found[0].startswith(f"{offending_id}:")


@pytest.mark.parametrize(
    ("name", "line"),
    [
        # Split the synthetic ids so the repo scan does not treat them as real tags.
        ("threat-model.md", "| **" + "REQ-999** | x |"),
        ("threat-model.md", "| " + "REQ-999 | spec | x |"),
        ("security-requirements.md", "| " + "REQ-999 | spec | x |"),
    ],
    ids=["row", "register-line", "stub"],
)
def test_requirement_line_outside_the_requirements_file(tmp_path, name, line):
    (tmp_path / name).write_text(f"# Heading\n\n{line}\n", "utf-8")
    found = misplaced(tmp_path)
    assert len(found) == 1
    assert found[0].startswith(f"{name}:")
