"""Read-only description of orch's ticket, change and configured pipeline flows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, replace

from ..core.flowdef import (
    _RELEASE_GUARDS,
    ARCHIVE,
    BOUNDS,
    CHANGE,
    DEFINITION,
    GUARDS,
    REVIEW,
    STEP_TEMPLATES,
    TICKET,
    Definition,
    Edge,
    Level,
    Node,
)
from ..platform import hooks
from ..platform.config import Config


def drift(definition: Definition | None = None) -> list[str]:
    """Name mismatches between the descriptive flow and its implementation (REQ-400)."""
    import importlib
    import re
    import tomllib
    from importlib.resources import files

    # Register the built-ins only when checking drift, never when building a document.
    importlib.import_module("beads_orch.app.pipeline.run")
    if definition is None:
        definition = DEFINITION
    problems: list[str] = []
    template_kinds = {kind for kind, _ in definition.step_templates}
    for kind in sorted(hooks.BUILTIN_STEP_KINDS - template_kinds):
        problems.append(f"step kind {kind}: missing pipeline step template")
    for kind in sorted(template_kinds - hooks.BUILTIN_STEP_KINDS):
        problems.append(f"step kind {kind}: template names no built-in step kind")

    # The flow engine runs every level; their code references are checked by the effect tables
    # (`app.ticketflow.EFFECTS`, `app.changeflow.EFFECTS`), not here.
    nodes = [node for _, node in definition.step_templates]
    references = {node.code for node in nodes if node.code is not None}
    references.update(bound.code for bound in definition.bounds if bound.code is not None)
    references.update(guard.code for guard in definition.guards)
    for reference in sorted(references):
        module_name, _, name = reference.rpartition(".")
        try:
            getattr(importlib.import_module(f"beads_orch.{module_name}"), name)
        except (ImportError, AttributeError, ValueError) as exc:
            problems.append(f"code {reference}: cannot resolve ({exc})")

    # The init template contains placeholders, so parse assignments individually,
    # including commented defaults, rather than loading the whole file as TOML.
    template = files("beads_orch").joinpath("templates", "orch.toml").read_text(encoding="utf-8")
    section = ""
    defaults: dict[str, object] = {}
    for line in template.splitlines():
        line = line.strip()
        if line.startswith("# "):
            line = line[2:].strip()
        table = re.fullmatch(r"\[([\w.]+)\]\s*(?:#.*)?", line)
        if table:
            section = table[1]
            continue
        assignment = re.match(r"([\w-]+)\s*=\s*(.*)", line)
        if assignment:
            key, value = assignment.groups()
            try:
                defaults[f"{section}.{key}"] = tomllib.loads(f"value = {value}")["value"]
            except tomllib.TOMLDecodeError:
                continue

    for bound in definition.bounds:
        if bound.key is None:
            continue
        if bound.code is None:
            problems.append(f"bound {bound.key}: missing code reference")
        if bound.key not in defaults:
            problems.append(f"bound {bound.key}: missing from templates/orch.toml")
        elif bound.default != defaults[bound.key]:
            problems.append(
                f"bound {bound.key}: default {bound.default!r} differs from "
                f"templates/orch.toml value {defaults[bound.key]!r}"
            )
    return problems


def _kind_key(step: str) -> str | None:
    # Builtins are named too: flowdef renders before pipeline.py has registered them.
    return hooks.step_kind_key(step, hooks.BUILTIN_STEP_KINDS | hooks.STEP_KINDS.keys())


def _pipeline(cfg: Config, db: str) -> Level:
    start = Node("start", "start", "orch", "finished change queued", None)
    end = Node("done", "end", "orch", "done", None)
    if db not in cfg.pipelines:
        return Level((start, end), (Edge("start", "done", f"no [repos.{db}.pipeline] table", ""),))
    steps = cfg.pipelines[db]["steps"]
    nodes = [start]
    edges = [Edge("start", f"1-{steps[0]}", "start", "pipeline queued")]
    for n, step in enumerate(steps, 1):
        node_id = f"{n}-{step}"
        next_id = f"{n + 1}-{steps[n]}" if n < len(steps) else "done"
        kind = _kind_key(step)
        template = STEP_TEMPLATES.get(kind) if kind is not None else None
        if template is None:
            label = step if kind is not None else f"{step} (unknown step kind)"
            node = Node(node_id, "task", "orch", label, None)
        else:
            node = replace(template, id=node_id, label=step)
        nodes.extend((node, Node(f"hold-{n}", "wait", "human", f"hold {step}", None)))
        edges.extend(
            (
                Edge(
                    node_id,
                    next_id,
                    "done",
                    "step completed",
                    _RELEASE_GUARDS if kind == "release" else (),
                    "release" if kind == "release" else None,
                ),
                Edge(node_id, f"hold-{n}", "fail", "step failed"),
                Edge(f"hold-{n}", node_id, "resume", "human resumed step"),
                Edge(f"hold-{n}", next_id, "skip", "human skipped step"),
            )
        )
    return Level(tuple([*nodes, end]), tuple(edges))


def _document_level(name: str, level: Level, cfg: Config) -> dict:
    bound_ids = {edge.bound for edge in level.edges}
    guard_ids = {guard for edge in level.edges for guard in edge.guards}
    return {
        "level": name,
        "nodes": [asdict(node) for node in level.nodes],
        "edges": [
            {
                "id": f"{edge.frm}>{edge.to}:{edge.label}",
                "from": edge.frm,
                "to": edge.to,
                "label": edge.label,
                "condition": edge.condition,
                "guards": list(edge.guards),
                "moves": edge.moves,
                "bound": edge.bound,
            }
            for edge in level.edges
        ],
        "bounds": [
            {
                "id": bound.id,
                "key": bound.key,
                "value": cfg.general.get(bound.key.removeprefix("general."), bound.default)
                if bound.key is not None
                else len(cfg.roles)
                if bound.id == "escalations"
                else bound.default,
                "default": bound.default,
            }
            for bound in BOUNDS
            if bound.id in bound_ids
        ],
        "guards": [asdict(guard) for guard in GUARDS if guard.id in guard_ids],
    }


def build(cfg: Config, db: str, levels: Sequence[str] | None = None) -> dict:
    """Build an orch-flow v1 document for one repo without running any flow code."""
    definitions = {
        "pipeline": _pipeline(cfg, db),
        "change": CHANGE,
        "ticket": TICKET,
        "review": REVIEW,
        "archive": ARCHIVE,
    }
    return {
        "schema": "orch-flow",
        "v": 1,
        "repo": db,
        "levels": [
            _document_level(name, definition, cfg)
            for name, definition in definitions.items()
            if levels is None or name in levels
        ],
        "instances": [],
        "relations": [],
    }
