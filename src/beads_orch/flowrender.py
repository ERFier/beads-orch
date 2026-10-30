"""Pure renderers for orch-flow documents (ADR-0080)."""

from __future__ import annotations

import json
import re

from .flow import one_line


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


def _text(doc: dict) -> str:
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


def render(doc: dict, fmt: str) -> str:
    """Render a document without changing it or accessing external state."""
    if fmt == "json":
        return json.dumps(doc, indent=2, sort_keys=False)
    renderers = {"text": _text, "mermaid": _mermaid, "dot": _dot}
    # BPMN dispatch belongs here when its renderer is added.
    if fmt not in renderers:
        raise ValueError(f"unknown flow format: {fmt}")
    return renderers[fmt](doc)
