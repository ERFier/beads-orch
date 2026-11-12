"""Pure id parsing and locked reservation arithmetic (ADR-0051)."""

from __future__ import annotations

import argparse
import json
import random
import subprocess
from contextlib import contextmanager

import pytest

from beads_orch.app import gitops
from beads_orch.app.cli import questions
from beads_orch.app.gitops import adr_file_number, parse_id_lines
from beads_orch.platform import statelock
from beads_orch.platform.config import C
from beads_orch.store import state
from beads_orch.store.state import IdNumber, counted_top, load_state, reserve_ids, save_state


def test_parse_id_lines_per_ref_numbers():
    assert parse_id_lines(
        "refs/heads/develop:docs/a:REQ-12\n"
        "refs/heads/develop:docs/a:REQ-40\n"
        "refs/heads/develop:docs/a:REQ-9\n"
        "refs/heads/feature/x:docs/a:REQ-0050\n",
        "REQ-",
    ) == {
        "refs/heads/develop": {IdNumber(12, 2), IdNumber(40, 2), IdNumber(9, 1)},
        "refs/heads/feature/x": {IdNumber(50, 4)},
    }


def test_req290_inflated_number_on_a_branch():
    assert parse_id_lines(
        "refs/heads/x:docs/a:REQ-1234567\n"
        "refs/heads/x:docs/a:REQ-12a\n"
        "refs/heads/x:docs/a:REQ-40\n",
        "REQ-",
    ) == {"refs/heads/x": {IdNumber(40, 2)}}


def test_parse_id_lines_control_bytes_yield_only_number():
    assert parse_id_lines("refs/heads/x:docs/\x1b[31m\x07:REQ-40\n", "REQ-") == {
        "refs/heads/x": {IdNumber(40, 2)}
    }


@pytest.mark.parametrize("text", ["XREQ-5", "REQ-5abc", "REQ-5_", "_REQ-5"])
def test_parse_id_lines_preserves_word_boundaries(text):
    assert parse_id_lines(f"refs/heads/x:docs/a:{text}\n", "REQ-") == {}


@pytest.mark.parametrize("text,number", [("\x1b[2KREQ-7", 7), ("a\x1b[31mREQ-5", 5)])
def test_parse_id_lines_counts_ids_after_csi(text, number):
    assert parse_id_lines(f"refs/heads/x:docs/a:{text}\n", "REQ-") == {
        "refs/heads/x": {IdNumber(number, 1)}
    }


@pytest.mark.parametrize(
    "path,expected",
    [("docs/adr/0007-x.md", IdNumber(7, 4)), ("1234567-x.md", None)],
)
def test_adr_file_number(path, expected):
    assert adr_file_number(path) == expected


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return C.state_file


def write(st, data):
    st.write_text(json.dumps(data), encoding="utf-8")


def disk(st):
    return json.loads(st.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "found,reserved,expected",
    [
        ([IdNumber(40, 2)], "db:REQ-30", ["REQ-41", "REQ-42"]),
        ([IdNumber(40, 2)], "db:REQ-50", ["REQ-51", "REQ-52"]),
    ],
)
def test_req288_next_number_above_scan_and_reservations(st, found, reserved, expected):
    write(st, {"ids": {reserved: {"ticket": "old", "at": "then"}}})
    assert reserve_ids("db", "REQ-", 2, "ticket", found, (), "now") == expected
    for id_ in expected:
        assert disk(st)["ids"][f"db:{id_}"] == {"ticket": "ticket", "at": "now"}


@pytest.mark.parametrize(
    "numbers,expected",
    [
        ([], None),
        ([12, 40, 42, 50, 52], 52),
        ([*range(1, 293), 999, 999999], 292),
        ([40, 140], 140),
        ([40, 141], 40),
        ([150], None),
        ([100, 200], 200),
    ],
)
def test_req288_counted_top(numbers, expected):
    top = counted_top(IdNumber(n, 1) for n in numbers)
    assert (top.value if top else None) == expected


def test_req288_counted_top_keeps_the_width_of_the_first():
    assert counted_top([IdNumber(50, 4), IdNumber(50, 2)]) == IdNumber(50, 4)


def test_req288_reservations_join_the_count(st):
    write(st, {"ids": {f"db:REQ-{n}": {} for n in range(41, 61)}})
    found = [IdNumber(40, 2), IdNumber(141, 3)]
    assert reserve_ids("db", "REQ-", 1, "human", found, (), "now") == ["REQ-142"]


def test_req288_far_reservation_is_ignored_and_kept(st):
    write(st, {"ids": {"db:REQ-500": {}}})
    found = [IdNumber(n, 2) for n in range(1, 41)]
    assert reserve_ids("db", "REQ-", 1, "human", found, (), "now") == ["REQ-41"]
    assert "db:REQ-500" in disk(st)["ids"]


def test_req289_example_id_on_the_base_keeps_reservations(st):
    write(st, {"ids": {"db:REQ-293": {}}})
    base = [IdNumber(n, 3) for n in (*range(1, 293), 999999)]
    assert reserve_ids("db", "REQ-", 1, "human", base, base, "now") == ["REQ-294"]
    assert "db:REQ-293" in disk(st)["ids"]


@pytest.mark.parametrize(
    "prefix,found,reservations,expected",
    [
        ("REQ-", [IdNumber(50, 4)], {}, "REQ-0051"),
        ("REQ-", [], {"db:REQ-0050": {}}, "REQ-0051"),
        ("REQ-", [IdNumber(n, 3) for n in range(1, 288)], {}, "REQ-288"),
        ("REQ-", [], {}, "REQ-1"),
        ("ADR-", [], {}, "ADR-0001"),
    ],
)
def test_req288_padding(st, prefix, found, reservations, expected):
    write(st, {"ids": reservations})
    assert reserve_ids("db", prefix, 1, "human", found, (), "now") == [expected]


def test_req289_pruning_only_matching_repo_and_prefix(st):
    kept = {"other:REQ-2": {}, "db:R-2": {}, "db:REQ-9": {}}
    write(st, {"ids": {"db:REQ-2": {}, "db:REQ-5": {}, **kept}})
    assert reserve_ids("db", "REQ-", 1, "human", [IdNumber(5, 1)], [IdNumber(5, 1)], "now") == [
        "REQ-10"
    ]
    assert disk(st)["ids"] == {**kept, "db:REQ-10": {"ticket": "human", "at": "now"}}


def test_req289_malformed_keys_ignored_and_kept(st):
    kept = {"x": {}, "db:REQ-1234567": {}, "other:REQ-9": {}}
    write(st, {"ids": kept})
    assert reserve_ids("db", "REQ-", 1, "human", (), [IdNumber(10, 2)], "now") == ["REQ-1"]
    assert disk(st)["ids"] == {**kept, "db:REQ-1": {"ticket": "human", "at": "now"}}


def test_req289_non_object_reservation_still_counts(st):
    write(st, {"ids": {"db:REQ-0050": "damaged"}})
    assert reserve_ids("db", "REQ-", 1, "human", (), (), "now") == ["REQ-0051"]
    assert disk(st)["ids"]["db:REQ-0050"] == "damaged"


def test_non_dict_ids_section_reads_as_empty(st):
    write(st, {"ids": "damaged"})
    assert reserve_ids("db", "REQ-", 1, "human", (), (), "now") == ["REQ-1"]


@pytest.mark.parametrize("found,count", [(999999, 1), (999990, 20)])
def test_req290_overflow_leaves_state_identical(st, found, count):
    write(st, {"ids": {"db:REQ-2": {}}, "tickets": {"x": {}}})
    before = st.read_bytes()
    numbers = [IdNumber(n, 6) for n in (*range(100, found, 100), found)]
    with pytest.raises(RuntimeError, match="ids: no REQ- ids of 6 digits left in db"):
        reserve_ids("db", "REQ-", count, "human", numbers, [IdNumber(2, 1)], "now")
    assert st.read_bytes() == before


def test_reservation_changes_only_ids_under_one_lock(st, monkeypatch):
    original = {name: {"untouched": [1, None]} for name in state._DICT_SECTIONS if name != "ids"}
    original.update({"unknown": [1, 2], "running": "marker", "notified": ["x"]})
    write(st, original)
    real_lock = statelock.state_lock
    holds = []

    @contextmanager
    def lock():
        assert not holds
        with real_lock():
            holds.append(True)
            yield

    def forbidden(*args):
        pytest.fail("save_state must not run during reservation")

    monkeypatch.setattr("beads_orch.platform.statelock.state_lock", lock)
    monkeypatch.setattr(state, "save_state", forbidden)
    reserve_ids("db", "REQ-", 1, "human", (), (), "now")
    result = disk(st)
    result.pop("ids")
    assert result == original
    assert holds == [True]


def test_req289_dispatcher_save_keeps_reservations(st):
    s = load_state()
    reserve_ids("db", "REQ-", 1, "human", (), (), "now")
    s["tickets"]["db:x"] = {}
    save_state(s)
    assert disk(st)["ids"] == {"db:REQ-1": {"ticket": "human", "at": "now"}}
    assert disk(st)["tickets"]["db:x"] == {}


@pytest.mark.parametrize("seeded", [False, True])
@pytest.mark.parametrize(
    "prefix,count,named",
    [
        *[
            (p, "1", p)
            for p in ("req-", "REQ-;x", "ABCDEFGHI", "", "-e", "--x", "R.*", "REQ-$(id)")
            + ("REQ-`id`", "REQ- x")
        ],
        ("--open-files-in-pager=touch x", "1", "open-files-in-page"),
        *[("REQ-", c, "--count") for c in ("0", "21", "x", "-1", "1" * 5000)],
    ],
)
def test_req290_invalid_input_exits_2_before_scan(
    st, monkeypatch, capsys, prefix, count, named, seeded
):
    calls = []

    def forbidden(*args):
        pytest.fail("id_scan must not run")

    monkeypatch.setattr(gitops, "id_scan", forbidden)
    monkeypatch.setattr("beads_orch.app.gitops.git", lambda *a, **k: calls.append(a))
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", lambda *a, **k: calls.append(a))
    monkeypatch.setattr("beads_orch.app.gitops.git", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: calls.append(a))
    if seeded:
        write(st, {"ids": {"db:REQ-2": {}}, "notified": ["n"]})
    before = st.read_bytes() if seeded else None
    args = argparse.Namespace(prefix=prefix, count=count, repo="db", owner=None)
    with pytest.raises(SystemExit) as exit_:
        questions.cmd_ids(args)
    assert exit_.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith("orch ids: ")
    assert named in err
    assert calls == []
    if seeded:
        assert st.read_bytes() == before
    else:
        assert not st.exists()


@pytest.mark.parametrize("ids", [[], "x", None, 5])
def test_req289_non_object_ids_section_survives_load_and_save(st, ids):
    write(st, {"ids": ids})
    s = load_state()
    s["tickets"]["db:x"] = {}
    save_state(s)
    assert disk(st)["ids"] == {}
    assert reserve_ids("db", "REQ-", 1, "human", (), (), "now") == ["REQ-1"]


@pytest.mark.parametrize("value", [None, 5, "x", [], {"ticket": 3}])
def test_req289_odd_reservation_values_never_lower_a_number(st, value):
    write(st, {"ids": {"db:REQ-x": value, "db:REQ-7": value, "db:REQ-3": {}}})
    assert reserve_ids("db", "REQ-", 1, "human", (), (), "now") == ["REQ-8"]
    ids = disk(st)["ids"]
    assert ids["db:REQ-x"] == value
    assert ids["db:REQ-7"] == value


def test_req290_scan_runs_outside_the_state_lock(st, monkeypatch):
    seen = []

    def scan(db, prefix):
        seen.append((C.data / "state.lock").exists())
        return {}

    monkeypatch.setattr(gitops, "id_scan", scan)
    monkeypatch.setattr(C, "repos", {"db": {"base_branch": "develop"}}, raising=False)
    questions.cmd_ids(argparse.Namespace(prefix="REQ-", count="1", repo="db", owner=None))
    assert seen == [False]


def test_req290_git_stderr_control_characters_become_one_clean_line(st, monkeypatch, capsys):
    class Failed:
        returncode = 128
        stdout = ""
        stderr = "fatal: a\x1b[2Jb\x07\nsecond"

    monkeypatch.setattr(
        C, "repos", {"db": {"adr_dir": "docs/adr", "base_branch": "develop"}}, raising=False
    )
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: st.parent)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: st.parent)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: st.parent)
    monkeypatch.setattr("beads_orch.app.gitops.git", lambda *a, **k: Failed())
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", lambda *a, **k: Failed())
    monkeypatch.setattr("beads_orch.app.gitops.git", lambda *a, **k: Failed())
    with pytest.raises(SystemExit) as exit_:
        questions.cmd_ids(argparse.Namespace(prefix="REQ-", count="1", repo="db", owner=None))
    assert exit_.value.code == 1
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1
    assert "second" not in err
    assert all(ch.isprintable() or ch == "\n" for ch in err)
    assert not st.exists()


def test_req288_counted_top_chain_of_exact_steps_counts_through():
    top = counted_top(IdNumber(n, 4) for n in range(100, 1001, 100))
    assert top == IdNumber(1000, 4)


def test_req288_counted_top_step_of_101_stops_the_chain():
    top = counted_top(IdNumber(n, 3) for n in (100, 200, 301, 400))
    assert top == IdNumber(200, 3)


def test_req288_counted_top_ignores_input_order():
    numbers = [IdNumber(n, 2) for n in (30, 10, 20, 500, 40)]
    shuffled = numbers[::-1]
    assert counted_top(numbers) == counted_top(shuffled) == IdNumber(40, 2)


def test_req289_forged_far_reservation_never_raises_or_refuses(st):
    write(st, {"ids": {"db:REQ-999999": {"ticket": "forged", "at": "then"}}})
    found = [IdNumber(n, 2) for n in range(1, 41)]
    assert reserve_ids("db", "REQ-", 20, "human", found, (), "now") == [
        f"REQ-{n}" for n in range(41, 61)
    ]
    assert disk(st)["ids"]["db:REQ-999999"] == {"ticket": "forged", "at": "then"}


def test_req288_printed_ids_never_collide_with_found_numbers(st):
    rng = random.Random(176)  # noqa: S311 - seeded test data
    for _ in range(60):
        write(st, {})
        values = {rng.randint(1, 60) for _ in range(rng.randint(1, 25))}
        values |= {rng.randint(150, 999999) for _ in range(rng.randint(0, 5))}
        found = [IdNumber(v, 3) for v in values]
        seen: set[str] = set()
        for _ in range(2):
            printed = reserve_ids("db", "REQ-", rng.randint(1, 20), "t", found, (), "now")
            assert not seen & set(printed)
            seen |= set(printed)
            assert not {int(i[4:]) for i in printed} & values


@pytest.mark.parametrize("reserved,expected", [(25, "REQ-31"), (5, "REQ-31"), (10, "REQ-31")])
def test_req289_pruning_never_reprints_a_dropped_reservation(st, reserved, expected):
    write(st, {"ids": {f"db:REQ-{reserved}": {}}})
    base = [IdNumber(n, 2) for n in (*range(1, 11), 500)]
    found = [IdNumber(n, 2) for n in range(1, 31)]
    assert reserve_ids("db", "REQ-", 1, "t", found, base, "now") == [expected]
    kept = f"db:REQ-{reserved}" in disk(st)["ids"]
    assert kept is (reserved > 10)
