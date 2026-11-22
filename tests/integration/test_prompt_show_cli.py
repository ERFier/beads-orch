"""orch prompts show --ticket in a temporary workspace with the fake bd (REQ-331, REQ-332)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from beads_orch.adapters.beads.bd import issue
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import plan, work
from beads_orch.core import text
from beads_orch.platform.config import Config
from beads_orch.platform.statelock import _acquire_lock, _release_lock
from beads_orch.store.state import load_state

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
        ]
        assert data["parts"][2]["source"] == f"ticket {tid} (Beads, untrusted)"
        assert "- be nice" in data["parts"][1]["text"]
        rc, out, _ = _show(ws, "--ticket", tid)
        headers = [x for x in out.splitlines() if x.startswith("── ")]
        assert rc == 0 and len(headers) == 5 and "(state.json) (" in headers[4]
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

    monkeypatch.setattr("beads_orch.app.kinds.common.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.review.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.answer.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.summary.run_agent", run_agent)
    with pytest.raises(_Stop):
        work.process_work(REPO, issue(REPO, tid), "noter", inproc.roles["noter"], load_state())
    from beads_orch.app.agents import result_path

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


def _show_env(ws, *args, env=None):
    import os

    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "prompts", "show", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=os.environ | (env or {}),
    )
    return r.returncode, r.stdout, r.stderr


def _bd_calls(log):
    if not log.exists():
        return []
    return [json.loads(x)["argv"] for x in log.read_text().splitlines() if x.strip()]


@pytest.mark.parametrize(
    "bad",
    [
        "--help",
        "-x",
        "app-12;rm",
        "../x",
    ],
)
def test_req332_invalid_ticket_id_reaches_no_bd(ws, monkeypatch, tmp_path, bad):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    rc, out, err = _show_env(ws, f"--ticket={bad}")
    assert rc == 1 and "invalid ticket id" in out + err
    assert _bd_calls(log) == []


def test_req332_ticket_id_is_one_argv_element(ws, monkeypatch, tmp_path):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    tid = "csaf-toolkit-nope.1[x]:y"
    rc, _, err = _show_env(ws, f"--ticket={tid}")
    assert rc == 2 and "is in no repo" in err
    calls = [c for c in _bd_calls(log) if tid in " ".join(c)]
    assert calls and all(c.count(tid) == 1 and tid in c for c in calls)


def _snapshot(ws):
    files = {
        str(p): p.read_bytes()
        for p in sorted(ws.root.rglob("*"))
        if p.is_file() and ".git" not in p.relative_to(ws.root).parts
    }
    return files, _tree(ws)[1]


def test_req332_show_in_agent_run_is_not_refused_and_writes_nothing(ws, monkeypatch, tmp_path):
    tid = _ticket(ws, "noter")
    state = ws.sys / ".orchestra"
    state.mkdir(exist_ok=True)
    (state / "state.json").write_text(json.dumps({"index": {tid: REPO}}))
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    before = _snapshot(ws)
    env = {"ORCH_AGENT_CONFIG": str(ws.sys / "orch.toml")}
    for args in (("--ticket", tid), ("noter", "--repo", REPO, "--json")):
        rc, out, err = _show_env(ws, *args, env=env)
        assert rc == 0 and out.startswith(("── 1.", "{")), err
    assert _snapshot(ws) == before
    assert all(c[0] in ("show", "list", "memories", "kv") or "--json" in c for c in _bd_calls(log))


def _parts_json(ws, tid):
    rc, out, err = _show(ws, "--ticket", tid, "--json")
    assert rc == 0, err
    return json.loads(out)["parts"]


def test_req332_replan_with_change_section_equals_run_parts(ws, inproc):
    first = ws.bd(
        REPO,
        "create",
        "Other",
        "-t",
        "task",
        "-l",
        "change:c1",
        "-d",
        "other",
        "--metadata",
        json.dumps({"test": "x"}),
    )
    tid = ws.bd(REPO, "create", "R", "-t", "task", "-l", "role:replan,change:c1", "-d", "Redo")[
        "id"
    ]
    parts = _parts_json(ws, tid)
    section = [p for p in parts if p["kind"] == "change-tickets"]
    assert len(section) == 1 and first["id"] in section[0]["text"]
    state = load_state()
    from beads_orch.adapters import specs as adapters_specs

    i = issue(REPO, tid)
    expect = plan.meta_prompt_parts(
        REPO,
        i,
        kinds._Work(state, REPO, tid).st,
        inproc.roles["replan"],
        state,
        "replan",
        snap=inproc.snap,
        ref=adapters_specs.spec_ref(i, REPO),
        run_time=frozenset(text.PROMPT_RUN_TIME),
        TICKET=tid,
        DB=REPO,
    )
    assert [p["text"] for p in parts] == [p.text for p in expect]
    assert [p["source"] for p in parts] == [p.source for p in expect]
    assert "".join(p["text"] for p in parts) == "".join(p.text for p in expect)


def test_req332_work_with_kept_ancestor_refs_equals_run_parts(ws, inproc):
    from beads_orch.app import gitops as g

    parent = _ticket(ws, "noter")
    kid = ws.bd(
        REPO, "create", "K", "-t", "task", "-l", "role:noter", "-d", "Kid", "--parent", parent
    )
    tid = kid["id"]
    repo = ws.root / REPO
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()
    subprocess.run(
        ["git", "update-ref", f"refs/orch/replanned/{parent}/1", sha], cwd=repo, check=True
    )
    parts = _parts_json(ws, tid)
    earlier = [p for p in parts if p["kind"] == "earlier-attempt"]
    assert len(earlier) == 1 and sha[:12] in earlier[0]["text"] and parent in earlier[0]["text"]
    state = load_state()
    i = issue(REPO, tid)
    expect = kinds.work_prompt_parts(
        REPO,
        i,
        kinds._Work(state, REPO, tid).st,
        inproc.roles["noter"],
        refs=(),
        snap=inproc.snap,
        run_time=frozenset(text.PROMPT_RUN_TIME),
        TICKET=tid,
        BASE=g.ticket_base(REPO, i, state),
    )
    assert [p["text"] for p in parts] == [p.text for p in expect]
    assert [p["kind"] for p in parts] == [p.kind for p in expect]


def test_req531_cut_notes_shown(ws):
    tid = _ticket(ws, "noter")
    body = "".join(f"entry-{i:02d}: " + "x" * 2415 + "\n" for i in range(95))
    body += "z" * (230510 - len(body))
    for at in range(0, len(body), 60000):  # one argument stays below the OS limit
        ws.bd(REPO, "update", tid, "--append-notes", body[at : at + 60000])
    rc, out, err = _show(ws, "--ticket", tid, "--json")
    assert rc == 0, err
    orig = next(p for p in json.loads(out)["parts"] if p["kind"] == "ticket-notes")["cut"]["bytes"]
    assert orig >= 230510
    rc, out, err = _show(ws, "--ticket", tid)
    assert rc == 0, err
    lines = out.splitlines()
    header = next(x for x in lines if "ticket notes" in x.lower() or "notes (" in x.lower())
    assert header.startswith("── ") and f"cut from {orig} B" in header
    assert " B, ~" in header and " tok" in header
    n = lines.index(header)
    shown = [x for x in lines[n + 1 :] if x.startswith("│ ") and x != "│ "]
    assert shown[1].startswith("│ [cut by orch: ticket-notes ")  # after the heading
    assert lines[-1].startswith("run time: ")
    assert "; start prompt ~" in lines[-1]
    assert "of budget " in lines[-1] and "(tool fake: context_tokens " in lines[-1]
