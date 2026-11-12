"""The windows-path doctor check (ADR-0023 D8); PATH and platform are patched."""

from __future__ import annotations

import pytest

from beads_orch.app import doctor, pool
from beads_orch.app.doctor import Context, Result

GIT_BIN = r"C:\Program Files\Git\bin"
GIT_USR = r"C:\Program Files\Git\usr\bin"
MSYS = r"C:\msys64\usr\bin"
HINT = "put Git's bin directory before MSYS2 on PATH, or set [general] gate_shell to Git's bash.exe"


def ctx():
    return Context(cfg=None, config_error=None, repos=(), tools=())


@pytest.fixture
def win(monkeypatch):
    monkeypatch.setattr(doctor.sys, "platform", "win32")
    monkeypatch.setattr(doctor, "_SEP", ";")
    monkeypatch.setattr(doctor, "_norm", lambda p: p.lower().replace("/", "\\"))
    monkeypatch.delenv("PYTHONPATH", raising=False)
    monkeypatch.delenv("SystemRoot", raising=False)

    def setup(path, bash=(), pythonpath=None):
        monkeypatch.setenv("PATH", ";".join(path))
        if pythonpath is not None:
            monkeypatch.setenv("PYTHONPATH", pythonpath)
        have = {d.lower() + "\\bash.exe" for d in bash}
        monkeypatch.setattr(doctor.os.path, "isfile", lambda f: f.lower() in have)

    return setup


def test_off_windows_returns_nothing(monkeypatch):
    monkeypatch.setattr(doctor.sys, "platform", "linux")
    assert doctor._windows_path(ctx()) == []


def test_msys2_before_git_warns(win):
    win([MSYS, GIT_BIN, GIT_USR], bash=[MSYS, GIT_BIN])
    assert doctor._windows_path(ctx()) == [
        Result("warn", f"first bash on PATH is msys2 ({MSYS}), not Git Bash", HINT)
    ]


def test_git_first_is_ok(win):
    win([GIT_BIN, GIT_USR, MSYS], bash=[GIT_BIN, MSYS])
    assert doctor._windows_path(ctx()) == [Result("ok", "PATH order fine")]


def test_git_bin_without_usr_bin_warns(win):
    win([GIT_BIN], bash=[GIT_BIN])
    assert doctor._windows_path(ctx()) == [Result("warn", r"Git usr\bin is not on PATH")]


def test_system32_is_wsl_and_other_is_other(win):
    win([r"C:\Windows\system32", GIT_BIN, GIT_USR], bash=[r"C:\Windows\System32"])
    (r,) = doctor._windows_path(ctx())
    assert r.message.startswith("first bash on PATH is wsl (")
    win([r"D:\tools", ""], bash=[r"D:\tools"])
    (r,) = doctor._windows_path(ctx())
    assert r.message.startswith("first bash on PATH is other (")


def test_no_bash_on_path_is_ok(win):
    win([r"D:\tools"])
    assert doctor._windows_path(ctx()) == [Result("ok", "PATH order fine")]


def test_relative_pythonpath_warns(win):
    win([GIT_BIN, GIT_USR], bash=[GIT_BIN], pythonpath=r"src;C:\abs;")
    assert doctor._windows_path(ctx()) == [Result("warn", "relative PYTHONPATH entry src")]


def test_registered_after_openspec_before_repo():
    names = [c.name for c in doctor._BUILTINS]
    assert names.index("windows-path") == names.index("openspec") + 1
    assert names[names.index("windows-path") + 1] == "repo"


def test_req262_nice_warns_on_windows(tmp_path, monkeypatch):
    path = tmp_path / "machine.toml"
    path.write_text(
        '[schedule]\ntimezone = "UTC"\n'
        '[schedule.windows.a]\ndays = ["mon"]\nfrom = "08:00"\nto = "09:00"\nprofile = "slow"\n'
        "[profiles.slow]\nnice = 5\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))
    monkeypatch.setattr(doctor.sys, "platform", "win32")
    results = doctor._machine_settings(ctx())
    assert [r.status for r in results] == ["ok", "warn"]
    assert "nice has no effect on Windows: profiles slow" in results[1].message


def _machine(tmp_path, monkeypatch, profile):
    path = tmp_path / "machine.toml"
    path.write_text(
        '[schedule]\ntimezone = "UTC"\ndefault_profile = "p"\n'
        '[schedule.windows.a]\ndays = ["mon"]\nfrom = "08:00"\nto = "09:00"\nprofile = "p"\n'
        f"[profiles.p]\n{profile}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))


def test_req262_limits_shown(tmp_path, monkeypatch):
    _machine(tmp_path, monkeypatch, "max_parallel = 2\nmax_gates = 1")
    monkeypatch.setattr(doctor.sys, "platform", "linux")
    (r,) = doctor._machine_settings(ctx())
    assert r.status == "ok"
    assert "max_parallel 2" in r.message and "max_gates 1" in r.message


@pytest.mark.parametrize(
    ("line", "readings", "named"),
    [
        ("memory_reserve_mb = 512", pool.Readings(None, None, 0.5, 4), "memory_reserve_mb"),
        ("cpu_target = 80", pool.Readings(1024.0, 0.0, None, 4), "cpu_target"),
        ("gate_cpu_target = 60", pool.Readings(1024.0, 0.0, None, 4), "gate_cpu_target"),
    ],
)
def test_req262_reserve_without_readings(tmp_path, monkeypatch, line, readings, named):
    _machine(tmp_path, monkeypatch, line)
    monkeypatch.setattr(doctor.sys, "platform", "linux")
    monkeypatch.setattr(pool, "read_readings", lambda: readings)
    results = doctor._machine_settings(ctx())
    assert [r.status for r in results] == ["ok", "warn"]
    assert named in results[1].message
    assert "profiles p" in results[1].message
