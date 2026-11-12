"""REQ-722: every module of src/beads_orch belongs to a layer (change legacy-dissolution).

Report-only while phase 2 runs: a module outside the layer packages is allowed when the legacy
ratchet records it (ADR-0168 Decision 6). Step P2-13 empties the legacy layer, removes the
ratchet and sets `STRICT`; from then on any module outside the layers fails, by name.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "beads_orch"
RECORD = Path(__file__).with_name("legacy_ratchet.txt")
LAYERS = frozenset({"core", "ports", "services", "platform", "store", "adapters", "app"})
TOP_LEVEL = frozenset({"__init__.py", "__main__.py"})
#: Set by P2-13 when the legacy layer is empty (legacy-dissolution, tasks.md 9.4).
STRICT = False


def outside_layers(root: Path) -> list[str]:
    """Module paths below `root` that are in no layer package, except the top-level two."""
    out = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if rel.parts[0] in LAYERS or (len(rel.parts) == 1 and rel.name in TOP_LEVEL):
            continue
        out.append(rel.as_posix())
    return out


def allowed() -> set[str]:
    """The legacy modules the ratchet records; empty once STRICT is set."""
    if STRICT or not RECORD.exists():
        return set()
    return {
        line.split()[0]
        for line in RECORD.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def test_req722_every_module_belongs_to_a_layer():
    stray = [m for m in outside_layers(SOURCE) if m not in allowed()]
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


def test_req722_the_report_only_list_is_the_ratchet_list():
    # While STRICT is off, exactly the ratchet's modules may stay outside the layers.
    assert STRICT or set(outside_layers(SOURCE)) == allowed()
