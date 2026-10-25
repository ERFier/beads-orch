"""REQ-251 and REQ-253: per-run temp dirs, their removal and the sweep (ADR-0041)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from beads_orch import doctor, util
from beads_orch.config import Config

POSIX = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions and symlinks")


def test_req251_run_temp_env_and_removal(tmp_path):
    root = tmp_path / "root"
    with util.run_temp(root, "gate") as d:
        assert d is not None and d.parent == root and d.name.startswith("gate-")
        assert util.temp_env(d) == dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(d / "tmp"))
        assert (d / "tmp").is_dir()
    assert list(root.iterdir()) == []
    assert util.temp_env(None) == {}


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
def test_req253_sweep_keeps_live_dirs_and_removes_read_only_trees(tmp_path):
    root = tmp_path / "root"
    live = util.make_run_temp(root, "gate")
    assert live is not None
    stale = root / "gate-stale" / "tmp" / "ro"
    stale.mkdir(parents=True)
    (stale / "f").write_text("x")
    stale.chmod(0o500)
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "f").write_text("keep")
    (root / "link").symlink_to(keep, target_is_directory=True)
    try:
        assert util.sweep_run_temps(root) == (2, 0)
        assert [p.name for p in root.iterdir()] == [live.name]
        assert (keep / "f").read_text() == "keep"
    finally:
        util.remove_run_temp(live)
    assert util.sweep_run_temps(root) == (0, 0)
    assert util.sweep_run_temps(tmp_path / "missing") == (0, 0)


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
    assert util.sweep_run_temps(tmp_path) == (0, 1)  # no longer live, still not removable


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
