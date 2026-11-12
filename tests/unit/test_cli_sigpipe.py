from __future__ import annotations

import pytest

from beads_orch.app.cli.main import _read_only
from beads_orch.app.cli.parser import build_parser


@pytest.mark.parametrize(
    ("argv", "read_only"),
    [
        (["status"], True),
        (["prompts"], True),
        (["prompts", "--copy", "all"], False),
        (["--config", "status", "run"], False),
        (["run"], False),
        (["metrics"], True),
        (["metrics", "--tests"], True),
        (["metrics", "--csv", "out"], False),
        (["metrics", "--tests", "--csv", "out"], False),
    ],
)
def test_sigpipe_default_only_for_parsed_read_only_operations(argv, read_only):
    assert _read_only(build_parser().parse_args(argv)) is read_only
