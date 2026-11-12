"""Unit tests for state.py — merge, lock and atomic save (beads-orch-782.28)."""

from __future__ import annotations

import json
import os
import time
import unicodedata
from types import SimpleNamespace

import pytest

from beads_orch.app import gate as gates
from beads_orch.core import text as core_text
from beads_orch.platform import statelock
from beads_orch.platform.config import C
from beads_orch.store import state as state_mod
from beads_orch.store.state import load_state, save_state
from tests.kinds_modules import patch_kinds

from .entry_ctx import EntryContext


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return tmp_path


# ------------------------------------------------------------------ merge tests


def test_two_concurrent_saves_both_tickets_remain(st):
    """One load adds ticket A, another adds ticket B; sequential saves keep both."""
    s1 = load_state()
    s2 = load_state()
    s1["tickets"]["k1"] = {"v": 1}
    s2["tickets"]["k2"] = {"v": 2}
    save_state(s1)
    save_state(s2)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert result["tickets"]["k1"] == {"v": 1}
    assert result["tickets"]["k2"] == {"v": 2}


def test_removed_entry_is_removed(st):
    """An entry deleted from s since the base is absent after save."""
    (st / "state.json").write_text(
        json.dumps({"tickets": {"t1": {"v": 1}}, "notified": []}), encoding="utf-8"
    )
    s = load_state()
    del s["tickets"]["t1"]
    save_state(s)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert "t1" not in result["tickets"]


def test_notified_is_union(st):
    """notified on disk is the set union of both saved states."""
    s1 = load_state()
    s2 = load_state()
    s1["notified"].append("a")
    s2["notified"].append("b")
    save_state(s1)
    save_state(s2)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert set(result["notified"]) == {"a", "b"}


def test_same_entry_concurrent_change_later_wins_and_logged(st, capsys):
    """Two saves writing the same entry: the later save wins and the conflict is logged."""
    s1 = load_state()
    s2 = load_state()
    s1["tickets"]["t1"] = {"v": "first"}
    s2["tickets"]["t1"] = {"v": "second"}
    save_state(s1)
    save_state(s2)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert result["tickets"]["t1"] == {"v": "second"}
    assert "changed on disk by another writer" in capsys.readouterr().out


def test_concurrent_spec_record_change_keeps_cleared_open_plan(st):
    """The plan path pops open_plan; a stale copy changing another field must not restore it."""
    key = "db:openspec/changes/x"
    s0 = load_state()
    s0.setdefault("specs", {})[key] = {"tickets": ["a"], "open_plan": "p3"}
    save_state(s0)
    plan_path = load_state()
    merge_path = load_state()
    plan_path["specs"][key].pop("open_plan")
    merge_path["specs"][key]["tickets"] = ["a", "b"]
    save_state(plan_path)
    save_state(merge_path)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert result["specs"][key] == {"tickets": ["a", "b"]}


def test_concurrent_spec_record_integration_branch_is_never_dropped(st):
    """integration_branch is write-once: a saver that dropped it cannot erase the disk's value."""
    key = "db:openspec/changes/x"
    s0 = load_state()
    s0.setdefault("specs", {})[key] = {"tickets": ["a"], "integration_branch": "feature/x"}
    save_state(s0)
    dropper = load_state()
    other = load_state()
    dropper["specs"][key].pop("integration_branch")
    other["specs"][key]["tickets"] = ["a", "b"]
    save_state(other)
    save_state(dropper)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert result["specs"][key]["integration_branch"] == "feature/x"


def test_concurrent_spec_record_integration_branch_set_by_other_survives(st):
    """A saver whose copy predates the branch, changing another field, keeps the disk's branch."""
    key = "db:openspec/changes/x"
    s0 = load_state()
    s0.setdefault("specs", {})[key] = {"tickets": ["a"]}
    save_state(s0)
    old = load_state()
    setter = load_state()
    setter["specs"][key]["integration_branch"] = "feature/x"
    old["specs"][key]["tickets"] = ["a", "b"]
    save_state(setter)
    save_state(old)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert result["specs"][key] == {"tickets": ["a", "b"], "integration_branch": "feature/x"}


@pytest.mark.parametrize(
    ("mine", "disk", "expected"),
    [
        ({"a": ["1"], "b": ["2"]}, {"a": ["1"], "c": ["3"]}, {"a": ["1"], "b": ["2"], "c": ["3"]}),
        ({"a": ["1"], "b": ["2"]}, {}, {"b": ["2"]}),  # disk removed a, mine added b
        ({}, {"a": ["1"], "c": ["3"]}, {"c": ["3"]}),  # mine removed a, disk added c
        ({"a": ["1", "2"]}, {"a": ["1"], "c": ["3"]}, {"a": ["1", "2"], "c": ["3"]}),
        (["a", "b"], ["a", "c"], ["a", "b", "c"]),
        ({"a": ["2"]}, {"a": ["3"]}, {"a": ["2"]}),  # same id changed by both: saver wins
        ({}, {"a": ["3"]}, {}),  # saver removed a, disk changed it: removal wins
        ({"a": ["2"]}, {}, {}),  # disk removed a, saver changed it: removal wins
    ],
)
def test_concurrent_spec_record_tickets_merge_as_union(st, mine, disk, expected, capsys):
    key = "db:openspec/changes/x"
    s0 = load_state()
    s0.setdefault("specs", {})[key] = {"tickets": {"a": ["1"]} if isinstance(mine, dict) else ["a"]}
    save_state(s0)
    s_mine = load_state()
    s_disk = load_state()
    s_mine["specs"][key]["tickets"] = mine
    s_disk["specs"][key]["tickets"] = disk
    save_state(s_disk)
    save_state(s_mine)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert result["specs"][key]["tickets"] == expected
    out = capsys.readouterr().out
    if mine == {"a": ["2"]} and disk == {"a": ["3"]}:
        line = next(ln for ln in out.splitlines() if "WARNING" in ln)
        assert "tickets: a (kept the saver's ['2'], dropped disk's ['3'])" in line
        assert "kept both" not in line
    elif mine == {} and disk == {"a": ["3"]}:
        line = next(ln for ln in out.splitlines() if "WARNING" in ln)
        assert "tickets: a (kept the saver's removal, dropped disk's ['3'])" in line
        assert "kept both" not in line
    elif mine == {"a": ["2"]} and disk == {}:
        line = next(ln for ln in out.splitlines() if "WARNING" in ln)
        assert "tickets: a (kept disk's removal, dropped the saver's ['2'])" in line
        assert "kept both" not in line
    elif disk != ({"a": ["1"]} if isinstance(mine, dict) else ["a"]) and mine != disk:
        assert "merged per entry, kept both: tickets" in out
        assert "disk change is lost: none" in out
        assert "WARNING" not in out


# ------------------------------------------------------------------ lock tests


def test_stale_lock_is_stolen(st):
    """A state.lock with mtime > 30 s ago is removed and save_state succeeds."""
    lock = st / "state.lock"
    lock.write_text("stale", encoding="utf-8")
    old = time.time() - 60
    os.utime(lock, (old, old))
    s = load_state()
    s["tickets"]["t1"] = {"v": 1}
    save_state(s)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert result["tickets"]["t1"] == {"v": 1}
    assert not lock.exists()


# ------------------------------------------------------------------ atomic write test


def test_crash_between_tmp_and_replace_leaves_original_intact(st):
    """A leftover state.json.tmp does not corrupt state.json."""
    original = {"tickets": {"t_old": {"v": 0}}, "notified": []}
    (st / "state.json").write_text(json.dumps(original), encoding="utf-8")
    # Simulate a .tmp left behind by a crashed previous save.
    (st / "state.json.tmp").write_text('{"crashed": true}', encoding="utf-8")
    # load_state must read state.json, ignoring the stale .tmp.
    s = load_state()
    assert "t_old" in s["tickets"]
    assert "crashed" not in s
    # state.json itself is intact and parseable.
    on_disk = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert "t_old" in on_disk["tickets"]


# ------------------------------------------------------------------ registry growth test


def test_no_global_registry_growth(st):
    """_State carries its own base; no module-level registry accumulates over many cycles."""
    assert not hasattr(state_mod, "_BASE")
    for i in range(5):
        s = load_state()
        s["tickets"][f"t{i}"] = {"v": i}
        save_state(s)
    # Still no global registry after repeated cycles.
    assert not hasattr(state_mod, "_BASE")


def test_state_instance_carries_independent_base(st):
    """Each load_state call produces a _State with its own ._base; they are independent."""
    s1 = load_state()
    s2 = load_state()
    assert hasattr(s1, "_base")
    assert hasattr(s2, "_base")
    assert s1._base is not s2._base
    # Mutating s1 does not affect s2's base.
    s1["tickets"]["x"] = {"v": 1}
    assert "x" not in s2._base.get("tickets", {})


def test_stale_lock_steal_is_atomic(st, monkeypatch):
    """os.rename is used for the steal so only one concurrent caller can win."""
    lock = st / "state.lock"
    lock.write_text("stale", encoding="utf-8")
    old = time.time() - 60
    os.utime(lock, (old, old))

    rename_calls = []
    real_rename = os.rename

    def tracking_rename(src, dst):
        rename_calls.append((src, dst))
        return real_rename(src, dst)

    monkeypatch.setattr(os, "rename", tracking_rename)

    s = load_state()
    save_state(s)
    # rename was used for the steal (src is the lock path).
    assert any(str(lock) == str(src) for src, _ in rename_calls)


# ------------------------------------------------------------------ paused section

from datetime import UTC, datetime, timedelta  # noqa: E402

_NOW = datetime(2026, 10, 12, 12, 0, tzinfo=UTC)


def _future(**kw):
    return {"until": (_NOW + timedelta(hours=1)).isoformat(), "cls": "quota", **kw}


@pytest.mark.parametrize("paused", ["x", [], None, 5])
def test_pause_entries_non_dict_section_is_empty(paused):
    assert state_mod.pause_entries({"paused": paused}, _NOW) == {}


@pytest.mark.parametrize(
    "entry",
    [
        "x",
        1,
        [],
        {"until": "garbage"},
        {"until": 5},
        {},
        {"until": "2026-10-12T14:00:00"},
        {"until": "9999-12-31T00:00:00+00:00"},
    ],
)
def test_pause_entries_malformed_inactive_and_logged_once(entry, capsys):
    state_mod._MALFORMED.clear()
    s = {"paused": {"anthropic": entry}}
    for _ in range(2):
        e = state_mod.pause_entries(s, _NOW)["anthropic"]
        assert e["expired"] is True and e["active"] is False
    out = capsys.readouterr().out
    assert out.count("malformed pause entry for anthropic; treated as expired") == 1


_ABSENT = object()


def _dp(**kw):
    since = "2026-10-12T10:00:00Z"
    return {"by": "me", "since": since, "until": None, "reason": "why", **kw}


@pytest.mark.parametrize(
    ("field", "active"),
    [
        (_dp(), True),
        (_dp(until=(_NOW + timedelta(hours=1)).isoformat()), True),
        (_dp(until=(_NOW - timedelta(minutes=1)).isoformat()), False),
        ("x", None),
        ([], None),
        (_dp(by=1), None),
        (_dp(reason=None), None),
        (_dp(since="garbage"), None),
        (_dp(since="2026-10-12T10:00:00"), None),
        (_dp(until="garbage"), None),
        (_dp(until=5), None),
        (_dp(until="2026-10-12T14:00:00"), None),
        (_dp(until="9999-12-31T00:00:00+00:00"), None),
        ({k: v for k, v in _dp().items() if k != "since"}, None),
        ({k: v for k, v in _dp().items() if k != "until"}, None),
        (None, None),
        (_ABSENT, "absent"),
    ],
)
def test_dispatch_pause_reader(field, active, capsys):
    state_mod._MALFORMED.discard("dispatch_pause")
    s = {} if field is _ABSENT else {"dispatch_pause": field}
    got = [state_mod.dispatch_pause(s, _NOW) for _ in range(2)]
    out = capsys.readouterr().out
    if active == "absent":
        assert got == [None, None] and "malformed" not in out
    elif active is not None:
        assert got[0] == got[1] and got[0]["active"] is active
        assert got[0]["by"] == "me" and got[0]["reason"] == "why"
        assert (got[0]["until"] is None) == (field["until"] is None)
        assert "malformed" not in out
    else:
        assert got == [None, None]
        assert out.count("state: malformed dispatch_pause; treated as absent") == 1


@pytest.mark.parametrize("step", [7, -1, True, "2", None])
def test_pause_entries_bad_step_is_zero(step):
    s = {"paused": {"p": _future(step=step)}}
    assert state_mod.pause_entries(s, _NOW)["p"]["step"] == 0


@pytest.mark.parametrize("by,since", [("operator", "2026-10-12T12:00:00Z"), (5, None)])
def test_pause_entries_valid_and_normalised(by, since):
    s = {"paused": {"p": _future(step=3, detail=5, notified=True, by=by, since=since)}}
    e = state_mod.pause_entries(s, _NOW)["p"]
    assert e["active"] is True and e["step"] == 3 and e["detail"] == ""
    assert e["cls"] == "quota" and e["notified"] is True and e["expired"] is False
    assert e["by"] == (by if isinstance(by, str) else "")
    assert e["since"] == (since if isinstance(since, str) else "")


@pytest.mark.parametrize(
    "raw,active,expired,logged",
    [
        ({"cls": "manual", "until": None}, True, False, False),
        ({"cls": "manual", "until": None, "expired": True}, False, True, False),
        ({"cls": "quota", "until": None}, False, True, True),
        (
            {"cls": "manual", "until": (_NOW + timedelta(days=9)).isoformat()},
            False,
            True,
            True,
        ),
    ],
)
def test_pause_entries_manual_open_end(raw, active, expired, logged, monkeypatch):
    monkeypatch.setattr(state_mod, "_MALFORMED", set())
    messages = []
    monkeypatch.setattr(state_mod, "log", messages.append)
    for _ in range(2):
        entry = state_mod.pause_entries({"paused": {"p": raw}}, _NOW)["p"]
        assert entry["active"] is active
        assert entry["expired"] is expired
        if raw["until"] is None:
            assert entry["until"] is None
    assert messages == (
        ["state: malformed pause entry for p; treated as expired"] if logged else []
    )


@pytest.mark.parametrize(
    "for_,until,expected",
    [
        (None, None, None),
        ("90m", None, _NOW + timedelta(minutes=90)),
        ("2h", None, _NOW + timedelta(hours=2)),
        ("1d", None, _NOW + timedelta(days=1)),
        (None, "09:00", _NOW + timedelta(hours=2)),
        (None, "06:00", _NOW + timedelta(hours=23)),
        (None, "2026-10-13T09:00", _NOW + timedelta(days=1, hours=2)),
        *[
            (value, None, f"--for must be <n>m, <n>h or <n>d with n >= 1, got {value!r}")
            for value in ("0h", "2", "1.5h", "-1d", "", "100000d", "1H", "+1h", "1h\n", "01h")
        ],
        *[
            (
                None,
                value,
                f"--until must be HH:MM or YYYY-MM-DDTHH:MM (local time), got {value!r}",
            )
            for value in (
                "25:00",
                "24:00",
                "9:00",
                "09:00\n",
                "09:60",
                "\u0660\u0669:00",
                "2026-02-30T10:00",
                "2026-10-13T09:00:00",
                "9999-12-31T23:59",
            )
        ],
        (None, "2026-10-12T06:00", "the end 2026-10-12 06:00 (local) is in the past"),
        (
            None,
            "2026-10-21T07:00",
            "the end 2026-10-21 07:00 (local) is beyond the pause horizon of 8 days",
        ),
        (
            None,
            "2020-01-01T00:00",
            "the end 2020-01-01 00:00 (local) is in the past",
        ),
        (
            None,
            "2099-01-01T00:00",
            "the end 2099-01-01 00:00 (local) is beyond the pause horizon of 8 days",
        ),
        (
            "9d",
            None,
            f"the end {(_NOW + timedelta(days=9, hours=-5)):%Y-%m-%d %H:%M} "
            "(local) is beyond the pause horizon of 8 days",
        ),
        (
            "99999d",
            None,
            f"the end {(_NOW + timedelta(days=99999, hours=-5)):%Y-%m-%d %H:%M} "
            "(local) is beyond the pause horizon of 8 days",
        ),
    ],
)
def test_pause_end(for_, until, expected, monkeypatch):
    if not hasattr(time, "tzset"):
        pytest.skip("setting the local time zone needs time.tzset")
    with monkeypatch.context() as local_zone:
        local_zone.setenv("TZ", "EST5")
        time.tzset()
        try:
            if isinstance(expected, str):
                with pytest.raises(ValueError) as error:
                    state_mod.pause_end(for_, until, _NOW)
                assert str(error.value) == expected
            else:
                end = state_mod.pause_end(for_, until, _NOW)
                assert end == expected
                if end is not None:
                    assert end.tzinfo is UTC
        finally:
            local_zone.undo()
            time.tzset()


@pytest.mark.parametrize(
    "text,expected",
    [
        (" \x1b\x07\r\n\u202e" + "a" * 300, "a" * 200),
        (None, ""),
        ("a\x1b]52;c;Zm9v\x07\r\nb\u202ec " + "x" * 300, ("a]52;c;Zm9vb" + "c " + "x" * 300)[:200]),
    ],
)
def test_req187_clean_reason(text, expected):
    got = core_text.clean_reason(text)
    assert got == expected
    assert not any(unicodedata.category(c).startswith("C") for c in got)


def test_until_text_open_end():
    from beads_orch.app.loop.order import _until_text

    assert _until_text(None) == "orch unpause"


def test_dispatch_pause_log_names_the_end_date_when_not_today(monkeypatch, capsys):
    from beads_orch.app.loop import housekeeping

    monkeypatch.setattr(housekeeping, "_DISPATCH_HELD", False)
    end = datetime.now(UTC) + timedelta(days=2)
    housekeeping._log_dispatch_hold({"by": "me", "since": "x", "until": end, "reason": ""})
    assert f"until {end.astimezone():%Y-%m-%d %H:%M}" in capsys.readouterr().out


def test_pause_entries_past_and_expired_inactive():
    past = {"until": (_NOW - timedelta(seconds=1)).isoformat()}
    s = {"paused": {"a": past, "b": _future(expired=True)}}
    got = state_mod.pause_entries(s, _NOW)
    assert got["a"]["active"] is False and got["a"]["expired"] is False
    assert got["b"]["active"] is False and got["b"]["expired"] is True


def test_save_state_non_dict_paused_on_disk(st):
    (st / "state.json").write_text(json.dumps({"paused": "x"}), encoding="utf-8")
    s = load_state()
    s["paused"] = {"anthropic": _future()}
    save_state(s)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert result["paused"] == {"anthropic": _future()}


def test_save_state_non_dict_paused_in_s(st):
    s = load_state()
    s["paused"] = "x"
    save_state(s)
    assert json.loads((st / "state.json").read_text(encoding="utf-8"))["paused"] == {}


def test_save_state_paused_merges_per_provider(st):
    s1 = load_state()
    s2 = load_state()
    s1["paused"] = {"anthropic": _future()}
    s2["paused"] = {"other": _future(cls="network")}
    save_state(s1)
    save_state(s2)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert set(result["paused"]) == {"anthropic", "other"}


def test_old_state_without_paused_loads_unchanged(st):
    (st / "state.json").write_text(json.dumps({"tickets": {"k": 1}}), encoding="utf-8")
    assert "paused" not in load_state()


# ------------------------------------------------------------------ expedited and running marker

_M1 = {"db": "a", "kind": "change", "id": "x", "since": "2026-10-17T10:00:00+00:00"}
_M2 = {"db": "a", "kind": "ticket", "id": "a-1", "since": "2026-10-17T10:01:00+00:00"}
_M3 = {"db": "b", "kind": "ticket", "id": "b-7", "since": "2026-10-17T10:02:00+00:00"}


def _write(st, data):
    (st / "state.json").write_text(json.dumps(data), encoding="utf-8")


def _disk(st):
    return json.loads((st / "state.json").read_text(encoding="utf-8"))


def test_state_without_expedited_loads(st):
    _write(st, {"tickets": {"k": 1}})
    s = load_state()
    assert "expedited" not in s
    assert (s.get("expedited") or []) == []


def test_expedited_marks_keep_order(st):
    s = load_state()
    s["expedited"] = [dict(_M1), dict(_M2)]
    save_state(s)
    s = load_state()
    assert s["expedited"] == [_M1, _M2]
    s["expedited"].append(dict(_M3))
    save_state(s)
    assert load_state()["expedited"] == [_M1, _M2, _M3]
    assert _disk(st)["expedited"] == [_M1, _M2, _M3]


@pytest.mark.parametrize("value", ["x", [1, {}, {"db": "a"}], None])
def test_req108_malformed_expedited_loads(st, value):
    _write(st, {"expedited": value})
    s = load_state()
    assert s["expedited"] == value


@pytest.mark.parametrize("keep_other", [True, False], ids=["keeps-other", "prunes-last"])
@pytest.mark.parametrize("cli_first", [True, False], ids=["cli-first", "job-first"])
def test_expedited_concurrent_cli_add_and_job_prune_both_kept(st, capsys, keep_other, cli_first):
    from beads_orch.app.loop import order as loop_order

    other = {"db": "a", "kind": "ticket", "id": "a-2", "since": "2026-10-17T10:03:00+00:00"}
    _write(st, {"expedited": [dict(_M2), other] if keep_other else [dict(_M2)]})
    job = load_state()
    cli = load_state()
    cli["expedited"] = [*cli["expedited"], dict(_M3)]
    open_by_db = {"a": [{"id": "a-2"}] if keep_other else []}
    if cli_first:
        save_state(cli)
    loop_order._prune_expedited(job, open_by_db)  # the real prune path; saves job
    if not cli_first:
        save_state(cli)
    assert [m["id"] for m in _disk(st)["expedited"]][-1] == "b-7"
    assert "a-1" not in [m["id"] for m in _disk(st)["expedited"]]
    assert ("a-2" in [m["id"] for m in _disk(st)["expedited"]]) == keep_other
    if cli_first:
        assert job["expedited"] == _disk(st)["expedited"]
    assert "merged per entry, kept both" in capsys.readouterr().out


def test_expedited_same_identity_added_twice_warns_and_keeps_saver(st, capsys):
    _write(st, {"expedited": []})
    first = load_state()
    second = load_state()
    first["expedited"] = [dict(_M2)]
    second["expedited"] = [{**_M2, "since": "2026-10-17T11:00:00+00:00"}]
    save_state(first)
    save_state(second)
    assert _disk(st)["expedited"] == [{**_M2, "since": "2026-10-17T11:00:00+00:00"}]
    line = next(x for x in capsys.readouterr().out.splitlines() if "WARNING" in x)
    assert "a-1" in line
    assert "2026-10-17T11:00:00" in line  # kept
    assert "2026-10-17T10:01:00" in line  # dropped


_Q = {"cls": "quota", "until": "2026-01-01T00:00:00+00:00", "detail": "q", "expired": False}
_MANUAL = {"cls": "manual", "until": None, "detail": "", "by": "me", "since": "s", "expired": False}


def test_stale_pause_expiry_keeps_newer_manual_pause(st, capsys):
    _write(st, {"paused": {"claude": dict(_Q)}})
    job = load_state()
    cli = load_state()
    cli["paused"]["claude"] = dict(_MANUAL)
    save_state(cli)
    job["paused"]["claude"]["expired"] = True  # what _expire_pauses does
    save_state(job)
    assert _disk(st)["paused"]["claude"] == _MANUAL
    assert job["paused"]["claude"] == _MANUAL
    assert "WARNING" in capsys.readouterr().out


def test_stale_pause_removal_keeps_newer_manual_pause(st):
    _write(st, {"paused": {"claude": dict(_Q)}})
    job = load_state()
    cli = load_state()
    cli["paused"]["claude"] = dict(_MANUAL)
    save_state(cli)
    job["paused"].pop("claude")  # what handle_unavailable does after a clean run
    save_state(job)
    assert _disk(st)["paused"]["claude"] == _MANUAL


@pytest.mark.parametrize("cls", ["quota", "network"])
def test_stale_automatic_pause_keeps_concurrent_manual_pause(st, cls, monkeypatch):
    from beads_orch.app.kinds import common as kinds

    monkeypatch.setattr("beads_orch.app.kinds.common.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.emit", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.emit", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.emit", lambda *a, **k: None)

    _write(st, {"paused": {}})
    job = load_state()
    cli = load_state()
    cli["paused"]["claude"] = dict(_MANUAL)
    save_state(cli)
    # the job's copy predates the manual pause, so it creates a provider pause itself
    meta = {"provider": "claude", "kind": cls, "detail": "d"}
    assert kinds.handle_unavailable("db", "t-1", 1, job, meta)
    save_state(job)
    assert _disk(st)["paused"]["claude"] == _MANUAL
    assert job["paused"]["claude"] == _MANUAL


def test_concurrent_pin_added_while_old_pin_consumed(st):
    from beads_orch.app import candidates

    _write(st, {"candidates": {"v": 1, "pins": ["old"]}})
    job = load_state()
    cli = load_state()
    cli["candidates"]["pins"] = ["old", "new"]
    save_state(cli)
    candidates.drop_pins(job, [("old", "closed")])
    save_state(job)
    assert _disk(st)["candidates"]["pins"] == ["new"]
    assert job["candidates"]["pins"] == ["new"]


@pytest.mark.parametrize("cli_first", [True, False])
def test_concurrent_pin_reorder_survives_job_consuming_a_pin(st, capsys, cli_first):
    from beads_orch.app import candidates

    _write(st, {"candidates": {"v": 1, "pins": ["a", "b", "c"]}})
    job = load_state()
    cli = load_state()
    cli["candidates"]["pins"] = ["c", "b", "a"]
    candidates.drop_pins(job, [("b", "closed")])
    for s in (cli, job) if cli_first else (job, cli):
        save_state(s)
    assert _disk(st)["candidates"]["pins"] == ["c", "a"]
    assert "WARNING" not in capsys.readouterr().out


def test_concurrent_incompatible_pin_reorders_saver_wins_and_warns(st, capsys):
    _write(st, {"candidates": {"v": 1, "pins": ["a", "b", "c"]}})
    job = load_state()
    cli = load_state()
    cli["candidates"]["pins"] = ["c", "b", "a"]
    save_state(cli)
    job["candidates"]["pins"] = ["b", "a", "c"]
    save_state(job)
    assert _disk(st)["candidates"]["pins"] == ["b", "a", "c"]
    out = capsys.readouterr().out
    assert "WARNING" in out and '"c", "b", "a"' in out


def test_concurrent_diagnostics_name_saver_and_fields(st, capsys):
    key = "a/c"
    _write(st, {"specs": {key: {"x": 1, "y": 1, "z": 1}}, "tickets": {"t": {"v": 0}}})
    job = load_state()
    state_mod.add_run(job, "j-1", {"kind": "merge", "tid": "t-9"})
    token = state_mod.current_job.set("j-1")
    try:
        other = load_state()
        other["specs"][key]["x"] = 2
        other["specs"][key]["y"] = 2
        other["tickets"]["t"] = {"v": 2}
        save_state(other)
        job["specs"][key]["y"] = 3
        job["specs"][key]["z"] = 3
        job["tickets"]["t"] = {"v": 3}
        save_state(job)
    finally:
        state_mod.current_job.reset(token)
    out = capsys.readouterr().out
    assert "job j-1 (merge t-9)" in out
    assert "kept from the saver: z; kept from disk: x; changed by both" in out and ": y)" in out
    assert "WARNING tickets['t'] changed on disk" in out
    assert _disk(st)["specs"][key] == {"x": 2, "y": 3, "z": 3}


def test_concurrent_creation_of_same_spec_is_reported_as_loss(st, capsys):
    a = load_state()
    b = load_state()
    a.setdefault("specs", {})["k"] = {"x": 1}
    b.setdefault("specs", {})["k"] = {"y": 1}
    save_state(a)
    save_state(b)
    out = capsys.readouterr().out
    assert "WARNING specs['k']" in out and "merged" not in out
    assert _disk(st)["specs"]["k"] == {"y": 1}


def test_running_marker_without_step_loads(st):
    marker = {"db": "a", "tid": "a-1", "pid": 1, "started": "2026-10-17T10:00:00"}
    _write(st, {"running": marker})
    s = load_state()
    assert s["running"].get("step") is None
    assert s["running"].get("merging") is None
    s["running"] = {**marker, "step": "merge", "merging": "a-1"}
    save_state(s)
    got = load_state()["running"]
    assert got["step"] == "merge" and got["merging"] == "a-1"
    assert got["tid"] == "a-1" and got["pid"] == 1


def test_old_running_marker_is_kept_by_a_save(st):
    marker = {"db": "a", "tid": "a-1", "pid": 1, "started": "x"}
    _write(st, {"running": marker})
    s = load_state()
    save_state(s)
    assert _disk(st)["running"] == marker


def test_req264_runs_entries_of_two_state_copies_are_both_kept(st):
    from beads_orch.store.state import add_run, remove_run, runs

    s1, s2 = load_state(), load_state()
    add_run(s1, "1-1", {"kind": "ticket", "db": "a", "tid": "a-1", "pid": 1, "merging": None})
    add_run(s2, "1-2", {"kind": "ticket", "db": "a", "tid": "a-2", "pid": 1, "merging": None})
    save_state(s1)
    save_state(s2)
    assert set(_disk(st)["runs"]) == {"1-1", "1-2"}
    s3 = load_state()
    assert set(runs(s3)) == {"1-1", "1-2"}
    remove_run(s1, "1-1")
    save_state(s1)
    assert set(_disk(st)["runs"]) == {"1-2"}


def test_runs_skips_malformed_entries():
    from beads_orch.store.state import runs

    s = {"runs": {"a": {"tid": "x", "db": "d"}, "b": "junk", "c": {"tid": 5}}}
    assert set(runs(s)) == {"a"}


# ------------------------------------------------------------------ approvals (ADR-0030)

_TIP = "a" * 40


@pytest.mark.parametrize(
    ("entry", "valid"),
    [
        ({"by": "u", "at": "t", "tip": _TIP}, True),
        ({"by": "u", "at": "t", "tip": "b" * 64}, True),
        ({}, False),
        ({"by": "u", "at": "t", "tip": _TIP, "x": "y"}, False),
        ({"by": "u", "at": "t", "tip": "abcdef0"}, False),
        ({"by": "u", "at": "t", "tip": "A" * 40}, False),
        ({"by": "u", "at": "t", "tip": "a" * 41}, False),
        ({"by": "u", "at": "t", "tip": "HEAD"}, False),
        ({"by": "u", "at": "t", "tip": _TIP + "\n"}, False),
        ({"by": "u", "at": "t", "tip": "refs/heads/x"}, False),
        ({"by": 1, "at": "t", "tip": _TIP}, False),
        ([_TIP], False),
    ],
)
def test_valid_approval_and_approval_of(entry, valid):
    assert state_mod.valid_approval(entry) is valid
    s = {"approvals": {"db:t-1": entry}}
    assert state_mod.approval_of(s, "db", "t-1") == (entry if valid else None)
    assert state_mod.approval_of({"approvals": [entry]}, "db", "t-1") is None


# ------------------------------------------------------------------ REQ-191 concurrent writers


def _seed(st, **sections):
    s = load_state()
    s.update(sections)
    save_state(s)


def _a_add_b(s):
    s.setdefault("approvals", {})["db:B"] = {"by": "u", "at": "t", "tip": _TIP}


def _a_drop_a(s):
    s["approvals"].pop("db:A")


def _pause_set(s):
    s.setdefault("paused", {})["p"] = {"until": "x", "cls": "quota", "detail": "d"}


def _tickets_x(s):
    s["tickets"]["x"] = {"v": 1}


def _dp_set(s):
    s["dispatch_pause"] = {"until": "x"}


def _dp_drop(s):
    s.pop("dispatch_pause")


@pytest.mark.parametrize("order", ["first-second", "second-first"])
@pytest.mark.parametrize(
    ("seed", "mut1", "mut2", "check"),
    [
        (
            {"approvals": {"db:A": {"by": "u", "at": "t", "tip": _TIP}}},
            _a_add_b,
            _a_drop_a,
            lambda s: set(s["approvals"]) == {"db:B"},
        ),
        (
            {},
            _pause_set,
            _tickets_x,
            lambda s: "p" in s["paused"] and s["tickets"]["x"] == {"v": 1},
        ),
        ({}, _dp_set, _tickets_x, lambda s: s["dispatch_pause"] == {"until": "x"}),
        (
            {"dispatch_pause": {"until": "x"}},
            _dp_drop,
            _tickets_x,
            lambda s: "dispatch_pause" not in s and s["tickets"]["x"] == {"v": 1},
        ),
    ],
    ids=["req191_a", "req191_b", "req191_c_set", "req191_c_remove"],
)
def test_req191_concurrent_copies_keep_both(st, seed, mut1, mut2, check, order):
    _seed(st, **seed)
    c1, c2 = load_state(), load_state()
    mut1(c1)
    mut2(c2)
    pair = [c1, c2] if order == "first-second" else [c2, c1]
    for c in pair:
        save_state(c)
    assert check(json.loads((st / "state.json").read_text()))


@pytest.mark.parametrize(
    ("at", "want"),
    [(None, 3), (2, 1), (-1, 3), (True, 3), ("x", 3), (2.0, 3), (5, 0)],
)
def test_req14_e_questions_since_replan(st, monkeypatch, at, want):
    from beads_orch.app import questions as app_questions

    monkeypatch.setattr(C, "qdir", st / "questions", raising=False)
    monkeypatch.setattr(C, "roles", {}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"d": {}}, raising=False)
    monkeypatch.setattr(C, "system", "d", raising=False)
    C.qdir.mkdir(parents=True)
    rows = [
        {"id": f"q{n}", "db": "d", "blocks": "t", "answer": "A" if n else None} for n in range(3)
    ]
    rows.append({"id": "other", "db": "d", "blocks": "u"})
    for row in rows:
        (C.qdir / f"d__{row['id']}.json").write_text(json.dumps(row))
    router = app_questions.router()
    assert router.total("d", "t") == 3
    assert router.since_replan("d", "t", at) == want
    assert router.since_replan("d", "t", None) == 3


def test_req264_tickets_entries_of_two_state_copies_are_both_kept_and_runs_end_empty(st):
    import threading

    from beads_orch.store.state import add_run, remove_run

    s1, s2 = load_state(), load_state()
    for s, n in ((s1, 1), (s2, 2)):
        add_run(
            s,
            f"1-{n}",
            {"kind": "merge", "db": "a", "tid": f"a-{n}", "pid": 1, "merging": f"a-{n}"},
        )
        s.setdefault("tickets", {})[f"a:a-{n}"] = {"branch": f"b{n}"}
    barrier = threading.Barrier(2)

    def both_save(states):
        def save(s):
            barrier.wait(60)
            save_state(s)

        threads = [threading.Thread(target=save, args=(s,)) for s in states]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
            assert not t.is_alive()

    both_save([s1, s2])
    disk = _disk(st)
    assert set(disk["runs"]) == {"1-1", "1-2"}
    assert disk["runs"]["1-2"]["merging"] == "a-2"
    assert set(disk["tickets"]) == {"a:a-1", "a:a-2"}
    remove_run(s1, "1-1")
    remove_run(s2, "1-2")
    both_save([s1, s2])
    assert _disk(st)["runs"] == {}
    assert set(_disk(st)["tickets"]) == {"a:a-1", "a:a-2"}


# ------------------------------------------------------------------ one state.json reader/writer


@pytest.mark.parametrize("content", ["[1, 2]", "{broken"])
@pytest.mark.parametrize(
    "call",
    [
        lambda: load_state(),
        lambda: save_state({"tickets": {}}),
        lambda: state_mod.reserve_ids("db", "ADR-", 1, "t", [], [], "now"),
        lambda: statelock.take_remote_run("db", "b", 1, "2026-11-01"),
    ],
    ids=["load", "save", "ids", "remote"],
)
def test_every_state_path_refuses_an_unreadable_document_alike(st, content, call):
    (st / "state.json").write_text(content, encoding="utf-8")
    with pytest.raises(RuntimeError, match=r"cannot read state\.json"):
        call()
    assert (st / "state.json").read_text(encoding="utf-8") == content
    assert not (st / "state.lock").exists()


@pytest.fixture
def store(monkeypatch):
    from beads_orch.adapters.beads import bd as beads

    out = SimpleNamespace(created=[], rows=[], fail=False, links=[])

    def fake_create(db, title, desc, lbls, prio=2, parent=None, itype="task", **kw):
        out.created.append((title, parent))
        out.rows.append(
            {
                "id": f"t{len(out.created)}",
                "title": title,
                "labels": list(lbls),
                "description": desc,
                "status": "open",
                "parent": parent,
            }
        )
        return out.rows[-1]["id"]

    def listing(db):
        if out.fail:
            raise RuntimeError("bd list failed")
        return list(out.rows)

    monkeypatch.setattr(beads, "bd_create", fake_create)
    monkeypatch.setattr(beads, "all_issues", listing)
    monkeypatch.setattr(
        beads, "open_issues", lambda db: [r for r in listing(db) if r["status"] == "open"]
    )
    monkeypatch.setattr(beads, "dep_add", lambda *a: out.links.append(a) or True)
    return out


def test_ensure_ticket_reuses_the_ticket_of_a_key_after_lost_state(store):
    from beads_orch.adapters.beads import bd as beads

    first = beads.ensure_ticket("db", "human:r1:0", "Held", "text", ["human-task"])
    store.rows[0]["status"] = "closed"  # a human closed it while orch was down
    again = beads.ensure_ticket("db", "human:r1:0", "Held", "text", ["human-task"])
    other = beads.ensure_ticket("db", "human:r1:1", "Held", "text", ["human-task"])
    assert (first, again, other) == ("t1", "t1", "t2")
    assert store.rows[0]["description"].endswith("\n\norch-key: human:r1:0")


def test_backlog_and_flaky_tickets_are_found_again_with_and_without_a_marker(store, monkeypatch):
    from beads_orch.adapters.beads import bd as beads
    from beads_orch.app.cli import questions

    monkeypatch.setattr("beads_orch.app.cli.questions.agent_db", lambda a: "db")
    monkeypatch.setattr("beads_orch.app.cli.setup.agent_db", lambda a: "db")
    monkeypatch.setattr("beads_orch.app.cli.questions.bd_create", beads.bd_create)
    monkeypatch.setattr("beads_orch.app.cli.work.bd_create", beads.bd_create)
    monkeypatch.setattr("beads_orch.app.cli.questions.dep_add", beads.dep_add)
    monkeypatch.setattr(
        "beads_orch.app.cli.checks.issue", lambda db, tid: {"id": tid, "dependencies": []}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.show.issue", lambda db, tid: {"id": tid, "dependencies": []}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.pipeline.issue", lambda db, tid: {"id": tid, "dependencies": []}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.candidates.issue", lambda db, tid: {"id": tid, "dependencies": []}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.approve.issue", lambda db, tid: {"id": tid, "dependencies": []}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.questions.issue", lambda db, tid: {"id": tid, "dependencies": []}
    )
    monkeypatch.setattr(beads, "bd", lambda *a, **k: None)
    args = SimpleNamespace(title="Find", details="more", from_="x-1", type="task")
    questions.cmd_backlog(args)
    questions.cmd_backlog(args)
    assert [r["title"] for r in store.rows] == ["Find"]  # the replay reused the marked ticket
    store.rows.append(  # a finding of an older orch: title and backlog label, no marker
        {"id": "old", "title": "Flaky tests in the db gate", "labels": ["backlog"],
         "description": "x", "status": "open", "parent": None}
    )  # fmt: skip
    assert beads.flaky_note("db", "t-1", "pytest", "tail") == "old"
    store.rows.pop()
    first = beads.flaky_note("db", "t-1", "pytest", "tail")
    assert beads.flaky_note("db", "t-2", "pytest", "tail") == first
    assert len(store.rows) == 2


@pytest.mark.parametrize("linked", [False, True])
def test_backlog_reuses_a_pre_marker_finding_and_repairs_only_a_missing_link(
    store, monkeypatch, capsys, linked
):
    from beads_orch.app.cli import questions

    deps = [{"id": "x-1", "dependency_type": "discovered-from"}] if linked else []
    monkeypatch.setattr("beads_orch.app.cli.questions.agent_db", lambda a: "db")
    monkeypatch.setattr("beads_orch.app.cli.setup.agent_db", lambda a: "db")
    monkeypatch.setattr(
        "beads_orch.app.cli.questions.dep_add", lambda *a: store.links.append(a) or True
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.checks.issue", lambda db, tid: {"id": tid, "dependencies": deps}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.show.issue", lambda db, tid: {"id": tid, "dependencies": deps}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.pipeline.issue", lambda db, tid: {"id": tid, "dependencies": deps}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.candidates.issue", lambda db, tid: {"id": tid, "dependencies": deps}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.approve.issue", lambda db, tid: {"id": tid, "dependencies": deps}
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.questions.issue", lambda db, tid: {"id": tid, "dependencies": deps}
    )
    store.rows.append(
        {"id": "old", "title": "Find", "labels": ["backlog"], "status": "open", "parent": None,
         "description": "more\n\nFound while working on x-1."}
    )  # fmt: skip
    questions.cmd_backlog(SimpleNamespace(title="Find", details="more", from_="x-1", type="task"))
    assert capsys.readouterr().out.strip() == "old" and store.created == []
    assert store.links == ([] if linked else [("db", "old", "x-1", "discovered-from")])


def test_ensure_ticket_with_closed_ok_false_creates_a_new_ticket_for_a_new_episode(store):
    from beads_orch.adapters.beads import bd as beads

    beads.ensure_ticket("db", "hold:r1", "Held", "text", [], closed_ok=False)
    store.rows[0]["status"] = "closed"
    assert beads.ensure_ticket("db", "hold:r1", "Held", "text", [], closed_ok=False) == "t2"


def test_a_failed_lookup_creates_nothing(store):
    from beads_orch.adapters.beads import bd as beads

    store.fail = True
    with pytest.raises(RuntimeError):
        beads.ensure_ticket("db", "k", "T", "d", [])
    with pytest.raises(RuntimeError):
        beads.create_child("db", "T", "d", [], 2, "p", "task", None, key="k")
    assert store.created == []


def test_create_child_with_a_key_reuses_the_ticket_and_keeps_the_fallback(store, monkeypatch):
    from beads_orch.adapters.beads import bd as beads

    assert beads.create_child("db", "T", "d", [], 2, "p", "task", "f", key="k") == ("t1", True)
    assert beads.create_child("db", "T", "d", [], 2, "p", "task", "f", key="k") == ("t1", True)
    assert len(store.created) == 1

    def refuse(db, title, desc, lbls, prio, parent, itype, **kw):
        if parent == "p":
            raise RuntimeError("no parent")
        store.created.append((title, parent))
        return "t9"

    monkeypatch.setattr(beads, "bd_create", refuse)
    assert beads.create_child("db", "T", "d", [], 2, "p", "task", "f", key="k2") == ("t9", False)
    assert store.created[-1] == ("T", "f")


def test_create_child_replay_after_a_fallback_creation_reports_it_and_repairs_the_link(
    store, monkeypatch
):
    from beads_orch.adapters.beads import bd as beads

    def no_parent(db, title, desc, lbls, prio=2, parent=None, itype="task", **kw):
        if parent == "p":
            raise RuntimeError("no parent")
        return store_create(db, title, desc, lbls, prio, parent, itype, **kw)

    store_create = beads.bd_create
    monkeypatch.setattr(beads, "bd_create", no_parent)

    def crash(*a):
        raise KeyboardInterrupt  # cut off before the related link and the state are saved

    with monkeypatch.context() as m:
        m.setattr(beads, "dep_add", crash)
        with pytest.raises(KeyboardInterrupt):
            beads.create_child("db", "T", "d", [], 2, "p", "task", "f", key="k")
    assert len(store.rows) == 1 and store.links == []
    again = beads.create_child("db", "T", "d", [], 2, "p", "task", "f", key="k")
    assert again == ("t1", False)
    assert len(store.rows) == 1
    assert store.links == [("db", "t1", "p", "related")]


@pytest.fixture
def replay(store, monkeypatch):
    """Run a creation site twice with the same orch state, closing its ticket in between.

    Returns the orch-key line of the ticket; a key with closed_ok=True is reused after the
    close, one with closed_ok=False only while the ticket is open."""
    from beads_orch.adapters.beads import bd as beads

    def run(modules, site, closed_ok):
        for mod in modules:
            monkeypatch.setattr(mod, "bd_create", beads.bd_create)
        first = site()
        if not closed_ok:  # a replay after a crash finds the still-open ticket
            assert site() == "t1" and len(store.rows) == 1
        store.rows[0]["status"] = "closed"
        again = site()
        assert first == "t1"
        assert (again == "t1", len(store.rows)) == (closed_ok, 1 if closed_ok else 2)
        return store.rows[0]["description"].splitlines()[-1]

    return run


def test_hold_ticket_replay_reuses_an_open_ticket_only(replay):
    from beads_orch.app.pipeline import run as pipeline
    from beads_orch.core.units import PipelineRunRecord

    e = PipelineRunRecord(db="db", run="r1", name="x", index=3)
    site = lambda: pipeline._hold_ticket("db", e, "gate", "m", "o")  # noqa: E731
    assert replay([pipeline], site, False) == "orch-key: hold:r1:gate:3"


def test_human_task_replay_reuses_the_ticket_even_when_closed(replay):
    from beads_orch.app.pipeline import human
    from beads_orch.core.units import PipelineRunRecord

    def site():
        rec = PipelineRunRecord(db="db", run="r1", name="x", index=1)  # state lost: no ticket
        ctx = SimpleNamespace(db="db", step="human:check", arg="check", record=rec, cfg={})
        human._human(ctx)
        return ctx.record.ticket

    assert replay([human], site, True) == "orch-key: human:r1:1:human:check"


def test_follow_up_replay_reuses_the_ticket_even_when_closed(replay, monkeypatch):
    from beads_orch.app.pipeline import release

    monkeypatch.setattr(release, "_follow_up_dir", lambda *a: "2026-x")
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: ".")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: ".")
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: ".")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.follow_up_section", lambda text: "section")
    monkeypatch.setattr("beads_orch.app.pipeline.release.follow_up_section", lambda text: "section")
    monkeypatch.setattr(release, "_lowest_containing_tag", lambda db, commit: "v1.0.0")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.git",
        lambda *a, **k: SimpleNamespace(stdout="tasks.md\n", returncode=0),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.git",
        lambda *a, **k: SimpleNamespace(stdout="tasks.md\n", returncode=0),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.git",
        lambda *a, **k: SimpleNamespace(stdout="tasks.md\n", returncode=0),
    )

    def site():
        from beads_orch.adapters.beads import bd as beads

        rec = {"db": "db", "name": "x", "commit": "a" * 40, "change": None}
        monkeypatch.setattr(release, "_update_record", lambda *a: None)
        release._file_follow_up({}, "k", rec)
        return beads.all_issues("db")[-1]["id"]  # the ticket the pass filed or reused

    assert replay([release], site, True) == f"orch-key: follow-up:x:{'a' * 40}"


def test_conflict_resolution_replay_reuses_an_open_ticket_only(replay, monkeypatch):
    from beads_orch.app import gitops

    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: ".")
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: ".")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: ".")
    monkeypatch.setattr(
        "beads_orch.app.gitops.git", lambda *a, **k: SimpleNamespace(stdout="abc\n")
    )
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.git", lambda *a, **k: SimpleNamespace(stdout="abc\n")
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.git", lambda *a, **k: SimpleNamespace(stdout="abc\n")
    )
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"labels": [], "priority": 2})

    def site():
        from beads_orch.store.changes import changes as change_repo

        rec = {"epic": "e1"}
        s = {"specs": {"db:e1": rec}}
        unit = change_repo(s).get("db", "e1")
        assert gitops._create_resolution("db", unit, s, "impl", "develop", "feat", ["a.py"])
        return rec["conflict_ticket"]

    assert replay([gitops], site, False) == "orch-key: conflict:e1:develop:feat"


def test_review_ticket_replay_reuses_the_open_review_of_the_same_round(store, monkeypatch):
    from contextlib import contextmanager

    from beads_orch.adapters.beads import bd as beads
    from beads_orch.app.kinds import common as kinds
    from beads_orch.app.kinds import work
    from beads_orch.platform import config

    @contextmanager
    def lease(rc, db):
        yield None, None

    quiet = {
        "claimed": True,
        "ticket_base": "develop",
        "resolution_of": None,
        "sync_with_base": True,
        "route_questions": False,
        "handle_unavailable": False,
        "_questions": SimpleNamespace(open_for=lambda *a: []),
        "work_prompt_parts": [],
        "unmerged_paths": [],
        "commit_subject": "s",
        "commit_body": "b",
        "commit_all": None,
        "ensure_base": ("ok", []),
        "emit": None,
        "_plan_mitigations": None,
        "save_state": None,
        "label_add": None,
        "root_of": None,
        "base_of": "develop",
        "_select_tool": "t",
    }
    # prompt fitting reads the real config object (Decision 7): give it tools, general, repos
    for key, value in (("tools", {}), ("general", {}), ("repos", {"db": {}})):
        monkeypatch.setattr(config.C, key, value, raising=False)
    for name, value in quiet.items():
        patch_kinds(monkeypatch, name, lambda *a, _v=value, **k: _v)
    monkeypatch.setattr(kinds, "note_run", lambda rec, meta: rec)
    monkeypatch.setattr(gates, "note_gate_commit", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.create_child", beads.create_child)
    monkeypatch.setattr("beads_orch.app.kinds.work.ticket_worktree", lambda *a: ("/w", "b"))
    monkeypatch.setattr("beads_orch.app.kinds.work.reference_lease", lease)
    monkeypatch.setattr("beads_orch.app.kinds.review.reference_lease", lease)
    monkeypatch.setattr("beads_orch.app.kinds.summary.reference_lease", lease)
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.run_agent",
        lambda *a, **k: (True, {"status": "done"}, {"kind": "ok", "tool": "t"}),
    )
    monkeypatch.setattr("beads_orch.app.decisions.check", lambda *a: None)
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.git", lambda *a, **k: SimpleNamespace(returncode=1)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.git", lambda *a, **k: SimpleNamespace(returncode=1)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.git", lambda *a, **k: SimpleNamespace(returncode=1)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.git", lambda *a, **k: SimpleNamespace(returncode=1)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.git", lambda *a, **k: SimpleNamespace(returncode=1)
    )

    def site():
        s = {"tickets": {}, "reviews": {}, "index": {}}
        i = {"id": "t0", "title": "Work", "labels": []}
        rc = {"run_tests": False, "review_role": "review"}
        work.process_work("db", i, "impl", rc, s)
        return list(s["reviews"])[0]

    first = site()
    again = site()  # state lost after bd create: the open review of this round is adopted
    assert first == again == "db:t1" and len(store.rows) == 1
    assert store.rows[0]["description"].splitlines()[-1] == "orch-key: review:t0:0"


class _Saved:
    """The question files of the test's question folder, as a dict of id to stored form."""

    @staticmethod
    def _files():
        return sorted(C.qdir.glob("*.json")) if C.qdir.exists() else []

    def __getitem__(self, qid):
        path = next(p for p in self._files() if p.name.endswith(f"__{qid}.json"))
        return json.loads(path.read_text(encoding="utf-8"))

    def __iter__(self):
        return iter([p.name.split("__", 1)[1][: -len(".json")] for p in self._files()])

    def clear(self):
        for p in self._files():
            p.unlink()


@pytest.fixture
def asks(store, monkeypatch, tmp_path):
    from beads_orch.adapters.beads import bd as beads

    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "qdir", tmp_path / "questions", raising=False)
    monkeypatch.setattr(C, "roles", {}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"sys": {}, "db": {}}, raising=False)
    monkeypatch.setattr(C, "system", "sys", raising=False)
    monkeypatch.setattr("beads_orch.app.cli.questions.agent_db", lambda a: "db")
    monkeypatch.setattr("beads_orch.app.cli.setup.agent_db", lambda a: "db")
    monkeypatch.setattr("beads_orch.app.cli.checks.issue", lambda db, tid: {"priority": 2})
    monkeypatch.setattr("beads_orch.app.cli.show.issue", lambda db, tid: {"priority": 2})
    monkeypatch.setattr("beads_orch.app.cli.pipeline.issue", lambda db, tid: {"priority": 2})
    monkeypatch.setattr("beads_orch.app.cli.candidates.issue", lambda db, tid: {"priority": 2})
    monkeypatch.setattr("beads_orch.app.cli.approve.issue", lambda db, tid: {"priority": 2})
    monkeypatch.setattr("beads_orch.app.cli.questions.issue", lambda db, tid: {"priority": 2})
    monkeypatch.setattr("beads_orch.app.cli.parser.role_of", lambda b: None)
    monkeypatch.setattr("beads_orch.app.cli.show.role_of", lambda b: None)
    monkeypatch.setattr("beads_orch.app.cli.questions.role_of", lambda b: None)
    monkeypatch.setattr(beads, "dep_add", lambda *a: True)
    return SimpleNamespace(saved=_Saved(), store=store)


def _ask(answerer="opus", options=("A=x", "B=y")):
    from beads_orch.app.cli import questions

    questions.cmd_ask(
        SimpleNamespace(
            blocks="b-1", question="Q?", context="c", option=list(options),
            suggest="A", answerer=answerer,
        )
    )  # fmt: skip


def test_ask_for_another_answerer_creates_a_distinct_question(asks, capsys):
    _ask("opus")
    _ask("human")
    assert [r["id"] for r in asks.store.rows] == ["t1", "t2"]
    assert "role:answer-opus" in asks.store.rows[0]["labels"]
    assert "answer:human" in asks.store.rows[1]["labels"]
    assert asks.saved["t1"]["answerer"] == "opus"
    assert asks.saved["t2"]["answerer"] == "human"


def test_ask_replay_after_lost_question_state_reuses_the_ticket(asks, capsys):
    _ask("opus")
    asks.saved.clear()  # crash before the question state was saved
    _ask("opus", options=("B=y", "A=x"))  # option order does not matter
    assert len(asks.store.created) == 1
    assert list(asks.saved) == ["t1"]


def test_ask_reuse_replay_after_lost_question_state_reuses_the_ticket(asks, monkeypatch, capsys):
    from beads_orch.core.units import QuestionRecord
    from beads_orch.services.questions import QuestionRouter

    monkeypatch.setattr(C, "roles", {"": {"question_triage": "triage"}}, raising=False)
    monkeypatch.setattr(
        QuestionRouter,
        "reusable",
        lambda self, db, tid, text: QuestionRecord(
            db=db, id="e-1", blocks=tid, question="Q?", answer="A"
        ),
    )
    monkeypatch.setattr(QuestionRouter, "answer", lambda self, q, text, by, **kw: q)
    _ask("opus")
    asks.saved.clear()  # crash before the reuse question state was saved
    _ask("opus")
    assert len(asks.store.created) == 1
    assert list(asks.saved) == ["t1"]
    assert "orch-key: question-reuse:db:b-1:e-1" in asks.store.rows[0]["description"]


@pytest.fixture
def keyed(store, monkeypatch):
    from beads_orch.adapters.beads import bd as beads

    monkeypatch.setattr("beads_orch.app.kinds.work.bd_create", beads.bd_create)
    monkeypatch.setattr("beads_orch.app.kinds.review.bd_create", beads.bd_create)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.bd_create", beads.bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.run.bd_create", beads.bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.human.bd_create", beads.bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.bd_create", beads.bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.release.bd_create", beads.bd_create)
    return store


def test_replayed_mirror_and_threat_requests_reuse_their_ticket(keyed, monkeypatch, tmp_path):
    from beads_orch.app import questions as app_questions
    from beads_orch.app.kinds import review
    from beads_orch.core.units import QuestionRecord
    from beads_orch.platform.config import C

    monkeypatch.setattr(C, "system", "sys", raising=False)
    monkeypatch.setattr(C, "roles", {}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"sys": {}, "a": {}}, raising=False)
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "qdir", tmp_path / "questions", raising=False)
    q = QuestionRecord(
        db="a", id="a-9", blocks="a-1", question="Which?", asked_for="system", mirror=None
    )
    blocked = {"id": "a-1", "priority": 2, "dependencies": []}
    router = app_questions.router()
    router.complete(q, blocked)
    for p in C.qdir.glob("*.json"):  # the state save was lost: the replay asks again
        p.unlink()
    router.complete(q, blocked)
    assert [r["description"].splitlines()[-1] for r in keyed.rows] == ["orch-key: mirror:a:a-9"]

    monkeypatch.setattr("beads_orch.app.kinds.work.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.review.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.answer.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.label_value", lambda i, p: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.label_value", lambda i, p: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.label_value", lambda i, p: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.label_value", lambda i, p: None)
    monkeypatch.setattr(review, "_threat_change", lambda *a: None)
    keyed.rows.clear()
    res = {"new_threats": ["spoofing of X", "tampering of Y", "spoofing of X"]}
    for _ in range(2):
        review._file_new_threats("a", "a-5", "a-1", {"priority": 2}, res)
    keys = [r["description"].splitlines()[-1] for r in keyed.rows]
    assert len(keys) == 2 and len(set(keys)) == 2  # one ticket per distinct threat text
    assert all(k.startswith("orch-key: threat:a:a-5:") for k in keys)


def test_replayed_change_and_proposal_requests_reuse_their_tickets(keyed, monkeypatch):
    from beads_orch.app.pipeline import propose

    ranking = {"batches": [{"name": "b-1", "candidates": []}], "where": {}}
    from types import SimpleNamespace

    from tests.unit.ranking_view import record

    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.ranking_repo",
        lambda s: SimpleNamespace(ranking=lambda: record(ranking)),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.ranking_repo",
        lambda s: SimpleNamespace(ranking=lambda: record(ranking)),
    )
    monkeypatch.setattr(
        propose,
        "_proposal_target",
        lambda ctx, b: ("openspec", "openspec/changes/b-1", "true", "b-1"),
    )
    monkeypatch.setattr("beads_orch.app.pipeline.propose.metadata_support", lambda db: False)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.write_gate_command", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.dep_add", lambda *a, **k: True)
    monkeypatch.setattr("beads_orch.app.pipeline.release.dep_add", lambda *a, **k: True)
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])

    def entry():
        return {
            "batch": "b-1",
            "run": "r1",
            "proposal": None,
            "ticket": None,
            "change_ticket": None,
            "steps": ["propose"],
            "index": 0,
        }

    def ctx(e):
        return EntryContext(
            db="sys",
            step="propose",
            arg="",
            index=0,
            entry=e,
            data={},
            cfg={"propose_role": "proposer"},
            s={},
            now=None,
        )

    assert propose._create_proposal(ctx(entry()), "b-1") is None
    assert propose._create_proposal(ctx(entry()), "b-1") is None  # state lost: replay
    keys = [r["description"].splitlines()[-1] for r in keyed.rows]
    assert keys == ["orch-key: change:r1:b-1", "orch-key: propose:r1:0:b-1"]


def _unkeyed_creations(source: str, fname: str) -> list[str]:
    """Direct `bd_create` calls (except `app/cli/work.py:cmd_plan`) and `create_child` without key=."""
    import ast

    found: list[str] = []

    def scan(node, fn):
        for child in ast.iter_child_nodes(node):
            cur = child.name if isinstance(child, ast.FunctionDef) else fn
            if isinstance(child, ast.Call):
                f = child.func
                name = f.id if isinstance(f, ast.Name) else getattr(f, "attr", None)
                # `orch plan` files the ticket a person asked for
                if name == "bd_create" and (fname, fn) != ("app/cli/work.py", "cmd_plan"):
                    found.append(f"{fname}:{child.lineno} bd_create in {fn}")
                if name == "create_child" and not any(k.arg == "key" for k in child.keywords):
                    found.append(f"{fname}:{child.lineno} create_child without key")
            scan(child, cur)

    scan(ast.parse(source), None)
    return found


def test_every_orch_created_ticket_goes_through_a_key():
    from pathlib import Path

    src = Path(__file__).resolve().parents[2] / "src" / "beads_orch"
    unkeyed: list[str] = []
    for path in sorted(src.rglob("*.py")):
        if path.relative_to(src).parts[:2] != ("adapters", "beads"):  # the Beads adapter itself
            name = path.relative_to(src).as_posix()
            unkeyed += _unkeyed_creations(path.read_text(encoding="utf-8"), name)
    assert unkeyed == []

    # a callback handed to ensure_ticket is no exception: its direct bd_create is rejected
    bad = (
        "def create(*a):\n    return bd_create(*a)\nensure_ticket(db, k, t, d, [], create=create)\n"
    )
    assert _unkeyed_creations(bad, "x.py") == ["x.py:2 bd_create in create"]


@pytest.mark.parametrize("raw", [None, [], "x"])
def test_req565_bd_gc_defaults_to_empty_dict(st, raw):
    doc = {"tickets": {}} if raw is None else {"bd_gc": raw}
    (st / "state.json").write_text(json.dumps(doc))
    assert load_state()["bd_gc"] == {}


def test_two_concurrent_saves_both_merge_steps_remain(st):
    """Two loads each put a merge step; both survive the saves (REQ-655)."""
    from beads_orch.core.merge import MergeKind, MergeStep
    from beads_orch.core.units import UnitKind, UnitRef
    from beads_orch.store.merges import steps

    s1, s2 = load_state(), load_state()
    made = [
        MergeStep(UnitRef(UnitKind.TICKET, "db", k), MergeKind.TICKET_INTO_BASE, "s", "t", "p", "z")
        for k in ("k1", "k2")
    ]
    steps(s1).put(made[0])
    steps(s2).put(made[1])
    save_state(s1)
    save_state(s2)
    assert set(steps(load_state()).all()) == set(made)


def test_pre_existing_threat_is_filed_below_one_epic_found_by_the_review(keyed, monkeypatch):
    from beads_orch.app.kinds import review
    from beads_orch.platform.config import C

    monkeypatch.setattr(C, "system", "sys", raising=False)
    monkeypatch.setattr(C, "roles", {}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"sys": {}, "a": {}}, raising=False)
    monkeypatch.setattr("beads_orch.app.kinds.work.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.review.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.answer.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.is_system_level", lambda db: False)
    links: list[tuple] = []
    monkeypatch.setattr("beads_orch.app.kinds.work.dep_add", lambda *a: links.append(a) or True)
    monkeypatch.setattr("beads_orch.app.kinds.review.dep_add", lambda *a: links.append(a) or True)
    monkeypatch.setattr("beads_orch.app.kinds.plan.dep_add", lambda *a: links.append(a) or True)
    res = {"new_threats": [{"threat": "spoofing of X", "pre_existing": True}]}
    for _ in range(2):  # a replay reuses the epic and the threat ticket
        review._file_new_threats("a", "a-5", "a-1", {"priority": 2}, res, {"specs": {}})
    assert [(t, p) for t, p in keyed.created] == [
        ("Threat mitigation from review a-5", None),
        ("Update threat model: spoofing of X", "t1"),
    ]
    assert links == [("a", "t1", "a-5", "discovered-from")] * 2
