"""The legacy ratchet of phase 2 (ADR-0168 Decision 6).

`legacy_ratchet.txt` records every module of the legacy layer (a module of `src/beads_orch` outside
the layer packages, except `__init__.py` and `__main__.py`) with its line count. The list only
shrinks: a legacy module that is not on it, or that has more lines than recorded, fails. A module
that moved away or got shorter must be lowered in the same branch, so the list stays exact.

Rewrite the list after a move with `python tests/unit/test_legacy_ratchet.py --write`; raising a
number needs a reason in the commit (ADR-0168 Decision 6).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "beads_orch"
RECORD = Path(__file__).with_name("legacy_ratchet.txt")
#: The layer packages of docs/architecture-target.md; everything else is legacy.
LAYER_PACKAGES = frozenset({"core", "ports", "services", "platform", "store", "adapters", "app"})
KEEP = frozenset({"__init__.py", "__main__.py"})


def legacy_modules() -> dict[str, int]:
    """Module path below src/beads_orch -> line count, for every legacy module."""
    out: dict[str, int] = {}
    for path in sorted(SOURCE.rglob("*.py")):
        rel = path.relative_to(SOURCE)
        if rel.parts[0] in LAYER_PACKAGES or (len(rel.parts) == 1 and rel.name in KEEP):
            continue
        out[rel.as_posix()] = len(path.read_text(encoding="utf-8").splitlines())
    return out


def recorded() -> dict[str, int]:
    out: dict[str, int] = {}
    for line in RECORD.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, count = line.rsplit(maxsplit=1)
        out[name] = int(count)
    return out


def problems(now: dict[str, int], rec: dict[str, int]) -> list[str]:
    out = []
    for name, n in sorted(now.items()):
        if name not in rec:
            out.append(f"{name}: new legacy module ({n} lines); put it into a layer package")
        elif n > rec[name]:
            out.append(f"{name}: {n} lines, recorded {rec[name]}; the legacy layer may not grow")
        elif n < rec[name]:
            out.append(f"{name}: {n} lines, recorded {rec[name]}; lower the record (--write)")
    out += [
        f"{name}: gone; remove it from the record (--write)"
        for name in sorted(rec.keys() - now.keys())
    ]
    return out


def write() -> None:
    now = legacy_modules()
    head = "# Legacy modules and their line counts (ADR-0168 Decision 6). Only shrinks.\n"
    body = "".join(f"{name} {n}\n" for name, n in sorted(now.items()))
    total = f"# {len(now)} modules, {sum(now.values())} lines\n"
    RECORD.write_text(head + total + body, encoding="utf-8")


def test_the_legacy_layer_only_shrinks():
    assert problems(legacy_modules(), recorded()) == []


def test_problems_name_each_kind_of_drift():
    rec = {"a.py": 10, "b.py": 10, "gone.py": 5}
    now = {"a.py": 11, "b.py": 9, "new.py": 1}
    got = problems(now, rec)
    assert [p.split(":")[0] for p in got] == ["a.py", "b.py", "new.py", "gone.py"]
    assert "may not grow" in got[0] and "lower" in got[1] and "new legacy" in got[2]
    assert problems({"a.py": 10}, {"a.py": 10}) == []


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        write()
    else:
        sys.exit("usage: python tests/unit/test_legacy_ratchet.py --write")
