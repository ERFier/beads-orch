"""Read-only description of orch's ticket, change and configured pipeline flows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace

from . import hooks
from .config import Config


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
    Guard("merge-gate", "merge gate", "gitops.run_gate"),
    Guard("approval", "approval", "gitops.hold_for_approval"),
    Guard("merge-into", "merge into", "gitops.merge_into"),
    Guard("release-gate", "release gate", "gitops.release_gate"),
)
BOUNDS = (
    Bound("attempts", "general.max_attempts", 2, "kinds.process_work"),
    Bound("review-rounds", "general.max_review_rounds", 2, "kinds.process_review"),
    Bound("replans", "general.max_replans", 1, "kinds.process_replan"),
    Bound("sendbacks", "general.max_sendbacks", 3, "gitops.send_back"),
)
_BASE_GUARDS = ("base-check", "merge-gate", "approval", "merge-into")
_INTEGRATION_GUARDS = ("base-check", "merge-gate", "merge-into")
_RELEASE_GUARDS = ("release-gate", "merge-into")

TICKET = Level(
    nodes=(
        Node("start", "start", "orch", "start", "loop.next_ticket"),
        Node("dispatch", "task", "orch", "dispatch", "gitops.ticket_worktree"),
        Node("implement", "task", "agent", "implement", "agents.run_agent"),
        Node("post-run-checks", "task", "orch", "post-run checks", "kinds.process_work"),
        Node("attempt-gate", "gate", "orch", "attempt gate", "gitops.run_gate"),
        Node("replan", "task", "agent", "replan", "kinds.process_replan"),
        Node("review", "task", "agent", "review", "kinds.process_review"),
        Node("approval", "gate", "orch", "approval", "gitops.hold_for_approval"),
        Node("human-approval", "wait", "human", "human approval", "cli.cmd_approve"),
        Node("merge", "task", "orch", "merge", "gitops.do_merge"),
        Node("needs-human", "wait", "human", "needs human", "gitops.needs_human"),
        Node("merged", "end", "orch", "merged", "gitops.do_merge"),
        Node("closed", "end", "human", "closed", None),
    ),
    edges=(
        Edge("start", "dispatch", "ready", "ticket selected"),
        Edge("dispatch", "implement", "dispatched", "worktree ready"),
        Edge("implement", "post-run-checks", "done", "agent returned"),
        Edge("post-run-checks", "attempt-gate", "checked", "post-run checks passed"),
        Edge("post-run-checks", "implement", "base conflict", "send-back", bound="sendbacks"),
        Edge("attempt-gate", "implement", "red", "gate failed (code)", bound="attempts"),
        Edge(
            "attempt-gate", "replan", "attempts used up", "attempt limit reached", bound="replans"
        ),
        Edge("attempt-gate", "needs-human", "replans used up or env failure", "cannot retry"),
        Edge("replan", "closed", "sub-tickets carry the work", "replan complete"),
        Edge("attempt-gate", "review", "green", "gate passed or run_tests = false"),
        Edge("attempt-gate", "approval", "no review_role", "no review role configured"),
        Edge(
            "review",
            "implement",
            "changes_requested",
            "review requests changes",
            bound="review-rounds",
        ),
        Edge("review", "implement", "base conflict", "send-back before review", bound="sendbacks"),
        Edge("review", "needs-human", "rounds used up", "no escalate_to configured"),
        Edge("review", "approval", "approved", "review approved"),
        Edge(
            "approval",
            "merge",
            "no human needed",
            "require_approval = false, clear policy decision, or integration member",
        ),
        Edge("approval", "human-approval", "human needed", "approval required"),
        Edge("human-approval", "merge", "orch approve", "human approved"),
        Edge("merge", "implement", "send-back", "conflict or red merge gate", bound="sendbacks"),
        Edge("merge", "needs-human", "send-backs used up", "send-back limit reached"),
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
        Edge("needs-human", "closed", "closed", "human closed ticket"),
    ),
)

CHANGE = Level(
    nodes=(
        Node("start", "start", "orch", "start", "pipeline._propose"),
        Node("propose", "task", "agent", "propose", "kinds.process_work"),
        Node("approve-proposal", "wait", "human", "approve proposal", "pipeline._approve_proposal"),
        Node("proposal-merge", "task", "orch", "proposal merge", "gitops.do_merge"),
        Node("plan", "task", "agent", "plan", "kinds.process_plan"),
        Node("decisions", "task", "agent", "decisions", "kinds.process_work"),
        Node("tickets", "task", "agent", "tickets", "kinds.process_work", "ticket"),
        Node("replan", "task", "agent", "replan", "kinds.process_replan"),
        Node("archive", "task", "orch", "archive", "archive.process_archive"),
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
        Edge("plan", "decisions", "decisions created", "architecture or security tickets created"),
        Edge("plan", "tickets", "no decisions", "no decision tickets created"),
        Edge("decisions", "tickets", "done", "decisions complete"),
        Edge("tickets", "replan", "replan", "replan required", bound="replans"),
        Edge("replan", "tickets", "replanned", "replacement tickets created"),
        Edge("tickets", "archive", "done", "tickets complete"),
        Edge("archive", "change-merge", "integration branch", "integration branch configured"),
        Edge("archive", "done", "no integration branch", "integration branch absent"),
        Edge(
            "change-merge",
            "done",
            "into integration branch",
            "change merged",
            _INTEGRATION_GUARDS,
            "integration",
        ),
    ),
)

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


def _kind_key(step: str) -> str | None:
    kinds = hooks.BUILTIN_STEP_KINDS | hooks.STEP_KINDS.keys()
    if step in kinds:
        return step
    if ":" in step:
        prefix = step.split(":", 1)[0] + ":"
        if prefix in kinds:
            return prefix
    return None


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
    definitions = {"pipeline": _pipeline(cfg, db), "change": CHANGE, "ticket": TICKET}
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
