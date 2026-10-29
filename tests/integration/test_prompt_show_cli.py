"""orch prompts show --ticket in a temporary workspace with the fake bd (REQ-331, REQ-332)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from beads_orch import kinds
from beads_orch.beads import issue
from beads_orch.config import Config
from beads_orch.state import _acquire_lock, _release_lock, load_state

REPO = "csaf-toolkit"
EXTRA_ROLES = """
[roles.noter]
level = "repo"
kind = "work"
tool = "fake"
prompt = "worker.md"
notes = "worker"
review_role = ""
"""


@pytest.fixture
def ws(workspace):
    w = workspace(extra_roles=EXTRA_ROLES)
    repo = w.root / REPO
    (repo / "docs" / "agents").mkdir(parents=True, exist_ok=True)
    (repo / "docs" / "agents" / "worker.md").write_text("- be nice\n")
    (repo / "docs" / "decisions.md").write_text("- use the fake\n")
    return w


def _ticket(ws, role, desc="Do it", title="T"):
    return ws.bd(REPO, "create", title, "-t", "task", "-l", f"role:{role}", "-d", desc)["id"]


def _show(ws, *args):
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "prompts", "show", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return r.returncode, r.stdout, r.stderr


def _answer(ws, tid):
    q = ws.sys / ".orchestra" / "questions"
    q.mkdir(parents=True, exist_ok=True)
    (q / "q-1.json").write_text(
        json.dumps(
            {
                "id": "q-1",
                "db": REPO,
                "blocks": tid,
                "question": "Which one?",
                "answer": "The first.",
                "answered_at": "2026-01-01T00:00:00Z",
            }
        )
    )


@pytest.mark.parametrize(
    "case",
    ["work", "review", "no-role", "other-role", "other-repo", "plan-spec", "unreadable"],
)
def test_req331_ticket(ws, case):
    if case == "work":
        tid = _ticket(ws, "noter")
        ws.bd(REPO, "update", tid, "--append-notes", "a note")
        _answer(ws, tid)
        rc, out, _ = _show(ws, "--ticket", tid, "--json")
        data = json.loads(out)
        assert rc == 0 and data["ticket"] == tid and data["kind"] == "work"
        assert [p["kind"] for p in data["parts"]] == [
            "role-prompt",
            "role-notes",
            "ticket",
            "ticket-notes",
            "answers",
            "decisions",
        ]
        assert data["parts"][2]["source"] == f"ticket {tid} (Beads, untrusted)"
        assert "- be nice" in data["parts"][1]["text"]
        rc, out, _ = _show(ws, "--ticket", tid)
        headers = [x for x in out.splitlines() if x.startswith("── ")]
        assert rc == 0 and len(headers) == 6 and headers[4].endswith("(state.json) ──")
    elif case == "review":
        tid = _ticket(ws, "review")
        rc, _, err = _show(ws, "--ticket", tid)
        assert rc == 2
        assert (
            "prompts show: --ticket covers roles of kind work, plan and replan; "
            "run prompts show review" in err
        )
    elif case == "no-role":
        tid = ws.bd(REPO, "create", "T", "-t", "task")["id"]
        rc, _, err = _show(ws, "--ticket", tid)
        assert rc == 2 and tid in err and f"repo {REPO}'s level" in err
    elif case == "other-role":
        tid = _ticket(ws, "noter")
        rc, _, err = _show(ws, "impl-simple", "--ticket", tid)
        assert rc == 2 and "impl-simple" in err and "noter" in err
    elif case == "other-repo":
        tid = _ticket(ws, "noter")
        rc, _, err = _show(ws, "--repo", "csaf-pipeline", "--ticket", tid)
        assert rc == 2 and "csaf-pipeline" in err and REPO in err
    elif case == "plan-spec":
        tid = _ticket(ws, "plan", desc="Plan it\nSpec: openspec/changes/x")
        rc, out, _ = _show(ws, "--ticket", tid, "--json")
        spec = [p for p in json.loads(out)["parts"] if p["kind"] == "spec"]
        assert rc == 0 and len(spec) == 1
        assert "(filled at run time from" in spec[0]["text"]
    else:
        tid = _ticket(ws, "noter")
        state = ws.sys / ".orchestra"
        state.mkdir(exist_ok=True)
        (state / "state.json").write_text(json.dumps({"index": {tid: REPO}}))
        (ws.root / REPO / ".beads" / "db.json").write_text("{not json")
        rc, _, err = _show(ws, "--ticket", tid)
        assert rc == 1 and f"prompts show: cannot read ticket {tid}: " in err


@pytest.fixture
def inproc(ws, monkeypatch):
    """Load the workspace configuration into this process, as a loop pass does."""
    c = Config().load(ws.sys / "orch.toml")
    for mod in list(sys.modules.values()):
        if getattr(mod, "__name__", "").startswith("beads_orch") and hasattr(mod, "C"):
            monkeypatch.setattr(mod, "C", c, raising=False)
    return c


class _Stop(Exception):
    pass


def test_req332_same_as_run(ws, inproc, monkeypatch):
    tid = _ticket(ws, "noter", desc="Do it\n\nwith care")
    ws.bd(REPO, "update", tid, "--append-notes", "a note")
    _answer(ws, tid)
    rc, out, _ = _show(ws, "--ticket", tid, "--json")
    assert rc == 0
    shown = "".join(p["text"] for p in json.loads(out)["parts"])
    sent = {}

    def run_agent(db, tool, prompt, path, ticket, *args, **kw):
        sent.update(prompt=prompt, path=path)
        raise _Stop

    monkeypatch.setattr(kinds, "run_agent", run_agent)
    with pytest.raises(_Stop):
        kinds.process_work(REPO, issue(REPO, tid), "noter", inproc.roles["noter"], load_state())
    from beads_orch.agents import result_path

    branch = subprocess.run(
        ["git", "-C", sent["path"], "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    run_text = (
        sent["prompt"]
        .replace(branch, "$BRANCH")
        .replace(str(result_path(sent["path"])), "$RESULT_PATH")
        .replace(f"- `{inproc.snap}/{inproc.system}`", "$REFERENCE")
        .replace(str(inproc.snap), "$SNAPSHOT")
    )
    assert run_text == shown


def _tree(ws):
    files = {str(p): p.read_bytes() for p in sorted(ws.root.glob("*/.beads/**/*")) if p.is_file()}
    refs = {
        d.name: subprocess.run(
            ["git", "for-each-ref"], cwd=d, capture_output=True, text=True, check=True
        ).stdout
        for d in sorted(ws.root.iterdir())
        if (d / ".git").exists()
    }
    return files, refs


def test_req332_read_only(ws):
    tid = _ticket(ws, "noter")
    state = ws.sys / ".orchestra"
    state.mkdir(exist_ok=True)
    (state / "state.json").write_text(json.dumps({"index": {tid: REPO}}))
    before_state = (state / "state.json").read_bytes()
    before = _tree(ws)
    lock = state / "orch.lock"
    fd = _acquire_lock(lock)
    try:
        rc, out, err = _show(ws, "--ticket", tid)
    finally:
        _release_lock(lock, fd)
    assert rc == 0, err
    assert out.startswith("── 1.")
    assert (state / "state.json").read_bytes() == before_state
    assert _tree(ws) == before
