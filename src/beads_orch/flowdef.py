"""Read-only description of orch's ticket, change and configured pipeline flows."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace

from .platform import hooks
from .platform.config import Config


@dataclass(frozen=True)
class Node:
    id: str
    type: str
    actor: str
    label: str
    code: str | None
    sublevel: str | None = None


@dataclass(frozen=True)
class Edge:
    frm: str
    to: str
    label: str
    condition: str
    guards: tuple[str, ...] = ()
    moves: str | None = None
    bound: str | None = None


@dataclass(frozen=True)
class Bound:
    id: str
    key: str | None
    default: int
    code: str | None


@dataclass(frozen=True)
class Guard:
    id: str
    label: str
    code: str


@dataclass(frozen=True)
class Level:
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]


GUARDS = (
    Guard("base-check", "base check", "gitops.ensure_base"),
    Guard("merge-gate", "merge gate", "app.gate.run_gate"),
    Guard("approval", "approval", "gitops.hold_for_approval"),
    Guard("merge-into", "merge into", "adapters.git.GitVcs"),
    Guard("release-gate", "release gate", "app.gate.release_gate"),
)
BOUNDS = (
    Bound("attempts", "general.max_attempts", 2, "kinds.process_work"),
    Bound("review-rounds", "general.max_review_rounds", 2, "kinds.process_review"),
    Bound("replans", "general.max_replans", 1, "kinds.process_replan"),
    Bound("sendbacks", "general.max_sendbacks", 3, "gitops.send_back"),
    Bound("conflict-sendbacks", "general.max_conflict_sendbacks", 3, "gitops.send_back"),
    # No orch.toml key: the value is the number of configured roles (ADR-0144 Decision 4).
    Bound("escalations", None, 0, None),
)
_BASE_GUARDS = ("base-check", "merge-gate", "approval", "merge-into")
_INTEGRATION_GUARDS = ("base-check", "merge-gate", "merge-into")
_RELEASE_GUARDS = ("release-gate", "merge-into")

TICKET = Level(
    nodes=(
        Node("start", "start", "orch", "start", "loop.next_ticket"),
        Node(
            "dispatch",
            "task",
            "orch",
            "dispatch (stays when no tool, worktree or claim is possible)",
            "gitops.ticket_worktree",
        ),
        Node(
            "implement",
            "task",
            "agent",
            "implement (stays when the provider is unavailable, an answer or fix is awaited, "
            "or a run was interrupted)",
            "agents.run_agent",
        ),
        Node("post-run-checks", "task", "orch", "post-run checks", "kinds.process_work"),
        Node("attempt-gate", "gate", "orch", "attempt gate", "app.gate.run_gate"),
        Node("replan", "task", "agent", "replan", "kinds.process_replan"),
        Node(
            "review",
            "task",
            "agent",
            "review (stays when no tool is chosen or the provider is unavailable)",
            "kinds.process_review",
            "review",
        ),
        Node("approval", "gate", "orch", "approval", "gitops.hold_for_approval"),
        Node("human-approval", "wait", "human", "human approval", "cli.cmd_approve"),
        Node(
            "merge",
            "task",
            "orch",
            "merge (stays while the target moved, a change is not ready or a shared fix is ahead)",
            "gitops.do_merge",
        ),
        Node("needs-human", "wait", "human", "needs human", "gitops.needs_human"),
        Node("merged", "end", "orch", "merged", "gitops.do_merge"),
        Node("closed", "end", "human", "closed", None),
    ),
    edges=(
        Edge("start", "dispatch", "ready", "ticket selected"),
        Edge("dispatch", "implement", "dispatched", "worktree ready"),
        Edge(
            "dispatch",
            "needs-human",
            "cannot run",
            "no usable tool fits the prompt, or its size cannot be estimated",
        ),
        Edge("implement", "post-run-checks", "done", "agent returned"),
        Edge("implement", "attempt-gate", "failed", "run failed or returned no done result"),
        Edge(
            "implement",
            "needs-human",
            "cannot run",
            "environment or tool failure, or prompt core over budget after the claim",
        ),
        Edge("implement", "replan", "questions routed", "question routing chose the replan"),
        Edge("post-run-checks", "attempt-gate", "checked", "post-run checks passed"),
        Edge(
            "post-run-checks",
            "attempt-gate",
            "failed",
            "invalid decision, unresolved base merge or no change after a send-back",
        ),
        Edge(
            "post-run-checks",
            "implement",
            "base conflict",
            "send-back",
            bound="conflict-sendbacks",
        ),
        Edge(
            "post-run-checks",
            "needs-human",
            "conflicts used up",
            "conflict send-back limit reached",
        ),
        Edge(
            "post-run-checks",
            "implement",
            "target red",
            "no change after a send-back and the target is red through the same tests",
            bound="sendbacks",
        ),
        Edge("attempt-gate", "implement", "red", "gate failed (code)", bound="attempts"),
        Edge(
            "attempt-gate",
            "implement",
            "escalated",
            "attempt limit reached, escalated to another role",
            bound="escalations",
        ),
        Edge(
            "attempt-gate",
            "replan",
            "attempts used up",
            "attempt limit reached, escalated to a replan role",
            bound="replans",
        ),
        Edge("attempt-gate", "needs-human", "replans used up or env failure", "cannot retry"),
        Edge("attempt-gate", "closed", "no change", "green branch changes nothing over its base"),
        Edge("replan", "closed", "sub-tickets carry the work", "replan complete"),
        Edge(
            "replan",
            "replan",
            "replanned",
            "replan run created its tickets",
            bound="replans",
        ),
        Edge("attempt-gate", "review", "green", "gate passed or run_tests = false"),
        Edge("attempt-gate", "approval", "no review_role", "no review role configured"),
        Edge(
            "review",
            "implement",
            "changes_requested",
            "review requests changes",
            bound="review-rounds",
        ),
        Edge(
            "review",
            "implement",
            "base conflict",
            "send-back before review",
            bound="conflict-sendbacks",
        ),
        Edge(
            "review",
            "implement",
            "escalated",
            "review rounds used up, escalated to another role",
            bound="escalations",
        ),
        Edge("review", "replan", "rounds used up", "review rounds used up, escalated to a replan"),
        Edge("review", "needs-human", "conflicts used up", "conflict send-back limit reached"),
        Edge("review", "needs-human", "rounds used up", "no escalation applies"),
        Edge("review", "approval", "approved", "review approved"),
        Edge(
            "approval",
            "merge",
            "no human needed",
            "approval off in config, clear policy decision, or integration member",
        ),
        Edge("approval", "human-approval", "human needed", "approval required"),
        Edge("human-approval", "merge", "orch approve", "human approved"),
        Edge("merge", "implement", "send-back", "red merge gate", bound="sendbacks"),
        Edge("merge", "implement", "base conflict", "send-back", bound="conflict-sendbacks"),
        Edge("merge", "needs-human", "send-backs used up", "send-back limit reached"),
        Edge("merge", "needs-human", "conflicts used up", "conflict send-back limit reached"),
        Edge("merge", "merged", "into base", "base branch merge", _BASE_GUARDS, "base"),
        Edge(
            "merge",
            "merged",
            "into integration branch",
            "integration branch merge",
            _INTEGRATION_GUARDS,
            "integration",
        ),
        Edge("needs-human", "dispatch", "label removed", "human unblocked ticket"),
        Edge("needs-human", "dispatch", "attempts reset", "triage answered an attempts stop"),
        Edge("needs-human", "dispatch", "review rounds reset", "triage answered a rounds stop"),
        Edge("needs-human", "closed", "closed", "human closed ticket"),
    ),
)

REVIEW = Level(
    nodes=(
        Node("start", "start", "orch", "start", "kinds.process_review"),
        Node("run", "task", "agent", "run", "kinds.process_review"),
        Node("needs-human", "wait", "human", "needs human", "gitops.needs_human"),
        Node("approved", "end", "orch", "approved", "kinds.process_review"),
        Node("changes-requested", "end", "orch", "changes requested", "kinds.process_review"),
        Node("closed", "end", "human", "closed", None),
    ),
    edges=(
        Edge("start", "run", "dispatched", "claimed, the reviewer runs"),
        Edge("start", "closed", "base conflict", "reviewed branch conflicts with its base"),
        Edge("start", "needs-human", "cannot run", "no usable tool fits the review prompt"),
        Edge("run", "run", "failed", "review run failed", bound="attempts"),
        Edge("run", "needs-human", "attempts used up", "attempt limit reached"),
        Edge("run", "needs-human", "cannot run", "environment or tool failure of the run"),
        Edge("run", "closed", "base conflict", "base conflict before the run, on a retry"),
        Edge("run", "approved", "approved", "review approved"),
        Edge("run", "changes-requested", "changes requested", "review requests changes"),
        Edge("needs-human", "run", "label removed", "human unblocked review"),
        Edge("needs-human", "closed", "closed", "human closed review"),
    ),
)

CHANGE = Level(
    nodes=(
        Node("start", "start", "orch", "start", "pipeline._propose"),
        Node("propose", "task", "agent", "propose", "kinds.process_work"),
        Node("approve-proposal", "wait", "human", "approve proposal", "pipeline._approve_proposal"),
        Node("proposal-merge", "task", "orch", "proposal merge", "gitops.do_merge"),
        Node("plan", "task", "agent", "plan", "kinds.process_plan"),
        Node("tickets", "task", "agent", "tickets", "kinds.process_work", "ticket"),
        Node("replan", "task", "agent", "replan", "kinds.process_replan"),
        Node("security-review", "task", "orch", "security review", "specs.sync_specs"),
        Node("archive", "task", "orch", "archive", "archive.process_archive", "archive"),
        Node("change-merge", "task", "orch", "change merge", "gitops.do_merge"),
        Node("done", "end", "orch", "done", "specs.sync_specs"),
    ),
    edges=(
        Edge("start", "propose", "start", "proposal requested"),
        Edge(
            "propose", "approve-proposal", "approval configured", "approve-proposal step configured"
        ),
        Edge("propose", "proposal-merge", "no approval step", "approve-proposal step absent"),
        Edge("approve-proposal", "proposal-merge", "approved", "proposal approved"),
        Edge("proposal-merge", "plan", "into base", "proposal merged", _BASE_GUARDS, "base"),
        Edge("plan", "tickets", "planned", "plan run created the tickets"),
        Edge("tickets", "replan", "replan", "replan required", bound="replans"),
        Edge("done", "replan", "revised", "finished change planned again", bound="replans"),
        Edge("replan", "tickets", "replanned", "replacement tickets created"),
        Edge("tickets", "archive", "done", "tickets complete, no security review due"),
        Edge(
            "tickets",
            "security-review",
            "done",
            "tickets complete, security review due",
        ),
        Edge(
            "tickets",
            "change-merge",
            "done",
            "tickets complete, no archive, no security review due, integration branch configured",
        ),
        Edge("tickets", "done", "done", "tickets complete, no archive, no integration branch"),
        Edge("tickets", "done", "merged", "mini change epic merged"),
        Edge("tickets", "done", "epic closed", "mini change epic closed"),
        Edge("security-review", "archive", "approved", "review approved, OpenSpec change"),
        Edge("security-review", "change-merge", "approved", "review approved, no archive"),
        Edge(
            "security-review",
            "security-review",
            "changes requested",
            "a new round after the fixes",
            bound="review-rounds",
        ),
        Edge("archive", "change-merge", "integration branch", "integration branch configured"),
        Edge("archive", "done", "no integration branch", "integration branch absent"),
        Edge(
            "change-merge",
            "done",
            "into base",
            "change merged",
            _BASE_GUARDS,
            "base",
        ),
    ),
)

ARCHIVE = Level(
    nodes=(
        Node("start", "start", "orch", "start", "archive.process_archive"),
        Node("run", "task", "orch", "run", "archive.process_archive"),
        Node("merge", "task", "orch", "merge", "gitops.do_merge"),
        Node("needs-human", "wait", "human", "needs human", "gitops.needs_human"),
        Node("archived", "end", "orch", "archived", "gitops.do_merge"),
        Node("closed", "end", "human", "closed", None),
    ),
    edges=(
        Edge("start", "run", "dispatched", "worktree and claim ready"),
        Edge("start", "needs-human", "cannot run", "no Spec line for the repo, or invalid name"),
        Edge("run", "merge", "archived", "archive CLI ok and validation passed"),
        Edge("run", "needs-human", "failed", "archive CLI, a check or the validation failed"),
        Edge(
            "merge",
            "run",
            "sent back",
            "archive ticket sent back, branch dropped",
            bound="sendbacks",
        ),
        Edge("merge", "archived", "merged", "archive ticket merged"),
        Edge("needs-human", "start", "label removed", "human unblocked archive ticket"),
        Edge("needs-human", "closed", "closed", "human closed archive ticket"),
    ),
)

#: Entry nodes of the levels whose engine machine holds only the edges reachable from them
#: (ADR-0161 Decision 2); the edges out of the other start nodes stay in the document only.
ENTRIES: dict[str, tuple[str, ...]] = {"change": ("plan", "tickets"), "archive": ("start",)}


def engine_edges(name: str) -> tuple[Edge, ...]:
    """The edges of level `name` reachable from its entry nodes (all edges without entries)."""
    level = {"ticket": TICKET, "change": CHANGE, "review": REVIEW, "archive": ARCHIVE}[name]
    entries = ENTRIES.get(name)
    if entries is None:
        return level.edges
    seen: set[str] = set()
    pending = list(entries)
    while pending:
        node = pending.pop()
        if node not in seen:
            seen.add(node)
            pending.extend(e.to for e in level.edges if e.frm == node)
    return tuple(e for e in level.edges if e.frm in seen)


STEP_TEMPLATES = {
    "close-candidates": Node(
        "close-candidates", "task", "orch", "close candidates", "pipeline._close_candidates"
    ),
    "release": Node("release", "task", "orch", "release", "pipeline._release"),
    "follow-up": Node("follow-up", "task", "orch", "follow up", "pipeline._follow_up"),
    "restart-self": Node("restart-self", "task", "orch", "restart self", "pipeline._restart_self"),
    "propose": Node("propose", "task", "orch", "propose", "pipeline._propose", "change"),
    "approve-proposal": Node(
        "approve-proposal", "wait", "human", "approve proposal", "pipeline._approve_proposal"
    ),
    "plan": Node("plan", "task", "orch", "plan", "pipeline._plan", "change"),
    "command:": Node("command:", "task", "orch", "command", "pipeline._command"),
    "human:": Node("human:", "wait", "human", "human", "pipeline._human"),
}


@dataclass(frozen=True)
class Definition:
    step_templates: tuple[tuple[str, Node], ...]
    levels: tuple[Level, ...]
    bounds: tuple[Bound, ...]
    guards: tuple[Guard, ...]


DEFINITION = Definition(
    tuple(STEP_TEMPLATES.items()), (TICKET, CHANGE, REVIEW, ARCHIVE), BOUNDS, GUARDS
)


def drift(definition: Definition | None = None) -> list[str]:
    """Name mismatches between the descriptive flow and its implementation (REQ-400)."""
    import importlib
    import re
    import tomllib
    from importlib.resources import files

    # Register the built-ins only when checking drift, never when building a document.
    importlib.import_module("beads_orch.pipeline")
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


def _shape(
    value: object, fields: dict[str, tuple[type, ...]], where: str, problems: list[str]
) -> dict | None:
    """Check required fields before using any untrusted value in graph operations."""
    if not isinstance(value, dict):
        problems.append(f"{where}: expected an object")
        return None
    valid = True
    for key, types in fields.items():
        if key not in value:
            problems.append(f"{where}: missing {key}")
            valid = False
        elif not isinstance(value[key], types) or (int in types and isinstance(value[key], bool)):
            problems.append(f"{where}: invalid {key} type")
            valid = False
    return value if valid else None


def _records(
    value: list, fields: dict[str, tuple[type, ...]], where: str, problems: list[str]
) -> list[dict]:
    records = []
    ids: set[str] = set()
    for index, item in enumerate(value):
        name = f"{where} #{index + 1}"
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            name = f"{where} {item['id']}"
        record = _shape(item, fields, name, problems)
        if record is None:
            continue
        if "id" in fields:
            identifier = record["id"]
            if not identifier:
                problems.append(f"{name}: empty id")
            if identifier in ids:
                problems.append(f"{name}: duplicate id")
            ids.add(identifier)
        records.append(record)
    return records


def _choices(record: dict, key: str, choices: tuple, where: str, problems: list[str]) -> None:
    if record[key] not in choices:
        problems.append(f"{where}: invalid {key} {record[key]!r}")


def _reachable(starts: list[str], graph: dict[str, list[str]]) -> set[str]:
    seen: set[str] = set()
    pending = list(starts)
    while pending:
        node = pending.pop()
        if node not in seen:
            seen.add(node)
            pending.extend(graph[node])
    return seen


def _cyclic_components(graph: dict[str, list[str]]) -> list[set[str]]:
    """Iterative Tarjan, with separate DFS frames and component membership stack."""
    indices: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    active: set[str] = set()
    cycles = []
    for root in graph:
        if root in indices:
            continue
        indices[root] = low[root] = len(indices)
        stack.append(root)
        active.add(root)
        frames = [(root, iter(graph[root]))]
        while frames:
            node, children = frames[-1]
            child = next(children, None)
            if child is not None:
                if child not in indices:
                    indices[child] = low[child] = len(indices)
                    stack.append(child)
                    active.add(child)
                    frames.append((child, iter(graph[child])))
                elif child in active:
                    low[node] = min(low[node], indices[child])
                continue
            frames.pop()
            if frames:
                parent = frames[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == indices[node]:
                component = set()
                while True:
                    member = stack.pop()
                    active.remove(member)
                    component.add(member)
                    if member == node:
                        break
                if len(component) > 1 or node in graph[node]:
                    cycles.append(component)
    return cycles


def _validate_level(level: dict, problems: list[str]) -> set[str]:
    name = level["level"]
    text = (str,)
    nullable_text = (str, type(None))
    nodes = _records(
        level["nodes"],
        dict(
            id=text, type=text, actor=text, label=text, code=nullable_text, sublevel=nullable_text
        ),
        f"{name}: node",
        problems,
    )
    edges = _records(
        level["edges"],
        {
            "id": text,
            "from": text,
            "to": text,
            "label": text,
            "condition": text,
            "guards": (list,),
            "moves": nullable_text,
            "bound": nullable_text,
        },
        f"{name}: edge",
        problems,
    )
    bounds = _records(
        level["bounds"],
        dict(id=text, key=nullable_text, value=(int,), default=(int,)),
        f"{name}: bound",
        problems,
    )
    guards = _records(
        level["guards"],
        dict(id=text, label=text, code=text),
        f"{name}: guard",
        problems,
    )
    node_ids = {node["id"] for node in nodes}
    bound_ids = {bound["id"] for bound in bounds}
    guard_ids = {guard["id"] for guard in guards}
    graph: dict[str, list[str]] = {node: [] for node in node_ids}
    reverse: dict[str, list[str]] = {node: [] for node in node_ids}
    # REQ-402 applies to every cycle: take components after removing human nodes
    # and bounded edges, rather than accepting a larger SCC containing either.
    reduced: dict[str, list[str]] = {node["id"]: [] for node in nodes if node["actor"] != "human"}
    for node in nodes:
        where = f"{name}: node {node['id']}"
        _choices(node, "type", ("start", "end", "task", "gate", "wait"), where, problems)
        _choices(node, "actor", ("orch", "agent", "human"), where, problems)
    required = {
        "base": _BASE_GUARDS,
        "integration": _INTEGRATION_GUARDS,
        "release": _RELEASE_GUARDS,
    }
    for edge in edges:
        where = f"{name}: edge {edge['id']}"
        _choices(edge, "moves", (None, "base", "integration", "release"), where, problems)
        expected_id = f"{edge['from']}>{edge['to']}:{edge['label']}"
        if edge["id"] != expected_id:
            problems.append(f"{where}: id must be {expected_id}")
        for end in ("from", "to"):
            if edge[end] not in node_ids:
                problems.append(f"{where}: unknown {end} node {edge[end]}")
        if edge["bound"] is not None and edge["bound"] not in bound_ids:
            problems.append(f"{where}: unknown bound {edge['bound']}")
        carried = set()
        for guard in edge["guards"]:
            if not isinstance(guard, str):
                problems.append(f"{where}: invalid guard type")
            else:
                carried.add(guard)
                if guard not in guard_ids:
                    problems.append(f"{where}: unknown guard {guard}")
        for guard in required.get(edge["moves"], ()):
            if guard not in carried:
                problems.append(f"{where}: moves {edge['moves']} needs guard {guard}")
        frm, to = edge["from"], edge["to"]
        if frm in graph and to in graph:
            graph[frm].append(to)
            reverse[to].append(frm)
            if not edge["bound"] and frm in reduced and to in reduced:
                reduced[frm].append(to)
    starts = [node["id"] for node in nodes if node["type"] == "start"]
    ends = [node["id"] for node in nodes if node["type"] == "end"]
    if len(starts) != 1:
        problems.append(
            f"{name}: expected exactly one start node, found {len(starts)} ({', '.join(starts)})"
        )
    if not ends:
        problems.append(f"{name}: no end node")
    reached = _reachable(starts, graph)
    finishing = _reachable(ends, reverse)
    for node in dict.fromkeys(node["id"] for node in nodes):
        if node not in reached:
            problems.append(f"{name}: node {node} is unreachable from start")
        if node not in finishing:
            problems.append(f"{name}: node {node} has no path to an end")
    for component in _cyclic_components(reduced):
        ordered = ", ".join(node for node in reduced if node in component)
        problems.append(f"{name}: cycle {ordered} has no bound or human node")
    return {f"{name}:{node}" for node in node_ids}


def _overlay(
    instance: dict,
    where: str,
    steps: set[str],
    ticket_bounds: set[str],
    problems: list[str],
) -> None:
    """Validate optional instance data before consumers use it as an overlay."""
    if "role" in instance and not isinstance(instance["role"], (str, type(None))):
        problems.append(f"{where}: role: invalid value {instance['role']!r}")
    if "loops" in instance:
        loops = instance["loops"]
        if not isinstance(loops, dict):
            problems.append(f"{where}: loops: expected an object, got {loops!r}")
        else:
            for bound, count in loops.items():
                if not isinstance(bound, str) or bound not in ticket_bounds:
                    problems.append(f"{where}: loops: unknown bound {bound}")
                if type(count) is not int or count < 0:
                    problems.append(f"{where}: loops: {bound}: not an integer >= 0: {count!r}")
    if "path" in instance:
        path = instance["path"]
        if not isinstance(path, list):
            problems.append(f"{where}: path: expected a list, got {path!r}")
        else:
            for index, value in enumerate(path, 1):
                location = f"{where}: path #{index}"
                record = _shape(
                    value,
                    dict(
                        step=(str,),
                        start=(str,),
                        end=(str,),
                        outcome=(str,),
                        duration_s=(int, float),
                    ),
                    location,
                    problems,
                )
                if record is None:
                    continue
                if record["step"] not in steps:
                    problems.append(f"{location}: unknown step {record['step']}")
                duration = record["duration_s"]
                if duration < 0 or (isinstance(duration, float) and not math.isfinite(duration)):
                    problems.append(
                        f"{location}: duration_s: not a finite number >= 0: {duration!r}"
                    )
    if "queue" in instance:
        queue = instance["queue"]
        if type(queue) is not int or queue < 1:
            problems.append(f"{where}: queue: not an integer >= 1: {queue!r}")


def validate(doc: object) -> list[str]:
    """Report shape, graph safety and instance-link problems without executing a flow."""
    problems: list[str] = []
    text = (str,)
    document = _shape(
        doc,
        dict(
            schema=text, v=(int,), repo=text, levels=(list,), instances=(list,), relations=(list,)
        ),
        "document",
        problems,
    )
    if document is None:
        return problems
    _choices(document, "schema", ("orch-flow",), "document", problems)
    _choices(document, "v", (1,), "document", problems)
    steps: set[str] = set()
    ticket_bounds: set[str] = set()
    names: set[str] = set()
    for index, value in enumerate(document["levels"]):
        where = f"level #{index + 1}"
        if isinstance(value, dict) and isinstance(value.get("level"), str):
            where = value["level"]
        level = _shape(
            value,
            dict(level=text, nodes=(list,), edges=(list,), bounds=(list,), guards=(list,)),
            where,
            problems,
        )
        if level is None:
            continue
        if level["level"] in names:
            problems.append(f"{level['level']}: duplicate level")
        names.add(level["level"])
        steps.update(_validate_level(level, problems))
        if level["level"] == "ticket":
            ticket_bounds.update(
                bound["id"]
                for bound in level["bounds"]
                if isinstance(bound, dict) and isinstance(bound.get("id"), str)
            )
    instances = _records(
        document["instances"],
        dict(id=text, kind=text, repo=text, title=text, status=text, step=text),
        "instance",
        problems,
    )
    instance_ids = {instance["id"] for instance in instances}
    for instance in instances:
        where = f"instance {instance['id']}"
        _choices(
            instance,
            "kind",
            ("ticket", "change", "review", "question", "work-package"),
            where,
            problems,
        )
        if instance["step"] not in steps:
            problems.append(f"{where}: unknown step {instance['step']}")
        _overlay(instance, where, steps, ticket_bounds, problems)
    relations = _records(
        document["relations"],
        {"from": text, "to": text, "rel": text},
        "relation",
        problems,
    )
    for relation in relations:
        for end in ("from", "to"):
            if relation[end] not in instance_ids:
                problems.append(
                    f"relation {relation['from']} -> {relation['to']}: "
                    f"unknown instance {relation[end]}"
                )
    return problems
