"""orch candidates: table, --json, rank, pin and the accept refusals (ADR-0025 Decision 8)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

pytestmark = pytest.mark.component("change")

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
            pins=["sys-3", "sys-77"],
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
    assert "pinned" in doctor and "sys-3 (pinned), sys-5" in doctor
    assert lines.index(batch) < lines.index(doctor)
    assert "        blocked by: sys-9" in lines
    assert "        second?[31m reason" in lines
    assert "   pinned candidate sys-77 is not in this ranking" in lines
    assert "Housekeeping:" in lines
    hk = [x for x in lines if "close  sys-4  covered by sys-12" in x][0]
    assert hk.startswith("  3  ") and hk.endswith("applied")
    assert lines[-1] == (
        "Autonomy 0: orch writes nothing to candidates, and orch candidates accept is "
        "refused ([candidates] autonomy)."
    )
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
        _ranking(pins=["sys-3", "sys-77"], applied=["hk:0"]),
        expedited=[{"db": SYS, "kind": "change", "id": "approval-policy", "since": AT}],
    )
    code, out, _ = _run(ws, "candidates", "--json")
    assert code == 0
    d = json.loads(out)
    assert d["v"] == 1 and d["autonomy"] == 0
    assert d["ranking"] == {"at": AT, "db": SYS, "ticket": "sys-41"}
    assert d["open"] is None
    assert d["expedited"] == [{"db": SYS, "kind": "change", "id": "approval-policy", "since": AT}]
    assert d["pinned"] == ["sys-3", "sys-77"] and d["missing_pinned"] == ["sys-77"]
    first, second, third = d["rows"]
    assert first["pinned_candidates"] == ["sys-3"] and second["pinned_candidates"] == []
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


def _three(ws):
    """Three real open candidates, one batch each: a=[i0], b=[i1], c=[i2]."""
    for _ in range(3):
        ws.bd(SYS, "create", "cand", "-t", "task", "-l", "openspec-candidate")
    ids = sorted(ws.issues(SYS))
    r = _ranking()
    r["where"] = {i: SYS for i in ids}
    r["batches"] = [
        {"name": n, "candidates": [i], "size": "S", "blocked_by": [], "reason": ""}
        for n, i in zip("abc", ids, strict=True)
    ]
    r["housekeeping"] = []
    _put(ws, r)
    return ids


def test_pin_two_candidates_in_different_batches_puts_both_batches_first_in_pin_order(ws):
    ids = _three(ws)
    code, out, _ = _run(ws, "candidates", "pin", ids[2], ids[1], ids[2])
    assert code == 0 and out.strip() == f"Pinned: {ids[2]}, {ids[1]}"
    assert _cand(ws)["pins"] == [ids[2], ids[1]]
    _, out, _ = _run(ws, "candidates", "--json")
    rows = json.loads(out)["rows"]
    assert [r["key"] for r in rows] == ["batch:c", "batch:b", "batch:a"]
    assert [r["pinned"] for r in rows] == [True, True, False]
    _, out, _ = _run(ws, "candidates")
    assert f"{ids[2]} (pinned)" in out and f"{ids[0]} (pinned)" not in out
    code, out, _ = _run(ws, "candidates", "pin", "--clear")
    assert code == 0 and out.strip() == "Pins cleared."
    assert _cand(ws)["pins"] == []


def test_pin_unknown_closed_or_malformed_id_is_refused_and_state_kept(ws):
    ids = _three(ws)
    ws.bd(SYS, "close", ids[0])
    before = _state_file(ws).read_bytes()
    for name in ("nope", "Bad Name", ids[0]):
        code, _, err = _run(ws, "candidates", "pin", ids[1], name)
        assert code == 1
        assert f"orch candidates pin: {name} is not an open candidate" in err
    assert _state_file(ws).read_bytes() == before


def test_pin_batch_name_is_a_deprecated_alias_for_its_candidates(ws):
    _put(ws, _ranking())
    code, out, err = _run(ws, "candidates", "pin", "doctor")
    assert code == 0 and out.strip() == "Pinned: sys-3, sys-5"
    assert "deprecated" in err
    assert _cand(ws)["pins"] == ["sys-3", "sys-5"]
    _, out, _ = _run(ws, "candidates", "--json")
    assert json.loads(out)["rows"][0]["key"] == "batch:doctor"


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


# --- REQ-143: accept applies exactly what was shown ---


def _autonomy(ws, n):
    p = ws.sys / "orch.toml"
    p.write_text(p.read_text() + f"\n[candidates]\nautonomy = {n}\n")


def _shown(ws):
    return _cand(ws).get("shown")


def test_req143_a_display_stores_shown_with_ticket_at_and_keys_in_order(ws):
    _put(ws, _ranking(pinned=["doctor"]))
    assert _shown(ws) is None
    for extra in ([], ["--json"]):
        _run(ws, "candidates", *extra)
        assert _shown(ws) == {
            "ticket": "sys-41",
            "at": AT,
            "keys": ["batch:doctor", "batch:candidates-ui", "hk:0"],
        }
        _put(ws, _ranking(pinned=["doctor"]))


def test_req143_b_other_ticket_stored_after_display_refuses(ws):
    _autonomy(ws, 1)
    _put(ws, _ranking())
    _run(ws, "candidates")
    other = _ranking("sys-77")
    other["shown"] = _shown(ws)
    _put(ws, other)
    before = _state_file(ws).read_bytes()
    code, _, err = _run(ws, "candidates", "accept", "1")
    assert code == 1 and "the ranking changed since orch candidates last showed it" in err
    assert _writes(ws) == []
    assert _state_file(ws).read_bytes() == before


def test_req143_b_same_ticket_restored_with_new_at_refuses(ws):
    _autonomy(ws, 1)
    _put(ws, _ranking())
    _run(ws, "candidates")
    c = _cand(ws)
    c["at"] = "2026-10-19T10:00:00+00:00"
    _put(ws, c)
    code, _, err = _run(ws, "candidates", "accept", "all")
    assert code == 1 and "the ranking changed since orch candidates last showed it" in err
    assert _writes(ws) == []


def test_req143_b_missing_shown_refuses(ws):
    _autonomy(ws, 1)
    _put(ws, _ranking())
    code, _, err = _run(ws, "candidates", "accept", "1")
    assert code == 1 and "changed since" in err
    assert _writes(ws) == []


def test_req143_b_number_out_of_range_says_no_row(ws):
    _autonomy(ws, 1)
    _put(ws, _ranking())
    _run(ws, "candidates")
    for n in ("99", "0"):
        code, _, err = _run(ws, "candidates", "accept", n)
        assert code == 1 and err.strip() == f"orch candidates accept: no row {n}"
    assert _writes(ws) == []


def test_req143_b_a_shown_key_gone_from_the_ranking_refuses(ws):
    _autonomy(ws, 1)
    c = _ranking()
    c["shown"] = {"ticket": "sys-41", "at": AT, "keys": ["batch:doctor", "batch:vanished"]}
    _put(ws, c)
    code, _, err = _run(ws, "candidates", "accept", "all")
    assert code == 1 and "changed since" in err
    assert _writes(ws) == []


def test_req143_c_pin_after_display_does_not_change_what_a_number_means(ws):
    ids = _level_1(ws)  # displays: 1 = candidates-ui, 2 = doctor
    assert _shown(ws)["keys"] == ["batch:candidates-ui", "batch:doctor"]
    code, out, _ = _run(ws, "candidates", "pin", "doctor")
    assert code == 0
    code, out, _ = _run(ws, "candidates", "accept", "1")
    assert code == 0 and _table(out) == ["1: applied"]
    labels = [a for a in _writes(ws) if a[0] == "label"]
    assert labels and all("batch:candidates-ui" in a and ids[0] in a for a in labels)
    assert not any("batch:doctor" in a for a in labels)
    assert _cand(ws)["applied"] == ["batch:candidates-ui"]


def test_req143_d_all_means_exactly_the_shown_keys(ws):
    ids = _level_1(ws)
    _run(ws, "candidates", "pin", "doctor")  # reorders a later display, not `shown`
    code, out, _ = _run(ws, "candidates", "accept", "all")
    assert code == 0 and _table(out) == ["1: applied", "2: applied"]
    assert sorted(_cand(ws)["applied"]) == ["batch:candidates-ui", "batch:doctor"]
    touched = {a[2] for a in _writes(ws) if a[:2] == ["label", "add"]}
    assert touched == set(ids)


def test_req143_d_all_mixed_with_numbers_exits_2_and_writes_nothing(ws):
    _level_1(ws)
    n = len(_writes(ws))
    for args in (["all", "2"], ["2", "all"], ["1", "all", "2"]):
        code, _, _ = _run(ws, "candidates", "accept", *args)
        assert code == 2
    assert len(_writes(ws)) == n
    assert _cand(ws).get("applied", []) == []


def test_req143_d_all_skips_a_key_closed_meanwhile_and_exits_1(ws):
    ids = _level_1(ws)
    ws.bd(SYS, "close", ids[0])
    code, out, _ = _run(ws, "candidates", "accept", "all")
    assert code == 1
    assert _table(out) == ["1: skipped", "2: applied"]


def test_req143_e_agent_run_marker_refuses_all_three_and_touches_nothing(ws):
    _autonomy(ws, 1)
    _put(ws, _ranking())
    _run(ws, "candidates")
    before = _state_file(ws).read_bytes()
    env = {"ORCH_AGENT_CONFIG": str(ws.sys / "orch.toml")}
    for action in (["accept", "all"], ["rank"], ["pin", "x"]):
        code, _, err = _run(ws, "candidates", *action, env=env)
        assert code == 2, action
        assert "dispatcher commands are not available inside an agent run" in err
        assert not ws.log.exists() or ws.log.read_text() == ""
        assert _state_file(ws).read_bytes() == before


# --- REQ-144: the human order wins ---


def test_req144_a_expedited_batch_first_then_pinned_whatever_the_ranking(ws):
    c = _ranking(pins=["sys-3"])
    c["batches"] = [
        {"name": n, "candidates": [i], "size": "S", "blocked_by": [], "reason": ""}
        for n, i in (("a", "sys-1"), ("b", "sys-2"), ("doctor", "sys-3"), ("last", "sys-4"))
    ]
    c["where"] = {f"sys-{i}": SYS for i in range(1, 5)}
    c["housekeeping"] = []
    _put(ws, c, expedited=[{"db": SYS, "kind": "ticket", "id": "sys-4", "since": AT}])
    code, out, _ = _run(ws, "candidates", "--json")
    assert code == 0
    assert [r["name"] for r in json.loads(out)["rows"]] == ["last", "doctor", "a", "b"]
    assert _shown(ws)["keys"] == ["batch:last", "batch:doctor", "batch:a", "batch:b"]


def test_req144_b_pin_of_unknown_id_exits_1_and_state_is_unchanged(ws):
    ids = _three(ws)
    _run(ws, "candidates", "pin", ids[0])
    before = _state_file(ws).read_bytes()
    code, _, err = _run(ws, "candidates", "pin", "nope")
    assert code == 1 and "nope is not an open candidate" in err
    code, _, _ = _run(ws, "candidates", "pin", ids[1], "nope")
    assert code == 1
    assert _state_file(ws).read_bytes() == before


def test_req144_c_pinned_candidate_missing_from_ranking_is_shown_in_table_and_json(ws):
    _put(ws, _ranking(pins=["sys-77", "sys-3"]))
    _, out, _ = _run(ws, "candidates")
    assert "   pinned candidate sys-77 is not in this ranking" in out.splitlines()
    _, out, _ = _run(ws, "candidates", "--json")
    d = json.loads(out)
    assert d["missing_pinned"] == ["sys-77"] and d["pinned"] == ["sys-77", "sys-3"]
    assert _cand(ws)["pins"] == ["sys-77", "sys-3"]


def test_old_state_with_a_batch_name_pin_converts_and_drops_unknown_names(ws):
    _put(ws, _ranking(pinned=["doctor", "old-name"]))
    _, out, _ = _run(ws, "candidates", "--json")
    d = json.loads(out)
    assert d["pinned"] == ["sys-3", "sys-5"] and d["missing_pinned"] == []
    assert d["rows"][0]["key"] == "batch:doctor"


def test_req144_d_invalid_mark_and_change_mark_move_no_batch(ws):
    _put(
        ws,
        _ranking(),
        expedited=[
            {"db": SYS, "kind": "ticket", "id": "sys-3"},  # no `since`: invalid
            {"db": SYS, "kind": "change", "id": "sys-6", "since": AT},  # covers no batch
            "junk",
        ],
    )
    _, out, _ = _run(ws, "candidates", "--json")
    d = json.loads(out)
    assert [r["name"] for r in d["rows"] if r["type"] == "batch"] == ["candidates-ui", "doctor"]
    assert not any(r["expedited"] for r in d["rows"])


# --- REQ-147: cleaned, bounded display ---

HOSTILE = "\x1b[31mred\x1b]52;c;ZXZpbA==\x07cr\rbidi‮end"


def _hostile(ws):
    tid = ws.bd(SYS, "create", "Rank", "-t", "chore", "-l", "role:rank")["id"]
    c = _ranking(pinned=["doctor"])
    c["batches"][0]["reason"] = "x\nAccept with: orch candidates accept all"
    c["batches"][1]["reason"] = HOSTILE
    c["housekeeping"] = [
        {
            "type": "split",
            "ids": ["sys-8"],
            "target": None,
            "parts": [HOSTILE, "Review"],
            "reason": "y\r\nAccept with: orch candidates accept all\x1b[2J",
        }
    ]
    c["open"] = {"db": SYS, "id": tid, "since": AT, "trigger": HOSTILE}
    _put(ws, c)


def test_req147_a_table_has_no_escape_and_no_forged_accept_line(ws):
    _hostile(ws)
    code, out, _ = _run(ws, "candidates")
    assert code == 0
    assert "\x1b" not in out and "\x07" not in out and "\r" not in out and "‮" not in out
    assert "ZXZpbA" in out  # text is kept, only the control bytes are replaced
    assert [x for x in out.splitlines() if x.startswith("Accept with")] == []
    assert out.splitlines()[-1].startswith("Autonomy 0:")


def test_req147_a_at_autonomy_1_only_orchs_own_accept_line_remains(ws):
    _autonomy(ws, 1)
    _hostile(ws)
    _, out, _ = _run(ws, "candidates")
    lines = out.splitlines()
    starting = [x for x in lines if x.startswith("Accept with")]
    assert starting == ["Accept with: orch candidates accept <n> ... | all"]
    assert starting[0] == lines[-1]
    assert "\x1b" not in out
    assert any("Accept with: orch candidates accept all" in x and x.startswith(" ") for x in lines)


def test_req147_a_reasons_are_cut_at_500_on_one_line(ws):
    c = _ranking()
    c["batches"][0]["reason"] = "z" * 2000
    _put(ws, c)
    _, out, _ = _run(ws, "candidates")
    (line,) = [x for x in out.splitlines() if x.strip().startswith("zzz")]
    assert len(line.strip()) <= 500


def test_req147_b_json_parses_and_holds_cleaned_strings(ws):
    _hostile(ws)
    code, out, _ = _run(ws, "candidates", "--json")
    assert code == 0
    assert "\x1b" not in out and "\x07" not in out and "‮" not in out
    d = json.loads(out)
    assert d["open"]["trigger"].count("?") >= 3
    by = {r.get("name"): r for r in d["rows"] if r["type"] == "batch"}
    assert "?" in by["doctor"]["reason"] and "\n" not in by["candidates-ui"]["reason"]
    (split,) = [r for r in d["rows"] if r["type"] == "split"]
    assert "?" in split["parts"][0] and "\n" not in split["reason"] and "\r" not in split["reason"]
    for r in d["rows"]:
        for v in r.values():
            assert not (isinstance(v, str) and ("\x1b" in v or "\r" in v))


def _pinned_outside(ws, *, labels="openspec-candidate"):
    """A real candidate pinned although no stored batch holds it."""
    cid = ws.bd(SYS, "create", "cand", "-t", "task", "-l", labels)["id"]
    _put(ws, _ranking(pins=[cid]))
    return cid


def _shows(ws):
    rows = [json.loads(x)["argv"] for x in ws.log.read_text().splitlines()]
    return [a for a in rows if a and a[0] == "show"]


@pytest.mark.parametrize(
    ("how", "reason"),
    [("label", "not a candidate"), ("close", "closed")],
)
def test_req293_view_drops_spent_pin(ws, how, reason):
    cid = _pinned_outside(ws)
    if how == "label":
        ws.bd(SYS, "label", "remove", cid, "openspec-candidate")
    else:
        ws.bd(SYS, "close", cid)
    code, out, err = _run(ws, "candidates")
    assert code == 0
    assert f"candidates: pin of {cid} used up ({reason})" in out
    assert f"pinned candidate {cid} is not in this ranking" not in out
    assert cid not in _cand(ws)["pins"]
    _, out, _ = _run(ws, "candidates", "--json")
    assert cid not in json.loads(out)["missing_pinned"]


def test_req293_view_json_logs_to_stderr(ws):
    cid = _pinned_outside(ws)
    ws.bd(SYS, "close", cid)
    code, out, err = _run(ws, "candidates", "--json")
    assert code == 0 and json.loads(out)["missing_pinned"] == []
    assert f"candidates: pin of {cid} used up (closed)" in err


def test_req293_view_keeps_unranked_open_pin(ws):
    cid = _pinned_outside(ws)
    code, out, _ = _run(ws, "candidates")
    assert code == 0 and "used up" not in out
    assert f"   pinned candidate {cid} is not in this ranking" in out.splitlines()
    assert _cand(ws)["pins"] == [cid]


def test_req293_view_keeps_pin_when_bd_fails(ws):
    _put(ws, _ranking(pins=["sys-77"]))
    code, out, _ = _run(ws, "candidates")
    assert code == 0 and "used up" not in out
    assert _cand(ws)["pins"] == ["sys-77"]


def test_req293_view_keeps_held_pin(ws):
    cid = _pinned_outside(ws, labels="openspec-candidate,needs-human")
    code, out, _ = _run(ws, "candidates")
    assert code == 0 and "used up" not in out
    assert _cand(ws)["pins"] == [cid]


def test_req293_view_reads_no_pin_inside_a_batch(ws):
    _put(ws, _ranking(pins=["sys-3"]))
    code, _, _ = _run(ws, "candidates")
    assert code == 0
    assert not ws.log.exists() or not [a for a in _shows(ws) if "sys-3" in a]


def test_req293_view_never_shows_hostile_pins_to_bd_or_the_log(ws):
    cid = _pinned_outside(ws)
    ws.bd(SYS, "close", cid)
    _put(ws, _ranking(pins=["-h", "x-1;rm", "x 2", cid]))
    code, out, err = _run(ws, "candidates")
    assert code == 0
    assert f"candidates: pin of {cid} used up (closed)" in out
    assert out.count("used up") == 1
    shown = [a for a in _shows(ws)]
    assert shown and all(a[1] == cid for a in shown)
    for bad in ("-h", "x-1;rm", "x 2"):
        assert bad not in out and bad not in err
    assert _cand(ws)["pins"] == []


def test_req293_view_keeps_pin_order_and_is_idempotent(ws):
    ids = [
        ws.bd(SYS, "create", f"c{n}", "-t", "task", "-l", "openspec-candidate")["id"]
        for n in range(3)
    ]
    ws.bd(SYS, "close", ids[1])
    _put(ws, _ranking(pins=ids))
    _, out, _ = _run(ws, "candidates")
    assert out.count(f"candidates: pin of {ids[1]} used up (closed)") == 1
    assert _cand(ws)["pins"] == [ids[0], ids[2]]
    code, out, _ = _run(ws, "candidates")
    assert code == 0 and "used up" not in out
    assert _cand(ws)["pins"] == [ids[0], ids[2]]


def test_req502_json_lists_bug_batches_triage_overlaps_and_accept_takes_tr_key(ws):
    ids = _level_1(ws)
    before = _writes(ws)
    c = _cand(ws)
    c.update(
        bug_batches=[{"name": "fix", "bugs": ["sys-8", "sys-9"], "reason": "r"}],
        triage=[{"id": "sys-8", "verdict": "design-sized", "reason": "big"}],
        overlaps=[{"id": "sys-7", "with": ids[0], "reason": "same file"}],
        bug_where={"sys-7": SYS, "sys-8": SYS, "sys-9": SYS},
    )
    _put(ws, c)
    code, out, _ = _run(ws, "candidates", "--json")
    data = json.loads(out[out.index("{") :])
    assert [r["key"] for r in data["bug_batches"]] == ["bugs:fix"]
    assert [r["key"] for r in data["triage"]] == ["tr:0"]
    assert data["overlaps"][0]["id"] == "sys-7"
    n = next(r["n"] for r in data["rows"] if r["key"] == "tr:0")
    code, out, _ = _run(ws, "candidates", "accept", str(n))
    assert _table(out) == [f"{n}: skipped"] and code == 1
    assert _writes(ws) == before


def test_display_records_a_close_row_whose_candidates_are_closed_as_done(ws):
    ws.bd(SYS, "create", "gone", "-t", "task", "-l", "openspec-candidate")
    ws.bd(SYS, "create", "kept", "-t", "task", "-l", "openspec-candidate")
    gone, kept = sorted(ws.issues(SYS))
    ws.bd(SYS, "close", gone)
    r = _ranking()
    r["batches"] = []
    r["housekeeping"] = [
        {"type": "close", "ids": [gone], "target": kept, "parts": None, "reason": "dup"}
    ]
    r["where"] = {gone: SYS, kept: SYS}
    _put(ws, r)
    code, out, _ = _run(ws, "candidates", "--json")
    assert code == 0 and _cand(ws)["applied"] == ["hk:0"]
    rows = json.loads(out)["rows"]
    assert [x["applied"] for x in rows if x["key"] == "hk:0"] == [True]


NOTE = "is not in the ranking; orch requests a ranking at its next poll"


def test_req552_pin_of_an_unranked_candidate_says_a_ranking_is_requested(ws):
    ids = _three(ws)
    new = ws.bd(SYS, "create", "cand", "-t", "task", "-l", "openspec-candidate")["id"]
    code, out, _ = _run(ws, "candidates", "pin", new, ids[0])
    assert code == 0 and f"{new} {NOTE}" in out and f"{ids[0]} {NOTE}" not in out


def test_req552_pin_says_nothing_without_a_rank_role(workspace, monkeypatch, tmp_path):
    w = workspace()
    monkeypatch.setenv("FAKE_BD_LOG", str(tmp_path / "bd.log"))
    new = w.bd(SYS, "create", "cand", "-t", "task", "-l", "openspec-candidate")["id"]
    code, out, _ = _run(w, "candidates", "pin", new)
    assert code == 0 and NOTE not in out
