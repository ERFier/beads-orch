"""Pure renderers for orch-flow documents (ADR-0080)."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET

from .core.text import one_line
from .platform.journal import duration_text


def _identifier(value: object) -> str:
    """Keep identifiers printable without the label length limit."""
    text = "".join(str(value).splitlines())
    return one_line(text, n=len(text))


def _mermaid_id(value: object) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", str(value))


def _mermaid_label(value: object) -> str:
    text = one_line(value)
    escapes = {"#": "#35;", '"': "#quot;", "&": "#38;", "<": "#60;", ">": "#62;", "\\": "#92;"}
    return '"' + "".join(escapes.get(ch, ch) for ch in text) + '"'


def _dot_str(value: object) -> str:
    text = _identifier(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _bead(instance: dict) -> str:
    """The bead id: the instance id after its repo prefix."""
    return str(instance["id"]).partition(":")[2] or str(instance["id"])


def _by_repo(instances: list[dict]) -> dict[str, list[dict]]:
    repos: dict[str, list[dict]] = {}
    for instance in sorted(instances, key=lambda i: (str(i["repo"]), str(i["id"]))):
        repos.setdefault(str(instance["repo"]), []).append(instance)
    return repos


def _node_label(instance: dict) -> str:
    parts = [_bead(instance), instance["status"], instance["step"]]
    return " \u00b7 ".join(one_line(part) for part in parts)


def _instances_text(doc: dict) -> str:
    instances = {str(i["id"]): i for i in doc["instances"]}
    children: dict[str, list[str]] = {}
    parent_of: dict[str, str] = {}
    outgoing: dict[str, list[dict]] = {}
    for relation in doc["relations"]:
        if relation["rel"] == "parent":
            child, parent = str(relation["from"]), str(relation["to"])
            if child in instances and parent in instances and child not in parent_of:
                parent_of[child] = parent
                children.setdefault(parent, []).append(child)
        else:
            outgoing.setdefault(str(relation["from"]), []).append(relation)
    order = sorted(instances.values(), key=lambda i: (str(i["repo"]), str(i["id"])))
    lines: list[str] = []
    seen: set[str] = set()

    def show(key: str, depth: int) -> None:
        seen.add(key)
        instance = instances[key]
        pad = "  " * depth
        line = (
            f"{pad}{_identifier(instance['id'])} [{one_line(instance['kind'])}] "
            f"{one_line(instance['status'])} {one_line(instance.get('role') or '-')} "
            f"@{one_line(instance['step'])}"
        )
        if "queue" in instance:
            line += f" queue #{instance['queue']}"
        loops = ", ".join(
            f"{one_line(k)} {v}" for k, v in sorted(instance.get("loops", {}).items()) if v
        )
        if loops:
            line += f" {loops}"
        lines.append(line)
        for relation in outgoing.get(key, []):
            lines.append(f"{pad}  \u21b3 {one_line(relation['rel'])} {_identifier(relation['to'])}")
        if instance.get("path"):
            steps = ", ".join(
                f"{one_line(record['step'])} {duration_text(record['duration_s'])}"
                for record in instance["path"]
            )
            lines.append(f"{pad}  path: {steps}")
        for child in sorted(children.get(key, [])):
            if child not in seen:
                show(child, depth + 1)

    for instance in order:
        if str(instance["id"]) not in parent_of:
            show(str(instance["id"]), 0)
    for instance in order:  # a parent cycle has no root
        if str(instance["id"]) not in seen:
            show(str(instance["id"]), 0)
    return "\n".join(lines)


def _instances_mermaid(doc: dict) -> str:
    lines = ["flowchart LR"]
    names: dict[str, str] = {}
    for n, (repo, members) in enumerate(_by_repo(doc["instances"]).items()):
        lines.append(f"  subgraph repo_{n}[{_mermaid_label(repo)}]")
        for instance in members:
            names[str(instance["id"])] = f"i{len(names)}"
            label = _mermaid_label(_node_label(instance))
            lines.append(f"    {names[str(instance['id'])]}[{label}]")
        lines.append("  end")
    for relation in doc["relations"]:
        source, target = names.get(str(relation["from"])), names.get(str(relation["to"]))
        if source is not None and target is not None:
            lines.append(f"  {source} -->|{_mermaid_label(relation['rel'])}| {target}")
    return "\n".join(lines)


def _instances_dot(doc: dict) -> str:
    lines = ["digraph orch_flow {"]
    names: dict[str, str] = {}
    for n, (repo, members) in enumerate(_by_repo(doc["instances"]).items()):
        lines.append(f"  subgraph {_dot_str(f'cluster_{n}')} {{")
        lines.append(f"    label={_dot_str(one_line(repo))};")
        for instance in members:
            names[str(instance["id"])] = f"i{len(names)}"
            label = _dot_str(_node_label(instance))
            lines.append(f"    {_dot_str(names[str(instance['id'])])} [label={label}];")
        lines.append("  }")
    for relation in doc["relations"]:
        source, target = names.get(str(relation["from"])), names.get(str(relation["to"]))
        if source is not None and target is not None:
            label = _dot_str(one_line(relation["rel"]))
            lines.append(f"  {_dot_str(source)} -> {_dot_str(target)} [label={label}];")
    lines.append("}")
    return "\n".join(lines)


def _text(doc: dict) -> str:
    if doc.get("instances"):
        return _instances_text(doc)
    lines = []
    for level in doc["levels"]:
        lines.append(f"{_identifier(level['level'])} ({one_line(doc['repo'])})")
        bounds = {bound["id"]: bound for bound in level["bounds"]}
        for node in level["nodes"]:
            lines.append(
                f"  {_identifier(node['id'])} [{one_line(node['actor'])}] {one_line(node['label'])}"
            )
            for edge in level["edges"]:
                if edge["from"] != node["id"]:
                    continue
                line = f"    → {_identifier(edge['to'])}  {one_line(edge['label'])}"
                if edge["bound"] is not None:
                    bound = bounds[edge["bound"]]
                    key = bound["key"] if bound["key"] is not None else bound["id"]
                    line += f"  (bound {_identifier(key)} = {one_line(bound['value'])})"
                if edge["guards"]:
                    line += f"  (guards {', '.join(_identifier(g) for g in edge['guards'])})"
                lines.append(line)
    return "\n".join(lines)


def _mermaid(doc: dict) -> str:
    if doc.get("instances"):
        return _instances_mermaid(doc)
    lines = ["flowchart LR"]
    shapes = {
        "start": ("([", "])"),
        "end": ("([", "])"),
        "gate": ("{", "}"),
        "wait": ("[/", "/]"),
        "task": ("[", "]"),
    }
    for level in doc["levels"]:
        name = level["level"]
        lines.append(f"  subgraph {_mermaid_id(name)}[{_mermaid_label(name)}]")
        for node in level["nodes"]:
            node_id = _mermaid_id(f"{name}_{node['id']}")
            opening, closing = shapes[node["type"]]
            lines.append(f"    {node_id}{opening}{_mermaid_label(node['label'])}{closing}")
        for edge in level["edges"]:
            source = _mermaid_id(f"{name}_{edge['from']}")
            target = _mermaid_id(f"{name}_{edge['to']}")
            label = _mermaid_label(edge["label"])
            arrow = f"-. {label} .->" if edge["bound"] is not None else f"-->|{label}|"
            lines.append(f"    {source} {arrow} {target}")
        lines.append("  end")
    return "\n".join(lines)


def _dot(doc: dict) -> str:
    if doc.get("instances"):
        return _instances_dot(doc)
    lines = ["digraph orch_flow {"]
    for level in doc["levels"]:
        name = level["level"]
        lines.append(f"  subgraph {_dot_str(f'cluster_{name}')} {{")
        lines.append(f"    label={_dot_str(one_line(name))};")
        for node in level["nodes"]:
            node_id = _dot_str(f"{name}_{node['id']}")
            lines.append(f"    {node_id} [label={_dot_str(one_line(node['label']))}];")
        for edge in level["edges"]:
            source = _dot_str(f"{name}_{edge['from']}")
            target = _dot_str(f"{name}_{edge['to']}")
            lines.append(f"    {source} -> {target} [label={_dot_str(one_line(edge['label']))}];")
        lines.append("  }")
    lines.append("}")
    return "\n".join(lines)


_SIZES = {
    "task": (100, 80),
    "wait": (100, 80),
    "gate": (50, 50),
    "start": (36, 36),
    "end": (36, 36),
}
_LAYER_GAP = 160
_ROW_GAP = 120
_POOL_GAP = 60
_POOL_LEFT = 60  # pool header strip plus margin
_POOL_TOP = 30
_NOTE_IDS = 10  # bead ids named in one annotation
_NOTE_W = 160
_NOTE_H = 24  # with a 4 px gap the annotation of a node in the top row still fits in the pool
_COLUMN = 100  # widest shape; a layer's shapes are centred in a column of this width

Point = tuple[int, int]
Layout = tuple[dict[str, tuple[int, int, int, int]], dict[str, list[Point]]]


def layout(level: dict) -> Layout:
    """Layered layout of one level: node id -> (x, y, w, h), edge id -> waypoints.

    Coordinates are relative to the pool's top left corner; deterministic, standard library only.
    """
    nodes = [node["id"] for node in level["nodes"]]
    order = {node_id: n for n, node_id in enumerate(nodes)}
    edges = level["edges"]
    children: dict[str, list[int]] = {node_id: [] for node_id in nodes}
    for n, edge in enumerate(edges):
        children[edge["from"]].append(n)

    # 1. Back edges: depth-first from start (then from any unreached node), edge order.
    back: set[int] = set()
    seen: set[str] = set()
    path: set[str] = set()

    def walk(node_id: str) -> None:
        seen.add(node_id)
        path.add(node_id)
        for n in children[node_id]:
            target = edges[n]["to"]
            if target in path:
                back.add(n)
            elif target not in seen:
                walk(target)
        path.discard(node_id)

    starts = [node["id"] for node in level["nodes"] if node["type"] == "start"]
    for node_id in starts[:1] + nodes:
        if node_id not in seen:
            walk(node_id)

    # 2. Layers: longest path over the forward edges.
    forward = [n for n in range(len(edges)) if n not in back]
    parents: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    for n in forward:
        parents[edges[n]["to"]].append(edges[n]["from"])
    layer: dict[str, int] = {}

    def depth(node_id: str) -> int:
        if node_id not in layer:
            layer[node_id] = max((depth(p) + 1 for p in parents[node_id]), default=0)
        return layer[node_id]

    for node_id in nodes:
        depth(node_id)

    # 3. Order inside a layer: definition order, then one barycenter pass.
    layers: dict[int, list[str]] = {}
    for node_id in nodes:
        layers.setdefault(layer[node_id], []).append(node_id)
    row: dict[str, int] = {}
    for depth_no in sorted(layers):
        members = layers[depth_no]
        if depth_no > 0:
            previous = [p for p in layers.get(depth_no - 1, [])]
            slot = {node_id: row[node_id] for node_id in previous}

            def barycenter(
                node_id: str, slot: dict[str, int] = slot, members: list[str] = members
            ) -> float:
                rows = [slot[p] for p in parents[node_id] if p in slot]
                return sum(rows) / len(rows) if rows else float(members.index(node_id))

            members.sort(key=lambda node_id: (barycenter(node_id), order[node_id]))
        for n, node_id in enumerate(members):
            row[node_id] = n

    # 4. Coordinates.
    positions: dict[str, tuple[int, int, int, int]] = {}
    pitch_y = 80 + _ROW_GAP
    for node in level["nodes"]:
        width, height = _SIZES[node["type"]]
        x = _POOL_LEFT + layer[node["id"]] * (_COLUMN + _LAYER_GAP) + (_COLUMN - width) // 2
        y = _POOL_TOP + row[node["id"]] * pitch_y + (80 - height) // 2
        positions[node["id"]] = (x, y, width, height)

    # 5. Waypoints.
    lowest = max((y + h for _, y, _, h in positions.values()), default=_POOL_TOP)
    waypoints: dict[str, list[Point]] = {}
    lanes = 0
    for n, edge in enumerate(edges):
        sx, sy, sw, sh = positions[edge["from"]]
        tx, ty, tw, th = positions[edge["to"]]
        if n in back:
            below = lowest + 30 + 15 * lanes
            lanes += 1
            waypoints[edge["id"]] = [
                (sx + sw // 2, sy + sh),
                (sx + sw // 2, below),
                (tx + tw // 2, below),
                (tx + tw // 2, ty + th),
            ]
        else:
            start = (sx + sw, sy + sh // 2)
            end = (tx, ty + th // 2)
            mid = start[0] + (end[0] - start[0]) // 2
            waypoints[edge["id"]] = [start, (mid, start[1]), (mid, end[1]), end]
    return positions, waypoints


_BPMN_NS = {
    "bpmn": "http://www.omg.org/spec/BPMN/20100524/MODEL",
    "bpmndi": "http://www.omg.org/spec/BPMN/20100524/DI",
    "dc": "http://www.omg.org/spec/DD/20100524/DC",
    "di": "http://www.omg.org/spec/DD/20100524/DI",
}
for _prefix, _uri in _BPMN_NS.items():
    ET.register_namespace(_prefix, _uri)

_TARGET_NAMESPACE = "https://github.com/tommylehmann/beads-orch/flow"

_BPMN_TYPES = {
    "start": "startEvent",
    "end": "endEvent",
    "gate": "exclusiveGateway",
    "wait": "userTask",
}


def _q(prefix: str, name: str) -> str:
    return f"{{{_BPMN_NS[prefix]}}}{name}"


def _bpmn(doc: dict) -> str:
    used: set[str] = set()

    def make_id(*parts: object) -> str:
        base = _mermaid_id("_".join(str(part) for part in parts))
        if not base[:1].isalpha():
            base = "id_" + base
        name, n = base, 1
        while name in used:
            n += 1
            name = f"{base}_{n}"
        used.add(name)
        return name

    root = ET.Element(
        _q("bpmn", "definitions"),
        {"id": make_id("definitions"), "targetNamespace": _TARGET_NAMESPACE},
    )
    collaboration = ET.SubElement(root, _q("bpmn", "collaboration"), {"id": make_id("collab")})
    processes = []
    plane_items: list[ET.Element] = []
    offset = 0
    plane_id = make_id("plane")
    at_step: dict[str, list[dict]] = {}
    for instance in doc.get("instances", []):
        at_step.setdefault(str(instance["step"]), []).append(instance)
    for level in doc["levels"]:
        name = level["level"]
        pool_id, process_id = make_id(name, "pool"), make_id(name, "process")
        ET.SubElement(
            collaboration,
            _q("bpmn", "participant"),
            {"id": pool_id, "name": one_line(name), "processRef": process_id},
        )
        process = ET.Element(_q("bpmn", "process"), {"id": process_id, "isExecutable": "false"})
        processes.append(process)
        positions, waypoints = layout(level)
        node_ids = {}
        for node in level["nodes"]:
            node_id = node_ids[node["id"]] = make_id(name, node["id"])
            kind = _BPMN_TYPES.get(node["type"])
            if kind is None:
                kind = "serviceTask" if node["actor"] == "orch" else "task"
            element = ET.SubElement(
                process, _q("bpmn", kind), {"id": node_id, "name": one_line(node["label"])}
            )
            if node["type"] == "task" and node["actor"] != "orch":
                ET.SubElement(
                    element, _q("bpmn", "documentation")
                ).text = f"agent: {one_line(node['label'])}"
        bounds = {bound["id"]: bound for bound in level["bounds"]}
        edge_ids = {}
        for edge in level["edges"]:
            edge_id = edge_ids[edge["id"]] = make_id(name, edge["id"])
            flow = ET.SubElement(
                process,
                _q("bpmn", "sequenceFlow"),
                {
                    "id": edge_id,
                    "name": one_line(edge["label"]),
                    "sourceRef": node_ids[edge["from"]],
                    "targetRef": node_ids[edge["to"]],
                },
            )
            notes = []
            if edge["bound"] is not None:
                bound = bounds[edge["bound"]]
                key = bound["key"] if bound["key"] is not None else bound["id"]
                notes.append(f"bound {one_line(key)} = {one_line(bound['value'])}")
            if edge["guards"]:
                notes.append(f"guards {', '.join(one_line(g) for g in edge['guards'])}")
            if notes:
                ET.SubElement(flow, _q("bpmn", "documentation")).text = "; ".join(notes)
        overlays: list[tuple[str, str, str, int, int, int, int]] = []
        for node in level["nodes"]:
            members = at_step.get(f"{name}:{node['id']}", [])
            if not members:
                continue
            ids = [one_line(_bead(i)) for i in members[:_NOTE_IDS]]
            if len(members) > _NOTE_IDS:
                ids.append(f"+{len(members) - _NOTE_IDS} more")
            note_id = make_id(node_ids[node["id"]], "note")
            link_id = make_id(note_id, "link")
            note = ET.SubElement(process, _q("bpmn", "textAnnotation"), {"id": note_id})
            ET.SubElement(note, _q("bpmn", "text")).text = ", ".join(ids)
            ET.SubElement(
                process,
                _q("bpmn", "association"),
                {"id": link_id, "sourceRef": node_ids[node["id"]], "targetRef": note_id},
            )
            x, y, w, h = positions[node["id"]]
            centre = x + w // 2
            overlays.append(
                (
                    node_ids[node["id"]],
                    note_id,
                    link_id,
                    centre - _NOTE_W // 2,
                    y - _NOTE_H - 4,
                    y,
                    centre,
                )
            )
        extent = max(
            [y + h for _, y, _, h in positions.values()]
            + [y for points in waypoints.values() for _, y in points]
            + [_POOL_TOP]
        )
        width = max([x + w for x, _, w, _ in positions.values()] + [_POOL_LEFT]) + 30
        width = max([width] + [nx + _NOTE_W + 30 for _, _, _, nx, _, _, _ in overlays])
        height = extent + 30
        shape = ET.Element(
            _q("bpmndi", "BPMNShape"), {"id": make_id(pool_id, "di"), "bpmnElement": pool_id}
        )
        _bounds(shape, 0, offset, width, height)
        plane_items.append(shape)
        for node in level["nodes"]:
            x, y, w, h = positions[node["id"]]
            shape = ET.Element(
                _q("bpmndi", "BPMNShape"),
                {"id": make_id(node_ids[node["id"]], "di"), "bpmnElement": node_ids[node["id"]]},
            )
            _bounds(shape, x, y + offset, w, h)
            plane_items.append(shape)
        for edge in level["edges"]:
            shape = ET.Element(
                _q("bpmndi", "BPMNEdge"),
                {"id": make_id(edge_ids[edge["id"]], "di"), "bpmnElement": edge_ids[edge["id"]]},
            )
            for x, y in waypoints[edge["id"]]:
                ET.SubElement(shape, _q("di", "waypoint"), {"x": str(x), "y": str(y + offset)})
            plane_items.append(shape)
        for _, note_id, link_id, nx, ny, node_top, centre in overlays:
            shape = ET.Element(
                _q("bpmndi", "BPMNShape"),
                {"id": make_id(note_id, "di"), "bpmnElement": note_id},
            )
            _bounds(shape, nx, ny + offset, _NOTE_W, _NOTE_H)
            plane_items.append(shape)
            shape = ET.Element(
                _q("bpmndi", "BPMNEdge"),
                {"id": make_id(link_id, "di"), "bpmnElement": link_id},
            )
            for point_y in (ny + _NOTE_H, node_top):
                ET.SubElement(
                    shape,
                    _q("di", "waypoint"),
                    {"x": str(centre), "y": str(point_y + offset)},
                )
            plane_items.append(shape)
        offset += height + _POOL_GAP
    root.extend(processes)
    diagram = ET.SubElement(root, _q("bpmndi", "BPMNDiagram"), {"id": make_id("diagram")})
    plane = ET.SubElement(
        diagram,
        _q("bpmndi", "BPMNPlane"),
        {"id": plane_id, "bpmnElement": collaboration.get("id", "")},
    )
    plane.extend(plane_items)
    ET.indent(root)
    body = ET.tostring(root, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + body


def _bounds(shape: ET.Element, x: int, y: int, w: int, h: int) -> None:
    ET.SubElement(
        shape,
        _q("dc", "Bounds"),
        {"x": str(x), "y": str(y), "width": str(w), "height": str(h)},
    )


def render(doc: dict, fmt: str) -> str:
    """Render a document without changing it or accessing external state."""
    if fmt == "json":
        return json.dumps(doc, indent=2, sort_keys=False)
    renderers = {"text": _text, "mermaid": _mermaid, "dot": _dot, "bpmn": _bpmn}
    if fmt not in renderers:
        raise ValueError(f"unknown flow format: {fmt}")
    return renderers[fmt](doc)
