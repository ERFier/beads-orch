from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from beads_orch import journal, progress


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    logs = []
    monkeypatch.setattr(progress, "_phases", {})
    monkeypatch.setattr(progress, "_path", None)
    monkeypatch.setattr(progress, "_last_text", None)
    monkeypatch.setattr(progress, "_estimates", None)
    monkeypatch.setattr(progress, "_warned", set())
    monkeypatch.setattr(progress, "log", logs.append)
    monkeypatch.setattr(progress.time, "monotonic", lambda: 0.0)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 10, 28, 12, 0, tzinfo=timezone(timedelta(hours=2)))

    monkeypatch.setattr(progress, "datetime", Clock)
    yield logs
    progress.uninstall()


@pytest.mark.parametrize("expect,announce", [(None, True), (720, True), (720, False)])
def test_req294_phase_announces(isolated, expect, announce):
    with pytest.raises(ValueError), progress.phase("s", "w", expect=expect, announce=announce):
        assert len(progress._phases) == 1
        raise ValueError("body failed")
    suffix = f" (usually {journal.duration_text(expect)})" if expect is not None else ""
    assert isolated == ([f"s: w started{suffix}"] if announce else [])
    assert progress._phases == {}


def test_req295_heartbeat(isolated):
    with progress.phase("pipeline app", "release", announce=False):
        with progress.phase("release-0.19.0", "release gate", expect=720, announce=False):
            entry = next(iter(progress._phases.values()))[-1]
            progress.beat(299)
            assert isolated == []
            for now in (300, 599, 600):
                progress.beat(now)
                count = 1 if now < 600 else 2
                assert len(isolated) == count
                elapsed = 300 if now < 600 else 600
                assert isolated[-1] == (
                    "release-0.19.0: release gate still running after "
                    f"{journal.duration_text(elapsed)} (since {entry.since:%H:%M:%S}, "
                    f"usually {journal.duration_text(720)})"
                )
    isolated.clear()
    with progress.phase("s", "w", announce=False):
        progress.beat(300)
        assert isolated[0].endswith("no estimate)")
    isolated.clear()
    with progress.phase("short", "gate", announce=False):
        progress.beat(299)
    progress.beat(300)
    assert isolated == []


def test_req295_heartbeat_failure(isolated, monkeypatch):
    def broken(text):
        assert not progress._lock.locked()
        if text.startswith("progress:"):
            isolated.append(text)
        else:
            raise RuntimeError("logger failed")

    monkeypatch.setattr(progress, "log", broken)
    with progress.phase("s", "w", announce=False):
        progress.beat(300)
        progress.beat(600)
    assert isolated == ["progress: heartbeat failed: RuntimeError"]


def gate(duration, **fields):
    return (
        dict(type="gate", repo="app", stage="release", outcome="passed", duration_s=duration)
        | fields
    )


@pytest.mark.parametrize(
    "lines,result",
    [
        ([gate(n) for n in (600, 700, 720, 760, 2000)], 720),
        ([gate(600), gate(700)], None),
        ([gate(720, repo="other")] * 3, None),
        ([gate(720)] * 3 + [gate(2000, outcome="failed"), gate(None)], 720),
        ([gate(720)] * 3 + [gate(2000, stage="merge"), gate(2000, type="pipeline")], 720),
        ([gate(1)] * 5 + [gate(n) for n in range(10, 20)], 14.5),
        ([gate(720)] * 3 + [gate(n) for n in (True, float("nan"), float("inf"), 0, -1, "9")], 720),
        (
            [gate(10, type="agent", kind="impl", tool="codex")] * 3
            + [gate(90, type="agent", kind="impl", tool="claude")],
            10,
        ),
        (
            [dict(type="pipeline", repo="app", step="release", outcome="done", duration_s=10)] * 3
            + [dict(type="pipeline", repo="app", step="rank", outcome="done", duration_s=90)],
            10,
        ),
    ],
)
def test_req296_expected(lines, result):
    kind = lines[0]["type"]
    match = {
        "gate": {"stage": "release", "outcome": "passed"},
        "agent": {"kind": "impl", "tool": "codex"},
        "pipeline": {"step": "release", "outcome": "done"},
    }[kind]
    assert progress.expected(iter(lines), type=kind, repo="app", match=match) == result


def test_req296_estimate(isolated, monkeypatch, tmp_path):
    path = tmp_path / "runs.jsonl"
    path.write_text("\n".join(json.dumps({"v": 1, **gate(n)}) for n in (600, 700, 720)))
    monkeypatch.setattr(journal, "path", lambda: path)
    monkeypatch.setattr(journal, "enabled", lambda: True)
    match = {"stage": "release", "outcome": "passed"}
    assert progress.estimate("gate", "app", match) == 700
    cache = progress._estimates
    assert progress.estimate("gate", "app", match) == 700
    assert progress._estimates is cache
    path = tmp_path / "other.jsonl"
    path.write_text("\n".join(json.dumps({"v": 1, **gate(900)}) for _ in range(3)))
    assert progress.estimate("gate", "app", match) == 900
    assert progress._estimates is not cache
    monkeypatch.setattr(journal, "enabled", lambda: False)
    assert progress.estimate("gate", "app", match) is None
    monkeypatch.setattr(journal, "enabled", lambda: True)
    path.unlink()
    assert progress.estimate("gate", "app", match) is None


def test_activity_file(isolated, tmp_path):
    path = tmp_path / "activity.json"
    progress.install(path)
    assert json.loads(path.read_text()) == dict(v=1, pid=os.getpid(), phases=[])
    with progress.phase("s", "w", expect=720):
        entry = next(iter(progress._phases.values()))[0]
        rows = [dict(subject="s", what="w", depth=0, since=entry.since.isoformat(), expect_s=720)]
        assert entry.since.utcoffset() is not None
        assert progress.read_activity(path, alive=lambda pid: pid == os.getpid()) == rows
        with progress.phase("inner", "gate", announce=False):
            nested = progress.read_activity(path, alive=lambda pid: True)
            assert nested[0] == rows[0]
            assert nested[1]["depth"] == 1 and nested[1]["subject"] == "inner"
        text, mtime = path.read_text(), path.stat().st_mtime_ns
        progress.beat(300)
        assert path.read_text() == text
        assert path.stat().st_mtime_ns == mtime
    assert json.loads(path.read_text())["phases"] == []
    progress.uninstall()
    assert not path.exists()


@pytest.mark.parametrize(
    "text,live",
    [(None, True), ("{", True), ('{"v": 2}', True), ('{"v": 1, "pid": 42, "phases": [{}]}', False)],
)
def test_activity_file_invalid(isolated, tmp_path, text, live):
    path = tmp_path / "activity.json"
    if text is not None:
        path.write_text(text)
    assert progress.read_activity(path, alive=lambda pid: live) == []


def test_activity_file_write_failure(isolated, tmp_path, monkeypatch):
    def broken(*args):
        assert not progress._lock.locked()
        raise OSError("replace failed")

    monkeypatch.setattr(progress.os, "replace", broken)
    progress.install(tmp_path / "activity.json")
    with progress.phase("s", "w", announce=False):
        assert progress._phases
    assert progress._phases == {}
    assert isolated == ["progress: activity file not written: OSError"]
    assert list(tmp_path.iterdir()) == []


def test_activity_file_estimate_failure(isolated, monkeypatch):
    def broken():
        raise RuntimeError("journal unavailable")

    monkeypatch.setattr(journal, "enabled", broken)
    with progress.phase("s", "w", expect=progress.estimate("gate", "app", {})):
        assert next(iter(progress._phases.values()))[0].expect is None
    assert progress._phases == {}
