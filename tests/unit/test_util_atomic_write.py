from __future__ import annotations

import os
import stat

import pytest

from beads_orch.platform import util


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


SYMLINKS = pytest.mark.skipif(os.name == "nt", reason="symlinks")


@SYMLINKS
@pytest.mark.parametrize(
    "temp_name", ["state.json.tmp", "state.json.{pid}.tmp", "instance.{pid}.tmp"]
)
def test_atomic_write_ignores_symlink_at_old_fixed_temp_names(tmp_path, temp_name):
    temp_name = temp_name.format(pid=os.getpid())
    outside = tmp_path / "outside"
    outside.write_text("secret")
    d = tmp_path / "d"
    d.mkdir()
    (d / temp_name).symlink_to(outside)
    for name in ("state.json", "instance"):
        util.atomic_write(d / name, "new")
        assert (d / name).read_text() == "new"
        assert not (d / name).is_symlink()
    assert outside.read_text() == "secret"
    assert (d / temp_name).is_symlink()
    assert os.readlink(d / temp_name) == str(outside)


@pytest.mark.parametrize("temp_name", ["state.json.tmp", "state.json.{pid}.tmp"])
def test_atomic_write_does_not_overwrite_file_at_old_fixed_temp_names(tmp_path, temp_name):
    temp_name = temp_name.format(pid=os.getpid())
    (tmp_path / temp_name).write_text("planted")
    util.atomic_write(tmp_path / "state.json", "new")
    assert (tmp_path / temp_name).read_text() == "planted"
    assert (tmp_path / "state.json").read_text() == "new"


@SYMLINKS
def test_atomic_write_replaces_a_symlink_target_name_without_following_it(tmp_path):
    outside = tmp_path / "outside"
    outside.write_text("secret")
    d = tmp_path / "d"
    d.mkdir()
    (d / "f").symlink_to(outside)
    util.atomic_write(d / "f", "new")
    assert outside.read_text() == "secret"
    assert not (d / "f").is_symlink()
    assert (d / "f").read_text() == "new"


@pytest.mark.parametrize("failing", ["fsync", "chmod"])
def test_atomic_write_failure_before_replace_leaves_no_temp(tmp_path, monkeypatch, failing):
    p = tmp_path / "f"
    p.write_text("old")

    def boom(*a, **k):
        raise OSError("nope")

    monkeypatch.setattr(util.os, failing, boom)
    with pytest.raises(OSError):
        util.atomic_write(p, "new", mode=0o755)
    assert p.read_text() == "old"
    assert [e.name for e in tmp_path.iterdir()] == ["f"]


def test_atomic_write_keyboard_interrupt_leaves_no_temp(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(util.os, "replace", boom)
    with pytest.raises(KeyboardInterrupt):
        util.atomic_write(tmp_path / "f", "new")
    assert list(tmp_path.iterdir()) == []
