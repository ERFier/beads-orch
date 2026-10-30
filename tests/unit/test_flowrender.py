from __future__ import annotations

import json
import re
from copy import deepcopy

import pytest

from beads_orch.flowrender import render

# A hand-built document, independent of flowdef and its code references.
DOCUMENT_JSON = r"""{
  "schema": "orch-flow",
  "v": 1,
  "repo": "demo",
  "levels": [
    {
      "level": "ticket",
      "nodes": [
        {
          "id": "start",
          "type": "start",
          "actor": "orch",
          "label": "Start",
          "code": null,
          "sublevel": null
        },
        {
          "id": "work",
          "type": "task",
          "actor": "agent",
          "label": "Do work",
          "code": null,
          "sublevel": null
        },
        {
          "id": "gate",
          "type": "gate",
          "actor": "orch",
          "label": "Check",
          "code": null,
          "sublevel": null
        },
        {
          "id": "hold",
          "type": "wait",
          "actor": "human",
          "label": "Wait",
          "code": null,
          "sublevel": null
        },
        {
          "id": "end",
          "type": "end",
          "actor": "orch",
          "label": "Done",
          "code": null,
          "sublevel": null
        }
      ],
      "edges": [
        {
          "id": "start>work:ready",
          "from": "start",
          "to": "work",
          "label": "ready",
          "condition": "",
          "guards": [],
          "moves": null,
          "bound": null
        },
        {
          "id": "work>gate:done",
          "from": "work",
          "to": "gate",
          "label": "done",
          "condition": "",
          "guards": [],
          "moves": null,
          "bound": null
        },
        {
          "id": "gate>work:retry",
          "from": "gate",
          "to": "work",
          "label": "retry",
          "condition": "",
          "guards": [],
          "moves": null,
          "bound": "attempts"
        },
        {
          "id": "gate>hold:ask",
          "from": "gate",
          "to": "hold",
          "label": "ask",
          "condition": "",
          "guards": [],
          "moves": null,
          "bound": null
        },
        {
          "id": "hold>end:approved",
          "from": "hold",
          "to": "end",
          "label": "approved",
          "condition": "",
          "guards": [
            "approval"
          ],
          "moves": null,
          "bound": null
        }
      ],
      "bounds": [
        {
          "id": "attempts",
          "key": "general.max_attempts",
          "value": 2,
          "default": 2
        }
      ],
      "guards": [
        {
          "id": "approval",
          "label": "approval",
          "code": "gitops.hold_for_approval"
        }
      ]
    }
  ],
  "instances": [],
  "relations": []
}"""


@pytest.fixture
def doc():
    return json.loads(DOCUMENT_JSON)


EXPECTED_TEXT = """ticket (demo)
  start [orch] Start
    → work  ready
  work [agent] Do work
    → gate  done
  gate [orch] Check
    → work  retry  (bound general.max_attempts = 2)
    → hold  ask
  hold [human] Wait
    → end  approved  (guards approval)
  end [orch] Done"""

EXPECTED_MERMAID = """flowchart LR
  subgraph ticket["ticket"]
    ticket_start(["Start"])
    ticket_work["Do work"]
    ticket_gate{"Check"}
    ticket_hold[/"Wait"/]
    ticket_end(["Done"])
    ticket_start -->|"ready"| ticket_work
    ticket_work -->|"done"| ticket_gate
    ticket_gate -. "retry" .-> ticket_work
    ticket_gate -->|"ask"| ticket_hold
    ticket_hold -->|"approved"| ticket_end
  end"""

EXPECTED_DOT = """digraph orch_flow {
  subgraph "cluster_ticket" {
    label="ticket";
    "ticket_start" [label="Start"];
    "ticket_work" [label="Do work"];
    "ticket_gate" [label="Check"];
    "ticket_hold" [label="Wait"];
    "ticket_end" [label="Done"];
    "ticket_start" -> "ticket_work" [label="ready"];
    "ticket_work" -> "ticket_gate" [label="done"];
    "ticket_gate" -> "ticket_work" [label="retry"];
    "ticket_gate" -> "ticket_hold" [label="ask"];
    "ticket_hold" -> "ticket_end" [label="approved"];
  }
}"""


@pytest.mark.parametrize(
    ("fmt", "expected"),
    [
        ("text", EXPECTED_TEXT),
        ("mermaid", EXPECTED_MERMAID),
        ("dot", EXPECTED_DOT),
        ("json", DOCUMENT_JSON),
    ],
)
def test_req405_render_formats(doc, fmt, expected):
    before = deepcopy(doc)
    assert render(doc, fmt) == expected
    assert doc == before


def test_req405_text_fixed_bound(doc):
    doc["levels"][0]["bounds"][0]["key"] = None
    assert render(doc, "text") == EXPECTED_TEXT.replace("general.max_attempts", "attempts")


@pytest.mark.parametrize("fmt", ["mermaid", "dot"])
def test_req407_hostile_label(doc, fmt):
    hostile = 'a"];x[b' + "\n" + "<y>"
    level = doc["levels"][0]
    level["nodes"][1]["id"] = hostile
    level["nodes"][1]["label"] = hostile
    for edge in level["edges"]:
        for key in ("from", "to"):
            if edge[key] == "work":
                edge[key] = hostile
    output = render(doc, fmt)
    assert hostile not in output
    expected = EXPECTED_MERMAID if fmt == "mermaid" else EXPECTED_DOT
    assert len(output.splitlines()) == len(expected.splitlines())
    if fmt == "mermaid":
        assert "#quot;" in output
        declarations = re.findall(r"^    [A-Za-z0-9_]+(?:\[|\{|\()", output, re.MULTILINE)
        assert "ticket_a___x_b__y_" in output
    else:
        assert r"\"" in output
        # Quoted ids may contain escaped quotes; edges are not declarations.
        declarations = re.findall(r'^    "(?:[^"\\]|\\.)*" \[label=', output, re.MULTILINE)
        assert r'"ticket_a\"];x[b<y>"' in output
    assert len(declarations) == len(level["nodes"])


def test_req405_json_round_trip(doc):
    assert json.loads(render(doc, "json")) == doc


def test_req405_unknown_format(doc):
    with pytest.raises(ValueError, match="unknown flow format"):
        render(doc, "unknown")


@pytest.mark.parametrize("fmt", ["text", "mermaid", "dot", "bpmn", "json"])
def test_req405_pipeline_command_and_human_steps_render(tmp_path, fmt):
    from beads_orch.config import Config
    from beads_orch.flowdef import build, validate

    (tmp_path / "orch.toml").write_text(
        "[workspace]\nsystem_repo = 'sys'\n[repos.sys]\npath = 'sys'\nbase_branch = 'develop'\n"
        "[repos.sys.pipeline]\nsteps = ['command:x', 'human:y']\n"
        "commands = {x = 'echo x'}\nhuman = {y = 'Check.'}\n"
        "[roles.propose]\nkind = 'work'\nlevel = 'repo'\ntool = 't'\n",
        encoding="utf-8",
    )
    built = build(Config().load(tmp_path / "orch.toml"), "sys")
    assert validate(built) == []
    output = render(built, fmt)
    assert "command:x" in output and "human:y" in output
