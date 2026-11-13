"""The gate for orch's own single-path registry (ADR-0173, REQ-741)."""

from __future__ import annotations

from pathlib import Path

import pytest

from beads_orch.services import singlepaths as sp

REPO = Path(__file__).resolve().parents[2]


def violations(root: Path, registry_text: str) -> list[sp.Violation]:
    """Check every `.py` under `<root>/src` in-process against the registry (REQ-740)."""
    registry = sp.parse(registry_text)
    sources: dict[str, str] = {}
    packages: set[str] = set()
    for path in sorted((root / "src").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(root).as_posix()
        module = sp.module_of(rel, registry.roots)
        if module is None:
            continue
        sources[module] = path.read_text(encoding="utf-8")
        if path.name == "__init__.py":
            packages.add(module)
    found = sp.sites(sources, registry, packages)
    return sp.check(found, registry)


def test_req741_single_paths_hold() -> None:
    registry_text = (REPO / "path-registry.toml").read_text(encoding="utf-8")
    found = violations(REPO, registry_text)
    assert not found, "second paths or registry drift:\n" + "\n".join(v.message for v in found)


SECOND_PATH = "import subprocess\n\ndef run():\n    subprocess.run(['true'])\n"


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        pytest.param(
            {"beads_orch/app/new.py": SECOND_PATH},
            ("new", "process-start", "beads_orch.app.new"),
            id="adds-second-path",
        ),
        pytest.param(
            {"beads_orch/app/cli/work.py": "x = 1\n"},
            ("stale", "atomic-replace", "beads_orch.app.cli.work"),
            id="kept-tight",
        ),
    ],
)
def test_req741_registry_tracks_the_tree(
    tmp_path: Path, files: dict[str, str], expected: tuple[str, str, str]
) -> None:
    registry_text = (REPO / "path-registry.toml").read_text(encoding="utf-8")
    for rel, text in files.items():
        target = tmp_path / "src" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    found = violations(tmp_path, registry_text)
    keys = {(v.kind, v.operation, v.module) for v in found}
    assert expected in keys, "\n".join(v.message for v in found)
