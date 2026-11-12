"""orch flow show: levels, formats, unknown repo and no side effects (ADR-0080)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app.cli import main
from beads_orch.app.cli import parser as cli_parser
from beads_orch.app.cli.status import _journal_row
from beads_orch.platform import util
from beads_orch.platform.config import Config

TOML = """
[workspace]
root = "."
system_repo = "s"
[tools.fake]
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Fake <fake@example.invalid>"
[repos.s]
path = "s"
level = "system"
base_branch = "main"
[repos.app]
path = "app"
base_branch = "develop"
[roles.worker]
level = "repo"
kind = "work"
tool = "fake"
prompt = "worker.md"
review_role = ""
[plugins]
modules = ["math"]
files = ["plug.py"]
"""


@pytest.fixture
def ws(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    (tmp_path / "plug.py").write_text("raise RuntimeError('flow show must not load plugins')\n")
    c = Config().load(tmp_path / "orch.toml")
    for mod in list(sys.modules.values()):
        if getattr(mod, "__name__", "").startswith("beads_orch") and hasattr(mod, "C"):
            monkeypatch.setattr(mod, "C", c, raising=False)
    return c


def _show(capsys, ws, *args):
    try:
        main.main(["--config", str(ws.path), "flow", "show", *args])
        rc = 0
    except SystemExit as e:
        rc = e.code
    out = capsys.readouterr()
    return rc, out.out, out.err


def test_req405_default_text(ws, capsys):
    rc, out, _ = _show(capsys, ws)
    heads = [f"{lv} (s)" for lv in ("pipeline", "change", "ticket", "review", "archive")]
    positions = [out.index(h) for h in heads]
    assert rc == 0
    assert positions == sorted(positions)


def test_req405_mermaid_one_level(ws, capsys):
    rc, out, _ = _show(capsys, ws, "--level", "ticket", "--format", "mermaid")
    assert rc == 0
    assert out.startswith("flowchart LR")
    assert out.count("subgraph ") == 1
    assert "subgraph ticket[" in out


def test_req405_dot(ws, capsys):
    rc, out, _ = _show(capsys, ws, "--format", "dot")
    assert rc == 0
    assert out.count("digraph orch_flow") == 1
    assert out.count('subgraph "cluster_') == 5


def test_req405_unknown_repo(ws, capsys):
    rc, out, err = _show(capsys, ws, "--repo", "nope")
    assert rc == 2 and out == "" and "nope" in err


def test_req401_json_document(ws, capsys):
    rc, out, _ = _show(capsys, ws, "--repo", "app", "--format", "json")
    doc = json.loads(out)
    assert rc == 0
    assert doc["schema"] == "orch-flow" and doc["v"] == 1 and doc["repo"] == "app"
    assert [lv["level"] for lv in doc["levels"]] == [
        "pipeline",
        "change",
        "ticket",
        "review",
        "archive",
    ]
    assert doc["instances"] == [] and doc["relations"] == []
    assert "plugin" not in out  # configured plugins are never loaded (ADR-0080 Decision 8)


def test_req407_no_side_effects(ws, capsys, monkeypatch):
    ws.data.mkdir(parents=True, exist_ok=True)
    (ws.data / "orch.lock").write_text("12345")

    def listing():
        return sorted((str(p.relative_to(ws.data)), p.read_bytes()) for p in ws.data.rglob("*"))

    def boom(*args, **kwargs):
        raise AssertionError("flow show must start no process and call no bd")

    for mod, name in ((beads, "bd"), (util, "sh"), (subprocess, "run"), (subprocess, "Popen")):
        monkeypatch.setattr(mod, name, boom)
    before = listing()
    rc, out, err = _show(capsys, ws)
    assert rc == 0 and out.strip()
    assert "plugin" not in err
    assert listing() == before


def test_req405_fixed_choices_complete(monkeypatch, safe_argcomplete_debug_stream):
    import io

    argcomplete = pytest.importorskip("argcomplete")
    line = "orch flow show --level t"
    for k, v in {
        "_ARGCOMPLETE": "1",
        "_ARGCOMPLETE_IFS": "\n",
        "COMP_LINE": line,
        "COMP_POINT": str(len(line)),
    }.items():
        monkeypatch.setenv(k, v)
    out = io.StringIO()

    def stop(code):
        raise SystemExit(code)

    with pytest.raises(SystemExit):
        argcomplete.CompletionFinder()(
            cli_parser.build_parser(), exit_method=stop, output_stream=out
        )
    assert out.getvalue().split() == ["ticket"]


def test_req405_format_choices_keep_argcompletes_completer():
    parser = cli_parser.build_parser()
    flow = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    show = flow.choices["flow"]._subparsers._group_actions[0].choices["show"]
    fmt = next(a for a in show._actions if a.dest == "format")
    assert not hasattr(fmt, "completer")
    assert fmt.choices == ["text", "mermaid", "dot", "bpmn", "json"]


def test_req407_hostile_repo_name_in_error_has_control_characters_removed(ws, capsys):
    rc, out, err = _show(capsys, ws, "--repo", "ev\x1b[31mil\x07\r\x00x")
    assert rc == 2 and out == ""
    assert "unknown repo" in err
    assert not any(ch in err for ch in "\x1b\x07\r\x00")


def test_req407_hostile_repo_name_in_text_format(tmp_path, capsys):
    (tmp_path / "orch.toml").write_text(
        '[workspace]\nsystem_repo = "ev\\u001b[31mil\\u0007"\n'
        '[repos."ev\\u001b[31mil\\u0007"]\npath = "s"\nbase_branch = "main"\n'
        '[roles.worker]\nlevel = "repo"\nkind = "work"\ntool = "fake"\n',
        encoding="utf-8",
    )
    c = Config().load(tmp_path / "orch.toml")
    assert all(ch in name for name in c.repos for ch in "\x1b\x07")
    rc, out, _ = _show(capsys, c)
    assert rc == 0 and "ev" in out
    assert not any(ch in out for ch in "\x1b\x07")


def test_journal_row_gate_discarded_uses_target_and_time():
    row = _journal_row(
        {"type": "gate_discarded", "target": "develop", "at": "2026-11-01T21:22:16+00:00"}, None
    )
    assert row[1] != "-"
    assert row[2:] == ("gate discarded (develop moved)", "-", "moved")
