"""`orch decisions import` cut off by a failure or an interrupt (REQ-364).

Split from test_decisions_cli.py: the behaviour is the command's, a module of `ops`: it keeps the
registrations made so far (the `finally` that saves the state) and exits 1 with the failed key. The
decision records it imports are reached through `app.decisions`, a contract module of `tracker`.
"""

from __future__ import annotations

import pytest

from beads_orch.app import decisions as app_decisions
from beads_orch.app.cli import parser
from beads_orch.platform.config import C
from tests.integration.test_decisions_cli import DB, reg, run

pytestmark = pytest.mark.component("ops")


@pytest.mark.parametrize("case", ["failure", "interrupt"])
def test_req364_import(workspace, monkeypatch, capsys, case):
    ws = workspace()
    log = ws.sys / "decisions.md"
    log.write_text(
        "- 2026-10-12 [ADR-0014] Single-repo mode\n- 2026-10-20 Answers are in English\n"
    )
    C.load(ws.sys / "orch.toml")
    original = app_decisions.beads.bd_create
    count = 0

    def fail_second(*args, **kw):
        nonlocal count
        count += 1
        if count == 2:
            if case == "interrupt":
                raise KeyboardInterrupt
            raise RuntimeError("bd create failed")
        return original(*args, **kw)

    monkeypatch.setattr("beads_orch.adapters.beads.bd.bd_create", fail_second)
    args = parser.build_parser().parse_args(["decisions", "import", "--repo", DB, str(log)])
    if case == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            args.f(args)
    else:
        assert args.f(args) == 1
    second = app_decisions.entries(log)[1].key
    if case == "failure":
        assert second in capsys.readouterr().err
    assert len(reg(ws)) == 1
    monkeypatch.setattr("beads_orch.adapters.beads.bd.bd_create", original)
    result = run(ws, "import", str(log))
    assert result.returncode == 0, result.stderr
    assert len(reg(ws)) == 2
