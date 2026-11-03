from __future__ import annotations

import os
import stat

import pytest

from beads_orch import util


@pytest.mark.parametrize("data", ["héllo\n", b"\x00\x01bytes"])
def test_atomic_write_str_and_bytes(tmp_path, data):
    p = tmp_path / "f"
    util.atomic_write(p, data)
    assert p.read_bytes() == (data.encode() if isinstance(data, str) else data)


def test_atomic_write_replaces_existing_and_applies_mode(tmp_path):
    p = tmp_path / "f"
    p.write_text("old")
    util.atomic_write(p, "new", mode=0o755)
    assert p.read_text() == "new"
    assert stat.S_IMODE(p.stat().st_mode) == 0o755
    assert [e.name for e in tmp_path.iterdir()] == ["f"]


def test_atomic_write_default_mode_is_private(tmp_path):
    p = tmp_path / "f"
    util.atomic_write(p, "x")
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


def test_atomic_write_fsyncs_before_replace(tmp_path, monkeypatch):
    calls: list[str] = []
    real_replace = os.replace
    monkeypatch.setattr(util.os, "fsync", lambda fd: calls.append("fsync"))
    monkeypatch.setattr(
        util.os, "replace", lambda a, b: (calls.append("replace"), real_replace(a, b))
    )
    util.atomic_write(tmp_path / "f", "x")
    assert calls[:2] == ["fsync", "replace"]


def test_atomic_write_failed_replace_keeps_old_file_and_no_temp(tmp_path, monkeypatch):
    p = tmp_path / "f"
    p.write_text("old")

    def boom(a, b):
        raise OSError("nope")

    monkeypatch.setattr(util.os, "replace", boom)
    with pytest.raises(OSError):
        util.atomic_write(p, "new")
    assert p.read_text() == "old"
    assert [e.name for e in tmp_path.iterdir()] == ["f"]


def test_atomic_write_missing_parent_raises(tmp_path):
    with pytest.raises(OSError):
        util.atomic_write(tmp_path / "missing" / "f", "x")
