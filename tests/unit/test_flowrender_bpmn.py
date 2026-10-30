"""BPMN rendering and the built-in layered layout (REQ-406, REQ-407)."""

from __future__ import annotations

import json
import re
from xml.etree import ElementTree as ET  # noqa: S405

import pytest

from beads_orch.config import Config
from beads_orch.flowdef import build
from beads_orch.flowrender import layout, render

BPMN = "{http://www.omg.org/spec/BPMN/20100524/MODEL}"
BPMNDI = "{http://www.omg.org/spec/BPMN/20100524/DI}"
NCNAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
ALL_STEPS = [
    "close-candidates",
    "release",
    "follow-up",
    "restart-self",
    "propose",
    "approve-proposal",
    "plan",
    "command:true",
    "human:check",
]


def config(tmp_path, steps=None):
    pipeline = ""
    if steps is not None:
        pipeline = (
            f"[repos.sys.pipeline]\nsteps = {json.dumps(steps)}\n"
            "[repos.sys.pipeline.commands]\ntrue = 'true'\n"
        )
    path = tmp_path / "orch.toml"
    path.write_text(
        "[workspace]\nsystem_repo = 'sys'\n[repos.sys]\npath = 'sys'\nbase_branch = 'develop'\n"
        f"{pipeline}[roles.propose]\nkind = 'work'\nlevel = 'repo'\ntool = 't'\n",
        encoding="utf-8",
    )
    return Config().load(path)


def parse(text):
    return ET.fromstring(text)  # noqa: S314 - our own output


@pytest.fixture
def doc(tmp_path):
    return build(config(tmp_path), "sys", ["ticket"])


def test_req406_well_formed(doc):
    root = parse(render(doc, "bpmn"))
    level = doc["levels"][0]
    processes = list(root.iter(BPMN + "process"))
    assert root.get("targetNamespace") == "https://github.com/tommylehmann/beads-orch/flow"
    assert len(processes) == 1
    assert processes[0].get("isExecutable") == "false"
    assert len(list(root.iter(BPMN + "participant"))) == 1
    assert len(list(root.iter(BPMNDI + "BPMNShape"))) == len(level["nodes"]) + 1
    assert len(list(root.iter(BPMNDI + "BPMNEdge"))) == len(level["edges"])
    assert len(list(root.iter(BPMN + "sequenceFlow"))) == len(level["edges"])
    kinds = {el.tag for el in processes[0]}
    assert {BPMN + k for k in ("startEvent", "endEvent", "exclusiveGateway", "userTask")} <= kinds
    assert BPMN + "serviceTask" in kinds
    assert BPMN + "task" in kinds


def test_req406_deterministic(doc):
    assert render(doc, "bpmn") == render(doc, "bpmn")


@pytest.mark.parametrize("first", [None, "attempt-gate"])
def test_req406_loop_edges(doc, first):
    level = doc["levels"][0]
    if first:
        level["nodes"].sort(key=lambda node: node["id"] != first)
    positions, waypoints = layout(level)
    assert positions["implement"][0] > positions["dispatch"][0]
    lowest = max(y + h for _, y, _, h in positions.values())
    red = next(e for e in level["edges"] if e["from"] == "attempt-gate" and e["label"] == "red")
    points = waypoints[red["id"]]
    assert points[1][1] > lowest and points[2][1] > lowest
    sx, sy, sw, sh = positions["attempt-gate"]
    assert points[0] == (sx + sw // 2, sy + sh)


def test_req406_ids_are_ncnames(tmp_path):
    out = render(build(config(tmp_path, ALL_STEPS), "sys"), "bpmn")
    ids = re.findall(r' id="([^"]*)"', out)
    assert ids and len(ids) == len(set(ids))
    assert all(NCNAME.match(i) for i in ids)


def test_req407_hostile_label(doc):
    hostile = 'a"];x[b' + "\n" + "<y>"
    level = doc["levels"][0]
    level["nodes"][1]["id"] = hostile
    level["nodes"][1]["label"] = hostile
    for edge in level["edges"]:
        for key in ("from", "to"):
            if edge[key] == "dispatch":
                edge[key] = hostile
    clean = render(doc, "bpmn")
    root = parse(clean)
    assert len(list(root.iter(BPMN + "process"))) == 1
    assert len(list(root.iter())) == len(root.findall(".//*")) + 1
    assert len(list(root.iter(BPMN + "sequenceFlow"))) == len(level["edges"])
    for el in root.iter():
        assert all("\n" not in v for v in el.attrib.values())
    assert hostile not in clean
    assert len(list(root.iter(BPMN + "serviceTask"))) == len(
        [n for n in level["nodes"] if n["type"] == "task" and n["actor"] == "orch"]
    )


def test_req406_no_overlapping_shapes(tmp_path):
    for steps in (None, ALL_STEPS):
        for level in build(config(tmp_path, steps), "sys")["levels"]:
            boxes = list(layout(level)[0].values())
            for n, (ax, ay, aw, ah) in enumerate(boxes):
                for bx, by, bw, bh in boxes[n + 1 :]:
                    assert ax + aw <= bx or bx + bw <= ax or ay + ah <= by or by + bh <= ay
