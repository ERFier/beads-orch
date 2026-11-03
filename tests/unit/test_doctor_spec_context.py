"""The spec-context doctor check reads only the base branch's openspec/config.yaml (REQ-472)."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

from beads_orch import doctor
from beads_orch.doctor import Context

HINT = "orch spec-context --repo app --format openspec --write"


def _run(monkeypatch, tmp_path, *, has_dir=True, config=b"", timeout=False):
    monkeypatch.setattr(doctor, "repo_path", lambda db: tmp_path)
    monkeypatch.setattr(doctor, "base_of", lambda db: "develop")

    def fake_git(*args, **kw):
        if timeout:
            raise subprocess.TimeoutExpired("git", 10)
        if args[0] == "cat-file":
            assert args[2] == "develop:openspec"
            return SimpleNamespace(returncode=0 if has_dir else 1, stdout="")
        assert args[:2] == ("show", "develop:openspec/config.yaml")
        if config is None:
            return SimpleNamespace(returncode=128, stdout=b"")
        return SimpleNamespace(returncode=0, stdout=config)

    monkeypatch.setattr(doctor, "git", fake_git)
    ctx = Context(cfg=SimpleNamespace(), config_error=None, repos=("app",), tools=())
    monkeypatch.setattr(doctor, "_item", lambda c: "app")
    return doctor._spec_context(ctx)


def test_req472_config_without_context(monkeypatch, tmp_path):
    res = _run(monkeypatch, tmp_path, config=b"schema: spec-driven\n")
    assert [r.status for r in res] == ["warn"]
    assert HINT in res[0].hint


def test_req472_repo_without_openspec(monkeypatch, tmp_path):
    assert _run(monkeypatch, tmp_path, has_dir=False) == []


def test_req472_context_only_in_checkout(monkeypatch, tmp_path):
    (tmp_path / "openspec").mkdir()
    (tmp_path / "openspec" / "config.yaml").write_text("context: |\n  x\n")
    res = _run(monkeypatch, tmp_path, config=None)
    assert [r.status for r in res] == ["warn"]
    assert HINT in res[0].hint


def test_req472_context_present(monkeypatch, tmp_path):
    res = _run(monkeypatch, tmp_path, config=b"schema: x\ncontext: |\n  Hello\n")
    assert [r.status for r in res] == ["ok"]


def test_req472_git_error_warns(monkeypatch, tmp_path):
    res = _run(monkeypatch, tmp_path, timeout=True)
    assert [r.status for r in res] == ["warn"]
