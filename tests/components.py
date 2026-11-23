"""The component map of src/beads_orch (ADR-0175 Decision 6, REQ-745, REQ-746).

A component is a set of modules that change and are tested together. Every module of
`src/beads_orch` belongs to exactly one component. A module may import a module of another
component only when that module is a contract module of its own component. Every module of `core`
and `ports` is a contract module. `docs/architecture-target.md` shows the same map under
`<!-- component-map -->`; `tests/unit/test_component_boundaries.py` checks both.

Entries are dotted names under `beads_orch`; a name ending in "." is a package prefix and covers
the package and everything below it.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Component:
    modules: tuple[str, ...]
    contract: tuple[str, ...] = ()
    reasons: Mapping[str, str] = field(default_factory=dict)


COMPONENTS: dict[str, Component] = {
    "core": Component(
        modules=(
            "beads_orch",
            "beads_orch.core.",
            "beads_orch.adapters",
            "beads_orch.app",
            "beads_orch.platform",
            "beads_orch.ports",
            "beads_orch.services",
        ),
        contract=(
            "beads_orch",
            "beads_orch.core.",
            "beads_orch.adapters",
            "beads_orch.app",
            "beads_orch.platform",
            "beads_orch.ports",
            "beads_orch.services",
        ),
        reasons={
            "beads_orch": "the package root: __version__, imported for the version string",
            "beads_orch.adapters": "empty package marker, implied by every import below it",
            "beads_orch.app": "empty package marker, implied by every import below it",
            "beads_orch.platform": "empty package marker, implied by every import below it",
            "beads_orch.ports": "empty package marker, implied by every import below it",
            "beads_orch.services": "empty package marker, implied by every import below it",
        },
    ),
    "foundation": Component(
        modules=(
            "beads_orch.platform.agent_env",
            "beads_orch.platform.config",
            "beads_orch.platform.confkeys",
            "beads_orch.platform.estimates",
            "beads_orch.platform.feature_registry",
            "beads_orch.platform.hooks",
            "beads_orch.platform.instance",
            "beads_orch.platform.layers",
            "beads_orch.platform.schedule",
            "beads_orch.platform.secrets",
            "beads_orch.platform.statelock",
            "beads_orch.platform.util",
        ),
        contract=(
            "beads_orch.platform.agent_env",
            "beads_orch.platform.config",
            "beads_orch.platform.confkeys",
            "beads_orch.platform.estimates",
            "beads_orch.platform.feature_registry",
            "beads_orch.platform.hooks",
            "beads_orch.platform.instance",
            "beads_orch.platform.layers",
            "beads_orch.platform.schedule",
            "beads_orch.platform.secrets",
            "beads_orch.platform.statelock",
            "beads_orch.platform.util",
        ),
        reasons={
            "beads_orch.platform.agent_env": "imported by ops, runner; Shared process restrictions for agent CLI invocations",
            "beads_orch.platform.config": "imported by change, dispatch, gate, git, ops, runner, telemetry, tracker; Workspace configuration: discovery of orch.toml, derived paths, prompt lookup",
            "beads_orch.platform.confkeys": "imported by change, dispatch, gate, git, ops, runner; Configuration key catalog and scope permissions (ADR-0086)",
            "beads_orch.platform.estimates": "imported by telemetry; Run-time estimates from the run journal (ADR-0046), shared by the pool and progress lines",
            "beads_orch.platform.feature_registry": "imported by tracker; The feature registry: descriptors of user configurable features (ADR-0065, ADR-0095)",
            "beads_orch.platform.hooks": "imported by change, dispatch, gate, git, ops, runner, telemetry, tracker; Extension points: ticket kinds, agent strategies and event hooks, plus plugin loading",
            "beads_orch.platform.instance": "imported by dispatch, ops, tracker; orch's instance id in the data directory (ADR-0081)",
            "beads_orch.platform.layers": "imported by gate, ops; Best-effort source locations for layered TOML configuration",
            "beads_orch.platform.schedule": "imported by dispatch, gate, git, ops, runner, telemetry; Machine-local schedule settings and validation",
            "beads_orch.platform.secrets": "imported by change, dispatch, gate, ops, telemetry; Validate and resolve secret references without retaining secret values",
            "beads_orch.platform.statelock": "imported by change, dispatch, gate, telemetry, tracker; The state lock (`state.lock` in the data directory): one writer of orch's state at a time",
            "beads_orch.platform.util": "imported by change, dispatch, gate, git, ops, runner, telemetry, tracker; Logging and subprocess helpers",
        },
    ),
    "tracker": Component(
        modules=(
            "beads_orch.adapters.beads.",
            "beads_orch.store.",
            "beads_orch.ports.tracker",
            "beads_orch.ports.units",
            "beads_orch.ports.outbox",
            "beads_orch.ports.questions",
            "beads_orch.app.shared",
            "beads_orch.app.approval",
            "beads_orch.app.decisions",
            "beads_orch.app.state_text",
            "beads_orch.app.ticketflow",
            "beads_orch.app.questions",
            "beads_orch.services.questions",
            "beads_orch.services.events",
        ),
        contract=(
            "beads_orch.ports.tracker",
            "beads_orch.ports.units",
            "beads_orch.ports.outbox",
            "beads_orch.ports.questions",
            "beads_orch.adapters.beads",
            "beads_orch.adapters.beads.bd",
            "beads_orch.app.approval",
            "beads_orch.app.decisions",
            "beads_orch.app.questions",
            "beads_orch.app.shared",
            "beads_orch.app.state_text",
            "beads_orch.app.ticketflow",
            "beads_orch.services.events",
            "beads_orch.services.questions",
            "beads_orch.store",
            "beads_orch.store._fields",
            "beads_orch.store.changes",
            "beads_orch.store.decisions",
            "beads_orch.store.merges",
            "beads_orch.store.outbox",
            "beads_orch.store.questions",
            "beads_orch.store.ranking",
            "beads_orch.store.runs",
            "beads_orch.store.shared",
            "beads_orch.store.state",
            "beads_orch.store.tickets",
            "beads_orch.store.work_packages",
        ),
        reasons={
            "beads_orch.adapters.beads": "imported by dispatch, git, ops, runner; Beads implementation of the Tracker port; all CLI details stay in beads.py",
            "beads_orch.adapters.beads.bd": "imported by change, dispatch, gate, git, ops, runner, telemetry; Thin wrapper around the `bd` CLI; every repo has its own database",
            "beads_orch.app.approval": "imported by change, dispatch, git, ops, runner; Merge approval policy (ADR-0024): data classes, constants, path classifiers, display helpers",
            "beads_orch.app.decisions": "imported by change, dispatch, git, ops; Decision records (ADR-0074): create, supersede, import and retire the Beads issues",
            "beads_orch.app.questions": "imported by dispatch, ops; The question router's wiring: `QuestionEffects` over the legacy modules (ADR-0136)",
            "beads_orch.app.shared": "imported by dispatch; Adopt and migrate the shared ticket records in Beads (ADR-0081)",
            "beads_orch.app.state_text": "imported by runner; Text built from the state and Beads: pending decisions and memories for prompts",
            "beads_orch.app.ticketflow": "imported by change, dispatch, git, ops; Ticket and review flow composition: decide, run the edge's effect, save, publish (ADR-0144)",
            "beads_orch.services.events": "imported by dispatch; At-most-once domain event delivery (REQ-581..583, ADR-0122)",
            "beads_orch.services.questions": "imported by dispatch, ops; The question router: today's question-routing rules behind ports (ADR-0136 Decision 5)",
            "beads_orch.store": "imported by change, dispatch, git, ops; Store layer of the target architecture (ADR-0119, docs/architecture-target.md)",
            "beads_orch.store._fields": "imported by change; The typed field reader shared by the unit stores (ADR-0124, ADR-0131)",
            "beads_orch.store.changes": "imported by change, dispatch, git, telemetry; Change, bug-batch and mini-change records over the `specs` section of `state.json` (ADR-0131)",
            "beads_orch.store.decisions": "imported by change, git, ops; Decision records (ADR-0074): Beads issues of type `decision` and their registry in the state",
            "beads_orch.store.merges": "imported by git; Merge steps in the `merges` section of state.json, keyed by `str(unit)` (ADR-0140)",
            "beads_orch.store.outbox": "imported by dispatch; The events outbox in the `outbox` section of state.json (REQ-581, REQ-586, ADR-0122)",
            "beads_orch.store.questions": "imported by dispatch, git, ops, runner; Question records over the question folder `C.qdir`, one JSON file per question (ADR-0136)",
            "beads_orch.store.ranking": "imported by change, dispatch, ops; The candidate ranking record over the `candidates` section of `state.json` (ADR-0135)",
            "beads_orch.store.runs": "imported by change, dispatch, git, ops, telemetry; Pipeline and release run records, their requests and release triggers (ADR-0135)",
            "beads_orch.store.shared": "imported by dispatch; The shared ticket record in Beads (ADR-0081): its format and its writer",
            "beads_orch.store.state": "imported by change, dispatch, git, ops, telemetry; Dispatcher state, questions, pending decisions and Beads memories",
            "beads_orch.store.tickets": "imported by change, dispatch, gate, git, ops; Ticket and review records over the sections of `state.json` (ADR-0124)",
            "beads_orch.store.work_packages": "imported by dispatch; Work package records over the `wps` section of `state.json` (ADR-0136)",
        },
    ),
    "git": Component(
        modules=(
            "beads_orch.adapters.git.",
            "beads_orch.ports.vcs",
            "beads_orch.ports.merge",
            "beads_orch.services.merge",
            "beads_orch.app.gitops",
            "beads_orch.app.merge",
        ),
        contract=(
            "beads_orch.ports.vcs",
            "beads_orch.ports.merge",
            "beads_orch.adapters.git",
            "beads_orch.adapters.git.ops",
            "beads_orch.app.gitops",
            "beads_orch.app.merge",
        ),
        reasons={
            "beads_orch.adapters.git": "imported by change, dispatch, gate, ops; Git implementation of the Vcs port and the single branch mover (ADR-0019)",
            "beads_orch.adapters.git.ops": "imported by change, dispatch, gate, ops, runner; Git mechanics of orch: worktrees, base merges, commits, tags, replan refs, review pushes",
            "beads_orch.app.gitops": "imported by change, dispatch, ops, runner, telemetry, tracker; Git: one worktree per ticket, the read-only snapshot, commits, gate and merge",
            "beads_orch.app.merge": "imported by change, dispatch; Ticket merge specs, the `MergeEffects` over `gitops`, and the service wiring (REQ-621)",
        },
    ),
    "gate": Component(
        modules=(
            "beads_orch.ports.gate_runner",
            "beads_orch.services.gate",
            "beads_orch.adapters.gate",
            "beads_orch.adapters.gatebackends",
            "beads_orch.adapters.gatephases",
            "beads_orch.adapters.containers",
            "beads_orch.app.gate",
        ),
        contract=(
            "beads_orch.ports.gate_runner",
            "beads_orch.adapters.containers",
            "beads_orch.adapters.gate",
            "beads_orch.adapters.gatebackends",
            "beads_orch.app.gate",
            "beads_orch.services.gate",
        ),
        reasons={
            "beads_orch.adapters.containers": "imported by dispatch, ops, runner; The container engine: the only module that starts engine or compose programs (ADR-0083)",
            "beads_orch.adapters.gate": "imported by change, git, ops, runner; The gate's stage run and its files: script, data files, stages, reruns, probes (REQ-692)",
            "beads_orch.adapters.gatebackends": "imported by change, git, ops, telemetry; Gate backend interfaces and bounded reading of untrusted backend results",
            "beads_orch.app.gate": "imported by change, dispatch, git, ops, runner; The gate composition: every gate orch starts, from the service's plan and the adapter's run",
            "beads_orch.services.gate": "imported by dispatch, git; The gate policy from given values (ADR-0163 Decision 2, REQ-691)",
        },
    ),
    "telemetry": Component(
        modules=(
            "beads_orch.platform.journal",
            "beads_orch.platform.progress",
            "beads_orch.ports.notifier",
            "beads_orch.adapters.notify",
            "beads_orch.services.admission",
            "beads_orch.app.admission",
            "beads_orch.app.pool",
            "beads_orch.app.budget",
        ),
        contract=(
            "beads_orch.ports.notifier",
            "beads_orch.adapters.notify",
            "beads_orch.app.admission",
            "beads_orch.app.budget",
            "beads_orch.app.pool",
            "beads_orch.platform.journal",
            "beads_orch.platform.progress",
            "beads_orch.services.admission",
        ),
        reasons={
            "beads_orch.adapters.notify": "imported by change, dispatch, gate, git, ops; Notifications: ntfy by default, or any `notify` hook from a plugin",
            "beads_orch.app.admission": "imported by change, dispatch, git, ops; The admission facts of one pass and the drain state (ADR-0138 Decisions 3, 7 and 8)",
            "beads_orch.app.budget": "imported by dispatch, ops; Deterministic, byte-based prompt budgets (ADR-0107)",
            "beads_orch.app.pool": "imported by change, dispatch, git, ops, runner; Worker-pool resource estimates from the run journal (ADR-0046)",
            "beads_orch.platform.journal": "imported by change, dispatch, foundation, gate, git, ops, runner, tracker; Run journal: append-only writer and tolerant reader of `runs.jsonl` (ADR-0022)",
            "beads_orch.platform.progress": "imported by change, dispatch, gate, ops, runner; Best-effort phase progress, journal estimates and local activity publication",
            "beads_orch.services.admission": "imported by change, dispatch, git, ops; The admission manager: every rule that decides whether a unit or a job may start (ADR-0138)",
        },
    ),
    "runner": Component(
        modules=(
            "beads_orch.ports.agent_runner",
            "beads_orch.adapters.agents",
            "beads_orch.adapters.strategies",
            "beads_orch.adapters.skills",
            "beads_orch.app.agents",
            "beads_orch.app.reqs",
        ),
        contract=(
            "beads_orch.ports.agent_runner",
            "beads_orch.adapters.agents",
            "beads_orch.adapters.skills",
            "beads_orch.adapters.strategies",
            "beads_orch.app.agents",
            "beads_orch.app.reqs",
        ),
        reasons={
            "beads_orch.adapters.agents": "imported by change, dispatch; The process side of an agent run: strategy call, classification, journal line, wrappers",
            "beads_orch.adapters.skills": "imported by ops; Agent skills: the bundled set, workspace overrides and installation (ADR-0091)",
            "beads_orch.adapters.strategies": "imported by dispatch, ops; Agent strategies: the CLI-specific parts of an agent run (ADR-0015)",
            "beads_orch.app.agents": "imported by change, dispatch, ops; Prompt rendering, ticket context and agent runs",
            "beads_orch.app.reqs": "imported by ops; `orch reqs`: read, index and split the requirement files below a security directory (ADR-0177)",
        },
    ),
    "change": Component(
        modules=(
            "beads_orch.app.pipeline.",
            "beads_orch.app.candidates",
            "beads_orch.app.specs",
            "beads_orch.app.archive",
            "beads_orch.app.changeflow",
            "beads_orch.app.archreview",
            "beads_orch.app.debt",
            "beads_orch.app.sizedebt",
            "beads_orch.app.basegate",
            "beads_orch.app.flakydebt",
            "beads_orch.app.pathdebt",
            "beads_orch.app.boundarydebt",
            "beads_orch.app.propagation",
            "beads_orch.app.reviewreq",
            "beads_orch.adapters.openspec",
            "beads_orch.adapters.speckit",
            "beads_orch.adapters.specs",
            "beads_orch.adapters.reviewreq",
            "beads_orch.ports.spec_format",
            "beads_orch.ports.review_host",
            "beads_orch.services.changesecurity",
            "beads_orch.services.debt",
            "beads_orch.services.sizebudget",
            "beads_orch.services.archreview",
            "beads_orch.services.propagation",
            "beads_orch.services.boundaries",
            "beads_orch.services.singlepaths",
        ),
        contract=(
            "beads_orch.ports.spec_format",
            "beads_orch.ports.review_host",
            "beads_orch.adapters.openspec",
            "beads_orch.adapters.reviewreq",
            "beads_orch.adapters.speckit",
            "beads_orch.adapters.specs",
            "beads_orch.app.archive",
            "beads_orch.app.archreview",
            "beads_orch.app.basegate",
            "beads_orch.app.candidates",
            "beads_orch.app.changeflow",
            "beads_orch.app.debt",
            "beads_orch.app.pipeline",
            "beads_orch.app.pipeline.release",
            "beads_orch.app.pipeline.run",
            "beads_orch.app.propagation",
            "beads_orch.app.reviewreq",
            "beads_orch.app.specs",
            "beads_orch.services.archreview",
            "beads_orch.services.boundaries",
            "beads_orch.services.changesecurity",
            "beads_orch.services.propagation",
            "beads_orch.services.singlepaths",
            "beads_orch.services.sizebudget",
        ),
        reasons={
            "beads_orch.adapters.openspec": "imported by ops; OpenSpec format: a change folder openspec/changes/<name>/ with proposal.md, delta specs",
            "beads_orch.adapters.reviewreq": "imported by dispatch, git, ops; Review hosts (ADR-0090): GitHub and GitLab providers, HTTP client, checks, title and body",
            "beads_orch.adapters.speckit": "imported by ops; Spec Kit format: a feature folder with spec.md, plan.md, contracts/, tasks.md (T001 …)",
            "beads_orch.adapters.specs": "imported by dispatch, git, ops; Spec folders (ADR-0168): refs, formats, tasks lines and reads on the base branch",
            "beads_orch.app.archive": "imported by dispatch; The `openspec-archive` kind: archive a finished OpenSpec change with the CLI, deterministically",
            "beads_orch.app.archreview": "imported by dispatch; The architecture review feature: registration and doctor check (ADR-0164, REQ-696)",
            "beads_orch.app.basegate": "imported by dispatch, git; The base gate: a full gate on the base tip after `base_gate_every` standalone merges (ADR-0175 Decisions 3 and 4)",
            "beads_orch.app.candidates": "imported by dispatch, ops; Candidate ranking (ADR-0025): constants, id rules, data classes and the state entry",
            "beads_orch.app.changeflow": "imported by git; Change and archive flow composition: decide, run the edge's effect, save, publish (ADR-0161)",
            "beads_orch.app.debt": "imported by dispatch; The debt registry, the pass trigger and the one filing path (ADR-0166 Decisions 1, 2, 3, 5)",
            "beads_orch.app.pipeline": "imported by dispatch, git, ops; The change and release pipelines (ADR-0026, ADR-0103) (legacy-dissolution P2-11)",
            "beads_orch.app.pipeline.release": "imported by dispatch, git; The release and follow-up steps (ADR-0026, ADR-0103)",
            "beads_orch.app.pipeline.run": "imported by dispatch, git, ops; Change pipeline (ADR-0026): the per-repo state entry, the loop step `tick` and the requests",
            "beads_orch.app.propagation": "imported by dispatch, git; Flag propagation: the `flag-propagation` subscriber and the per-pass worker (ADR-0145)",
            "beads_orch.app.reviewreq": "imported by dispatch; Review providers and the `[repos.<db>.review_requests]` settings (ADR-0090)",
            "beads_orch.app.specs": "imported by dispatch, ops; Spec folders as planning input: Spec Kit features and OpenSpec changes",
            "beads_orch.services.archreview": "imported by dispatch; The pure part of the architecture review (ADR-0164, spec `architecture-review`)",
            "beads_orch.services.boundaries": "imported by ops; The boundary budget service: data types and parse of the budget (ADR-0170)",
            "beads_orch.services.changesecurity": "imported by dispatch; The change security review: due rule, review ticket texts, escaped findings (ADR-0165)",
            "beads_orch.services.propagation": "imported by git; The carry policy: what a created unit inherits from its parent (ADR-0145, Decision 1)",
            "beads_orch.services.singlepaths": "imported by ops; The single-path registry service: declared operations and their second paths (ADR-0173)",
            "beads_orch.services.sizebudget": "imported by ops; The size budget service: parse, count, check and excess (ADR-0169, REQ-727, REQ-728)",
        },
    ),
    "dispatch": Component(
        modules=(
            "beads_orch.app.loop.",
            "beads_orch.app.kinds.",
            "beads_orch.app.preflight",
            "beads_orch.app.dispatch",
            "beads_orch.app.events",
            "beads_orch.app.reactions",
            "beads_orch.app.readmodel",
            "beads_orch.services.flowengine",
            "beads_orch.services.flowview",
            "beads_orch.services.readmodel",
        ),
        contract=(
            "beads_orch.app.dispatch",
            "beads_orch.app.events",
            "beads_orch.app.kinds",
            "beads_orch.app.kinds.common",
            "beads_orch.app.kinds.plan",
            "beads_orch.app.loop.common",
            "beads_orch.app.loop.order",
            "beads_orch.app.loop.recovery",
            "beads_orch.app.loop.run",
            "beads_orch.app.readmodel",
            "beads_orch.services.flowengine",
            "beads_orch.services.flowview",
            "beads_orch.services.readmodel",
        ),
        reasons={
            "beads_orch.app.dispatch": "imported by git, ops, telemetry; Pure dispatch stages and ordering over rows and state (ADR-0021)",
            "beads_orch.app.events": "imported by change, git, tracker; The process-wide event bus: plugin hooks are its first subscriber (REQ-582, REQ-584)",
            "beads_orch.app.kinds": "imported by ops, tracker; The ticket kinds of orch, one module per kind (legacy-dissolution P2-10)",
            "beads_orch.app.kinds.common": "imported by change, ops, tracker; Built-in ticket kinds: work, review, answer, plan, replan, delegate",
            "beads_orch.app.kinds.plan": "imported by ops; The plan and replan kinds: plan a change or a failed ticket into tickets",
            "beads_orch.app.loop.common": "imported by ops; The main loop: work-package sync, human-task notices, picking and dispatching tickets",
            "beads_orch.app.loop.order": "imported by ops; The dispatch order of the loop: which ready ticket starts next",
            "beads_orch.app.loop.recovery": "imported by ops; The instance lock and the recovery of runs a crash or restart left",
            "beads_orch.app.loop.run": "imported by ops; The dispatcher loop, orch run",
            "beads_orch.app.readmodel": "imported by ops; The read model builder (REQ-614..617, ADR-0132 Decisions 2, 3, 5 and 6)",
            "beads_orch.services.flowengine": "imported by change, tracker; The flow engine: a pure rule table over a flow machine (ADR-0139, ADR-0144)",
            "beads_orch.services.flowview": "imported by ops; Pure classification of Beads rows into orch-flow instances (ADR-0085, ADR-0143)",
            "beads_orch.services.readmodel": "imported by ops; Read model projection and decisions (REQ-614..617, ADR-0132)",
        },
    ),
    "ops": Component(
        modules=(
            "beads_orch.app.cli.",
            "beads_orch.app.doctor",
            "beads_orch.app.graph",
            "beads_orch.app.flowdef",
            "beads_orch.__main__",
        ),
        contract=("beads_orch.app.doctor", "beads_orch.app.flowdef"),
        reasons={
            "beads_orch.app.doctor": "imported by dispatch; orch doctor's check registry and checks (ADR-0023)",
            "beads_orch.app.flowdef": "imported by dispatch; Read-only description of orch's ticket, change and configured pipeline flows",
        },
    ),
}


def matches(entry: str, module: str) -> bool:
    if entry.endswith("."):
        return module == entry[:-1] or module.startswith(entry)
    return module == entry


def component_of(module: str) -> str | None:
    """The first component that lists `module`, or None. Membership tests check for two."""
    for name, component in COMPONENTS.items():
        if any(matches(entry, module) for entry in component.modules):
            return name
    return None


def is_contract(module: str) -> bool:
    return any(
        matches(entry, module) for component in COMPONENTS.values() for entry in component.contract
    )


def component_marks(tree: ast.Module) -> list[str | None]:
    """The first argument of each `pytest.mark.component(...)` in module-level `pytestmark`.

    A string literal gives the name; a missing or non-literal argument gives None.
    """
    marks: list[str | None] = []
    for node in tree.body:
        if not (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
        ):
            continue
        items = node.value.elts if isinstance(node.value, (ast.List, ast.Tuple)) else [node.value]
        for mark in items:
            if not (
                isinstance(mark, ast.Call)
                and isinstance(mark.func, ast.Attribute)
                and mark.func.attr == "component"
                and isinstance(mark.func.value, ast.Attribute)
                and mark.func.value.attr == "mark"
                and isinstance(mark.func.value.value, ast.Name)
                and mark.func.value.value.id == "pytest"
            ):
                continue
            arg = mark.args[0] if mark.args else None
            literal = isinstance(arg, ast.Constant) and isinstance(arg.value, str)
            marks.append(arg.value if isinstance(arg, ast.Constant) and literal else None)
    return marks


# Temporary (REQ-761, design Decision 2): integration/e2e imports of non-contract modules of
# another component, per test module, grouped by home. Rewrite tickets remove their entries.
TEST_IMPORT_DEBT: dict[str, tuple[str, ...]] = {
    # home: change
    "tests/integration/test_archreview.py": ("beads_orch.app.reactions",),
    "tests/integration/test_archreview_security.py": ("beads_orch.app.reactions",),
    "tests/integration/test_change_merge.py": ("beads_orch.app.reactions",),
    "tests/integration/test_change_security_review.py": ("beads_orch.app.kinds.review",),
    "tests/integration/test_changeflow_security.py": ("beads_orch.app.cli.show",),
    "tests/integration/test_gate_debt.py": ("beads_orch.app.reactions",),
    "tests/integration/test_pipeline_command.py": ("beads_orch.app.reactions",),
    "tests/integration/test_pipeline_follow_up.py": ("beads_orch.app.reactions",),
    "tests/integration/test_pipeline_release.py": (
        "beads_orch.app.loop",
        "beads_orch.app.reactions",
    ),
    "tests/integration/test_release_flag.py": ("beads_orch.app.reactions",),
    "tests/integration/test_release_pipeline.py": ("beads_orch.app.reactions",),
    "tests/integration/test_req_replan_depends_on.py": ("beads_orch.app.kinds.work",),
    "tests/integration/test_req_threat_tickets_to_change.py": ("beads_orch.app.kinds.review",),
    # home: dispatch
    "tests/integration/test_dispatch_refusal.py": ("beads_orch.app.cli.main",),
    "tests/integration/test_readmodel_readonly.py": (
        "beads_orch.app.cli.approve",
        "beads_orch.app.cli.status",
    ),
    "tests/integration/test_review_record.py": ("beads_orch.services.merge",),
    # home: gate
    "tests/e2e/test_req_gate_shell_preflight.py": ("beads_orch.app.preflight",),
    "tests/integration/test_doctor_gate_target.py": ("beads_orch.app.preflight",),
    "tests/integration/test_gate_files.py": ("beads_orch.app.pipeline.human",),
    "tests/integration/test_gate_rules_paths.py": ("beads_orch.app.kinds.work",),
    "tests/integration/test_req_gate_profile_forged.py": ("beads_orch.app.loop.merges",),
    "tests/integration/test_req_gate_rerun.py": ("beads_orch.app.kinds.work",),
    "tests/integration/test_req_gate_run.py": ("beads_orch.app.cli.parser",),
    "tests/integration/test_req_shared_gate_failure.py": ("beads_orch.app.loop.merges",),
    # home: git
    "tests/integration/test_merge_queue_expedite.py": ("beads_orch.app.loop.merges",),
    # home: ops
    "tests/integration/test_doctor_preflight.py": ("beads_orch.app.preflight",),
    "tests/integration/test_req_single_repo_followups.py": ("beads_orch.app.kinds.review",),
    "tests/integration/test_req_status_text.py": ("beads_orch.app.loop.jobs",),
    "tests/integration/test_single_repo_kinds.py": ("beads_orch.app.kinds.review",),
    # home: runner
    "tests/integration/test_agentcli.py": ("beads_orch.app.cli.agent",),
    "tests/integration/test_prompt_show_cli.py": ("beads_orch.app.kinds.work",),
    "tests/integration/test_req_agentcli.py": ("beads_orch.app.cli.agent",),
    # home: telemetry
    "tests/integration/test_test_budget.py": ("beads_orch.app.reactions",),
    # home: tracker
    "tests/integration/test_approval_merge.py": ("beads_orch.app.loop.merges",),
    "tests/integration/test_decisions_cli.py": ("beads_orch.app.cli.parser",),
    "tests/integration/test_req_approval_head.py": ("beads_orch.app.loop.merges",),
    "tests/integration/test_req_question_replan.py": ("beads_orch.app.loop.housekeeping",),
    "tests/integration/test_review_requests_approval.py": ("beads_orch.app.loop.merges",),
    "tests/integration/test_ticketflow_security.py": ("beads_orch.app.cli.show",),
    "tests/integration/test_ticketflow_sites.py": ("beads_orch.app.cli.approve",),
}
