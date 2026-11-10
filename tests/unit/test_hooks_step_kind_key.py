from __future__ import annotations

import pytest

from beads_orch.platform.hooks import step_kind_key


@pytest.mark.parametrize(
    ("step", "kinds", "expected"),
    [
        ("plan", {"plan", "command:"}, "plan"),
        ("command:x", {"plan", "command:"}, "command:"),
        ("other", {"plan", "command:"}, None),
        ("a:b", {"a"}, None),
    ],
)
def test_step_kind_key(step, kinds, expected) -> None:
    assert step_kind_key(step, kinds) == expected
