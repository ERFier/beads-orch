"""REQ-377: argcomplete is an optional extra, imported lazily only in cli.py (ADR-0077 D1)."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

import beads_orch
from beads_orch.app.cli import main, parser


@pytest.fixture
def no_extra(monkeypatch):
    monkeypatch.setitem(sys.modules, "argcomplete", None)


def test_req377_orch_runs_without_the_extra(no_extra, capsys):
    with pytest.raises(SystemExit) as e:
        main.main(["--help"])
    assert e.value.code == 0
    assert "completion" in capsys.readouterr().out
    assert parser.build_parser() is not None


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_req377_completion_names_the_extra(no_extra, capsys, shell):
    with pytest.raises(SystemExit) as e:
        main.main(["completion", shell])
    assert e.value.code == 1
    assert "beads-orch[completion]" in capsys.readouterr().err


def test_req377_tab_without_the_extra_runs_nothing(no_extra, monkeypatch, capsys):
    called = []
    monkeypatch.setattr("beads_orch.app.cli.parser.cmd_status", lambda a: called.append(a))
    monkeypatch.setattr("beads_orch.app.cli.status.cmd_status", lambda a: called.append(a))
    monkeypatch.setenv("_ARGCOMPLETE", "1")
    with pytest.raises(SystemExit) as e:
        main.main(["status"])
    assert e.value.code == 1
    out = capsys.readouterr()
    assert (out.out, out.err, called) == ("", "", [])


def test_req377_only_cli_imports_argcomplete():
    src = Path(beads_orch.__file__).parent
    for path in src.rglob("*.py"):
        tree = ast.parse(path.read_text("utf-8"))
        for node in ast.walk(tree):
            names = (
                [x.name for x in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            if any(n.split(".")[0] == "argcomplete" for n in names):
                assert path.as_posix().endswith("app/cli/parser.py"), path
                assert node not in tree.body, "module-level argcomplete import"
