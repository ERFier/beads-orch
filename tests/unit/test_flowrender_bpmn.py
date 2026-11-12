"""BPMN rendering and the built-in layered layout (REQ-406, REQ-407)."""

from __future__ import annotations

import json
import re
from xml.etree import ElementTree as ET  # noqa: S405

import pytest

from beads_orch.app.flowdef import build
from beads_orch.core.flowrender import layout, render
from beads_orch.platform.config import Config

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


def node_bounds(root):
    return {
        shape.get("bpmnElement"): tuple(
            shape.find("{http://www.omg.org/spec/DD/20100524/DC}Bounds").attrib.values()
        )
        for shape in root.iter(BPMNDI + "BPMNShape")
    }


def overlay_instance(n, step="ticket:review", **extra):
    return {
        "id": f"app:app-{n}",
        "kind": "ticket",
        "repo": "app",
        "title": "t",
        "status": "open",
        "step": step,
        **extra,
    }


def test_req436_bpmn_overlay(doc):
    plain = parse(render(doc, "bpmn"))
    document = {**doc, "instances": [overlay_instance(1), overlay_instance(2)]}
    root = parse(render(document, "bpmn"))
    notes = list(root.iter(BPMN + "textAnnotation"))
    assert len(notes) == 1
    assert notes[0].findtext(BPMN + "text") == "app-1, app-2"
    (link,) = root.iter(BPMN + "association")
    assert link.get("targetRef") == notes[0].get("id")
    assert link.get("sourceRef") == "ticket_review"
    assert notes[0].get("id") == "ticket_review_note"
    assert link.get("id") == "ticket_review_note_link"
    assert NCNAME.match(notes[0].get("id")) and NCNAME.match(link.get("id"))
    before, after = node_bounds(plain), node_bounds(root)
    # the pool does not grow either: the annotation fits above the top row of nodes
    assert {k: v for k, v in after.items() if k in before} == before
    assert set(after) - set(before) == {"ticket_review_note"}
    shape = next(
        s for s in root.iter(BPMNDI + "BPMNShape") if s.get("bpmnElement") == notes[0].get("id")
    )
    node_y = int(before["ticket_review"][1])
    assert int(shape[0].get("y")) + int(shape[0].get("height")) < node_y


def test_req436_bpmn_overlay_ten_ids_and_more(doc):
    document = {**doc, "instances": [overlay_instance(n) for n in range(11)]}
    (note,) = parse(render(document, "bpmn")).iter(BPMN + "textAnnotation")
    text = note.findtext(BPMN + "text")
    assert text == ", ".join(f"app-{n}" for n in range(10)) + ", +1 more"


def test_req437_hostile_title(doc):
    hostile = 'a"];x[b' + "\n" + "<y>"
    document = {
        **doc,
        "instances": [
            {**overlay_instance(1), "title": hostile, "status": hostile},
            {**overlay_instance(2, "ticket:implement"), "title": hostile, "status": hostile},
        ],
    }
    out = render(document, "bpmn")
    root = parse(out)
    assert hostile not in out
    assert len(list(root.iter(BPMN + "textAnnotation"))) == 2
    assert len(list(root.iter(BPMN + "association"))) == 2
    plain = parse(render(doc, "bpmn"))
    assert (
        len(list(root.iter())) - len(list(plain.iter())) == 2 * 8
    )  # per node: note, text, link, shape, bounds, edge, 2 waypoints
