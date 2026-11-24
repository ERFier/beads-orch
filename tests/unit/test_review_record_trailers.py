"""REQ-166: only the ticket merge passes review trailers (ADR-0027 Decision 6).

Moved from `tests/integration/test_review_record.py`: it reads the source of the merge service
and starts no process.
"""

from __future__ import annotations

import ast
import inspect

import pytest

from beads_orch.services import merge as merge_service


def _is_merge_into(node: ast.Call) -> bool:
    """A call of `merge_into(...)` or of the method `<vcs>.merge_into(...)`."""
    func = node.func
    return getattr(func, "id", "") == "merge_into" or getattr(func, "attr", "") == "merge_into"


@pytest.mark.req("REQ-166")
def test_only_ticket_and_change_merges_pass_trailers():
    # the ticket merge moved to the merge service (REQ-622); the change merge moved to it too
    for module, expected in ((merge_service, {"merge"}),):
        tree = ast.parse(inspect.getsource(module))
        owners = {}
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name != "merge_into":  # not the delegate
                for node in ast.walk(fn):
                    if isinstance(node, ast.Call) and _is_merge_into(node):
                        owners[(fn.name, node.lineno)] = [k.arg for k in node.keywords]
        passing = {name for (name, _), kws in owners.items() if "trailers" in kws}
        assert passing == expected
        assert {name for name, _ in owners} >= expected
