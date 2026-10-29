"""Named host settings and TOML conversion errors."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from beads_orch.schedule import ScheduleError, active, load


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_req337_host_table(tmp_path: Path) -> None:
    named = load(_write(tmp_path / "named.toml", '[host]\nname = "xeon-vm"\n'))
    assert named is not None
    assert named.host_name == "xeon-vm"

    only_host = load(_write(tmp_path / "host.toml", '[host]\nname = "xeon-vm"\n'))
    assert only_host is not None
    assert only_host.windows == ()
    assert only_host.profiles == {}
    result = active(only_host, datetime(2026, 10, 20, 9, tzinfo=UTC))
    assert (result.window, result.profile) == (None, None)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('[host]\nname = "unknown"\n', "host.name"),
        ('[host]\nname = "a b"\n', "host.name"),
        ('[host]\nid = "x"\n', "host.id"),
        ("[host]\nname = 5\n", "host.name"),
    ],
)
def test_req337_host_table_invalid(tmp_path: Path, text: str, key: str) -> None:
    path = _write(tmp_path / "invalid.toml", text)
    with pytest.raises(ScheduleError) as info:
        load(path)
    assert str(path) in str(info.value)
    assert key in str(info.value)


def test_req337_oversized_integer_settings(tmp_path: Path) -> None:
    path = _write(tmp_path / "oversized.toml", "[host]\nname = " + "9" * 5000)
    with pytest.raises(ScheduleError) as info:
        load(path)
    assert str(path) in str(info.value)
    assert "file" in str(info.value)
