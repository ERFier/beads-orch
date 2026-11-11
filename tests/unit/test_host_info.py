"""Named host settings and TOML conversion errors."""

from __future__ import annotations

import hashlib
import os
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from beads_orch.platform import journal, schedule
from beads_orch.platform.config import C
from beads_orch.platform.schedule import Active, ScheduleError, active, describe, host_info, load

MACHINE_ID = "0123456789abcdef0123456789abcdef"
UPPER_ID = "ABCDEF0123456789ABCDEF0123456789"


def _hash(value: str) -> str:
    return hashlib.sha256(b"beads-orch host\0" + value.encode()).hexdigest()[:12]


@pytest.fixture(autouse=True)
def host_env(tmp_path, monkeypatch):
    """Point every host source into tmp_path; nothing exists until a test writes it."""
    schedule.reset()
    monkeypatch.setattr(
        schedule, "MACHINE_ID_FILES", (tmp_path / "machine-id", tmp_path / "dbus-machine-id")
    )
    monkeypatch.setattr(schedule, "CPUINFO_PATH", tmp_path / "cpuinfo")
    monkeypatch.setattr(schedule, "MEMINFO_PATH", tmp_path / "meminfo")
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "")
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(tmp_path / "machine.toml"))
    yield tmp_path
    schedule.reset()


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


@pytest.mark.parametrize(
    ("case", "expected_source", "expected_raw"),
    [
        ("named", "named", None),
        ("etc", "machine-id", MACHINE_ID),
        ("dbus", "machine-id", MACHINE_ID),
        ("upper", "machine-id", UPPER_ID),
        ("unencodable", "none", None),
        ("malformed", "hostname", None),
        ("hostname", "hostname", "96897809c8ff"),
        ("empty", "none", None),
    ],
)
def test_req334_host_id(host_env, monkeypatch, case, expected_source, expected_raw):
    if case == "named":
        _write(host_env / "machine.toml", '[host]\nname = "xeon-vm"\n')
    if case == "etc":
        _write(host_env / "machine-id", MACHINE_ID + "\n")
    if case == "dbus":
        _write(host_env / "dbus-machine-id", MACHINE_ID + "\n")
    if case == "upper":
        _write(host_env / "machine-id", UPPER_ID + "\n")
    if case == "unencodable":
        monkeypatch.setattr(schedule.socket, "gethostname", lambda: "host-\udcff")
    if case == "malformed":
        _write(host_env / "machine-id", "not-a-machine-id\n")
    if case in ("hostname", "malformed"):
        monkeypatch.setattr(schedule.socket, "gethostname", lambda: "96897809c8ff")
        expected_raw = "96897809c8ff"
    info = host_info()
    assert info.source == expected_source
    if case == "upper":
        assert info.host == "05f3355a1770"
    if case == "unencodable":
        assert describe(None, Active(), path=host_env / "machine.toml")[-1] == "host unknown"
    if case == "named":
        assert info.host == "xeon-vm"
    elif case in ("empty", "unencodable"):
        assert info.host is None
    else:
        assert expected_raw is not None
        assert info.host == _hash(expected_raw)
        assert len(info.host) == 12
        assert expected_raw not in repr(info)


def test_req334_hardware_readings(host_env):
    assert (host_info().cpu_model, host_info().mem_mb) == (None, None)
    schedule.reset()
    _write(
        host_env / "cpuinfo",
        "processor\t: 0\nmodel name\t: Xeon\x1b[31m\x0bA\x0c "
        + "x" * 300
        + "\nmodel name\t: other\n",
    )
    _write(host_env / "meminfo", "MemFree: 1 kB\nMemTotal:       24615700 kB\n")
    info = host_info()
    assert info.cpu_model is not None
    assert info.cpu_model.startswith("Xeon[31mA x")
    assert len(info.cpu_model) == 100
    assert info.cpu_model.isprintable()
    assert info.mem_mb == 24039


def test_req334_hardware_readings_degrade(host_env, monkeypatch):
    _write(host_env / "cpuinfo", "model name\t: Xeon\n")
    _write(host_env / "meminfo", "MemTotal: " + "9" * 400 + " kB\n")
    assert host_info().mem_mb is None
    schedule.reset()
    _write(host_env / "meminfo", "MemTotal:       24615700 kB\n")
    monkeypatch.setattr(schedule.sys, "platform", "darwin")
    info = host_info()
    assert (info.cpu_model, info.mem_mb) == (None, None)


def test_req337_describe(host_env, monkeypatch):
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "96897809c8ff")
    path = host_env / "machine.toml"
    lines = describe(None, Active(), path=path)
    assert lines[-1] == f"host {_hash('96897809c8ff')} (from hostname)"
    assert "96897809c8ff" not in lines[-1]
    settings = load(_write(path, '[host]\nname = "xeon-vm"\n'))
    assert describe(settings, active(settings, datetime(2026, 10, 20, tzinfo=UTC)), path=path)[
        -1
    ] == ("host xeon-vm (named)")
    schedule.reset()
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "")
    assert describe(None, Active(), path=path, error="bad")[-1] == "host unknown"


def test_usable_cpus_is_positive_or_none():
    count = schedule.usable_cpus()
    assert count is None or count >= 1


def test_req334_host_readings_cached_name_not(host_env, monkeypatch):
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "host-a")
    first = host_info()
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "host-b")
    assert host_info() == first
    path = _write(host_env / "machine.toml", '[host]\nname = "one"\n')
    assert host_info().host == "one"
    _write(path, '[host]\nname = "two"\n')
    assert host_info().host == "two"
    path.unlink()
    assert host_info() == first
    schedule.reset()
    assert host_info().host == _hash("host-b")


def test_req334_host_info_oversized_integer_settings(host_env, monkeypatch):
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "96897809c8ff")
    path = _write(host_env / "machine.toml", "[host]\nname = " + "9" * 5000)
    assert (host_info().host, host_info().source) == (_hash("96897809c8ff"), "hostname")
    lines = describe(None, Active(), path=path, error="bad")
    assert lines[-1] == f"host {_hash('96897809c8ff')} (from hostname)"


def _journal_lines(tmp_path: Path, monkeypatch) -> tuple[Path, list[dict]]:
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    t0 = datetime(2026, 10, 17, 12, tzinfo=UTC)
    info = host_info()
    assert journal.append_agent(
        ticket="t-1", repo="r", role="implementer", kind=None, tool="claude", provider="a",
        model="m", attempt=1, rerun=False, session="s", start=t0, end=t0, duration_s=1.0,
        exit=0, cls=None, status="done", log=None, transcript=None, usage=None,
        host=info.host,
    )  # fmt: skip
    assert journal.append_gate(
        ticket="t-1", repo="r", stage="merge", rerun_of=None, command="pytest", start=t0,
        end=t0, duration_s=1.0, outcome="passed", flaky=False, scope="full", host=info.host,
        cpus=4, cpu_model=info.cpu_model, mem_mb=info.mem_mb,
    )  # fmt: skip
    path = tmp_path / "runs.jsonl"
    return path, journal.read(path)


@pytest.mark.parametrize("source", ["machine-id", "hostname"])
def test_req334_hj1_raw_id_and_hostname_never_written_or_shown(host_env, monkeypatch, source):
    hostname = "alices-laptop.example"
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: hostname)
    raw = MACHINE_ID if source == "machine-id" else hostname
    if source == "machine-id":
        _write(host_env / "machine-id", MACHINE_ID + "\n")
    path, lines = _journal_lines(host_env, monkeypatch)
    hashed = _hash(raw)
    assert [ln["host"] for ln in lines] == [hashed, hashed]
    # the prefix keeps the id apart from a plain digest of the same value
    assert hashed != hashlib.sha256(raw.encode()).hexdigest()[:12]
    assert len(hashed) == 12 and int(hashed, 16) >= 0
    shown = "\n".join(describe(None, Active(), path=host_env / "machine.toml"))
    text = path.read_text(encoding="utf-8") + shown + repr(host_info())
    assert hashed in text
    for secret in (MACHINE_ID, hostname, "alices-laptop"):
        assert secret not in text
    # the same input always gives the same id, in a fresh process state too
    schedule.reset()
    assert host_info().host == hashed


def test_req334_hj3_cpuinfo_controls_never_survive(host_env):
    nasty = "Xe\x1b[31mon\x00A\r\x7fB\x9b2J\u2028C\u202eD"
    _write(
        host_env / "cpuinfo",
        f"model name\t: {nasty}\x1b]0;evil\x07 tail\nmodel name\t: second\n",
    )
    model = host_info().cpu_model
    assert model is not None
    assert model.isprintable() and "\n" not in model
    assert not any(ord(c) < 32 or 0x7F <= ord(c) <= 0x9F for c in model)
    assert model.startswith("Xe[31monAB2J")  # controls dropped, never decoded


def test_req334_hj4_oversized_cpuinfo_is_bounded_and_null(host_env, monkeypatch):
    real = host_env / "cpuinfo"
    _write(
        real, "processor\t: 0\n" + ("flags\t: " + "x" * 100 + "\n") * 3000 + "model name\t: Late\n"
    )
    assert real.stat().st_size > 256 * 1024
    read = []

    class Spy:
        def open(self, mode="r"):
            stream = real.open(mode)
            readline = stream.readline

            def spy(size=-1):
                data = readline(size)
                read.append(len(data))
                return data

            stream.readline = spy  # type: ignore[method-assign]
            return stream

    monkeypatch.setattr(schedule, "CPUINFO_PATH", Spy())
    assert host_info().cpu_model is None
    assert 0 < sum(read) <= 256 * 1024
    assert sum(read) < real.stat().st_size
    # cached: a second call reads nothing more
    before = len(read)
    assert host_info().cpu_model is None
    assert len(read) == before


def test_req334_hj4_host_files_are_read_once_per_process(host_env, monkeypatch):
    _write(host_env / "machine-id", MACHINE_ID + "\n")
    _write(host_env / "cpuinfo", "model name\t: Xeon\n")
    _write(host_env / "meminfo", "MemTotal: 2048 kB\n")
    opened: list[str] = []

    class Counting:
        def __init__(self, path: Path) -> None:
            self.path = path

        def stat(self):
            return self.path.stat()

        def open(self, mode="r"):
            opened.append(self.path.name)
            return self.path.open(mode)

    for name in ("CPUINFO_PATH", "MEMINFO_PATH"):
        monkeypatch.setattr(schedule, name, Counting(getattr(schedule, name)))
    monkeypatch.setattr(
        schedule, "MACHINE_ID_FILES", tuple(Counting(p) for p in schedule.MACHINE_ID_FILES)
    )
    first = host_info()
    assert host_info() == first and host_info().cpu_model == "Xeon"
    assert sorted(opened) == ["cpuinfo", "machine-id", "meminfo"]


@pytest.mark.parametrize("kind", ["fifo", "directory"])
def test_req334_hj4_odd_machine_id_path_gives_the_next_source(host_env, monkeypatch, kind):
    monkeypatch.setattr(schedule.socket, "gethostname", lambda: "fallback-host")
    target = host_env / "machine-id"
    if kind == "fifo":
        os.mkfifo(target)
    else:
        target.mkdir()
    # the second file is only reached when the first is skipped without blocking
    _write(host_env / "dbus-machine-id", MACHINE_ID + "\n")
    out: list = []
    worker = threading.Thread(target=lambda: out.append(host_info()), daemon=True)
    worker.start()
    worker.join(10)
    if worker.is_alive() and kind == "fifo":  # release a blocked open so the thread ends
        fd = os.open(target, os.O_RDWR | os.O_NONBLOCK)
        os.close(fd)
        worker.join(2)
        pytest.fail("host_info blocked on a FIFO at the machine-id path")
    assert not worker.is_alive()
    assert (out[0].host, out[0].source) == (_hash(MACHINE_ID), "machine-id")


def test_req334_hj4_unreadable_sources_give_null_never_raise(host_env, monkeypatch):
    (host_env / "cpuinfo").mkdir()
    (host_env / "meminfo").mkdir()
    (host_env / "machine-id").mkdir()
    (host_env / "dbus-machine-id").mkdir()
    info = host_info()
    assert (info.host, info.source, info.cpu_model, info.mem_mb) == (None, "none", None, None)


def test_req337_hj5_only_journal_writes_and_estimates_read_the_host():
    import ast

    src = Path(schedule.__file__).parent.parent
    users: dict[str, set[str]] = {}
    for file in sorted([*src.glob("*.py"), *src.glob("app/*.py"), *src.glob("platform/*.py")]):
        if file.name == "schedule.py":
            continue
        sub = file.parent.name in ("app", "platform")
        name = f"{file.parent.name}/{file.name}" if sub else file.name
        tree = ast.parse(file.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            names = {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
            if names & {"host_info", "host_name"}:
                users.setdefault(name, set()).add(fn.name)
    # agent line writer (agents), admission estimate (pool) and gate line writer (app/gate): reports only
    assert users["app/gate.py"] == {"journal_gate"}
    assert users["pool.py"] == {"pool_need"}
    assert set(users) == {"agents.py", "app/gate.py", "pool.py"}
