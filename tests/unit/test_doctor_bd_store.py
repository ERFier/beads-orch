"""The `bd-store` doctor check: store and backup size, bd_gc warning (REQ-570)."""

from __future__ import annotations

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import doctor
from beads_orch.app.doctor import Context, Result
from beads_orch.platform.config import Config

GIB = 1 << 30
MIB = 1 << 20

REPO = '[repos.app]\npath = "app"\n'


def _run(tmp_path, monkeypatch, *, store=0, backup=0, body=""):
    path = tmp_path / "app"
    path.mkdir(exist_ok=True)
    (path / ".beads").mkdir(exist_ok=True)
    cfg_path = tmp_path / "orch.toml"
    cfg_path.write_text(
        '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\nlevel = "system"\n'
        + REPO
        + body
        + "[roles]\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(doctor, "repo_path", lambda db: path)
    monkeypatch.setattr(beads, "store_bytes", lambda db: store)
    monkeypatch.setattr(beads, "backup_bytes", lambda db: backup)
    ctx = Context(
        cfg=Config().load(cfg_path), config_error=None, repos=("app",), tools=(), item="app"
    )
    lines = doctor.run(ctx, only=["bd-store"])
    assert {line.label for line in lines} <= {"bd-store:app"}
    return [Result(line.status, line.message, line.hint) for line in lines]


@pytest.mark.req("REQ-570")
def test_req570_large_store_without_collection(tmp_path, monkeypatch):
    [result] = _run(tmp_path, monkeypatch, store=int(1.5 * GIB), backup=900 * MIB)
    assert result.status == "warn"
    assert "store 1.5 GiB" in result.message and "backup 900.0 MiB" in result.message
    assert "repos.app.bd_gc.every_h" in result.hint
    assert "docs/guide/how/bd-maintenance.md" in result.hint


@pytest.mark.req("REQ-570")
def test_req570_large_store_with_collection(tmp_path, monkeypatch):
    [result] = _run(
        tmp_path,
        monkeypatch,
        store=int(1.5 * GIB),
        backup=900 * MIB,
        body="[repos.app.bd_gc]\nevery_h = 24\n",
    )
    assert result == Result("ok", "store 1.5 GiB, backup 900.0 MiB")


@pytest.mark.req("REQ-570")
def test_req570_small_store(tmp_path, monkeypatch):
    [result] = _run(tmp_path, monkeypatch, store=20 * MIB, backup=900 * MIB)
    assert result == Result("ok", "store 20.0 MiB, backup 900.0 MiB")


@pytest.mark.req("REQ-570")
def test_req570_repo_without_beads_is_skipped(tmp_path, monkeypatch):
    def unexpected(db):
        pytest.fail("sizes must not be read without a .beads directory")

    (tmp_path / "app").mkdir()
    monkeypatch.setattr(doctor, "repo_path", lambda db: tmp_path / "app")
    monkeypatch.setattr(beads, "store_bytes", unexpected)
    monkeypatch.setattr(beads, "backup_bytes", unexpected)
    cfg_path = tmp_path / "orch.toml"
    cfg_path.write_text(
        '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\nlevel = "system"\n'
        + REPO
        + "[roles]\n",
        encoding="utf-8",
    )
    ctx = Context(
        cfg=Config().load(cfg_path), config_error=None, repos=("app",), tools=(), item="app"
    )
    assert doctor.run(ctx, only=["bd-store"]) == []
