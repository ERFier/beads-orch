"""Unit tests for beads.gc, the store sizes and the bd-gc journal line (REQ-565, REQ-566)."""

from __future__ import annotations

import os
import subprocess
import threading
from types import SimpleNamespace

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.platform import journal
from beads_orch.platform.config import C


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    (root / "app" / ".beads").mkdir(parents=True)
    monkeypatch.setattr(C, "root", root, raising=False)
    monkeypatch.setattr(C, "repos", {"app": {"path": "app"}}, raising=False)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    (tmp_path / "data").mkdir()
    return root / "app"


def _res(rc=0, out="", err=""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err)


def test_req565_argv(repo, monkeypatch):
    calls = []

    def fake(cmd, cwd, **kw):
        calls.append((cmd, cwd, kw))
        return _res()

    monkeypatch.setattr(beads, "sh", fake)
    r = beads.gc("app")
    assert r.ok and len(calls) == 1
    cmd, cwd, kw = calls[0]
    assert cmd == ["bd", "gc", "--skip-decay", "--force"]
    assert cwd == repo.resolve()
    assert kw["extra_env"]["BEADS_DIR"] == str(repo.resolve() / ".beads")
    assert kw["timeout"] == 3600 and kw["check"] is False
    assert "shell" not in kw


def test_req565_failure(repo, monkeypatch):
    logged = []
    monkeypatch.setattr(beads, "sh", lambda *a, **k: _res(1, "", "boom\nsecond line"))
    monkeypatch.setattr(beads, "log", logged.append)
    r = beads.gc("app")
    assert not r.ok and r.reason == "exit 1"
    assert logged == ["bd gc app failed: exit 1: boom"]


def test_req565_timeout_is_a_failure(repo, monkeypatch):
    logged = []

    def fake(*a, **k):
        raise subprocess.TimeoutExpired(["bd"], 3600)

    monkeypatch.setattr(beads, "sh", fake)
    monkeypatch.setattr(beads, "log", logged.append)
    r = beads.gc("app")
    assert not r.ok and r.reason == "timeout"
    assert logged == ["bd gc app failed: timeout"]


def test_req565_no_overlap_with_orchs_own_calls(repo, monkeypatch):
    in_gc, release = threading.Event(), threading.Event()
    order: list[str] = []

    def fake(cmd, cwd, **kw):
        if cmd[1] == "gc":
            in_gc.set()
            assert release.wait(10)
            order.append("gc-end")
        else:
            order.append("show")
        return _res()

    monkeypatch.setattr(beads, "sh", fake)
    t1 = threading.Thread(target=beads.gc, args=("app",))
    t1.start()
    assert in_gc.wait(10)
    t2 = threading.Thread(target=lambda: beads.bd("app", "show", "x"))
    t2.start()
    t2.join(0.3)
    assert order == []  # the show call has not reached sh while gc runs
    release.set()
    t1.join(10)
    t2.join(10)
    assert order == ["gc-end", "show"]


def test_req566_successful_collection(repo, monkeypatch):
    (repo / ".beads" / "db").write_bytes(b"x" * 100)
    monkeypatch.setattr(beads, "sh", lambda *a, **k: _res())
    r = beads.gc("app")
    assert journal.append_bd_gc(
        repo="app",
        ok=r.ok,
        duration_s=r.duration_s,
        store_before=r.store_before,
        store_after=r.store_after,
        reason=r.reason,
    )
    (line,) = journal.read()
    assert line["type"] == "bd-gc" and line["repo"] == "app" and line["ok"] is True
    assert isinstance(line["store_before"], int) and isinstance(line["store_after"], int)
    assert line["store_before"] == 100 and "reason" not in line


def test_req111_f_bd_output_never_reaches_the_journal(repo, monkeypatch):
    monkeypatch.setattr(beads, "sh", lambda *a, **k: _res(1, "OUT-MARK", "ERR-MARK"))
    monkeypatch.setattr(beads, "log", lambda m: None)
    r = beads.gc("app")
    assert journal.append_bd_gc(
        repo="app",
        ok=r.ok,
        duration_s=r.duration_s,
        store_before=r.store_before,
        store_after=r.store_after,
        reason=r.reason,
    )
    (line,) = journal.read()
    assert set(line) <= {
        "v",
        "type",
        "repo",
        "ok",
        "duration_s",
        "store_before",
        "store_after",
        "reason",
    }
    assert line["ok"] is False and line["reason"] == "exit 1"
    text = (C.data / "runs.jsonl").read_text()
    assert "OUT-MARK" not in text and "ERR-MARK" not in text


def test_req566_failure_line_has_cut_reason(repo):
    assert journal.append_bd_gc(
        repo="app", ok=False, duration_s=1.26, store_before=1, store_after=1, reason="r" * 500
    )
    (line,) = journal.read()
    assert line["ok"] is False and len(line["reason"]) == 200 and line["duration_s"] == 1.3


def test_req566_backup_not_counted(repo):
    (repo / ".beads" / "backup").mkdir()
    (repo / ".beads" / "backup" / "b.db").write_bytes(b"b" * 900)
    (repo / ".beads" / "sub").mkdir()
    (repo / ".beads" / "sub" / "a").write_bytes(b"a" * 60)
    (repo / ".beads" / "c").write_bytes(b"c" * 40)
    assert beads.store_bytes("app") == 100
    assert beads.backup_bytes("app") == 900


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlinks and modes")
def test_req566_symlink_not_followed_and_unreadable_counts_zero(repo, tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "big").write_bytes(b"z" * 1000)
    (repo / ".beads" / "link").symlink_to(outside)
    (repo / ".beads" / "flink").symlink_to(outside / "big")
    (repo / ".beads" / "ok").write_bytes(b"o" * 10)
    (repo / ".beads" / "bad").write_bytes(b"b" * 50)
    real = os.DirEntry.stat

    class Entry:
        def __init__(self, e):
            self._e = e
            self.path = e.path

        def is_symlink(self):
            return self._e.is_symlink()

        def is_dir(self, **kw):
            return self._e.is_dir(**kw)

        def is_file(self, **kw):
            return self._e.is_file(**kw)

        def stat(self, **kw):
            if self._e.name == "bad":
                raise PermissionError
            return real(self._e, **kw)

    orig = os.scandir

    class Scan:
        def __init__(self, d):
            self._c = orig(d)

        def __enter__(self):
            return (Entry(e) for e in self._c.__enter__())

        def __exit__(self, *a):
            return self._c.__exit__(*a)

    monkeypatch.setattr(beads.os, "scandir", Scan)
    assert beads.store_bytes("app") == 10
    monkeypatch.setattr(beads.os, "scandir", orig)
    (repo / ".beads" / "backup").symlink_to(outside)
    assert beads.backup_bytes("app") == 0


def test_req566_journal_off_writes_nothing(repo, monkeypatch):
    monkeypatch.setattr(C, "general", {"journal": False}, raising=False)
    assert (
        journal.append_bd_gc(repo="app", ok=True, duration_s=1, store_before=1, store_after=1)
        is False
    )
    assert not (C.data / "runs.jsonl").exists()
