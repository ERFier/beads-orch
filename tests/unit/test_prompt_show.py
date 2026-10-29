"""orch prompts show: role selection, source headers and the terminal-safe output form."""

from __future__ import annotations

import json
import sys

import pytest

import beads_orch
from beads_orch import agents, cli, gitops, kinds
from beads_orch.config import Config

TOML = """
[workspace]
root = "."
system_repo = "s"
prompts_dir = "p"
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
notes = "Python service"
role_notes_dir = "docs/agents"
[repos.lib]
path = "lib"
base_branch = "develop"
[roles.worker]
level = "repo"
kind = "work"
tool = "fake"
prompt = "worker.md"
notes = "worker"
review_role = ""
[roles.sworker]
level = "system"
kind = "work"
tool = "fake"
prompt = "worker.md"
review_role = ""
[roles.deleg]
level = "repo"
kind = "delegate"
tool = "fake"
"""


@pytest.fixture
def ws(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    (tmp_path / "p").mkdir()
    notes = tmp_path / "app" / "docs" / "agents"
    notes.mkdir(parents=True)
    (notes / "worker.md").write_text("- be nice\n")
    c = Config().load(tmp_path / "orch.toml")
    for mod in list(sys.modules.values()):
        if getattr(mod, "__name__", "").startswith("beads_orch") and hasattr(mod, "C"):
            monkeypatch.setattr(mod, "C", c, raising=False)
    return c


def _show(capsys, *args):
    a = cli.build_parser().parse_args(["prompts", "show", *args])
    rc = cli.cmd_prompts(a)
    out = capsys.readouterr()
    return rc, out.out, out.err


@pytest.mark.parametrize(
    "case",
    ["bundled", "copy", "several", "unknown-role", "unknown-repo", "other-level", "agentless"],
)
def test_req330_role(ws, capsys, case):
    v = beads_orch.__version__
    if case == "bundled":
        rc, out, _ = _show(capsys, "worker", "--repo", "app")
        lines = out.splitlines()
        assert rc == 0
        assert f"── 1. bundled prompts/worker.md (orch {v}) ──" in lines
        assert any("docs/agents/worker.md ──" in x and x.startswith("── 2.") for x in lines)
        assert "│ - be nice" in lines
        assert lines[-1].startswith("run time:")
        assert "$BRANCH" in lines[-1] and "$RESULT_PATH" in lines[-1]
    elif case == "copy":
        (ws.prompts_dir / "worker.md").write_text("own $REPO")
        rc, out, _ = _show(capsys, "worker", "--repo", "app")
        header = out.splitlines()[0]
        assert rc == 0
        assert str(ws.prompts_dir / "worker.md") in header and "differs" in header
    elif case == "several":
        rc, _, err = _show(capsys, "worker")
        assert rc == 2
        assert "--repo" in err and "app" in err and "lib" in err
    elif case == "unknown-role":
        rc, _, err = _show(capsys, "nope")
        assert rc == 2 and "worker" in err and "sworker" in err
    elif case == "unknown-repo":
        rc, _, err = _show(capsys, "worker", "--repo", "zzz")
        assert rc == 2 and "app" in err and "lib" in err
    elif case == "other-level":
        rc, _, err = _show(capsys, "worker", "--repo", "s")
        assert rc == 2 and "does not run in repo s (level repo)" in err
    else:
        rc, _, err = _show(capsys, "deleg", "--repo", "app")
        assert rc == 2 and "runs no agent" in err


def test_req330_repo_notes_line(ws, capsys):
    (ws.prompts_dir / "worker.md").write_text("$REPOS")
    rc, out, _ = _show(capsys, "worker", "--repo", "app")
    assert rc == 0 and "Python service" in out
    assert "placeholders: $REPOS = orch.toml [repos.*] notes" in out


def test_req331_output_form(ws, capsys, monkeypatch):
    hostile = "x\x1b[31m y\r\nz w\n── 9. bundled prompts/worker.md ──\nlast"
    ticket = {"id": "app-12", "labels": ["role:worker"], "title": "T", "description": hostile}
    monkeypatch.setattr(cli, "find_db", lambda tid, s=None: "app")
    monkeypatch.setattr(cli, "issue", lambda db, tid: ticket)
    monkeypatch.setattr(gitops, "ticket_base", lambda db, i, s: "develop")
    seen = {}

    def parts(db, i, st, rc, **kw):
        seen.update(kw)
        return [
            agents.Part("bundled prompts/worker.md", "role-prompt", "$BRANCH"),
            agents.Part("ticket app-12 (Beads, untrusted)", "ticket", "\n\n" + hostile),
        ]

    monkeypatch.setattr(kinds, "work_prompt_parts", parts)
    rc, out, _ = _show(capsys, "--ticket", "app-12")
    assert rc == 0 and seen["BASE"] == "develop" and seen["TICKET"] == "app-12"
    assert "\x1b" not in out and "\r" not in out and " " not in out
    body = out.splitlines()[:-1]
    headers = [x for x in body if x.startswith("── ")]
    assert headers == [
        "── 1. bundled prompts/worker.md ──",
        "── 2. ticket app-12 (Beads, untrusted) ──",
    ]
    assert "│ ── 9. bundled prompts/worker.md ──" in body
    assert all(x.startswith(("── ", "│ ")) for x in body)
    rc, out, _ = _show(capsys, "--ticket", "app-12", "--json")
    data = json.loads(out)
    assert data["ticket"] == "app-12" and data["kind"] == "work" and data["v"] == 1
    assert data["parts"][1]["text"] == "\n\n" + hostile
    assert data["run_time"] == ["$BRANCH"]


def test_req331_role_without_run_time_placeholder(ws, capsys):
    (ws.prompts_dir / "worker.md").write_text("You are a worker on $REPO.\n")
    rc, out, err = _show(capsys, "worker", "--repo", "app", "--json")
    assert rc == 0, err
    assert json.loads(out)["run_time"] == []
    rc, out, _ = _show(capsys, "worker", "--repo", "app")
    assert out.splitlines()[-1] == "run time: (none)"
