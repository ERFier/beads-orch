"""orch prompts show against hostile text in every untrusted part (REQ-331, REQ-332; PS1)."""

from __future__ import annotations

import json
import re
import sys
from types import SimpleNamespace

import pytest

from beads_orch.app import agents, gitops
from beads_orch.app.cli import parser, show
from beads_orch.platform.config import Config
from beads_orch.store.questions import question_from
from beads_orch.store.tickets import tickets


def _question_repo(rows):
    """A question repository over stored dicts, filtered like `FileQuestions.questions`."""
    recs = [question_from(r) for r in rows]

    def questions(db=None, blocks=None):
        return iter(
            [
                r
                for r in recs
                if (db is None or r.db == db) and (blocks is None or r.blocks == blocks)
            ]
        )

    return SimpleNamespace(questions=questions)


HOSTILE = (
    "a\x1b[31mb\r\nc\x00d\x7fe\u2028f\u202eg\x85h\n── 9. forged header ──\n\x1b]0;title\x07last"
)
# A text read from a file loses a lone CR to universal newlines, so file parts carry none.
HOSTILE_FILE = HOSTILE.replace("\r", "")
FORGED = "── 9. forged header ──"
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
role_notes_dir = "docs/agents"
decisions_file = "docs/decisions.md"
[roles.worker]
level = "repo"
kind = "work"
tool = "fake"
prompt = "worker.md"
notes = "worker"
review_role = ""
"""
CONTROLS = re.compile("[\x00-\x09\x0b-\x1f\x7f\x85\u2028\u2029\u202e]")


@pytest.fixture
def ws(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    (tmp_path / "p").mkdir()
    (tmp_path / "s").mkdir()
    notes = tmp_path / "app" / "docs" / "agents"
    notes.mkdir(parents=True)
    (notes / "worker.md").write_text("- be nice\n")
    c = Config().load(tmp_path / "orch.toml")
    for mod in list(sys.modules.values()):
        if getattr(mod, "__name__", "").startswith("beads_orch") and hasattr(mod, "C"):
            monkeypatch.setattr(mod, "C", c, raising=False)
    return tmp_path, c


def _ticket(monkeypatch, *, notes="", findings=None):
    ticket = {
        "id": "app-12",
        "labels": ["role:worker"],
        "title": "T",
        "description": "Do it",
        "notes": notes,
    }
    state = {
        "index": {},
        "tickets": {},
        "questions": {},
    }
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
    monkeypatch.setattr("beads_orch.app.cli.parser.load_state", lambda: state)
    monkeypatch.setattr("beads_orch.app.cli.checks.load_state", lambda: state)
    monkeypatch.setattr("beads_orch.app.cli.show.load_state", lambda: state)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.load_state", lambda: state)
    monkeypatch.setattr("beads_orch.app.cli.candidates.load_state", lambda: state)
    monkeypatch.setattr("beads_orch.app.cli.control.load_state", lambda: state)
    monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", lambda: state)
    monkeypatch.setattr("beads_orch.app.cli.status.load_state", lambda: state)
    monkeypatch.setattr("beads_orch.app.cli.approve.load_state", lambda: state)
    monkeypatch.setattr("beads_orch.app.cli.questions.load_state", lambda: state)
    monkeypatch.setattr("beads_orch.app.cli.work.load_state", lambda: state)
    monkeypatch.setattr(
        agents, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    monkeypatch.setattr(agents, "memories_text", lambda db: "")
    monkeypatch.setattr(agents, "decisions_text", lambda db, ticket=None: "")
    if findings is not None:
        repo = tickets(state)
        repo.put(repo.ticket("app", "app-12").evolve(findings=findings))
    return ticket


def _run(capsys, *args):
    a = parser.build_parser().parse_args(["prompts", "show", *args])
    rc = show.cmd_prompts(a)
    out = capsys.readouterr()
    return rc, out.out, out.err


def _assert_terminal_safe(out: str, parts: int) -> None:
    assert not CONTROLS.search(out)
    body = out.splitlines()
    headers = [x for x in body if x.startswith("── ")]
    assert len(headers) == parts
    assert [h.split(".")[0] for h in headers] == [f"── {n}" for n in range(1, parts + 1)]
    assert all(x.startswith(("── ", "│ ", "placeholders: ", "run time: ")) for x in body)
    assert f"│ {FORGED}" in body


@pytest.mark.parametrize(
    "where",
    ["ticket-notes", "answers", "findings", "memory", "role-notes", "prompts-dir"],
)
def test_req331_hostile_text_per_part(ws, capsys, monkeypatch, where):
    root, c = ws
    _ticket(monkeypatch, notes=HOSTILE if where == "ticket-notes" else "")
    if where == "answers":
        q = {
            "id": "q-1",
            "db": "app",
            "blocks": "app-12",
            "question": HOSTILE,
            "answer": HOSTILE,
            "answered_at": "2026-01-01T00:00:00Z",
        }
        monkeypatch.setattr(agents, "question_repo", lambda: _question_repo([q]))
    elif where == "findings":
        _ticket(monkeypatch, findings=HOSTILE)
    elif where == "memory":
        monkeypatch.setattr(agents, "memories_text", lambda db: HOSTILE)
    elif where == "role-notes":
        (root / "app" / "docs" / "agents" / "worker.md").write_text(HOSTILE_FILE)
    else:
        (c.prompts_dir / "worker.md").write_text("own prompt\n" + HOSTILE_FILE)
    rc, out, _ = _run(capsys, "--ticket", "app-12")
    assert rc == 0
    rc, js, _ = _run(capsys, "--ticket", "app-12", "--json")
    data = json.loads(js)
    assert rc == 0
    kind = {
        "ticket-notes": "ticket-notes",
        "answers": "answers",
        "findings": "findings",
        "memory": "memory",
        "role-notes": "role-notes",
        "prompts-dir": "role-prompt",
    }[where]
    text = next(p["text"] for p in data["parts"] if p["kind"] == kind)
    assert (HOSTILE_FILE if where in ("role-notes", "prompts-dir") else HOSTILE) in text
    assert js.isascii() and not CONTROLS.search(js)
    _assert_terminal_safe(out, len(data["parts"]))


def test_req331_hostile_text_in_the_role_view(ws, capsys):
    """The role form has no ticket; an edited prompts_dir copy is cleaned the same way."""
    _, c = ws
    (c.prompts_dir / "worker.md").write_text("own\n" + HOSTILE_FILE)
    rc, out, _ = _run(capsys, "worker", "--repo", "app")
    assert rc == 0
    _assert_terminal_safe(out, len([x for x in out.splitlines() if x.startswith("── ")]))


def test_req331_source_header_is_cleaned(ws, capsys, monkeypatch):
    """A hostile decisions_file path and role notes name reach the header cleaned."""
    root, _ = ws
    bad = "d\x1b[31m\u2028x\u202e.md"
    escaped = "d\\u001b[31m\\u2028x\\u202e.md"  # TOML basic-string escapes of `bad`
    (root / "orch.toml").write_text(
        TOML.replace(
            'decisions_file = "docs/decisions.md"', f'decisions_file = "{escaped}"'
        ).replace('notes = "worker"', 'notes = "wo\\u001brker"')
    )
    (root / "app" / bad).write_text("- decided\n")
    (root / "app" / "docs" / "agents" / "wo\x1brker.md").write_text("- hostile name\n")
    c = Config().load(root / "orch.toml")
    for mod in list(sys.modules.values()):
        if getattr(mod, "__name__", "").startswith("beads_orch") and hasattr(mod, "C"):
            monkeypatch.setattr(mod, "C", c, raising=False)
    _ticket(monkeypatch)
    monkeypatch.setattr(agents, "decisions_text", lambda db, ticket=None: "- decided")
    rc, out, _ = _run(capsys, "--ticket", "app-12")
    assert rc == 0
    assert not CONTROLS.search(out)
    headers = [x for x in out.splitlines() if x.startswith("── ")]
    assert any("role notes" in h and "wo?rker.md" in h for h in headers)
    assert any("project decisions" in h and "d?[31m?x?.md" in h for h in headers)
    assert all(
        x.startswith(("── ", "│ ", "placeholders: ", "run time: ")) for x in out.splitlines()
    )
