"""REQ-251 and REQ-253: per-run temp dirs, their removal and the sweep (ADR-0042)."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from beads_orch.app import doctor
from beads_orch.platform import util
from beads_orch.platform.config import Config

POSIX = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions and symlinks")
DEAD = 4194305  # above Linux's PID_MAX_LIMIT (2**22): never a live process


def _run_name(label: str, pid: int, hexpart: str = "0123456789abcdef") -> str:
    return f"{label}-{pid}-{hexpart}"


def test_req251_run_temp_env_and_removal(tmp_path):
    root = tmp_path / "root"
    with util.run_temp(root, "gate") as d:
        assert d is not None and d.parent == root
        assert util.RUN_DIR_RE.fullmatch(d.name)
        assert d.name.startswith(f"gate-{os.getpid()}-")
        assert util.temp_env(d) == dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(d / "tmp"))
        assert (d / "tmp").is_dir()
    assert list(root.iterdir()) == []
    assert util.temp_env(None) == {}


def test_req251_unknown_label_is_refused(tmp_path):
    with pytest.raises(ValueError):
        util.make_run_temp(tmp_path, "other")


def test_req251_removed_after_an_exception(tmp_path):
    root = tmp_path / "root"
    with pytest.raises(KeyboardInterrupt), util.run_temp(root, "agent") as d:
        assert d is not None
        (d / "tmp" / "x").write_text("x")
        raise KeyboardInterrupt
    assert list(root.iterdir()) == []


def test_req251_creation_failure_is_logged_and_none(tmp_path, monkeypatch):
    logged = []
    monkeypatch.setattr(util, "log", logged.append)
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with util.run_temp(blocker / "root", "gate") as d:
        assert d is None
    assert len(logged) == 1 and logged[0].startswith("per-run temp dir not created under")


@POSIX
def test_req253_sweep_removes_only_stale_run_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "pid_alive", lambda pid: pid == 4242)
    root = tmp_path / "root"
    live = util.make_run_temp(root, "gate")
    assert live is not None
    stale = root / _run_name("gate", DEAD) / "tmp" / "ro"
    stale.mkdir(parents=True)
    (stale / "f").write_text("x")
    stale.chmod(0o500)
    own = root / _run_name("agent", os.getpid())  # an exec'd orch: same pid, no live run
    own.mkdir()
    other = root / _run_name("files", 4242)  # another live orch process
    other.mkdir()
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "f").write_text("keep")
    (root / _run_name("index", DEAD, "fedcba9876543210")).symlink_to(keep, True)
    (root / "notes.txt").write_text("mine")
    (root / "gate-1-short").mkdir()
    try:
        sw = util.sweep_run_temps(root)
        assert (sw.removed, sw.failed, sw.busy) == (3, 0, 1)
        assert sw.foreign == ["gate-1-short", "notes.txt"]
        assert sorted(p.name for p in root.iterdir()) == sorted(
            [live.name, other.name, "notes.txt", "gate-1-short"]
        )
        assert (keep / "f").read_text() == "keep"
    finally:
        util.remove_run_temp(live)
    assert util.sweep_run_temps(tmp_path / "missing") == util.Sweep(0, 0, 0, [])


@POSIX
def test_req251_unremovable_link_never_touches_its_target(tmp_path, monkeypatch):
    logged = []
    monkeypatch.setattr(util, "log", logged.append)
    target = tmp_path / "outside"
    (target / "sub").mkdir(parents=True)
    (target / "sub" / "f").write_text("x")
    target.chmod(0o755)
    (target / "sub").chmod(0o500)
    modes = {p: stat.S_IMODE(os.lstat(p).st_mode) for p in (target, target / "sub")}
    link = tmp_path / "root" / _run_name("gate", DEAD)
    link.parent.mkdir()
    link.symlink_to(target, True)

    def boom(self, *a, **k):
        raise OSError("busy")

    monkeypatch.setattr(Path, "unlink", boom)
    try:
        assert util.remove_tree(link) is False
        assert {p: stat.S_IMODE(os.lstat(p).st_mode) for p in modes} == modes
        assert logged == [f"temp dir not removed: {link}: busy"]
    finally:
        (target / "sub").chmod(0o700)


def test_req251_failed_removal_is_logged_never_raised(tmp_path, monkeypatch):
    logged = []
    monkeypatch.setattr(util, "log", logged.append)
    d = util.make_run_temp(tmp_path, "gate")
    assert d is not None

    def boom(*a, **k):
        raise OSError("busy")

    monkeypatch.setattr(util.shutil, "rmtree", boom)
    util.remove_run_temp(d)
    assert logged == [f"temp dir not removed: {d}: busy"]
    # No longer live and owned by this process: stale, still not removable.
    assert util.sweep_run_temps(tmp_path).failed == 1


def test_req253_pid_alive():
    assert util.pid_alive(os.getpid())
    assert not util.pid_alive(DEAD)
    assert not util.pid_alive(0)
    # Ids the platform cannot represent: no process, never an exception into the sweep.
    assert not util.pid_alive(9_999_999_999)
    assert not util.pid_alive(2**64)


def test_req253_run_dir_names_take_any_32_bit_pid(tmp_path):
    assert util.RUN_DIR_RE.fullmatch(
        "gate-4294967295-0123456789abcdef"
    )  # a Windows pid above 10**7
    assert not util.RUN_DIR_RE.fullmatch("gate-99999999999-0123456789abcdef")
    assert util.RUN_DIR_RE.fullmatch(util.make_run_temp(tmp_path, "agent").name)
    (tmp_path / "gate-9999999999-0123456789abcdef").mkdir()  # pid_alive: OverflowError, no process
    (tmp_path / "gate-99999999999-0123456789abcdef").mkdir()
    sw = util.sweep_run_temps(tmp_path)
    assert sw.foreign == ["gate-99999999999-0123456789abcdef"] and sw.removed >= 1
    assert not (tmp_path / "gate-9999999999-0123456789abcdef").exists()


def test_req253_doctor_reports_entries_and_size(tmp_path):
    cfg = Config()
    cfg.tmp_root = tmp_path / "root"
    ctx = doctor.Context(cfg=cfg, config_error=None, repos=(), tools=())
    [line] = doctor._temp(ctx)
    assert line.status == "ok" and line.message == f"temp root {cfg.tmp_root}: 0 entries, 0.0 MiB"
    d = cfg.tmp_root / "gate-x"
    d.mkdir(parents=True)
    (d / "f").write_bytes(b"x" * 2 * 1024 * 1024)
    [line] = doctor._temp(ctx)
    assert line.message.startswith(f"temp root {cfg.tmp_root}: 1 entries, 2.0 MiB")
    assert Path(d / "f").exists()  # read-only: the doctor removes nothing
