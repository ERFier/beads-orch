from __future__ import annotations

import argparse
import re
import tomllib
from pathlib import Path

from beads_orch.cli import HIDDEN_COMMANDS, build_parser

ROOT = Path(__file__).resolve().parents[2]


def test_req353_build_mapping() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text())

    assert data["tool"]["hatch"]["build"]["targets"]["wheel"]["shared-data"] == {
        "completions/bash/orch": "share/bash-completion/completions/orch"
    }
    assert data["project"]["dependencies"] == []


def test_req353_loader_text() -> None:
    loader = (ROOT / "completions/bash/orch").read_text()
    lines = [
        line for line in loader.splitlines() if line.strip() and not line.lstrip().startswith("#")
    ]

    assert not loader.startswith("#!")
    assert lines == ['eval -- "$(command orch completion bash 2>/dev/null)"']

    subparsers = next(
        action
        for action in build_parser()._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    public_names = [name for name in subparsers.choices if name not in HIDDEN_COMMANDS]
    assert [name for name in public_names if re.search(rf"\b{re.escape(name)}\b", lines[0])] == [
        "completion"
    ]
