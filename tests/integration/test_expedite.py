"""orch expedite / unexpedite (ADR-0021 Decision 4): validation, marks, no Beads write."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

pytestmark = pytest.mark.component("dispatch")


@pytest.fixture
def ws(workspace, monkeypatch, tmp_path):
    w = workspace()
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    w.log = log
    return w


def _ticket(ws, repo="csaf-toolkit"):
    return ws.bd(repo, "create", "T", "-t", "task", "-l", "role:implementer", "-p", "1")["id"]


def _state_file(ws):
    return ws.sys / ".orchestra" / "state.json"


def _marks(ws):
    f = _state_file(ws)
    return json.loads(f.read_text()).get("expedited", []) if f.exists() else []


def _snapshot(ws):
    f = _state_file(ws)
    return f.read_bytes() if f.exists() else None


def _run(ws, *args):
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return r.returncode, r.stdout + r.stderr


def _change(ws, repo, name="flow"):
    d = ws.root / repo / "openspec" / "changes" / name
    d.mkdir(parents=True)
    return d


def _bd_verbs(ws):
    if not ws.log.exists():
        return set()
    return {json.loads(x)["argv"][0] for x in ws.log.read_text().splitlines()}


def _fails(ws, out_part, *args):
    before = _snapshot(ws)
    code, out = _run(ws, *args)
    assert code == 1, out
    assert out_part in out
    assert _snapshot(ws) == before


def test_expedite_ticket_marks_once_and_keeps_since(ws):
    tid = _ticket(ws)
    ws.log.unlink(missing_ok=True)
    code, out = _run(ws, "expedite", tid)
    assert code == 0 and f"Expedited {tid} (csaf-toolkit)." in out
    (m,) = _marks(ws)
    assert set(m) == {"db", "kind", "id", "since"}
    assert (m["db"], m["kind"], m["id"]) == ("csaf-toolkit", "ticket", tid)
    code, out = _run(ws, "expedite", tid, "--repo", "csaf-toolkit")
    assert code == 0 and f"{tid} is already expedited." in out
    assert _marks(ws) == [m]
    assert _bd_verbs(ws) <= {"show", "list"}


def test_expedite_appends_in_marking_order(ws):
    a, b = _ticket(ws), _ticket(ws, "csaf-pipeline")
    _run(ws, "expedite", a)
    _run(ws, "expedite", b)
    assert [m["id"] for m in _marks(ws)] == [a, b]
    assert _marks(ws)[1]["db"] == "csaf-pipeline"


def test_expedite_replaces_a_non_list_value(ws):
    tid = _ticket(ws)
    _state_file(ws).parent.mkdir(parents=True, exist_ok=True)
    _state_file(ws).write_text(json.dumps({"expedited": "junk"}))
    code, _ = _run(ws, "unexpedite", tid)
    assert code == 0
    assert _run(ws, "expedite", tid)[0] == 0
    assert [m["id"] for m in _marks(ws)] == [tid]


def test_change_mark_and_unexpedite(ws):
    _change(ws, "csaf-toolkit")
    code, out = _run(ws, "expedite", "--change", "flow")
    assert code == 0 and "Expedited flow (csaf-toolkit)." in out
    (m,) = _marks(ws)
    assert (m["db"], m["kind"], m["id"]) == ("csaf-toolkit", "change", "flow")
    assert "already expedited" in _run(ws, "expedite", "--change", "flow")[1]
    code, out = _run(ws, "unexpedite", "--change", "flow")
    assert code == 0 and "Unexpedited flow (csaf-toolkit)." in out
    assert _marks(ws) == []
    code, out = _run(ws, "unexpedite", "--change", "flow")
    assert code == 0 and "flow is not expedited." in out
    assert _bd_verbs(ws) <= {"show", "list"}


def test_unexpedite_ticket_needs_no_bd_and_honours_repo(ws):
    tid = _ticket(ws)
    _run(ws, "expedite", tid)
    ws.log.unlink(missing_ok=True)
    code, out = _run(ws, "unexpedite", tid, "--repo", "csaf-pipeline")
    assert code == 0 and f"{tid} is not expedited." in out
    assert len(_marks(ws)) == 1
    code, out = _run(ws, "unexpedite", tid)
    assert code == 0 and f"Unexpedited {tid} (csaf-toolkit)." in out
    assert _marks(ws) == []
    assert not ws.log.exists()


def test_unexpedite_works_for_a_closed_ticket(ws):
    tid = _ticket(ws)
    _run(ws, "expedite", tid)
    ws.bd("csaf-toolkit", "update", tid, "--status", "closed")
    assert "Unexpedited" in _run(ws, "unexpedite", tid)[1]


def test_unknown_ticket(ws):
    _fails(ws, "Unknown ticket nope-1.", "expedite", "nope-1")


def test_unknown_ticket_with_repo(ws):
    tid = _ticket(ws)
    _fails(ws, f"Unknown ticket {tid}.", "expedite", tid, "--repo", "csaf-pipeline")


def test_closed_ticket(ws):
    tid = _ticket(ws)
    ws.bd("csaf-toolkit", "update", tid, "--status", "closed")
    _fails(ws, f"{tid} is closed; nothing to expedite.", "expedite", tid)


def test_unknown_repo(ws):
    tid = _ticket(ws)
    _fails(ws, "Unknown repo 'nope'.", "expedite", tid, "--repo", "nope")
    _fails(ws, "Unknown repo 'nope'.", "unexpedite", tid, "--repo", "nope")
    _fails(ws, "Unknown repo 'nope'.", "expedite", "--change", "x", "--repo", "nope")


def test_unknown_change(ws):
    _fails(ws, "Unknown change flow.", "expedite", "--change", "flow")
    _change(ws, "csaf-toolkit")
    _fails(ws, "Unknown change flow.", "expedite", "--change", "flow", "--repo", "csaf-pipeline")


def test_ambiguous_change(ws):
    _change(ws, "csaf-toolkit")
    _change(ws, "csaf-pipeline")
    _fails(
        ws,
        "Change flow exists in csaf-toolkit, csaf-pipeline; give --repo.",
        "expedite",
        "--change",
        "flow",
    )
    assert _run(ws, "expedite", "--change", "flow", "--repo", "csaf-pipeline")[0] == 0


def test_change_symlink_outside_is_refused(ws, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    changes = ws.root / "csaf-toolkit" / "openspec" / "changes"
    changes.mkdir(parents=True)
    (changes / "flow").symlink_to(outside, target_is_directory=True)
    _fails(ws, "Unknown change flow.", "expedite", "--change", "flow")


def test_change_file_is_not_a_folder(ws):
    changes = ws.root / "csaf-toolkit" / "openspec" / "changes"
    changes.mkdir(parents=True)
    (changes / "flow").write_text("x")
    _fails(ws, "Unknown change flow.", "expedite", "--change", "flow")


@pytest.mark.parametrize("name", ["a/b", "..", "archive", "-x", "a b", ""])
@pytest.mark.parametrize("cmd", ["expedite", "unexpedite"])
def test_invalid_change_names(ws, cmd, name):
    _fails(ws, f"invalid change name: {name!r}", cmd, f"--change={name}")
    assert not ws.log.exists()


@pytest.mark.parametrize("tid", ["-x", "a b", "a;b", "x" * 201, "a$(b)"])
@pytest.mark.parametrize("cmd", ["expedite", "unexpedite"])
def test_invalid_ticket_ids(ws, cmd, tid):
    args = [cmd, "--", tid] if tid.startswith("-") else [cmd, tid]
    _fails(ws, f"invalid ticket id: {tid!r}", *args)
    assert not ws.log.exists()


@pytest.mark.parametrize("cmd", ["expedite", "unexpedite"])
def test_argparse_needs_exactly_one_target(ws, cmd):
    assert _run(ws, cmd)[0] == 2
    assert _run(ws, cmd, "t-1", "--change", "flow")[0] == 2


def test_help_lists_both_commands(ws):
    out = _run(ws, "--help")[1]
    assert "expedite" in out and "unexpedite" in out


_RANK = '\n[roles.rank]\nlevel = "system"\nkind = "rank"\ntool = "fake"\nprompt = "ranker.md"\n'
_NOTE = "is not in the ranking; orch requests a ranking at its next poll"


def _candidate(w):
    return w.bd("csaf-toolkit", "create", "C", "-t", "task", "-l", "openspec-candidate")["id"]


def test_req552_expedite_of_an_unranked_candidate_says_a_ranking_is_requested(
    workspace, monkeypatch, tmp_path
):
    w = workspace(extra_roles=_RANK)
    monkeypatch.setenv("FAKE_BD_LOG", str(tmp_path / "bd.log"))
    cid = _candidate(w)
    code, out = _run(w, "expedite", cid)
    assert code == 0 and f"Expedited {cid}" in out and f"{cid} {_NOTE}" in out


def test_req552_expedite_says_nothing_without_a_rank_role(workspace, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_BD_LOG", str(tmp_path / "bd.log"))
    plain = workspace()
    assert _NOTE not in _run(plain, "expedite", _candidate(plain))[1]


def test_req552_expedite_says_nothing_for_a_ranked_candidate(workspace, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_BD_LOG", str(tmp_path / "bd.log"))
    w = workspace(extra_roles=_RANK)
    cid = _candidate(w)
    f = _state_file(w)
    f.parent.mkdir(parents=True, exist_ok=True)
    batch = {"name": "b", "candidates": [cid], "size": "S", "blocked_by": [], "reason": ""}
    f.write_text(json.dumps({"candidates": {"v": 1, "batches": [batch]}}))
    assert _NOTE not in _run(w, "expedite", cid)[1]
