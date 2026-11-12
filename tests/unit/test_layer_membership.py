"""REQ-722: every module of src/beads_orch belongs to a layer (change legacy-dissolution).

While phase 2 ran, this check allowed the modules the legacy ratchet recorded (ADR-0168
Decision 6). Step P2-13 emptied the legacy layer and removed the ratchet: any module outside the
layer packages, except the top-level `__init__.py` and `__main__.py`, fails by name.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "beads_orch"
LAYERS = frozenset({"core", "ports", "services", "platform", "store", "adapters", "app"})
TOP_LEVEL = frozenset({"__init__.py", "__main__.py"})


def outside_layers(root: Path) -> list[str]:
    """Module paths below `root` that are in no layer package, except the top-level two."""
    out = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if rel.parts[0] in LAYERS or (len(rel.parts) == 1 and rel.name in TOP_LEVEL):
            continue
        out.append(rel.as_posix())
    return out


def test_req722_every_module_belongs_to_a_layer():
    stray = outside_layers(SOURCE)
    assert stray == [], f"modules outside the layer packages: {stray}"


def test_req722_a_module_outside_the_layers_is_named(tmp_path):
    for rel in (
        "__init__.py",
        "__main__.py",
        "core/flow.py",
        "app/cli/__init__.py",
        "extra.py",
        "misc/deep.py",
    ):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("")
    assert outside_layers(tmp_path) == ["extra.py", "misc/deep.py"]
