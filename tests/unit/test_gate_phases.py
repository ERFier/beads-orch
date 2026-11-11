"""Gate phases are bounded data, stamped by orch rather than the gate."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.adapters import gatephases
from beads_orch.adapters.gatephases import Phases, Reader, parse_line
from beads_orch.platform import journal

START = datetime(2026, 11, 3, tzinfo=UTC)


def stamp(seconds):
    return START + timedelta(seconds=seconds), 100.0 + seconds


def lines(texts, seconds=0):
    return [(text, *stamp(seconds)) for text in texts]


def test_req534_hostile_line():
    phases = Phases()
    phases.apply(lines(["begin $(touch pwned)", "begin ok"]))
    result = phases.finish(stamp(1), 0)
    assert result is not None
    assert [phase["name"] for phase in result] == ["ok"]
    assert phases.dropped == 1


def test_req534_too_many_phases():
    phases = Phases()
    phases.apply(lines([f"begin p{i}" for i in range(80)]))
    result = phases.finish(stamp(1), 0)
    assert result is not None
    assert [phase["name"] for phase in result] == [f"p{i}" for i in range(50)]
    assert phases.dropped == 30


@pytest.mark.parametrize(
    "text",
    [
        "begin " + "x" * 81,
        "end x 256",
        "end x -1",
        "begin  x",
        "begin\tx",
        "begin x 0",
        "end x",
        "end x +1",
        "end x ١",
        "begin x\n",
    ],
)
def test_req534_bounds_line(text):
    assert parse_line(text) is None
    assert parse_line("begin " + "x" * 80) == ("begin", "x" * 80, None)
    assert parse_line("begin A-z_0.1:/path") == ("begin", "A-z_0.1:/path", None)
    assert parse_line("end x 0") == ("end", "x", 0)
    assert parse_line("end x 255") == ("end", "x", 255)


def test_req534_bounds_bytes(tmp_path):
    path = tmp_path / "phases"
    # A partial line at the byte limit must never be completed with excess bytes.
    first = b"begin x\n" * 100
    path.write_bytes(first)
    reader = Reader(path, clock=lambda: stamp(0))
    assert len(reader.read()) == 100
    rest = b"begin x\n" * ((64 * 1024 - len(first)) // 8 - 1)
    with path.open("ab") as file:
        file.write(rest + b"begin xy" + b"\nbegin beyond\n")
    returned = reader.read()
    assert [line[0] for line in returned] == ["begin x"] * (len(rest) // 8)
    assert reader.read() == []
    with path.open("ab") as file:
        file.write(b"begin later\n")
    assert reader.read() == []


@pytest.mark.parametrize("kind", ["fifo", "symlink", "missing"])
def test_req534_non_regular(tmp_path, kind):
    path = tmp_path / "phases"
    if kind == "fifo":
        os.mkfifo(path)
    elif kind == "symlink":
        target = tmp_path / "target"
        target.write_text("begin x\n")
        path.symlink_to(target)
    assert Reader(path).read() == []


def test_req535_explicit_end():
    phases = Phases()
    phases.apply(lines(["begin docs"]))
    phases.apply(lines(["end docs 0"], 2.34))
    assert phases.finish(stamp(10), 1) == [
        {
            "name": "docs",
            "start": journal.iso(START),
            "end": journal.iso(stamp(2.34)[0]),
            "duration_s": 2.3,
            "rc": 0,
        }
    ]


def test_req535_timed_out_gate():
    phases = Phases()
    phases.apply(lines(["begin pytest"]))
    assert phases.finish(stamp(20), None) == [
        {
            "name": "pytest",
            "start": journal.iso(START),
            "end": journal.iso(stamp(20)[0]),
            "duration_s": 20.0,
            "rc": None,
        }
    ]


def test_req535_begin_closes_open():
    phases = Phases()
    phases.apply(lines(["begin lint"]))
    phases.apply(lines(["begin unit"], 3))
    result = phases.finish(stamp(10), 0)
    assert result == [
        {
            "name": "lint",
            "start": journal.iso(START),
            "end": journal.iso(stamp(3)[0]),
            "duration_s": 3.0,
            "rc": None,
        },
        {
            "name": "unit",
            "start": journal.iso(stamp(3)[0]),
            "end": journal.iso(stamp(10)[0]),
            "duration_s": 7.0,
            "rc": 0,
        },
    ]


def test_req534_partial_line(tmp_path):
    path = tmp_path / "phases"
    path.write_bytes(b"begin do")
    calls = []

    def clock():
        calls.append(None)
        return stamp(3)

    reader = Reader(path, clock=clock)
    assert reader.read() == []
    with path.open("ab") as file:
        file.write(b"cs\nend docs 0\nbegin bad\xff\n")
    assert reader.read() == lines(["begin docs", "end docs 0", "begin bad�"], 3)
    assert len(calls) == 1
    with path.open("ab") as file:
        file.write(b"begin final\nend final 1\n")
    assert reader.read(stamp(5)) == lines(["begin final", "end final 1"], 5)
    assert len(calls) == 1
    assert reader.read() == []


def test_req534_end_without_open_name():
    phases = Phases()
    phases.apply(lines(["end x 0"]))
    assert phases.finish(stamp(1), 0) is None
    phases.apply(lines(["begin docs", "end x 0"]))
    result = phases.finish(stamp(2), 1)
    assert result is not None
    assert result[0]["rc"] == 1
    assert result[0]["end"] == journal.iso(stamp(2)[0])
    assert phases.dropped == 2


def test_req534_logs_dropped_once(monkeypatch):
    logged = []
    monkeypatch.setattr(gatephases.util, "log", logged.append)
    phases = Phases()
    phases.log_dropped("ticket")
    assert logged == []
    phases.apply(lines(["bad", "end x 0"]))
    phases.log_dropped("ticket")
    phases.log_dropped("ticket")
    assert logged == ["ticket: gate phases: dropped 2 lines"]


def test_req534_read_growth(tmp_path):
    small = tmp_path / "small"
    large = tmp_path / "large"
    small.write_bytes(b"begin x\n" * (6 * 1024 // 8))
    large.write_bytes(b"begin x\n" * (64 * 1024 // 8))

    def cpu(path):
        start = time.process_time()
        for _ in range(50):
            reader = Reader(path, clock=lambda: stamp(0))
            reader.read()
        return time.process_time() - start

    # Warm both paths, then compare CPU work rather than elapsed scheduling time.
    cpu(small)
    cpu(large)
    assert cpu(large) <= 20 * cpu(small)


def test_req534_read_total_never_exceeds_limit(tmp_path, monkeypatch):
    path = tmp_path / "phases"
    sizes = []
    real = os.read

    def spy(fd, n):
        sizes.append(n)
        return real(fd, n)

    monkeypatch.setattr(gatephases.os, "read", spy)
    reader = Reader(path, clock=lambda: stamp(0))
    path.write_bytes(b"begin x\n" * 4)
    reader.read()
    with path.open("ab") as file:
        file.write(b"begin y\n" * 100000)
    reader.read()
    reader.read()
    assert sizes[0] == gatephases.MAX_BYTES
    assert sizes[1] == gatephases.MAX_BYTES - 32
    assert len(sizes) == 2  # at the limit, no further read happens


def test_req534_long_line_without_newline(tmp_path):
    path = tmp_path / "phases"
    path.write_bytes(b"begin " + b"x" * (1024 * 1024))
    reader = Reader(path, clock=lambda: stamp(0))
    assert reader.read() == []
    assert len(reader._partial) <= gatephases.MAX_BYTES


@pytest.mark.parametrize(
    "raw",
    [b"begin a\x00b\n", b"begin a\r\n", b"begin a\xff\n", b"begin \xc3\xa9\n", b"end a\x000\n"],
)
def test_req534_control_and_invalid_bytes(tmp_path, raw):
    path = tmp_path / "phases"
    path.write_bytes(raw)
    phases = Phases()
    phases.apply(Reader(path, clock=lambda: stamp(0)).read())
    assert phases.finish(stamp(1), 0) is None
    assert phases.dropped == 1


@pytest.mark.parametrize("name", ["..", "../x", "-rf", "TEST:x", "a/../b"])
def test_req534_odd_but_valid_names(name):
    assert parse_line(f"begin {name}") == ("begin", name, None)


@pytest.mark.parametrize(
    "name", ["a;b", "a b", "$(x)", "`x`", "a|b", "a&b", "a>b", "a'b", 'a"b', "a*"]
)
def test_req534_metacharacter_names_dropped(name):
    assert parse_line(f"begin {name}") is None
