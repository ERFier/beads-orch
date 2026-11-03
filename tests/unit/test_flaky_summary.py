"""REQ-530: flaky_note rewrites the notes of the flaky ticket as a bounded per-test summary."""

from __future__ import annotations

from datetime import date

import pytest

from beads_orch import beads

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
