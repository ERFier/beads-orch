"""Render the orch-flow document from the read model (ADR-0085, ADR-0143 Decisions 5 and 7).

Every instance, relation and problem comes from `app.readmodel.build`; this module only cuts
text, adds the flow levels and assembles the document (REQ-661). Read-only; ticket text is
untrusted and cut with `core.text.one_line` (REQ-437).
"""

from __future__ import annotations

import contextlib
import sys
from typing import NamedTuple

from .app import flowdef
from .app.readmodel import build
from .core.text import one_line
from .platform.config import C
from .platform.hooks import Feature, register_feature
from .services.flowview import Scope
from .services.readmodel import Need


class Mode(NamedTuple):
    """Selection mode: neither set is live work; `ticket` or `change` narrows it."""

    ticket: str | None = None
    change: str | None = None


def collect(mode: Mode) -> tuple[dict, list[str]]:
    """The orch-flow document of `flowdef.build(C, C.system)` with instances and relations.

    Read-only (Decision 9): no lock, no write. The second value holds one
    `graph: <repo>: <reason>` line per repo whose bd call failed. Raises `LookupError(name)`
    when a ticket or change selects nothing and no repo failed.
    """
    with contextlib.redirect_stdout(sys.stderr):  # util.log and the parsers print to stdout
        rm = build(None, Need.GRAPH | Need.FLOW, scope=Scope(mode.ticket, mode.change))
        doc = flowdef.build(C, C.system)
    view = rm.graph
    instances = []
    for v in view.instances:
        inst: dict = {
            "id": v.id,
            "kind": v.kind,
            "repo": v.repo,
            "title": one_line(v.title),
            "status": one_line(v.status),
            "step": v.step,
            "role": v.role,
        }
        if v.loops is not None:
            inst["loops"] = dict(v.loops)
        if v.path is not None:
            inst["path"] = [dict(p) for p in v.path]
        if v.queue is not None:
            inst["queue"] = v.queue
        instances.append(inst)
    instances.sort(key=lambda i: i["id"])
    rels = {(r.frm, cut, r.to) for r in view.relations if (cut := one_line(r.rel, 40))}
    doc["instances"] = instances
    doc["relations"] = [{"from": a, "rel": b, "to": c} for a, b, c in sorted(rels)]
    return doc, list(rm.problems)


register_feature(
    Feature(
        "flow-graph",
        since="0.49.0",
        keys=(),
        docs="docs/guide/how/flow-graph.md, docs/reference/flow-graph.md",
        summary="orch prints its built-in flow and the live work as a graph",
        default_on=True,
        commands=("flow", "graph"),
    ),
    module=__name__,
)
