"""Unit tests for journal.py — append-only writer and tolerant reader (ADR-0022)."""

from __future__ import annotations

import contextlib
import json
import os

import pytest

from beads_orch import journal, state
from beads_orch.config import C


@pytest.fixture
def jd(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    return tmp_path


def test_append_ascii_roundtrip(jd):
    cmd = "a\nb c\x1bd é "
    assert journal.append({"type": "gate", "command": cmd}) is True
    raw = (jd / "runs.jsonl").read_bytes()
    assert raw.count(b"\n") == 1 and raw.endswith(b"\n")
    assert all(b < 0x80 for b in raw)
    got = journal.read()
    assert len(got) == 1 and got[0]["command"] == cmd and got[0]["v"] == 1


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_file_mode(jd):
    journal.append({"type": "gate"})
    assert (jd / "runs.jsonl").stat().st_mode & 0o777 == 0o600


def test_two_appends_in_order(jd):
    journal.append({"type": "agent", "n": 1})
    journal.append({"type": "gate", "n": 2})
    assert [e["n"] for e in journal.read()] == [1, 2]


def test_journal_off(jd):
    C.general["journal"] = False
    assert journal.append({"type": "gate"}) is False
    assert not (jd / "runs.jsonl").exists()


def test_helpers(jd):
    assert journal.path() == jd / "runs.jsonl"
    assert journal.enabled() is True
    assert journal.iso(journal.now()).endswith("+00:00")


def _boom(exc):
    def f(*a, **k):
        raise exc

    return f


@pytest.mark.parametrize("kind", ["oserror", "timeout", "nan"])
def test_failures_return_false(jd, monkeypatch, capsys, kind):
    entry = {"type": "gate"}
    if kind == "oserror":
        monkeypatch.setattr(os, "open", _boom(OSError("secret")))
        name = "OSError"
    elif kind == "timeout":
        monkeypatch.setattr(state, "state_lock", _boom(TimeoutError("x")))
        monkeypatch.setattr(journal, "state_lock", _boom(TimeoutError("x")))
        name = "TimeoutError"
    else:
        entry["x"] = float("nan")
        name = "ValueError"
    assert journal.append(entry) is False
    out = capsys.readouterr().out
    assert out.count(f"journal: write failed: {name}") == 1
    assert "secret" not in out


def test_short_write(jd, monkeypatch):
    real = os.write
    calls = []

    def w(fd, data):
        calls.append(1)
        return real(fd, bytes(data)[:3]) if len(calls) == 1 else real(fd, data)

    monkeypatch.setattr(os, "write", w)
    assert journal.append({"type": "gate", "k": "value"}) is True
    assert len(calls) > 1
    assert journal.read()[0]["k"] == "value"


def test_read_skips_bad_lines(jd):
    good_a = json.dumps({"v": 1, "type": "agent"})
    good_g = json.dumps({"v": 1, "type": "gate"})
    lines = [
        good_a.encode(),
        b'{"v":2,"type":"agent"}',
        b'{"v":true,"type":"agent"}',
        b'{"type":"agent"}',
        b"[1]",
        b"x" * (2**20 + 1),
        b"[" * 500000,
        b"9" * 5000,
        b"\xff\xfe",
        b'{"v":1,"type":"x"}',
        good_g.encode(),
        b'{"v":1,"type":"agent"',
    ]
    (jd / "runs.jsonl").write_bytes(b"\n".join(lines))
    got = journal.read()
    assert [e["type"] for e in got] == ["agent", "gate"]


def test_read_long_line_without_newline_at_eof(jd):
    (jd / "runs.jsonl").write_bytes(b"x" * (2**21))
    assert journal.read() == []


def test_read_missing(jd):
    assert journal.read() == []
    assert journal.read(jd / "nope.jsonl") == []


def test_read_oserror(jd):
    (jd / "d").mkdir()
    assert journal.read(jd / "d") == []


def test_state_lock_creates_and_removes(jd):
    lock = jd / "state.lock"
    with state.state_lock():
        assert lock.exists()
    assert not lock.exists()
    with contextlib.suppress(RuntimeError), state.state_lock():
        raise RuntimeError
    assert not lock.exists()
