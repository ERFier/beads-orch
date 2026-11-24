"""The spec-context doctor check against real temporary git repos (REQ-472, ADR-0091 D5)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.app import doctor
from beads_orch.app.cli import checks
from beads_orch.app.doctor import Context
from tests.conftest import git

pytestmark = pytest.mark.component("ops")

CONTEXT = b"schema: spec-driven\ncontext: |\n  Python project\n"


def _repo(tmp_path, monkeypatch, base="develop"):
    repo = tmp_path / "repo"
    repo.mkdir()
    git("init", "-q", "-b", base, cwd=repo)
    git("config", "user.email", "t@example.com", cwd=repo)
    git("config", "user.name", "t", cwd=repo)
    monkeypatch.setattr(doctor, "repo_path", lambda db: repo)
    monkeypatch.setattr(doctor, "base_of", lambda db: base)
    monkeypatch.setattr(doctor, "_item", lambda c: "app")
    return repo


def _commit(repo, files):
    for name, data in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    git("add", "-A", cwd=repo)
    git("commit", "-q", "-m", "c", cwd=repo)


def _check():
    ctx = Context(cfg=SimpleNamespace(), config_error=None, repos=("app",), tools=())
    return doctor._spec_context(ctx)


def test_req472_base_branch_context_is_ok(tmp_path, monkeypatch):
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo, {"openspec/config.yaml": CONTEXT})
    assert [r.status for r in _check()] == ["ok"]


def test_req472_context_only_on_another_branch_warns(tmp_path, monkeypatch):
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo, {"openspec/config.yaml": b"schema: spec-driven\n"})
    git("checkout", "-q", "-b", "feature/x", cwd=repo)
    _commit(repo, {"openspec/config.yaml": CONTEXT})
    res = _check()
    assert [r.status for r in res] == ["warn"]
    assert "orch spec-context --repo app --format openspec --write" in res[0].hint


def test_req472_openspec_as_a_file_gives_a_line_without_crash(tmp_path, monkeypatch):
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo, {"openspec": b"not a folder\n"})
    res = _check()
    assert all(r.status in ("ok", "warn") for r in res)


def test_req472_oversize_config_warns_never_fails(tmp_path, monkeypatch):
    repo = _repo(tmp_path, monkeypatch)
    big = b"schema: x\n" + b"# pad\n" * 9000 + b"context: |\n  late\n"
    _commit(repo, {"openspec/config.yaml": big})
    assert [r.status for r in _check()] == ["warn"]


def test_req472_non_utf8_config_warns(tmp_path, monkeypatch):
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo, {"openspec/config.yaml": b"schema: \xff\xfe\x80\n"})
    res = _check()
    assert [r.status for r in res] == ["warn"] and res[0].message


def test_req472_option_like_base_creates_no_file_and_does_not_crash(tmp_path, monkeypatch):
    target = tmp_path / "pwned"
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo, {"openspec/config.yaml": CONTEXT})
    monkeypatch.setattr(doctor, "base_of", lambda db: f"--output={target}")
    res = _check()
    assert all(r.status in ("ok", "warn") for r in res)
    assert not target.exists()


def test_req472_doctor_exits_zero_when_spec_context_warns(tmp_path, monkeypatch, capsys):
    repo = _repo(tmp_path, monkeypatch)
    _commit(repo, {"openspec/config.yaml": b"schema: spec-driven\n"})
    ctx = Context(cfg=SimpleNamespace(), config_error=None, repos=("app",), tools=())
    monkeypatch.setattr(checks, "_load_for_doctor", lambda config: None)
    monkeypatch.setattr(doctor, "make_context", lambda cfg, error=None: ctx)
    args = SimpleNamespace(config=None, gate=False, live=False, list=False, only="spec-context")
    try:
        checks.cmd_doctor(args)
    except SystemExit as exc:  # pragma: no cover - the assertion below reports it
        pytest.fail(f"doctor exited {exc.code}")
    out = capsys.readouterr().out
    assert "1 warn, 0 fail" in out
