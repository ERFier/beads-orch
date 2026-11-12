"""The generated flow diagrams in docs/architecture.md equal the renderer output (REQ-408)."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from beads_orch.app.flowdef import build
from beads_orch.core.flowrender import render
from beads_orch.platform.config import Config

DOC = Path(__file__).resolve().parents[2] / "docs" / "architecture.md"
LEVELS = ("pipeline", "change", "ticket", "review", "archive")
STEPS = ["close-candidates", "release", "propose", "approve-proposal", "plan", "restart-self"]


def config(tmp_path):
    path = tmp_path / "orch.toml"
    path.write_text(
        "[workspace]\nsystem_repo = 'sys'\n[repos.sys]\npath = 'sys'\nbase_branch = 'develop'\n"
        f"[repos.sys.pipeline]\nsteps = {json.dumps(STEPS)}\n"
        "[roles.propose]\nkind = 'work'\nlevel = 'repo'\ntool = 't'\n",
        encoding="utf-8",
    )
    return Config().load(path)


def fence(level, body):
    return f"<!-- generated: flow {level} -->\n```mermaid\n{body}\n```\n<!-- end generated: flow {level} -->"


def committed(text, level):
    match = re.search(
        rf"<!-- generated: flow {level} -->\n```mermaid\n(.*?)\n```\n<!-- end generated: flow {level} -->",
        text,
        re.S,
    )
    assert match, f"no generated block for flow {level} in docs/architecture.md"
    return match.group(1)


def difference(text, level, doc):
    """Return a message with the regenerated block when the committed one differs, else ''."""
    expected = render(doc, "mermaid")
    if committed(text, level) == expected:
        return ""
    return f"docs/architecture.md: the flow {level} diagram is stale; regenerate:\n" + fence(
        level, expected
    )


def test_req408_diagrams_in_step(tmp_path):
    cfg = config(tmp_path)
    text = DOC.read_text(encoding="utf-8")
    for level in LEVELS:
        message = difference(text, level, build(cfg, "sys", [level]))
        assert not message, message


def test_req408_stale_diagram(tmp_path):
    doc = copy.deepcopy(build(config(tmp_path), "sys", ["ticket"]))
    ticket = doc["levels"][0]
    ticket["nodes"].append(
        {
            "id": "extra-step",
            "type": "task",
            "actor": "orch",
            "label": "extra step",
            "code": None,
            "sublevel": None,
        }
    )
    message = difference(DOC.read_text(encoding="utf-8"), "ticket", doc)
    assert "extra step" in message
    assert message.endswith("<!-- end generated: flow ticket -->")
