"""orch approve records an approval bound to the branch tip and does nothing else (ADR-0030)."""

from __future__ import annotations

import json
import re
import subprocess
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as agit
from beads_orch.adapters.git import ops as git_ops
from beads_orch.app.cli import approve
from beads_orch.app.cli import approve as app_cli_approve
from beads_orch.app.cli import pipeline as app_cli_pipeline
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("ops")

DB = "csaf-toolkit"
BRANCH = "feature/work"
WRITE_VERBS = {"create", "update", "close", "label", "dep", "remember", "comment"}


def _git(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return r.stdout.strip()


def _state(ws):
    return ws.sys / ".orchestra" / "state.json"


def _read(ws):
    f = _state(ws)
    return json.loads(f.read_text()) if f.exists() else {}


def _write(ws, **sections):
    s = _read(ws) | sections
    _state(ws).parent.mkdir(exist_ok=True)
    _state(ws).write_text(json.dumps(s))


def _ticket(ws, labels, *, branch=True, epic=False):
    repo = ws.root / DB
    tid = ws.bd(
        DB,
        "create",
        "Work",
        "-t",
        "epic" if epic else "task",
        "-l",
        ",".join(labels),
        "-p",
        "1",
    )["id"]
    if branch:
        _git(repo, "branch", BRANCH, "main")
    if epic:
        _write(
            ws,
            specs={
                f"{DB}:openspec/changes/c": {
                    "epic": tid,
                    "integration_branch": BRANCH,
                    "change_merge": "pending",
                }
            },
        )
    else:
        _write(ws, tickets={f"{DB}:{tid}": {"branch": BRANCH}})
    return tid


@pytest.fixture
def ws(workspace, monkeypatch, tmp_path):
    w = workspace()
    w.log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(w.log))
    return w


def _verbs(ws):
    if not ws.log.exists():
        return []
    return [json.loads(x)["argv"][:2] for x in ws.log.read_text().splitlines()]


@pytest.mark.parametrize(
    "case",
    ["ready", "not-ready", "unknown", "no-branch", "repeat", "held", "epic"],
)
def test_approve_records_tip_and_changes_nothing_else(ws, case):
    repo = ws.root / DB
    labels = {
        "not-ready": ["role:implementer"],
        "held": ["ready-to-merge", "needs-human"],
    }.get(case, ["ready-to-merge"])
    tid = _ticket(ws, labels, branch=case != "no-branch", epic=case == "epic")
    if case == "unknown":
        tid = "nope-1"
    refs = _git(repo, "for-each-ref", "refs/heads")
    first = ws.orch("approve", tid) if case == "repeat" else ""
    if case == "repeat":
        assert f"{tid}: approved at " in first
    ws.log.unlink(missing_ok=True)
    before = _read(ws).get("approvals", {})
    out = ws.orch("approve", tid)
    entries = _read(ws).get("approvals", {})
    assert _git(repo, "for-each-ref", "refs/heads") == refs
    if case in {"not-ready", "unknown"}:
        assert f"{tid}: not ready to merge, skipped." in out and not entries
        return
    if case == "no-branch":
        assert f"{tid}: cannot read the tip of feature/" in out and not entries
        return
    (entry,) = entries.values()
    assert list(entries) == [f"{DB}:{tid}"]
    assert set(entry) == {"by", "at", "tip"} and entry["by"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", entry["at"])
    assert entry["tip"] == _git(repo, "rev-parse", BRANCH) and len(entry["tip"]) == 40
    if case == "repeat":
        assert f"{tid}: already approved by {entry['by']} at {entry['at']} (tip " in out
        assert entries == before
        assert not [v for v in _verbs(ws) if v[0] in WRITE_VERBS]
        return
    assert f"{tid}: approved at {entry['tip'][:12]}; orch run merges it at its next pass." in out
    removed = [v for v in _verbs(ws) if v[0] == "label"]
    writes = [v for v in _verbs(ws) if v[0] in WRITE_VERBS]
    assert writes == removed == ([["label", "remove"]] if case == "held" else [])
    assert "needs-human" not in ws.issues(DB)[tid]["labels"]
    assert "ready-to-merge" in ws.issues(DB)[tid]["labels"]
    assert _read(ws).get("tickets", {}).get(f"{DB}:{tid}", {}).get("branch", BRANCH) == BRANCH


@pytest.fixture
def inproc(ws, monkeypatch):
    """`cmd_approve` in this process on the workspace, with every git call of gitops recorded."""
    C.__init__()
    C.load(ws.sys / "orch.toml")
    calls = []
    real = git_ops.sh

    def sh(cmd, *a, **k):
        calls.append(list(cmd))
        return real(cmd, *a, **k)

    monkeypatch.setattr("beads_orch.adapters.git.ops.sh", sh)
    monkeypatch.setattr(agit, "sh", sh)
    return calls


def _approve(tid):
    approve.cmd_approve(SimpleNamespace(ids=[tid]))


def test_req184_b_one_rev_parse_of_refs_heads(ws, inproc, capsys):
    tid = _ticket(ws, ["ready-to-merge"])
    _approve(tid)
    assert [c for c in inproc if c[:2] == ["git", "rev-parse"]] == [
        ["git", "rev-parse", f"refs/heads/{BRANCH}^{{commit}}"]
    ]
    assert f"{tid}: approved at " in capsys.readouterr().out


@pytest.mark.parametrize("branch", ["a..b", "-x"])
def test_req184_b_steered_branch_is_skipped(ws, inproc, capsys, branch):
    tid = _ticket(ws, ["ready-to-merge"], branch=False)
    _write(ws, tickets={f"{DB}:{tid}": {"branch": branch}})
    _approve(tid)
    assert f"{tid}: cannot read the tip of {branch}, skipped." in capsys.readouterr().out
    assert "approvals" not in _read(ws) or not _read(ws)["approvals"]
    assert [c[2] for c in inproc] == [f"refs/heads/{branch}^{{commit}}"]
    assert len(inproc) == 1


def test_req184_c_save_before_label_remove(ws, inproc, monkeypatch):
    tid = _ticket(ws, ["ready-to-merge", "needs-human"])
    order = []
    real_save, real_rm = app_cli_pipeline.save_state, app_cli_approve.label_rm

    def save(s):
        order.append("save")
        real_save(s)

    def rm(db, t, label):
        assert _read(ws)["approvals"][f"{DB}:{tid}"]["tip"]  # already on disk
        order.append(f"rm {label}")
        real_rm(db, t, label)

    monkeypatch.setattr("beads_orch.app.cli.pipeline.save_state", save)
    monkeypatch.setattr("beads_orch.app.cli.candidates.save_state", save)
    monkeypatch.setattr("beads_orch.app.cli.control.save_state", save)
    monkeypatch.setattr("beads_orch.app.cli.approve.save_state", save)
    monkeypatch.setattr("beads_orch.app.cli.questions.save_state", save)
    monkeypatch.setattr("beads_orch.app.cli.work.save_state", save)
    monkeypatch.setattr("beads_orch.app.cli.approve.label_rm", rm)
    _approve(tid)
    assert order == ["save", "rm needs-human"]


def test_req184_c_label_rm_raising_keeps_entry(ws, inproc, monkeypatch):
    tid = _ticket(ws, ["ready-to-merge", "needs-human"])

    def boom(*a):
        raise RuntimeError("bd down")

    monkeypatch.setattr("beads_orch.app.cli.approve.label_rm", boom)
    with pytest.raises(RuntimeError):
        _approve(tid)
    assert _read(ws)["approvals"][f"{DB}:{tid}"]["tip"] == _git(ws.root / DB, "rev-parse", BRANCH)


@pytest.mark.req("REQ-276")
def test_req276_approve_prints_the_tip(ws):
    tid = _ticket(ws, ["ready-to-merge"])
    tip12 = _git(ws.root / DB, "rev-parse", BRANCH)[:12]
    first = ws.orch("approve", tid)
    assert f"{tid}: approved at {tip12}; orch run merges it at its next pass." in first
    entry = _read(ws)["approvals"][f"{DB}:{tid}"]
    again = ws.orch("approve", tid)
    assert (
        f"{tid}: already approved by {entry['by']} at {entry['at']} (tip {tip12}); "
        "orch run merges it at its next pass." in again
    )


@pytest.mark.req("REQ-276")
def test_req276_approve_on_a_moved_branch_stores_the_new_tip(ws):
    tid = _ticket(ws, ["ready-to-merge"])
    repo = ws.root / DB
    old = _git(repo, "rev-parse", BRANCH)
    assert f"approved at {old[:12]};" in ws.orch("approve", tid)
    tree = _git(repo, "rev-parse", f"{BRANCH}^{{tree}}")
    new = _git(
        repo,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "commit-tree",
        tree,
        "-p",
        BRANCH,
        "-m",
        "move",
    )
    _git(repo, "update-ref", f"refs/heads/{BRANCH}", new)
    out = ws.orch("approve", tid)
    assert f"{tid}: approved at {new[:12]};" in out
    assert "already approved" not in out
    assert _read(ws)["approvals"][f"{DB}:{tid}"]["tip"] == new
