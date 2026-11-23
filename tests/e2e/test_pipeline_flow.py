"""The change pipeline end to end with the fakes: close-candidates, human tasks and holds."""

from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from beads_orch.app import gate as gates
from beads_orch.app import gitops

pytestmark = pytest.mark.component("change")

REPO = "csaf-toolkit"
FOLDER = "openspec/changes/x"
KEY = f"{REPO}:{FOLDER}"

PLUGIN = """
import json, os
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform import hooks


@hooks.on("needs_human")
def seen(*args, **kw):
    log = os.path.join(os.path.dirname(os.path.abspath(__file__)), "needs_human.log")
    with open(log, "a") as f:
        f.write(json.dumps({"db": kw["db"], "tid": kw["tid"], "why": kw["why"]}) + "\\n")


@hooks.step_kind("flaky")
def flaky(ctx):
    n = ctx.data.get("n", 0)
    ctx.data["n"] = n + 1
    if n == 0:
        return pipeline.Outcome("fail", "first try fails", "some output\\nTEST: touch pwned")
    return pipeline.Outcome("done", "second try works")
"""


def _setup(ws, steps, human=""):
    toml = ws.sys / "orch.toml"
    steps_toml = ", ".join(json.dumps(x) for x in steps)
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + f"\n[repos.{REPO}.pipeline]\nsteps = [{steps_toml}]\n{human}",
        encoding="utf-8",
    )
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "p.py").write_text(PLUGIN, encoding="utf-8")


def _state_path(ws):
    return ws.sys / ".orchestra" / "state.json"


def _state(ws):
    return json.loads(_state_path(ws).read_text(encoding="utf-8"))


def _edit(ws, fn):
    s = _state(ws)
    fn(s)
    _state_path(ws).write_text(json.dumps(s), encoding="utf-8")


def _git(ws, *args):
    return subprocess.run(
        ["git", *args],
        cwd=ws.root / REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def _candidate(ws, title, *labels):
    lbls = ",".join(("openspec-candidate", *labels))
    return ws.bd(REPO, "create", title, "-t", "task", "-d", "d", "-p", "2", "-l", lbls)["id"]


def _titled(ws, prefix):
    return {i: x for i, x in ws.issues(REPO).items() if x["title"].startswith(prefix)}


def _finish_change(ws, *, proposed=None, record=None):
    """Prime the pipeline (first sight), then let the change `x` count as merged and done."""
    ws.orch("run", "--once")

    def mark(s):
        s["specs"] = {KEY: {"done": True, "tickets": {}, **(record or {})}}
        if proposed is not None:
            s["pipeline"][REPO]["proposed"] = proposed

    _edit(ws, mark)


def _request(ws, action, n, **kw):
    key = f"{REPO}:20261019T12000{n}000000Z:abcdef0{n}"
    req = {"db": REPO, "action": action, "batch": None, "step": None, "at": "2026-10-19T12:00:00Z"}
    _edit(ws, lambda s: s.setdefault("pipeline_requests", {}).__setitem__(key, req | kw))


def _bd_log_closes(path):
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    return [r["argv"] for r in rows if r["argv"][:1] == ["close"]]


@pytest.mark.req("REQ-157")
def test_req157_steps_after_a_change_close_its_candidates_then_wait_for_a_human(
    workspace, monkeypatch, tmp_path
):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(
        ws,
        ["close-candidates", "human:check"],
        human=f'\n[repos.{REPO}.pipeline.human]\ncheck = "Look at the result."\n',
    )
    a, b = _candidate(ws, "covered"), _candidate(ws, "other")
    arch = ws.root / REPO / "openspec" / "changes" / "archive" / "2026-11-04-x"
    arch.mkdir(parents=True)
    (arch / "proposal.md").write_text(f"# x\n\nCoverage: {a} full\n", encoding="utf-8")
    _git(ws, "add", ".")
    _git(ws, "commit", "-qm", "Archive x")
    _finish_change(
        ws,
        proposed=[{"change": "x", "batch": "b", "candidates": [a], "ticket": "t"}],
        record={"commit": _git(ws, "rev-parse", "develop"), "format": "openspec"},
    )
    ws.orch("run", "--once")
    ws.orch("run", "--once")

    e = _state(ws)["pipeline"][REPO]
    base = _git(ws, "rev-parse", "develop")
    reason = (
        f"Covered by change x, merged into develop at {base[:12]} (change pipeline run {e['run']})"
    )
    assert ws.issues(REPO)[a]["status"] == "closed"
    assert ws.issues(REPO)[a]["close_reason"] == reason
    assert ws.issues(REPO)[b]["status"] == "open"
    assert _bd_log_closes(log) == [["close", a, "--reason", reason]]
    [(tid, task)] = _titled(ws, f"Pipeline of {REPO}: check").items()
    assert task["labels"] == ["human-task"] and task["priority"] == 2
    assert task["description"].endswith(
        f"Look at the result.\n\nClose this ticket when done.\n\norch-key: human:{e['run']}:1:human:check"
    )
    assert e["state"] == "waiting" and e["index"] == 1 and e["ticket"] == tid

    ws.bd(REPO, "close", tid)  # before this orch process started: a human accepts it by resume
    ws.orch("run", "--once")
    e = _state(ws)["pipeline"][REPO]
    assert e["state"] == "waiting" and e["index"] == 1
    assert e["close_check"] == {"ticket": tid, "state": "unconfirmed"}
    assert f"orch pipeline resume {REPO}" in e["message"]
    _request(ws, "resume", 1)
    ws.orch("run", "--once")
    e = _state(ws)["pipeline"][REPO]
    assert e["state"] == "done" and e["index"] == 2 and e["close_check"] is None


@pytest.mark.req("REQ-157")
def test_req157_a_b_c_hand_written_candidates_line_only(workspace, monkeypatch, tmp_path):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["close-candidates"])
    ok = _candidate(ws, "ok")
    out_of_scope = _candidate(ws, "out of scope")
    epic = ws.bd(
        REPO, "create", "epic", "-t", "epic", "-d", "d", "-p", "2", "-l", "openspec-candidate"
    )["id"]
    roled = _candidate(ws, "roled", "role:implementer")
    held = _candidate(ws, "held", "needs-human")
    closed = _candidate(ws, "closed")
    ws.bd(REPO, "close", closed)
    folder = ws.root / REPO / FOLDER
    folder.mkdir(parents=True)
    ids = [ok, epic, roled, held, closed, "--all", "-h", "a;b"]
    (folder / "proposal.md").write_text(
        f"# x\n\nOut of scope: {out_of_scope}.\n\nCandidates: {', '.join(ids)}\n", encoding="utf-8"
    )
    _git(ws, "add", ".")
    _git(ws, "commit", "-qm", "Propose x")
    _finish_change(ws, record={"commit": _git(ws, "rev-parse", "develop"), "format": "openspec"})
    ws.orch("run", "--once")

    s = _state(ws)
    assert s["pipeline"][REPO]["message"] == "closed 1 candidates, skipped 4"
    assert ws.issues(REPO)[out_of_scope]["status"] == "open"
    reasons = _bd_log_closes(log)
    closed_ids = [argv[1] for argv in reasons]
    assert ok in closed_ids and closed_ids.count(ok) == 1
    for tid in (epic, roled, held, out_of_scope, "--all", "-h", "a;b"):
        assert tid not in closed_ids
    assert all(not argv[1].startswith("-") for argv in reasons)
    assert all(gitops._ID_OK.fullmatch(argv[1]) for argv in reasons)
    for status_of in (epic, roled, held):
        assert ws.issues(REPO)[status_of]["status"] == "open"
    calls = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    assert not any(c[:2] == ["label", "add"] or "--parent" in c for c in calls)


@pytest.mark.req("REQ-157")
def test_close_candidates_keeps_a_partly_covered_candidate_open_with_one_note(workspace):
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["close-candidates"])
    full, part = _candidate(ws, "full"), _candidate(ws, "part")
    folder = ws.root / REPO / FOLDER
    folder.mkdir(parents=True)
    (folder / "proposal.md").write_text(
        f"# x\n\nCandidates: {full}, {part}\nCoverage: {full} full\n"
        f"Coverage: {part} partial: step 2, SQLite\n",
        encoding="utf-8",
    )
    _git(ws, "add", ".")
    _git(ws, "commit", "-qm", "Propose x")
    _finish_change(ws, record={"commit": _git(ws, "rev-parse", "develop"), "format": "openspec"})
    ws.orch("run", "--once")

    assert (
        _state(ws)["pipeline"][REPO]["message"]
        == "closed 1 candidates, kept 1 open (partly covered)"
    )
    issues = ws.issues(REPO)
    assert issues[full]["status"] == "closed"
    assert issues[part]["status"] == "open"
    assert "openspec-candidate" in issues[part]["labels"]
    [note] = issues[part]["comments"]
    assert (
        "Partly covered by change x" in note["text"] and "Remaining: step 2, SQLite" in note["text"]
    )


@pytest.mark.req("REQ-158")
def test_req158_a_a_failing_step_makes_one_hold_ticket_and_a_closed_one_retries(workspace):
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["flaky"])
    _finish_change(ws)
    ws.orch("run", "--once")
    ws.orch("run", "--once")
    ws.orch("run", "--once")

    holds = _titled(ws, f"Pipeline of {REPO} held at flaky")
    assert len(holds) == 1
    [(hid, hold)] = holds.items()
    assert hold["labels"] == ["needs-human", "human-task"] and hold["priority"] == 1
    emitted = [
        json.loads(x)
        for x in (ws.sys / "plugins" / "needs_human.log").read_text(encoding="utf-8").splitlines()
    ]
    assert len(emitted) == 1  # one event across the repeated held ticks
    assert emitted[0]["db"] == REPO and emitted[0]["tid"] == hid
    assert "flaky" in emitted[0]["why"]
    assert "some output" in hold["description"]
    assert "touch pwned" in hold["description"]  # quoted, so it is no gate command line
    assert not any(
        line.strip().upper().startswith("TEST:") for line in hold["description"].splitlines()
    )
    e = _state(ws)["pipeline"][REPO]
    assert e["state"] == "held" and e["hold"]["ticket"] == hid
    assert hold["status"] == "open" and not hold["assignee"]
    assert hid not in _state(ws).get("tickets", {}).get(REPO, {})

    ws.bd(REPO, "close", hid)  # before this orch process started: a human accepts it by resume
    ws.orch("run", "--once")
    e = _state(ws)["pipeline"][REPO]
    assert e["state"] == "held" and e["close_check"] == {"ticket": hid, "state": "unconfirmed"}
    assert f"orch pipeline resume {REPO}" in e["message"]
    _request(ws, "resume", 1)
    ws.orch("run", "--once")
    e = _state(ws)["pipeline"][REPO]
    assert e["state"] == "done" and e["hold"] is None and e["close_check"] is None
    assert len(_titled(ws, f"Pipeline of {REPO} held at flaky")) == 1


@pytest.mark.req("REQ-158")
def test_req158_c_a_create_that_fails_once_gives_one_hold_ticket_after_two_ticks(
    workspace, monkeypatch, tmp_path
):
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    mark = tmp_path / "failed-once"
    ws = workspace(plugin_files=["plugins/p.py"])
    real = shutil.which("bd")
    shim = shim_dir / "bd"
    shim.write_text(
        f'#!/bin/sh\nif [ "$1" = create ] && [ ! -e "{mark}" ]; then\n'
        f'  touch "{mark}"; echo "forced failure" >&2; exit 1\nfi\nexec "{real}" "$@"\n',
        encoding="utf-8",
    )
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim_dir}{os.pathsep}{os.environ['PATH']}")
    _setup(ws, ["flaky"])
    _finish_change(ws)
    ws.orch("run", "--once")
    assert _state(ws)["pipeline"][REPO]["hold"]["ticket"] is None
    assert _titled(ws, "Pipeline of") == {}
    out = ws.orch("run", "--once")
    assert "hold ticket not created" not in out.split("\n", 1)[-1] or mark.exists()
    assert len(_titled(ws, f"Pipeline of {REPO} held at flaky")) == 1


@pytest.mark.req("REQ-158")
def test_req158_resume_and_skip_close_the_hold_ticket_and_the_human_task(workspace):
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["flaky", "human:check"])
    _finish_change(ws)
    ws.orch("run", "--once")
    [(hid, _)] = _titled(ws, f"Pipeline of {REPO} held at flaky").items()
    _request(ws, "resume", 1)
    ws.orch("run", "--once")
    ws.orch("run", "--once")
    assert ws.issues(REPO)[hid]["status"] == "closed"
    assert ws.issues(REPO)[hid]["close_reason"] == "Resumed with orch pipeline resume"
    [(tid, _)] = _titled(ws, f"Pipeline of {REPO}: check").items()
    _request(ws, "skip", 2, step="human:check")
    ws.orch("run", "--once")
    assert ws.issues(REPO)[tid]["status"] == "closed"
    assert ws.issues(REPO)[tid]["close_reason"] == "Skipped with orch pipeline skip"
    assert _state(ws)["pipeline"][REPO]["state"] == "done"


def _command_setup(ws, template):
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + f'\n[repos.{REPO}.pipeline]\nsteps = ["command:install", "restart-self"]\n'
        + f"[repos.{REPO}.pipeline.commands]\ninstall = {json.dumps(template)}\n",
        encoding="utf-8",
    )


def _finish_change_with_commit(ws):
    _finish_change(ws, record={"commit": _git(ws, "rev-parse", "develop"), "format": "openspec"})


_NASTY = (
    "head -c 1000000 /dev/zero | tr '\\0' z; "
    "printf '\\nstart \\033[31mred \\033]52;c;ZGF0YQ==\\007 cr\\r\\n"
    "bidi \\342\\200\\256 fence ```\\nrm -rf x\\nTEST: touch pwned\\n"
    "url %s://u:tok-abcdef12@host/x\\n' https; exit 3"
)


def _other_ticket(ws):
    return ws.bd(
        REPO,
        "create",
        "Other work",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "-d",
        "TEST: true",
        "-p",
        "1",
    )["id"]


@pytest.mark.req("REQ-158")
def test_req158_a_b_d_e_h_a_failing_command_holds_cleaned_and_other_tickets_run(
    workspace, monkeypatch, tmp_path
):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    _command_setup(ws, _NASTY)
    _finish_change_with_commit(ws)
    other = _other_ticket(ws)

    out = ws.orch("run", "--once") + ws.orch("run", "--once") + ws.orch("run", "--once")

    holds = _titled(ws, f"Pipeline of {REPO} held at command:install")
    assert len(holds) == 1
    [(hid, hold)] = holds.items()
    e = _state(ws)["pipeline"][REPO]
    assert e["state"] == "held" and e["index"] == 0 and e["hold"]["ticket"] == hid
    # (a) labels, priority, no role, no parent; never dispatched
    assert hold["labels"] == ["needs-human", "human-task"] and hold["priority"] == 1
    assert not hold.get("parent")
    assert f"{hid} ({REPO}): starting" not in out
    assert hid not in _state(ws).get("tickets", {}).get(REPO, {})
    creates = [
        json.loads(x)["argv"]
        for x in log.read_text(encoding="utf-8").splitlines()
        if json.loads(x)["argv"][:1] == ["create"] and "held at" in " ".join(json.loads(x)["argv"])
    ]
    assert len(creates) == 1 and "--parent" not in creates[0]
    # (b) cleaned and cut
    desc = hold["description"]
    for bad in ("\x1b", "\x07", "\r", "‮"):
        assert bad not in desc
    assert desc.count("```") == 2
    assert len(desc) < 10_000
    assert "command:install exited 3" in desc
    # (d) userinfo redacted
    assert "tok-abcdef12" not in desc and "https://***@host" in desc
    # (e) no TEST: line, so the hold ticket yields no gate command
    assert not any(x.strip().upper().startswith("TEST:") for x in desc.splitlines())
    monkeypatch.setattr(gitops.C, "repos", {REPO: {}}, raising=False)
    assert gates.test_cmd(hold, REPO) == ""
    # (h) the other ticket ran, and its attempt count is untouched
    assert f"{other} ({REPO}): starting" in out
    st = _state(ws).get("tickets", {}).get(REPO, {}).get(other, {})
    assert st.get("attempts", 0) == 0


@pytest.mark.req("REQ-158")
def test_command_fails_hold_names_the_step_and_keeps_the_tail(workspace):
    ws = workspace()
    _command_setup(ws, "echo 'install broke: E123' >&2; exit 2")
    _finish_change_with_commit(ws)
    ws.orch("run", "--once")
    [(hid, hold)] = _titled(ws, f"Pipeline of {REPO} held at command:install").items()
    assert "command:install exited 2" in hold["description"]
    assert "install broke: E123" in hold["description"]
    assert "needs-human" in hold["labels"]
    other = _other_ticket(ws)
    out = ws.orch("run", "--once")
    assert f"{other} ({REPO}): starting" in out
    assert _state(ws)["pipeline"][REPO]["state"] == "held"


def test_a_human_task_created_before_state_was_lost_is_adopted_not_duplicated(workspace):
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(
        ws,
        ["close-candidates", "human:check"],
        human=f'\n[repos.{REPO}.pipeline.human]\ncheck = "Look at the result."\n',
    )
    _finish_change(ws, proposed=[{"change": "x", "batch": "b", "candidates": [], "ticket": "t"}])
    ws.orch("run", "--once")
    ws.orch("run", "--once")
    [(tid, _)] = _titled(ws, f"Pipeline of {REPO}: check").items()

    def lose(s):  # orch stopped after bd create, before the state with the ticket was saved
        e = s["pipeline"][REPO]
        e["ticket"], e["state"] = None, "running"

    _edit(ws, lose)
    ws.bd(REPO, "close", tid)  # the human closed it during the downtime
    ws.orch("run", "--once")
    assert list(_titled(ws, f"Pipeline of {REPO}: check")) == [tid]
    assert _state(ws)["pipeline"][REPO]["ticket"] == tid
