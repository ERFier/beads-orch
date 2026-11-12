from __future__ import annotations

import argparse
import tomllib
from pathlib import Path

import pytest

from beads_orch.app.cli import parser

ROOT = Path(__file__).resolve().parents[2]


def test_req377_extra_in_build_config() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text())
    project = data["project"]
    extras = project["optional-dependencies"]
    argcomplete = {
        name: [requirement for requirement in requirements if "argcomplete" in requirement.lower()]
        for name, requirements in extras.items()
    }
    argcomplete = {name: requirements for name, requirements in argcomplete.items() if requirements}

    assert project["dependencies"] == []
    assert argcomplete == {
        "dev": ["argcomplete>=3.5,<4"],
        "completion": ["argcomplete>=3.5,<4"],
    }
    assert all(
        "<4" in requirement for requirements in argcomplete.values() for requirement in requirements
    )


def test_req353_build_mapping() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text())

    assert data["tool"]["hatch"]["build"]["targets"]["wheel"]["shared-data"] == {
        "completions/bash/orch": "share/bash-completion/completions/orch",
        "completions/zsh/_orch": "share/zsh/site-functions/_orch",
        "completions/fish/orch.fish": "share/fish/vendor_completions.d/orch.fish",
    }
    assert data["project"]["dependencies"] == []


@pytest.mark.parametrize(
    ("shell", "path"),
    [
        ("bash", "completions/bash/orch"),
        ("zsh", "completions/zsh/_orch"),
        ("fish", "completions/fish/orch.fish"),
    ],
)
def test_req353_loader_text(shell: str, path: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert parser.cmd_completion(argparse.Namespace(shell=shell)) is None
    rendered = capsys.readouterr().out
    loader = (ROOT / path).read_text()
    body = "".join(
        line
        for line in loader.splitlines(keepends=True)
        if not line.startswith(("# Static completion loader", "# Regenerate:"))
    )

    assert "ADR-0077" in loader and f"orch completion {shell}" in loader
    assert not loader.startswith("#!")
    assert body == rendered
    if shell == "zsh":
        assert loader.startswith("#compdef orch\n")
