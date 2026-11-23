"""REQ-170: the pipeline command step gets no gate variable (home: change).

Split from test_gate_files.py (REQ-761): the case compares `app.pipeline.human.run_command`
with the gate adapter's.
"""

from __future__ import annotations

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.platform import util
from tests.integration import test_gate_files as base

pytestmark = pytest.mark.component("change")

env = base.env


@pytest.mark.req("REQ-170")
def test_req170_g_pipeline_command_step_gets_no_gate_variable(env, tmp_path, monkeypatch):
    from beads_orch.app.pipeline import human as app_pipeline_human

    assert app_pipeline_human.run_command is gate_adapter.run_command
    seen = []
    real = util.sh

    def spy(c, *a, **k):
        seen.append(k.get("extra_env"))
        return real(c, *a, **k)

    monkeypatch.setattr(util, "sh", spy)
    gate_adapter.run_command("db", env, "true", 30)
    # ORCH_GATE_PHASES is offered to every local gate run (REQ-533); the files are not
    names = {k for e in seen if e for k in e if k.startswith("ORCH_GATE_")}
    assert seen and names <= {"ORCH_GATE_PHASES"}
