"""orch candidates: table, --json, rank, pin and the accept refusals (ADR-0025 Decision 8)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

SYS = "sys"
RANK_ROLE = '\n[roles.rank]\nlevel = "system"\nkind = "rank"\ntool = "fake"\nprompt = "ranker.md"\n'
AT = "2026-10-19T09:12:00+00:00"


def _ranking(ticket="sys-41", **extra):
    return {
        "v": 1,
        "at": AT,
        "db": SYS,
        "ticket": ticket,
        "batches": [
            {
                "name": "candidates-ui",
                "candidates": ["sys-6"],
                "size": "M",
                "blocked_by": [],
                "reason": "second\x1b[31m reason",
            },
            {
                "name": "doctor",
                "candidates": ["sys-3", "sys-5"],
                "size": "S",
                "blocked_by": ["sys-9"],
                "reason": "first",
            },
        ],
        "housekeeping": [
            {"type": "close", "ids": ["sys-4"], "target": "sys-12", "parts": None, "reason": "dup"}
        ],
        "where": {"sys-3": SYS, "sys-5": SYS, "sys-6": SYS},
        **extra,
    }


@pytest.fixture
def ws(workspace, monkeypatch, tmp_path):
    w = workspace(extra_roles=RANK_ROLE)
    w.log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(w.log))
    return w


def _state_file(ws):
    return ws.sys / ".orchestra" / "state.json"


def _put(ws, cand, **top):
    f = _state_file(ws)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"candidates": cand, **top}), encoding="utf-8")


def _cand(ws):
    return json.loads(_state_file(ws).read_text(encoding="utf-8"))["candidates"]


def _run(ws, *args, env=None):
    import os

    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=None if env is None else os.environ | env,
    )
    return r.returncode, r.stdout, r.stderr


def _creates(ws):
    if not ws.log.exists():
        return []
    rows = [json.loads(x) for x in ws.log.read_text().splitlines()]
    return [r for r in rows if r["argv"][0] == "create"]


def test_no_ranking_says_so_and_writes_nothing(ws):
    code, out, _ = _run(ws, "candidates")
    assert code == 0
    assert out.strip() == "No candidate ranking yet. Run `orch candidates rank` to create one."
    assert not _state_file(ws).exists()


def test_no_ranking_json_and_open_ticket_line(ws):
    tid = ws.bd(SYS, "create", "Rank", "-t", "chore", "-l", "role:rank")["id"]
    _put(ws, {"v": 1, "open": {"db": SYS, "id": tid, "since": AT, "trigger": "t"}})
    code, out, _ = _run(ws, "candidates")
    assert code == 0
    assert f"Ranking ticket {tid} is open since 2026-10-19 09:12 UTC (trigger: t)." in out
    code, out, _ = _run(ws, "candidates", "--json")
    d = json.loads(out)
    assert d["ranking"] is None and d["rows"] == []
    assert d["open"]["needs_human"] is False
    ws.bd(SYS, "label", "add", tid, "needs-human")
    _, out, _ = _run(ws, "candidates")
    assert f"Ranking ticket {tid} is open and needs a human (remove needs-human" in out
    _, out, _ = _run(ws, "candidates", "--json")
    assert json.loads(out)["open"]["needs_human"] is True


def test_table_for_a_prepared_ranking(ws):
    tid = ws.bd(SYS, "create", "Rank", "-t", "chore", "-l", "role:rank")["id"]
    _put(
        ws,
        _ranking(
            pinned=["doctor", "old-name"],
            applied=["hk:0"],
            open={"db": SYS, "id": tid, "since": AT, "trigger": "every_h"},
        ),
        expedited=[
            {"db": SYS, "kind": "change", "id": "approval-policy", "since": AT},
            {"db": SYS, "kind": "ticket", "id": "sys-6", "since": AT},
            {"db": SYS, "kind": "bogus", "id": "x", "since": AT},
        ],
    )
    code, out, _ = _run(ws, "candidates")
    assert code == 0
    lines = out.splitlines()
    assert (
        lines[0] == "Candidate ranking of 2026-10-19 09:12 UTC (ranking ticket sys-41; autonomy 0)"
    )
    assert "Expedited (fixed; orch expedite):" in lines
    assert "   change approval-policy (sys)" in lines
    assert "   ticket sys-6 (sys)" in lines
    assert not any("bogus" in x for x in lines)
    batch = [x for x in lines if "candidates-ui" in x][0]
    assert "expedited" in batch and "sys-6" in batch
    doctor = [x for x in lines if " doctor " in x][0]
    assert "pinned" in doctor and "sys-3, sys-5" in doctor
    assert lines.index(batch) < lines.index(doctor)
    assert "        blocked by: sys-9" in lines
    assert "        second?[31m reason" in lines
    assert "   pinned batch old-name is not in this ranking" in lines
    assert "Housekeeping:" in lines
    hk = [x for x in lines if "close  sys-4  covered by sys-12" in x][0]
    assert hk.startswith("  3  ") and hk.endswith("applied")
    assert lines[-1] == "Autonomy 0: orch writes nothing to candidates ([candidates] autonomy)."
    assert "\x1b" not in out
    shown = _cand(ws)["shown"]
    assert shown == {
        "ticket": "sys-41",
        "at": AT,
        "keys": ["batch:candidates-ui", "batch:doctor", "hk:0"],
    }


def test_table_long_reason_is_cut_and_footer_at_autonomy_1(ws):
    ws.sys.joinpath("orch.toml").write_text(
        ws.sys.joinpath("orch.toml").read_text() + "\n[candidates]\nautonomy = 1\n"
    )
    c = _ranking()
    c["batches"][0]["reason"] = "x" * 900 + "\nsecond line"
    c["housekeeping"] = [
        {"type": "merge", "ids": ["sys-6"], "target": "sys-5", "parts": None, "reason": ""},
        {
            "type": "split",
            "ids": ["sys-8"],
            "target": None,
            "parts": ["Rules", "Review"],
            "reason": "",
        },
        {"type": "link", "ids": ["sys-3"], "target": "sys-7", "parts": None, "reason": ""},
    ]
    _put(ws, c)
    code, out, _ = _run(ws, "candidates")
    assert code == 0
    lines = out.splitlines()
    assert max(len(x) for x in lines) <= 520
    assert "  3  merge  sys-6 → sys-5" in lines
    assert "  4  split  sys-8 into: Rules | Review" in lines
    assert "  5  link   sys-3 ↔ sys-7" in lines
    assert lines[-1] == "Accept with: orch candidates accept <n> ... | all"


def test_json_for_a_prepared_ranking(ws):
    _put(
        ws,
        _ranking(pinned=["doctor", "old-name"], applied=["hk:0"]),
        expedited=[{"db": SYS, "kind": "change", "id": "approval-policy", "since": AT}],
    )
    code, out, _ = _run(ws, "candidates", "--json")
    assert code == 0
    d = json.loads(out)
    assert d["v"] == 1 and d["autonomy"] == 0
    assert d["ranking"] == {"at": AT, "db": SYS, "ticket": "sys-41"}
    assert d["open"] is None
    assert d["expedited"] == [{"db": SYS, "kind": "change", "id": "approval-policy", "since": AT}]
    assert d["pinned"] == ["doctor", "old-name"] and d["missing_pinned"] == ["old-name"]
    first, second, third = d["rows"]
    assert first["key"] == "batch:doctor" and first["pinned"] is True and first["n"] == 1
    assert first["blocked_by"] == ["sys-9"] and first["size"] == "S"
    assert second["name"] == "candidates-ui" and second["reason"] == "second?[31m reason"
    assert third["type"] == "close" and third["target"] == "sys-12" and third["applied"] is True
    assert third["parts"] is None
    assert _cand(ws)["shown"]["keys"] == ["batch:doctor", "batch:candidates-ui", "hk:0"]


def test_rank_twice_creates_one_ticket(ws):
    code, out, _ = _run(ws, "candidates", "rank")
    assert code == 0
    assert out.startswith("Created ranking ticket ")
    tid = out.split()[3]
    assert out.strip().endswith(
        f"orch run dispatches it like any new ticket; orch expedite {tid} runs it first."
    )
    code, out, _ = _run(ws, "candidates", "rank")
    assert code == 0
    assert out.strip() == f"Ranking ticket {tid} (sys) is already open; no second one created."
    assert len(_creates(ws)) == 1
    assert _cand(ws)["open"]["id"] == tid


def test_rank_without_a_rank_role_exits_2(workspace, monkeypatch, tmp_path):
    w = workspace()
    monkeypatch.setenv("FAKE_BD_LOG", str(tmp_path / "bd.log"))
    code, _, err = _run(w, "candidates", "rank")
    assert code == 2
    assert (
        'orch candidates rank: no role rank of kind "rank"; add [roles.rank] with kind = "rank" '
        "(see docs/extending.md)" in err
    )


def test_pin_orders_and_replaces(ws):
    _put(ws, _ranking())
    code, out, _ = _run(ws, "candidates", "pin", "doctor", "doctor")
    assert code == 0 and out.strip() == "Pinned: doctor"
    assert _cand(ws)["pinned"] == ["doctor"]
    _, out, _ = _run(ws, "candidates", "--json")
    assert [r["key"] for r in json.loads(out)["rows"]][0] == "batch:doctor"
    code, out, _ = _run(ws, "candidates", "pin", "--clear")
    assert code == 0 and out.strip() == "Pins cleared."
    assert _cand(ws)["pinned"] == []


def test_pin_unknown_or_malformed_batch_is_refused_and_state_kept(ws):
    _put(ws, _ranking())
    before = _state_file(ws).read_bytes()
    for name in ("nope", "Bad Name"):
        code, _, err = _run(ws, "candidates", "pin", name)
        assert code == 1
        assert f"orch candidates pin: no batch {name} in the current ranking" in err
    assert _state_file(ws).read_bytes() == before


def test_pin_with_names_and_clear_or_nothing_is_usage(ws):
    _put(ws, _ranking())
    before = _state_file(ws).read_bytes()
    assert _run(ws, "candidates", "pin", "doctor", "--clear")[0] == 2
    assert _run(ws, "candidates", "pin")[0] == 2
    assert _state_file(ws).read_bytes() == before


def test_accept_refusals(ws):
    ws.sys.joinpath("orch.toml").write_text(
        ws.sys.joinpath("orch.toml").read_text() + "\n[candidates]\nautonomy = 1\n"
    )
    code, _, err = _run(ws, "candidates", "accept", "1")
    assert code == 1 and "no ranking yet; run orch candidates rank" in err
    _put(ws, _ranking())
    code, _, err = _run(ws, "candidates", "accept", "1")
    assert code == 1 and "the ranking changed since orch candidates last showed it" in err
    _run(ws, "candidates")
    code, _, err = _run(ws, "candidates", "accept", "4")
    assert code == 1 and err.strip() == "orch candidates accept: no row 4"
    code, _, err = _run(ws, "candidates", "accept", "1", "all")
    assert code == 2
    code, _, err = _run(ws, "candidates", "accept", "x")
    assert code == 2
    # a ranking stored after the display, and one that dropped a shown key
    c = _cand(ws)
    c["at"] = "2026-10-20T00:00:00+00:00"
    _put(ws, c)
    assert "changed since" in _run(ws, "candidates", "accept", "1")[2]
    c = _ranking()
    c["shown"] = {"ticket": "sys-41", "at": AT, "keys": ["batch:gone"]}
    _put(ws, c)
    assert "changed since" in _run(ws, "candidates", "accept", "1")[2]


def test_accept_at_autonomy_0_is_refused(ws):
    _put(ws, _ranking())
    code, _, err = _run(ws, "candidates", "accept", "all")
    assert code == 1
    assert err.strip() == (
        "orch candidates accept: autonomy 0 writes nothing to candidates; "
        "set [candidates] autonomy = 1 or 2"
    )
    assert _creates(ws) == []


@pytest.mark.parametrize("action", [["rank"], ["pin", "doctor"], ["accept", "all"]])
def test_agent_run_refuses_rank_accept_and_pin(ws, action):
    _put(ws, _ranking())
    before = _state_file(ws).read_bytes()
    code, _, err = _run(
        ws, "candidates", *action, env={"ORCH_AGENT_CONFIG": str(ws.sys / "orch.toml")}
    )
    assert code == 2
    assert (
        f"orch candidates {action[0]}: dispatcher commands are not available inside an agent run"
        in err
    )
    assert not ws.log.exists() or ws.log.read_text() == ""
    assert _state_file(ws).read_bytes() == before


def test_agent_run_may_show_the_ranking(ws):
    _put(ws, _ranking())
    code, out, _ = _run(ws, "candidates", env={"ORCH_AGENT_CONFIG": str(ws.sys / "orch.toml")})
    assert code == 0 and "Candidate ranking of" in out


def _table(out):
    return [x for x in out.splitlines() if not x.startswith("[orch ")]


def _writes(ws):
    if not ws.log.exists():
        return []
    rows = [json.loads(x)["argv"] for x in ws.log.read_text().splitlines()]
    return [a for a in rows if a and a[0] in ("label", "dep", "close", "create", "update")]


def _level_1(ws):
    ws.sys.joinpath("orch.toml").write_text(
        ws.sys.joinpath("orch.toml").read_text() + "\n[candidates]\nautonomy = 1\n"
    )
    for _ in range(3):
        ws.bd(SYS, "create", "cand", "-t", "task", "-l", "openspec-candidate")
    ids = sorted(ws.issues(SYS))
    r = _ranking()
    r["where"] = {i: SYS for i in ids}
    r["batches"][0]["candidates"] = [ids[0]]
    r["batches"][1]["candidates"] = ids[1:]
    r["housekeeping"] = []
    _put(ws, r)
    _run(ws, "candidates")
    return ids


def test_accept_applies_only_the_chosen_row_and_not_twice(ws):
    ids = _level_1(ws)
    code, out, _ = _run(ws, "candidates", "accept", "1")
    assert code == 0 and _table(out) == ["1: applied"]
    labels = [a for a in _writes(ws) if a[0] == "label"]
    assert labels and all("batch:candidates-ui" in a and ids[0] in a for a in labels)
    n = len(_writes(ws))
    code, out, _ = _run(ws, "candidates", "accept", "1")
    assert code == 0 and _table(out) == ["1: already applied"]
    assert len(_writes(ws)) == n


def test_accept_all_applies_exactly_the_shown_keys(ws):
    ids = _level_1(ws)
    code, out, _ = _run(ws, "candidates", "accept", "all")
    assert code == 0 and _table(out) == ["1: applied", "2: applied"]
    labelled = {a[-2] if a[-1].startswith("batch:") else a[2] for a in _writes(ws)}
    assert {a for a in labelled if a in ids} == set(ids)
    assert sorted(_cand(ws)["applied"]) == ["batch:candidates-ui", "batch:doctor"]


def test_accept_exits_1_when_a_key_is_skipped(ws):
    ids = _level_1(ws)
    ws.bd(SYS, "close", ids[0])
    code, out, _ = _run(ws, "candidates", "accept", "1")
    assert code == 1 and _table(out) == ["1: skipped"]
    assert _cand(ws).get("applied", []) == []
