"""`orch flow drift` escapes a hostile change key (REQ-652, REQ-665).

Split from test_changeflow_security: the behaviour tested is the command's output, so the module
is homed in `ops`; it reaches the change flow only through its contract modules.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from beads_orch.app import changeflow
from beads_orch.app.cli import show
from beads_orch.core.units import UnitKind, UnitRef
from tests.integration.test_changeflow_security import (  # noqa: F401 - fixtures and helpers
    ESCAPES,
    _put,
    flow_env,
    held,
)

pytestmark = pytest.mark.component("ops")


@pytest.mark.req("REQ-652")
@pytest.mark.req("REQ-665")
def test_req665_flow_drift_escapes_a_hostile_change_key(flow_env, capsys):  # noqa: F811
    evil = "x\n\x1b]0;pwned\x07\x1b[31mred\r\x00‮"
    s = {}
    _put(s, evil, {"tickets": {"t-1": []}, "node": "plan"})
    assert changeflow.fire(s, UnitRef(UnitKind.CHANGE, "db", evil), "archived") is None
    for fmt in ("text", "json"):
        capsys.readouterr()
        args = SimpleNamespace(repo=None, format=fmt, action="drift")
        rc = show.cmd_flow_drift(args)
        out = capsys.readouterr().out
        assert rc == 1 and out
        assert not any(ch in out for ch in ESCAPES)
        if fmt == "text":
            assert len(out.splitlines()) == 1  # a newline in the key forges no second line
        else:
            assert json.loads(out)["drifts"]
