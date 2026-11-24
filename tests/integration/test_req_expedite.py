"""REQ-107 and REQ-108 (a): orch expedite / unexpedite validate first and never write to Beads."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys

import pytest

pytestmark = pytest.mark.component("dispatch")

READS = {"list", "show", "ready", "children", "memories", "search", "dep"}


@pytest.fixture
def ws(workspace, monkeypatch, tmp_path):
    w = workspace()
    w.log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(w.log))
    return w


def _state(ws):
    return ws.sys / ".orchestra" / "state.json"


def _digest(ws):
    f = _state(ws)
    return hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else None


def _marks(ws):
    f = _state(ws)
    return json.loads(f.read_text()).get("expedited", []) if f.exists() else []


def _calls(ws):
    if not ws.log.exists():
        return []
    return [json.loads(x)["argv"] for x in ws.log.read_text().splitlines()]


def _run(ws, *args):
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return r.returncode, r.stdout + r.stderr


def _ticket(ws, repo="csaf-toolkit"):
    return ws.bd(repo, "create", "T", "-t", "task", "-l", "role:implementer", "-p", "1")["id"]


def _change(ws, repo, name="flow"):
    d = ws.root / repo / "openspec" / "changes" / name
    d.mkdir(parents=True)
    return d


def _fails(ws, text, *args):
    """Run a command that must exit 1 with `text`, leaving state.json byte-identical."""
    before = _digest(ws)
    ws.log.unlink(missing_ok=True)
    code, out = _run(ws, *args)
    assert code == 1, out
    assert text in out
    assert _digest(ws) == before
    return out


@pytest.mark.parametrize("cmd", ["expedite", "unexpedite"])
# `test_invalid_ticket_ids` (test_expedite.py) runs the plain bad shapes (`-x`, `a b`, `a;b`, ...).
@pytest.mark.parametrize("tid", ["--db=/tmp/x", "x\n", "bd-1\x1b[31m"], ids=repr)
@pytest.mark.parametrize("seeded", [False, True], ids=["no-state", "state"])
def test_req107_a_malformed_ticket_id(ws, cmd, tid, seeded):
    if seeded:
        _change(ws, "csaf-toolkit")
        assert _run(ws, "expedite", "--change", "flow")[0] == 0
    out = _fails(ws, "invalid ticket id", cmd, "--", tid)
    assert _calls(ws) == []
    assert "\x1b" not in out


def test_req107_b_unknown_ticket_only_shows(ws):
    _ticket(ws)
    _fails(ws, "Unknown ticket nope-1.", "expedite", "nope-1")
    calls = _calls(ws)
    assert calls
    assert {c[0] for c in calls} <= {"show", "list"}


def test_req107_b_unknown_ticket_with_repo_only_shows(ws):
    _fails(ws, "Unknown ticket nope-1.", "expedite", "nope-1", "--repo", "csaf-toolkit")
    assert {c[0] for c in _calls(ws)} <= {"show"}


def test_req107_b_closed_ticket(ws):
    tid = _ticket(ws)
    ws.bd("csaf-toolkit", "update", tid, "--status", "closed")
    _fails(ws, "closed", "expedite", tid)
    assert {c[0] for c in _calls(ws)} <= READS
    assert _marks(ws) == []


def test_req107_b_unknown_repo_makes_no_bd_call(ws):
    tid = _ticket(ws)
    _fails(ws, "Unknown repo 'nope'.", "expedite", tid, "--repo", "nope")
    assert _calls(ws) == []
    _change(ws, "csaf-toolkit")
    _fails(ws, "Unknown repo 'nope'.", "expedite", "--change", "flow", "--repo", "nope")
    assert _calls(ws) == []


@pytest.mark.parametrize("cmd", ["expedite", "unexpedite"])
@pytest.mark.parametrize(
    "name",
    ["", "a/b", "a\\b", "..", "x..y", "-x", ".x", "archive", "/etc", "a" * 101],
    ids=lambda n: repr(n)[:20],
)
def test_req107_c_invalid_change_name(ws, cmd, name):
    _fails(ws, "invalid change name", cmd, f"--change={name}")
    assert _calls(ws) == []


def test_req107_c_longest_valid_name_is_accepted(ws):
    name = "a" * 100
    _change(ws, "csaf-toolkit", name)
    code, out = _run(ws, "expedite", f"--change={name}")
    assert code == 0, out
    assert [m["id"] for m in _marks(ws)] == [name]


def test_req107_d_symlinked_change_outside_is_refused(ws, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    changes = ws.root / "csaf-toolkit" / "openspec" / "changes"
    changes.mkdir(parents=True)
    try:
        (changes / "evil").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("cannot create symlinks on this platform")
    _fails(ws, "Unknown change evil.", "expedite", "--change", "evil")
    _fails(ws, "Unknown change evil.", "expedite", "--change", "evil", "--repo", "csaf-toolkit")
    assert _calls(ws) == []


def test_req107_e_change_in_two_repos_needs_repo(ws):
    _change(ws, "csaf-toolkit")
    _change(ws, "csaf-pipeline")
    out = _fails(ws, "Change flow exists in ", "expedite", "--change", "flow")
    assert "csaf-toolkit" in out and "csaf-pipeline" in out and "give --repo." in out
    assert _calls(ws) == []
    code, out = _run(ws, "expedite", "--change", "flow", "--repo", "csaf-pipeline")
    assert code == 0, out
    assert [(m["db"], m["id"]) for m in _marks(ws)] == [("csaf-pipeline", "flow")]


def test_req107_f_valid_ticket_and_change_one_mark_each(ws):
    tid = _ticket(ws)
    _change(ws, "csaf-toolkit")
    assert _run(ws, "expedite", tid)[0] == 0
    assert _run(ws, "expedite", "--change", "flow")[0] == 0
    marks = _marks(ws)
    assert [(m["kind"], m["id"], m["db"]) for m in marks] == [
        ("ticket", tid, "csaf-toolkit"),
        ("change", "flow", "csaf-toolkit"),
    ]
    assert all(m["since"] for m in marks)


def test_req107_f_marking_twice_keeps_one_entry_and_since(ws):
    tid = _ticket(ws)
    _change(ws, "csaf-toolkit")
    for args in ((tid,), ("--change", "flow")):
        assert _run(ws, "expedite", *args)[0] == 0
    first = _marks(ws)
    digest = _digest(ws)
    for args in ((tid,), ("--change", "flow")):
        code, out = _run(ws, "expedite", *args)
        assert code == 0 and "already expedited" in out
    assert _marks(ws) == first
    assert _digest(ws) == digest


def test_req107_g_unexpedite_archived_change_needs_no_bd(ws):
    d = _change(ws, "csaf-toolkit")
    assert _run(ws, "expedite", "--change", "flow")[0] == 0
    archive = d.parent / "archive"
    archive.mkdir()
    d.rename(archive / "2026-10-17-flow")
    ws.log.unlink(missing_ok=True)
    code, out = _run(ws, "unexpedite", "--change", "flow")
    assert code == 0 and "Unexpedited flow (csaf-toolkit)." in out
    assert _marks(ws) == []
    assert _calls(ws) == []


def test_req107_g_unexpedite_closed_ticket_needs_no_bd(ws):
    tid = _ticket(ws)
    assert _run(ws, "expedite", tid)[0] == 0
    ws.bd("csaf-toolkit", "update", tid, "--status", "closed")
    ws.log.unlink(missing_ok=True)
    code, out = _run(ws, "unexpedite", tid)
    assert code == 0 and f"Unexpedited {tid} (csaf-toolkit)." in out
    assert _marks(ws) == []
    assert _calls(ws) == []


def test_req108_a_expedite_commands_only_read(ws):
    tid = _ticket(ws)
    _change(ws, "csaf-toolkit")
    ws.log.unlink(missing_ok=True)
    for args in (
        ("expedite", tid),
        ("expedite", "--change", "flow"),
        ("expedite", tid),
        ("unexpedite", tid),
        ("unexpedite", "--change", "flow"),
        ("unexpedite", "--change", "flow"),
    ):
        code, out = _run(ws, *args)
        assert code == 0, out
    calls = _calls(ws)
    assert calls
    assert {c[0] for c in calls} <= READS, calls
