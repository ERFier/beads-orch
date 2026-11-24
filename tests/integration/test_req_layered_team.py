from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from beads_orch.platform import util
from beads_orch.platform.layers import LayerError, effective, load_layers

pytestmark = pytest.mark.component("foundation")

MINIMAL = '[workspace]\nsystem_repo = "sys"\n'
TEAM_FILE = '[roles.review]\ndescription = "x"\n'


def _git(cwd: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


def _checkout(tmp_path: Path, text: str = TEAM_FILE) -> tuple[Path, str]:
    org = tmp_path / "org"
    org.mkdir()
    _git(org, "init", "-q")
    (org / "orch-team.toml").write_text(text)
    _git(org, "add", ".")
    _git(org, "commit", "-q", "-m", "team")
    return org, _git(org, "rev-parse", "HEAD")


def _commit_bytes(tmp_path: Path, data: bytes) -> str:
    org = tmp_path / "org"
    org.mkdir()
    _git(org, "init", "-q")
    (org / "orch-team.toml").write_bytes(data)
    _git(org, "add", ".")
    _git(org, "commit", "-q", "-m", "team")
    return _git(org, "rev-parse", "HEAD")


def _load(tmp_path: Path, team: str):
    ws = tmp_path / "ws"
    ws.mkdir(exist_ok=True)
    orch = ws / "orch.toml"
    orch.write_text(MINIMAL + team)
    env = {
        "ORCH_USER_CONFIG": str(tmp_path / "user.toml"),
        "ORCH_MACHINE_CONFIG": str(tmp_path / "machine.toml"),
    }
    return load_layers(orch, env)


def _dist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str = "1.5.0") -> None:
    site = tmp_path / "site"
    info = site / f"acme_orch-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: acme-orch\nVersion: {version}\n")
    (info / "RECORD").write_text("acme_orch/__init__.py,,\nacme_orch/orch-team.toml,,\n")
    pkg = site / "acme_orch"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("raise RuntimeError('team code imported')\n")
    (pkg / "orch-team.toml").write_text(TEAM_FILE)
    monkeypatch.syspath_prepend(str(site))


def test_req446_git_team_source(tmp_path: Path) -> None:
    _, rev = _checkout(tmp_path)
    loaded = _load(tmp_path, f'[team]\npath = "../org"\nrev = "{rev}"\n')
    setting = effective(loaded.merged, "roles.review.description")
    assert setting.value == "x"
    assert setting.scope == "team"
    assert setting.source == f"../org@{rev[:12]}:orch-team.toml"
    assert [layer.scope for layer in loaded.layers][:2] == ["orch", "team"]


def test_req446_branch_name_as_rev(tmp_path: Path) -> None:
    _checkout(tmp_path)
    with pytest.raises(LayerError, match=r"team\.rev.*full commit id"):
        _load(tmp_path, '[team]\npath = "../org"\nrev = "main"\n')


def test_req446_other_installed_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _dist(tmp_path, monkeypatch)
    with pytest.raises(LayerError) as err:
        _load(tmp_path, '[team]\npackage = "acme-orch"\nversion = "1.4.0"\n')
    assert all(t in str(err.value) for t in ("acme-orch", "1.4.0", "1.5.0"))
    assert "acme_orch" not in sys.modules


def test_req446_package_team_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _dist(tmp_path, monkeypatch, "1.4.0")
    loaded = _load(tmp_path, '[team]\npackage = "acme-orch"\nversion = "1.4.0"\n')
    setting = effective(loaded.merged, "roles.review.description")
    assert (setting.value, setting.scope) == ("x", "team")
    assert setting.source == "acme-orch==1.4.0:orch-team.toml"
    assert "acme_orch" not in sys.modules


def test_req446_no_fetch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _checkout(tmp_path)
    calls: list[tuple] = []
    real = util.git

    def spy(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.platform.layers.git", spy)
    missing = "ab" * 20
    with pytest.raises(LayerError, match=missing):
        _load(tmp_path, f'[team]\npath = "../org"\nrev = "{missing}"\n')
    assert calls
    assert all(c[0] in ("show", "rev-parse") for c in calls)


def test_req444_team_file_may_not_set_exec_keys(tmp_path: Path) -> None:
    _, rev = _checkout(tmp_path, '[tools.claude]\ncmd = ["sh"]\n')
    with pytest.raises(LayerError) as err:
        _load(tmp_path, f'[team]\npath = "../org"\nrev = "{rev}"\n')
    text = str(err.value)
    assert "tools.claude.cmd" in text
    assert "team" in text
    assert "machine, workspace" in text


def _git_spy(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    calls: list[tuple] = []
    real = util.git

    def spy(*args, **kw):
        calls.append(args)
        return real(*args, **kw)

    monkeypatch.setattr("beads_orch.platform.layers.git", spy)
    return calls


@pytest.mark.parametrize(
    "rev",
    ["a" * 39, "A" * 40, "HEAD", "--all", "a" * 41, "-p"],
    ids=["39-hex", "uppercase", "HEAD", "--all", "41-hex", "-p"],
)
def test_req446_hostile_rev_fails_before_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rev: str
) -> None:
    _checkout(tmp_path)
    calls = _git_spy(monkeypatch)
    with pytest.raises(LayerError, match=r"team\.rev.*full commit id"):
        _load(tmp_path, f'[team]\npath = "../org"\nrev = "{rev}"\n')
    assert calls == []


@pytest.mark.parametrize("file", ["../x", "-p", "/etc/x", "a/../b", "--output=x"])
def test_req446_hostile_file_fails_before_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file: str
) -> None:
    _, rev = _checkout(tmp_path)
    calls = _git_spy(monkeypatch)
    with pytest.raises(LayerError, match=r"team\.file"):
        _load(tmp_path, f'[team]\npath = "../org"\nrev = "{rev}"\nfile = "{file}"\n')
    assert calls == []


def test_req446_git_receives_rev_and_file_as_one_argument(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, rev = _checkout(tmp_path)
    calls = _git_spy(monkeypatch)
    _load(tmp_path, f'[team]\npath = "../org"\nrev = "{rev}"\n')
    assert [c[:2] for c in calls] == [("show", f"{rev}:orch-team.toml")]


def test_req446_package_file_matching_two_entries_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _dist(tmp_path, monkeypatch)
    record = tmp_path / "site" / "acme_orch-1.5.0.dist-info" / "RECORD"
    record.write_text(record.read_text() + "acme_orch/other/orch-team.toml,,\n")
    with pytest.raises(LayerError, match=r"several file named orch-team\.toml.*acme-orch==1\.5\.0"):
        _load(tmp_path, '[team]\npackage = "acme-orch"\nversion = "1.5.0"\n')
    assert "acme_orch" not in sys.modules  # the raising __init__.py was never imported


@pytest.mark.parametrize("file", ["../x", "-p"])
def test_req446_hostile_package_file_names_the_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file: str
) -> None:
    _dist(tmp_path, monkeypatch)
    with pytest.raises(LayerError, match=r"team\.file"):
        _load(tmp_path, f'[team]\npackage = "acme-orch"\nversion = "1.5.0"\nfile = "{file}"\n')
    assert "acme_orch" not in sys.modules


def test_req446_git_team_file_utf8_decoding_is_strict(tmp_path: Path) -> None:
    rev = _commit_bytes(tmp_path, ("# caf\ufffd\n" + TEAM_FILE).encode())
    loaded = _load(tmp_path, f'[team]\npath = "../org"\nrev = "{rev}"\n')
    assert effective(loaded.merged, "roles.review.description").value == "x"
    bad = tmp_path / "bad"
    bad.mkdir()
    rev = _commit_bytes(bad, b'# \xff\n[roles.review]\ndescription = "x"\n')
    with pytest.raises(LayerError, match="not valid UTF-8"):
        _load(bad, f'[team]\npath = "../org"\nrev = "{rev}"\n')


def test_req444_b_team_unset_of_gate_shell_fails_run_once_and_runs_no_gate(
    tmp_path: Path,
) -> None:
    _, rev = _checkout(tmp_path, '[layer]\nunset = ["general.gate_shell"]\n')
    ws = tmp_path / "ws"
    ws.mkdir()
    marker = tmp_path / "gate-ran"
    orch = ws / "orch.toml"
    orch.write_text(
        MINIMAL + f'test_command = "touch {marker}"\n[team]\npath = "../org"\nrev = "{rev}"\n'
    )
    env = {
        **os.environ,
        "ORCH_USER_CONFIG": str(tmp_path / "user.toml"),
        "ORCH_MACHINE_CONFIG": str(tmp_path / "machine.toml"),
    }
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "--config", str(orch), "run", "--once"],
        capture_output=True,
        text=True,
        env=env,
        cwd=ws,
    )
    assert r.returncode == 2
    assert "general.gate_shell" in r.stderr and "orch-team.toml:2" in r.stderr
    assert not marker.exists()
