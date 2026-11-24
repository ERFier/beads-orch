"""REQ-25: bundled prompts write results through `$ORCH result` and carry the shared run rules."""

from __future__ import annotations

import re

import pytest

from beads_orch.app.agents import render
from beads_orch.platform.config import C
from tests.unit.test_req_prompt_rules import RESULT_PATH, RULES, _raw, _writers

pytestmark = pytest.mark.component("runner")


@pytest.mark.parametrize("prompt", _writers(), ids=lambda p: p.name)
def test_req25_a_result_writers_use_orch_agent_result_and_all_rules(workspace, prompt):
    rendered = _render(workspace, prompt.name)
    assert "$RESULT_FILE" not in _raw(prompt)
    assert "orch-agent result" in rendered
    assert "$ORCH" not in rendered
    for key, rule in RULES.items():
        assert rule.format(path=RESULT_PATH) in rendered, (prompt.name, key)


@pytest.mark.parametrize("prompt", _writers(), ids=lambda p: p.name)
def test_req25_extra_snapshot_roots_run_result_without_cd(workspace, prompt):
    rendered = _render(workspace, prompt.name)
    assert "orch-agent result <<'EOF'" in rendered
    assert "cd " not in "".join(re.findall(r".*orch-agent result <<.*", rendered)), prompt.name


def _render(workspace, name: str) -> str:
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    return render({"prompt": name}, "csaf-toolkit", TICKET="x-1", RESULT_PATH=RESULT_PATH)
