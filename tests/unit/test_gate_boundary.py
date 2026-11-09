"""REQ-692: the gate layering of `gitops-gate-split`; `gatebackends` does not import `gitops`.

The checks read the source (AST), at any depth, so an import inside a function counts too.
The next tickets of the change extend this file.
"""

from __future__ import annotations

import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "beads_orch"


def imports_of(module: str, source: str, target: str) -> list[str]:
    """`module:line` for every import of the sibling module `target` in `source`."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            names = [a.name for a in node.names]
            if node.level == 1 and (
                node.module == target or (node.module is None and target in names)
            ):
                found.append(f"{module}:{node.lineno}")
            elif node.level == 0 and (
                node.module == f"beads_orch.{target}"
                or (node.module == "beads_orch" and target in names)
            ):
                found.append(f"{module}:{node.lineno}")
        elif isinstance(node, ast.Import):
            if any(a.name == f"beads_orch.{target}" for a in node.names):
                found.append(f"{module}:{node.lineno}")
    return found


def test_req692_backend_imports_gitops():
    real = (SOURCE / "gatebackends.py").read_text(encoding="utf-8")
    assert imports_of("gatebackends", real, "gitops") == []
    snippet = "def f():\n    x = 1\n    from . import gitops\n    return gitops\n"
    assert imports_of("gatebackends", snippet, "gitops") == ["gatebackends:3"]


def test_req692_adapter_copies_equal_services_gate():
    """The adapter's private copies of the pure readers equal `services.gate` (ADR-0119)."""
    from beads_orch.adapters import gate as adapter
    from beads_orch.services import gate as policy

    assert adapter._ID_OK.pattern == policy._ID_OK.pattern
    samples = [
        "FAILED tests/a.py::t1 - boom\nERROR tests/b.py::t2\nFAILED tests/a.py::t1\n",
        "ERROR collecting tests/x.py\nerrors during collection\n",
        "Different tests were collected between gw0 and gw1",
        "worker 'gw3' crashed while running",
        "",
        "FAILED --evil\nFAILED a b\nFAILED " + "x" * 300 + "\nFAILED $(rm).py\n",
        "".join(f"FAILED t{i}.py::x\n" for i in range(15)),
    ]
    for out in samples:
        assert adapter._gate_test_ids(out) == policy.gate_test_ids(out)
        assert adapter._collection_failure(out) == policy.collection_failure(out)
