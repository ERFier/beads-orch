"""Behaviour kept by the mypy fixes of the type-check change (ADR-0040 Decision 7)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import doctor
from beads_orch.app import agents
from beads_orch.platform import secrets


@pytest.mark.parametrize("partial", [b"out\xff", "out�", None])
def test_agent_timeout_log_keeps_partial_output_as_text(partial, tmp_path, monkeypatch):
    """A timed-out run logs `TIMEOUT` and the partial output, bytes or text, never raises."""
    cfg = SimpleNamespace(
        logs=tmp_path / "logs",
        general={},
        data=tmp_path,
        path=tmp_path / "orch.toml",
        tools={"tool": {}},
    )
    monkeypatch.setattr("beads_orch.app.agents.C", cfg)
    monkeypatch.setattr("beads_orch.adapters.agents.C", cfg)
    monkeypatch.setattr("beads_orch.adapters.agents.install_fingerprint", lambda: "fp")
    monkeypatch.setattr("beads_orch.app.agents.install_fingerprint", lambda: "fp")
    monkeypatch.setattr("beads_orch.adapters.agents._check_install", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.agents._check_install", lambda *a: None)
    monkeypatch.setattr(agents, "bd_env", lambda db: {})

    def timing_out(*a, **k):
        exc = subprocess.TimeoutExpired("agent", 1, output=partial)
        exc.leftovers = []
        raise exc

    monkeypatch.setattr(agents, "sh", timing_out)
    run = agents._run_once(
        "db", "db-1", "tool", tmp_path, ["agent"], {}, None, frozenset(), "", "starting"
    )
    assert run["timed_out"] is True
    assert run["ok"] is False
    assert Path(run["log"]).read_text(
        encoding="utf-8"
    ) == f"TIMEOUT\n{'out' if partial else ''}" + ("�" if partial is not None else "")


@pytest.mark.parametrize(
    ("text", "want"), [("1.3.1 (abc)", (1, 3, 1)), ("2", (2,)), ("0.10.4-rc1", (0, 10, 4))]
)
def test_doctor_version_tuple(text, want):
    assert doctor._version_tuple(text) == want


@pytest.mark.parametrize("text", ["", "v1.2", "x" * 100])
def test_doctor_version_tuple_rejects_a_non_version_without_echoing_it_whole(text):
    with pytest.raises(ValueError) as e:
        doctor._version_tuple(text)
    assert len(str(e.value)) < 80


@pytest.mark.parametrize("service", [5, ["x"], None, True])
def test_keyring_service_falls_back_to_the_default_for_a_non_string(service):
    assert (
        secrets.keyring_service({"secrets": {"keyring_service": service}})
        == secrets.DEFAULT_SERVICE
    )
    assert secrets.keyring_service({"secrets": "not a table"}) == secrets.DEFAULT_SERVICE
