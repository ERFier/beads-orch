"""REQ-530: flaky_note rewrites the notes of the flaky ticket as a bounded per-test summary."""

from __future__ import annotations

from datetime import date

import pytest

from beads_orch.adapters.beads import bd as beads

TODAY = date.today().isoformat()


@pytest.fixture
def store(monkeypatch):
    """Stub bd: one flaky ticket whose notes `update --notes` replaces; records every call."""
    st = {"notes": "", "calls": []}
    monkeypatch.setattr(beads, "ensure_ticket", lambda *a, **k: "x-flaky")
    monkeypatch.setattr(beads, "issue", lambda db, tid: {"id": tid, "notes": st["notes"]})

    def fake_bd(db, *args, **kw):
        st["calls"].append(args)
        assert args[0] == "update" and args[2] == "--notes"
        st["notes"] = args[3]

    monkeypatch.setattr(beads, "bd", fake_bd)
    return st


def _lines(notes):
    return [x for x in notes.splitlines() if x.startswith("- ")]


def test_req530_legacy_notes(store):
    raw = []
    for n in range(95):
        names = "tests/a.py::t\n" if n < 40 else ""
        raw.append(f"{names}2026-10-{1 + n % 28:02d} x-{n} pytest -q\n```\nold tail {n}\n```")
    store["notes"] = "\n".join(raw)
    beads.flaky_note("db", "x-new", "pytest -q", "NEW TAIL", tests=["tests/a.py::t"])
    notes = store["notes"]
    (line,) = [x for x in _lines(notes) if x.startswith("- tests/a.py::t:")]
    assert ": 41x, first 2026-10-01 x-0, last " + TODAY + " x-new" in line
    assert "- pytest -q: 55x" in notes
    assert "old tail" not in notes and "x-39 pytest" not in notes
    assert notes.endswith(f"Newest output ({TODAY} x-new):\n```\nNEW TAIL\n```")


def test_req530_bounded_size(store):
    tests = [f"tests/t.py::t{n:03d}" for n in range(500)]
    beads.flaky_note("db", "x-1", "pytest", "z" * 5000, tests=tests)
    notes = store["notes"]
    assert len(_lines(notes)) == 50
    assert "… and 450 more tests" in notes
    assert notes.splitlines()[0] == beads.FLAKY_HEADER
    body = notes.split("```\n", 1)[1].rsplit("\n```", 1)[0]
    assert len(body.encode()) <= 2000


def test_req530_notes_as_one_argument(store):
    beads.flaky_note("db", "x-1", "pytest", "--notes $(touch pwned)\n```", tests=["a", "b"])
    (call,) = store["calls"]
    assert call[:3] == ("update", "x-flaky", "--notes") and len(call) == 4
    assert "--append-notes" not in call
    assert call[3] == store["notes"] and "- a: 1x" in call[3] and "- b: 1x" in call[3]
    assert "\n````\n--notes $(touch pwned)\n```\n````" in call[3]  # longer fence


def test_req530_summary_lines_are_parsed_back(store):
    beads.flaky_note("db", "x-1", "pytest", "one", tests=["a"])
    beads.flaky_note("db", "x-2", "pytest", "two", tests=["a", "b"])
    lines = _lines(store["notes"])
    assert f"- a: 2x, first {TODAY} x-1, last {TODAY} x-2" in lines
    assert f"- b: 1x, first {TODAY} x-2, last {TODAY} x-2" in lines
    assert "one" not in store["notes"] and "\ntwo\n" in store["notes"]


def test_req530_no_tests_count_under_the_cut_command_and_junk_is_dropped(store):
    store["notes"] = (
        "free text\n- not a summary line\n\n2026-01-01 x-0 " + "c" * 200 + "\n```\nt\n```"
    )
    beads.flaky_note("db", "x-1", "c" * 200, "t")
    assert "free text" not in store["notes"] and "not a summary" not in store["notes"]
    assert _lines(store["notes"]) == [f"- {'c' * 120}: 2x, first 2026-01-01 x-0, last {TODAY} x-1"]


def test_req530_tail_cut_at_a_character_boundary(store):
    beads.flaky_note("db", "x-1", "pytest", "é" * 1500)
    body = store["notes"].split("```\n", 1)[1].rsplit("\n```", 1)[0]
    assert body == "é" * 1000


HOSTILE = [
    "tests/a.py::t[; rm -rf / && echo $HOME | cat > /tmp/x]",
    "tests/a.py::t[$(touch /tmp/pwned)]",
    "tests/a.py::t[`touch /tmp/pwned`]",
    "--notes",
    "--append-notes=evil",
    "x" * 10_000,
]


def test_req530_hostile_test_ids_stay_one_notes_argument(store):
    beads.flaky_note("db", "x-1", "pytest", "tail $(id) `id` ; --notes", tests=HOSTILE)
    (call,) = store["calls"]
    assert call[:3] == ("update", "x-flaky", "--notes") and len(call) == 4
    assert call[3] == store["notes"]
    assert not any("$(" in a or "rm -rf" in a or "evil" in a for a in call[:3])
    assert len(_lines(store["notes"])) == len(HOSTILE)
    # every id line is bounded; the 10 000 character id is cut, not written in full
    assert all(len(x) < 400 for x in _lines(store["notes"]))
    assert "x" * (beads.FLAKY_NAME_MAX + 1) not in store["notes"]


def test_req530_newline_in_a_test_id_cannot_forge_a_summary_line(store):
    forged = "t\n- fake: 99x, first 2026-01-01 a, last 2026-01-01 b\nmore"
    beads.flaky_note("db", "x-1", "pytest", "tail", tests=[forged])
    beads.flaky_note("db", "x-2", "pytest", "tail", tests=["q"])  # second pass re-parses the notes
    lines = _lines(store["notes"])
    assert len(lines) == 2 and not any(x.startswith("- fake:") for x in lines)
    assert any(x.endswith(f": 1x, first {TODAY} x-1, last {TODAY} x-1") for x in lines)
    assert not any(x.endswith(", last 2026-01-01 b") or "99x, first" in x[-60:] for x in lines)
    assert len(store["calls"]) == 2 and all(len(c) == 4 for c in store["calls"])


def test_req530_four_backtick_fence_in_tail_is_enclosed(store):
    tail = "start\n````\n```\nescaped? $(x)\n````\nend"
    beads.flaky_note("db", "x-1", "pytest", tail, tests=["a"])
    notes = store["notes"]
    head, _, rest = notes.partition("Newest output (")
    block = rest.split("\n", 1)[1]
    assert block == f"`````\n{tail}\n`````"  # fence longer than the longest run inside
    # the fence line cannot be closed by anything inside: no inner line equals it
    assert all(x.strip() != "`````" for x in tail.splitlines())


@pytest.mark.parametrize(
    "line",
    [
        "- a: manyx, first 2026-01-01 x-0, last 2026-01-02 x-1",
        "- a: -3x, first 2026-01-01 x-0, last 2026-01-02 x-1",
        "- a: 1.5x, first 2026-01-01 x-0, last 2026-01-02 x-1",
        "- a: 3x, first 2026-13-45x x-0, last 2026-01-02 x-1",
        "- a: 3x, first yesterday x-0, last 2026-01-02 x-1",
        "- a: 3x, first 2026-01-01 x-0, last 2026/01/02 x-1",
        "- a: 3x, first 2026-01-01, last 2026-01-02 x-1",
    ],
)
def test_req530_malformed_summary_lines_are_dropped(store, line):
    store["notes"] = f"{beads.FLAKY_HEADER}\n{line}"
    beads.flaky_note("db", "x-9", "pytest", "t", tests=["b"])
    assert _lines(store["notes"]) == [f"- b: 1x, first {TODAY} x-9, last {TODAY} x-9"]


def test_req530_non_ascii_tail_over_2000_bytes_is_cut_on_a_boundary(store):
    for ch in ("é", "日", "😀"):
        beads.flaky_note("db", "x-1", "pytest", ch * 2500, tests=["a"])
        body = store["notes"].split("```\n", 1)[1].rsplit("\n```", 1)[0]
        raw = body.encode("utf-8")
        assert len(raw) <= beads.FLAKY_TAIL_BYTES
        assert raw.decode("utf-8") == body and set(body) == {ch}
        assert len(raw) > beads.FLAKY_TAIL_BYTES - 4  # the newest bytes are kept, not dropped


def test_req530_sequential_flakes_add_up_and_output_is_deterministic(store):
    for n in range(1, 5):
        beads.flaky_note(
            "db", f"x-{n}", "pytest", f"tail {n}", tests=["a", "b"] if n % 2 else ["a"]
        )
    assert f"- a: 4x, first {TODAY} x-1, last {TODAY} x-4" in _lines(store["notes"])
    assert f"- b: 2x, first {TODAY} x-1, last {TODAY} x-3" in _lines(store["notes"])
    first = store["notes"]
    # same inputs from the same stored notes give the same bytes
    seed = {"notes": first}
    outs = []
    for _ in range(2):
        store["notes"] = seed["notes"]
        beads.flaky_note("db", "x-5", "pytest", "t5", tests=["b", "a", "b"])
        outs.append(store["notes"])
    assert outs[0] == outs[1]
    assert "- a: 5x" in outs[0] and "- b: 3x" in outs[0]  # duplicate id in one call counts once
