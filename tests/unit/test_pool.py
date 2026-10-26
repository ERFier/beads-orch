"""Resource estimates and journal caching (REQ-266)."""

from __future__ import annotations

import json
import os

import pytest

from beads_orch import journal, pool


def _gate(**overrides):
    return {
        "type": "gate",
        "repo": "app",
        "stage": "merge",
        "peak_rss_mb": 1000,
        "cpu_s": 4,
        "duration_s": 2,
        **overrides,
    }


def _write(tmp_path, lines):
    path = tmp_path / "runs.jsonl"
    path.write_text(
        "".join(json.dumps({"v": 1, **line}) + "\n" for line in lines), encoding="utf-8"
    )
    return path


@pytest.mark.parametrize("agent", [False, True], ids=["gate", "agent"])
def test_req266_estimate_from_history(tmp_path, agent):
    key = {"type": "agent", "kind": "implement", "tool": "codex"} if agent else {}
    lines = [
        _gate(peak_rss_mb=1000, cpu_s=2, duration_s=2, **key),
        _gate(peak_rss_mb=1200, cpu_s=8, duration_s=4, **key),
        _gate(peak_rss_mb=1400, cpu_s=24, duration_s=8, **key),
    ]
    path = _write(tmp_path, lines)
    work, tool = ("implement", "codex") if agent else ("merge", "")
    assert pool.estimate(journal.read(path), work, "app", tool) == (1500, 2.5)


def test_req266_window_of_ten(tmp_path):
    lines = [_gate(peak_rss_mb=n * 100, cpu_s=n * 2) for n in range(1, 13)]
    path = _write(tmp_path, lines)
    assert pool.estimate(journal.read(path), "merge", "app", "") == (937.5, 9.375)


def test_req266_other_keys_ignored(tmp_path):
    valid = _gate(type="agent", kind="implement", tool="codex")
    bad = {**valid, "peak_rss_mb": 9000, "cpu_s": 100}
    invalid = [
        {**bad, "repo": "other"},
        {**bad, "tool": "claude"},
        {**bad, "kind": "review"},
        _gate(stage="attempt", peak_rss_mb=9000, cpu_s=100),
        _gate(stage="implement", peak_rss_mb=9000, cpu_s=100),
        {**bad, "type": "pipeline"},
        {k: v for k, v in valid.items() if k not in ("peak_rss_mb", "cpu_s")},
    ]
    for field in ("peak_rss_mb", "cpu_s", "duration_s"):
        invalid.extend({**bad, field: value} for value in (None, True, "1000"))
    invalid.append({**bad, "duration_s": 0})
    path = _write(tmp_path, [valid, _gate(), *invalid])
    lines = journal.read(path)
    assert pool.estimate(lines, "implement", "app", "codex") == (1250, 2.5)
    assert pool.estimate(lines, "merge", "app", "") == (1250, 2.5)
    assert pool.estimate(lines, "merge", "app", "codex") == (None, None)


def test_req266_no_history(tmp_path):
    path = _write(
        tmp_path, [{"type": "agent", "repo": "app", "kind": "implement", "tool": "codex"}]
    )
    assert pool.estimate(journal.read(path), "implement", "app", "codex") == (None, None)


@pytest.mark.parametrize("change", ["size", "mtime"])
def test_req266_cache_reads_once(tmp_path, monkeypatch, change):
    path = _write(tmp_path, [_gate()])
    read = journal.read
    reads = []

    def counted_read(path):
        reads.append(path)
        return read(path)

    monkeypatch.setattr(journal, "read", counted_read)
    cache = pool.Estimates(path)
    assert cache.estimate("merge", "app", "") == (1250, 2.5)
    assert cache.estimate("implement", "app", "codex") == (None, None)
    assert reads == [path]

    before = path.stat()
    if change == "size":
        _write(tmp_path, [_gate(), _gate(peak_rss_mb=1400)])
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        expected = (1500, 2.5)
    else:
        _write(tmp_path, [_gate(peak_rss_mb=1400)])
        assert path.stat().st_size == before.st_size
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
        expected = (1750, 2.5)
    assert cache.estimate("merge", "app", "") == expected
    assert cache.estimate("merge", "app", "") == expected
    assert reads == [path, path]
