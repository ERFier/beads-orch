"""A reload with a malformed role key keeps the previous configuration."""

from __future__ import annotations

import os

from beads_orch.config import C


def test_reload_with_bad_plannable_keeps_roles(workspace, capsys):
    ws = workspace(single=True)
    path = ws.sys / "orch.toml"
    C.__init__()
    C.load(path)
    old_roles = dict(C.roles)
    path.write_text(
        path.read_text(encoding="utf-8") + "\n[roles.zz]\nplannable = 'no'\n", encoding="utf-8"
    )
    t = path.stat().st_mtime_ns + 10**9
    os.utime(path, ns=(t, t))
    C.reload_if_changed()
    out = capsys.readouterr().out
    assert "config reload failed" in out and "plannable" in out
    assert C.roles == old_roles
