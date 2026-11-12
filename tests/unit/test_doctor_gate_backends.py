"""The `gate-backends` doctor check (ADR-0079 Decisions 8 and 11)."""

from __future__ import annotations

import pytest

from beads_orch.app import doctor
from beads_orch.app.doctor import Context, Result
from beads_orch.platform import hooks
from beads_orch.platform.config import Config


class Fake:
    definition = ()
    problem: str | None = None

    def __init__(self, options):
        self.options = options

    def available(self):
        return self.problem


class Missing(Fake):
    problem = "fake tool not found"


class Raising(Fake):
    def available(self):
        raise OSError("boom")


def _run(tmp_path, monkeypatch, body, **backends):
    (tmp_path / "r").mkdir(exist_ok=True)
    path = tmp_path / "orch.toml"
    path.write_text(
        f'[workspace]\nroot = "."\nsystem_repo = "r"\n[repos.r]\npath = "r"\n{body}[roles]\n',
        encoding="utf-8",
    )
    for name, cls in backends.items():
        monkeypatch.setitem(hooks.GATE_BACKENDS, name.replace("_", "-"), cls)
    ctx = Context(cfg=Config().load(path), config_error=None, repos=("r",), tools=(), item="r")
    return doctor._gate_backends(ctx)


SEL = '[repos.r.gate_backends]\nattempt = "fake-local"\n'


@pytest.mark.req("REQ-395")
def test_req395_available(tmp_path, monkeypatch):
    out = _run(tmp_path, monkeypatch, SEL, fake_local=Fake)
    assert out == [Result("ok", "attempt: fake-local is available")]


@pytest.mark.req("REQ-395")
def test_req395_missing_tool(tmp_path, monkeypatch):
    (r,) = _run(tmp_path, monkeypatch, SEL, fake_local=Missing)
    assert r.status == "fail"
    assert "fake-local" in r.message and "fake tool not found" in r.message


@pytest.mark.req("REQ-395")
def test_req395_default(tmp_path, monkeypatch):
    (r,) = _run(tmp_path, monkeypatch, "")
    assert r.status == "ok" and "shell" in r.message


@pytest.mark.req("REQ-395")
def test_req395_not_registered(tmp_path, monkeypatch):
    (r,) = _run(tmp_path, monkeypatch, '[repos.r.gate_backends]\nattempt = "nope"\n')
    assert r.status == "fail" and "nope" in r.message and "plugin" in r.hint


@pytest.mark.req("REQ-395")
def test_req395_raising_available(tmp_path, monkeypatch):
    (r,) = _run(tmp_path, monkeypatch, SEL, fake_local=Raising)
    assert r.status == "fail" and "OSError" in r.message


@pytest.mark.req("REQ-398")
def test_req398_auto_merge_with_definition(tmp_path, monkeypatch):
    body = 'require_approval = false\n[repos.r.gate_backend_options.shell]\ndefinition = ["Makefile"]\n'
    out = _run(tmp_path, monkeypatch, body)
    warn = [r for r in out if r.status == "warn"]
    assert len(warn) == 1 and "Makefile" in warn[0].message and "r" in warn[0].message
    assert "policy" in warn[0].hint


@pytest.mark.req("REQ-398")
def test_req398_policy_repo(tmp_path, monkeypatch):
    body = (
        'require_approval = "policy"\n'
        '[repos.r.gate_backend_options.shell]\ndefinition = ["Makefile"]\n'
    )
    assert not [r for r in _run(tmp_path, monkeypatch, body) if r.status == "warn"]
