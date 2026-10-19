"""The rank kind runs the ranker in the snapshot and stores its ranking (ADR-0025 Decision 4)."""

from __future__ import annotations

import json

from tests.e2e.test_flow_change_integration import _state

SYS = "sys"
RANK_ROLE = '\n[roles.rank]\nlevel = "system"\nkind = "rank"\ntool = "fake"\nprompt = "ranker.md"\n'


def _setup(workspace):
    ws = workspace(extra_roles=RANK_ROLE)
    for title in ("First candidate", "Second candidate"):
        ws.bd(SYS, "create", title, "-t", "task", "-l", "openspec-candidate")
    return ws


def _rank_ticket(ws):
    return ws.bd(SYS, "create", "Rank", "-t", "chore", "-l", "role:rank")["id"]


def _runs(ws, role="rank"):
    f = ws.sys / ".orchestra" / "runs.jsonl"
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []
    return [r for r in rows if r["type"] == "agent" and r["role"] == role]


def test_rank_ticket_stores_the_ranking_and_closes(workspace, monkeypatch, tmp_path):
    log = tmp_path / "rank.log"
    monkeypatch.setenv("FAKE_RANK_LOG", str(log))
    ws = _setup(workspace)
    cands = [i for i, x in ws.issues(SYS).items() if x["title"].endswith("candidate")]
    tid = _rank_ticket(ws)
    out = ws.orch("run", "--once")
    assert len(_runs(ws)) == 1
    (seen,) = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert "snap" in seen["cwd"] or ".orchestra" in seen["cwd"], seen
    c = _state(ws)["candidates"]
    assert [b["name"] for b in c["batches"]] == ["all"]
    assert sorted(c["batches"][0]["candidates"]) == sorted(cands)
    assert c["open"] is None and c["ticket"] == tid
    t = ws.issues(SYS)[tid]
    assert t["status"] == "closed"
    assert "Ranked: 1 batches, 0 housekeeping proposals" in json.dumps(t)
    assert f"{tid}: rank done, 1 batches, 0 proposals" in out
    assert all("openspec-candidate" in ws.issues(SYS)[c]["labels"] for c in cands)


def test_a_result_without_a_valid_batch_keeps_the_ranking(workspace, monkeypatch, tmp_path):
    ws = _setup(workspace)
    _rank_ticket(ws)
    ws.orch("run", "--once")
    before = json.dumps(_state(ws)["candidates"]["batches"])
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"status": "done", "batches": [], "summary": "IGNORE ME"}))
    monkeypatch.setenv("FAKE_RANK_RESULT", str(bad))
    second = _rank_ticket(ws)
    out = ws.orch("run", "--once")
    assert json.dumps(_state(ws)["candidates"]["batches"]) == before
    t = ws.issues(SYS)[second]
    assert "needs-human" in t["labels"] and t["status"] == "open"
    assert "rank failed: no valid batch" in out and "IGNORE ME" not in out
    assert _state(ws)["tickets"][f"{SYS}:{second}"].get("attempts", 0) == 0


def test_a_second_ranking_ticket_is_superseded(workspace):
    ws = _setup(workspace)
    first, second = _rank_ticket(ws), _rank_ticket(ws)
    ws.bd(SYS, "update", first, "--status", "in_progress")
    state = ws.sys / ".orchestra"
    state.mkdir(exist_ok=True)
    (state / "state.json").write_text(
        json.dumps(
            {
                "candidates": {
                    "v": 1,
                    "open": {
                        "db": SYS,
                        "id": first,
                        "since": "2026-10-19T00:00:00Z",
                        "trigger": "x",
                    },
                }
            }
        )
    )
    ws.orch("run", "--once")
    t = json.dumps(ws.issues(SYS)[second])
    assert f"Superseded: ranking ticket {first} is open" in t
    assert ws.issues(SYS)[second]["status"] == "closed"
    assert _runs(ws) == []
    assert ws.issues(SYS)[first]["status"] == "in_progress"
