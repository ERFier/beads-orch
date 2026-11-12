"""`orch pending` reads no `bd ready`: the closed-row read model starts no ready call (beads-orch-hmpvf)."""

from __future__ import annotations

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import readmodel
from beads_orch.platform.config import C
from beads_orch.services.readmodel import Need

ORCH_TOML = """
[workspace]
system_repo = "app"
[repos.app]
path = "app"
[roles]
"""


def test_build_with_need_closed_calls_no_bd_ready(tmp_path, monkeypatch):
    bd_calls: list[tuple] = []

    def fake_bd(db, *args, js=False, check=True, fresh=False):
        bd_calls.append(args)
        return []

    monkeypatch.setattr(beads, "bd", fake_bd)
    cfg = tmp_path / "orch.toml"
    cfg.write_text(ORCH_TOML, encoding="utf-8")
    C.load(cfg)

    readmodel.build({}, Need.CLOSED)

    assert [args for args in bd_calls if args[:1] == ("ready",)] == []
