"""orch prompts show: role selection, source headers and the terminal-safe output form."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import pytest

import beads_orch
from beads_orch.app import agents, gitops
from beads_orch.app.cli import parser, show
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import work
from beads_orch.platform.config import Config
from tests.kinds_modules import patch_kinds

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
    a = parser.build_parser().parse_args(["prompts", "show", *args])
    rc = show.cmd_prompts(a)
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
        assert any(
            x.startswith(f"── 1. bundled prompts/worker.md (orch {v}) (") and x.endswith(" tok) ──")
            for x in lines
        )
        assert any("docs/agents/worker.md (" in x and x.startswith("── 2.") for x in lines)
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
    monkeypatch.setattr("beads_orch.app.cli.checks.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.show.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.pipeline.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.control.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.approve.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.setup.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.checks.issue", lambda db, tid: ticket)
    monkeypatch.setattr("beads_orch.app.cli.show.issue", lambda db, tid: ticket)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.issue", lambda db, tid: ticket)
    monkeypatch.setattr("beads_orch.app.cli.candidates.issue", lambda db, tid: ticket)
    monkeypatch.setattr("beads_orch.app.cli.approve.issue", lambda db, tid: ticket)
    monkeypatch.setattr("beads_orch.app.cli.questions.issue", lambda db, tid: ticket)
    monkeypatch.setattr(gitops, "ticket_base", lambda db, i, s: "develop")
    seen = {}

    def parts(db, i, st, rc, **kw):
        seen.update(kw)
        return [
            agents.Part("bundled prompts/worker.md", "role-prompt", "$BRANCH"),
            agents.Part("ticket app-12 (Beads, untrusted)", "ticket", "\n\n" + hostile),
        ]

    monkeypatch.setattr("beads_orch.app.kinds.common.work_prompt_parts", parts)
    monkeypatch.setattr("beads_orch.app.kinds.work.work_prompt_parts", parts)
    rc, out, _ = _show(capsys, "--ticket", "app-12")
    assert rc == 0 and seen["BASE"] == "develop" and seen["TICKET"] == "app-12"
    assert "\x1b" not in out and "\r" not in out and " " not in out
    size = len(("\n\n" + hostile).encode())
    body = out.splitlines()[:-1]
    headers = [x for x in body if x.startswith("── ")]
    assert headers == [
        "── 1. bundled prompts/worker.md (7 B, ~2 tok) ──",
        f"── 2. ticket app-12 (Beads, untrusted) ({size} B, ~{(size + 3) // 4} tok) ──",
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


NOTES_BYTES = 230510


@pytest.fixture
def big(ws, monkeypatch):
    """app-24 with 230510 bytes of notes and a tool with a real window, offline."""

    ws.tools["claude-haiku"] = {"cmd": ["x"], "context_tokens": 128000}
    ws.roles["worker"]["tool"] = "claude-haiku"
    entries = "".join(f"entry-{i:02d}: " + "x" * 2415 + "\n" for i in range(95))
    body = entries + "z" * (NOTES_BYTES - len(entries))
    ticket = {"id": "app-24", "labels": ["role:worker"], "title": "T", "notes": body}
    monkeypatch.setattr("beads_orch.app.cli.checks.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.show.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.pipeline.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.control.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.approve.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.setup.find_db", lambda tid, s=None: "app")
    monkeypatch.setattr("beads_orch.app.cli.checks.issue", lambda db, tid: ticket)
    monkeypatch.setattr("beads_orch.app.cli.show.issue", lambda db, tid: ticket)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.issue", lambda db, tid: ticket)
    monkeypatch.setattr("beads_orch.app.cli.candidates.issue", lambda db, tid: ticket)
    monkeypatch.setattr("beads_orch.app.cli.approve.issue", lambda db, tid: ticket)
    monkeypatch.setattr("beads_orch.app.cli.questions.issue", lambda db, tid: ticket)
    patch_kinds(monkeypatch, "issue", lambda db, tid: ticket, raising=False)
    monkeypatch.setattr(gitops, "ticket_base", lambda db, i, s: "develop")
    monkeypatch.setattr("beads_orch.adapters.specs.spec_ref", lambda i, db: None)
    monkeypatch.setattr(
        agents, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    monkeypatch.setattr(agents, "decisions_text", lambda db, ticket=None: "")
    monkeypatch.setattr(agents, "memories_text", lambda db: "")
    return ticket


def test_req531_json_fields(big, capsys):
    rc, out, err = _show(capsys, "--ticket", "app-24", "--json")
    assert rc == 0, err
    data = json.loads(out)
    assert all({"bytes", "tokens", "cut"} <= set(p) for p in data["parts"])
    notes = next(p for p in data["parts"] if p["kind"] == "ticket-notes")
    assert notes["cut"]["bytes"] == NOTES_BYTES and notes["cut"]["lines"] > 0
    assert all(p["cut"] is None for p in data["parts"] if p["kind"] != "ticket-notes")
    assert data["budget"] == {
        "tool": "claude-haiku",
        "context_tokens": 128000,
        "share_pct": 10,
        "tokens": 12800,
    }


def test_req531_tool_not_of_the_role(big, capsys):
    rc, out, err = _show(capsys, "--ticket", "app-24", "--tool", "codex")
    assert rc == 2 and out == ""
    assert "tool codex is not a tool of role worker; tools: claude-haiku" in err


def test_req531_same_cut_as_the_run(big, ws, monkeypatch, tmp_path, capsys):
    (ws.prompts_dir / "worker.md").write_text("Role $TICKET on $BRANCH to $RESULT_PATH\n")
    sent = []

    class Stop(Exception):
        pass

    def run_agent(db, tool, prompt, *a, **k):
        sent.append(prompt)
        raise Stop

    from contextlib import contextmanager

    @contextmanager
    def lease(*a):
        yield (tmp_path, [])

    state = {"index": {}, "tickets": {}, "reviews": {}}
    for name, val in {
        "_select_tool": lambda *a, **k: "claude-haiku",
        "claimed": lambda db, tid: True,
        "ticket_worktree": lambda *a: (tmp_path, "feature/x"),
        "resolution_of": lambda *a: None,
        "sync_with_base": lambda *a, **k: True,
        "run_agent": run_agent,
        "reference_lease": lease,
    }.items():
        patch_kinds(monkeypatch, name, val, raising=False)
    monkeypatch.setattr("beads_orch.app.kinds.common._choose_for", lambda *a, **k: "claude-haiku")
    monkeypatch.setattr("beads_orch.app.kinds.work._choose_for", lambda *a, **k: "claude-haiku")
    monkeypatch.setattr("beads_orch.app.kinds.review._choose_for", lambda *a, **k: "claude-haiku")
    monkeypatch.setattr("beads_orch.app.kinds.plan._choose_for", lambda *a, **k: "claude-haiku")
    monkeypatch.setattr("beads_orch.app.kinds.answer._choose_for", lambda *a, **k: "claude-haiku")
    with pytest.raises(Stop):
        work.process_work("app", big, "worker", ws.roles["worker"], state)
    rc, out, err = _show(capsys, "--ticket", "app-24", "--tool", "claude-haiku", "--json")
    assert rc == 0, err
    shown = "".join(p["text"] for p in json.loads(out)["parts"])
    ran = (
        sent[0]
        .replace("feature/x", "$BRANCH")
        .replace(str(kinds.result_path(str(tmp_path))), "$RESULT_PATH")
    )
    assert shown == ran
    assert "cut" in shown and "ticket-notes" in out


def test_req531_over_budget_core_shows_no_cut(big, ws, capsys):
    ws.tools["claude-haiku"]["context_tokens"] = 1000
    rc, out, err = _show(capsys, "--ticket", "app-24", "--json")
    assert rc == 0, err
    data = json.loads(out)
    assert data["budget"]["tokens"] == 100
    assert all(p["cut"] is None for p in data["parts"])
    notes = next(p for p in data["parts"] if p["kind"] == "ticket-notes")
    assert notes["bytes"] >= NOTES_BYTES
    rc, out, _ = _show(capsys, "--ticket", "app-24")
    assert "cut from" not in out
