"""The read-only flow document (REQ-399, REQ-401 and REQ-404)."""

from __future__ import annotations

import json
from dataclasses import replace

from beads_orch.app.flowdef import build, drift
from beads_orch.core.flowdef import DEFINITION
from beads_orch.platform import hooks
from beads_orch.platform.config import Config


def config(tmp_path, steps=None, general="", extra=""):
    path = tmp_path / "orch.toml"
    pipeline = ""
    if steps is not None:
        pipeline = f"[repos.sys.pipeline]\nsteps = {json.dumps(steps)}\n{extra}\n"
    path.write_text(
        f"{general}\n[workspace]\nsystem_repo = 'sys'\n[repos.sys]\npath = 'sys'\n"
        f"base_branch = 'develop'\n{pipeline}"
        "[roles.propose]\nkind = 'work'\nlevel = 'repo'\ntool = 't'\n",
        encoding="utf-8",
    )
    return Config().load(path)


def level(cfg, name):
    return build(cfg, "sys", [name])["levels"][0]


def edge(graph, frm, to, label=None):
    return next(
        e
        for e in graph["edges"]
        if e["from"] == frm and e["to"] == to and (label is None or e["label"] == label)
    )


def test_req399_ticket_level(tmp_path):
    graph = level(config(tmp_path), "ticket")
    assert {
        "dispatch",
        "implement",
        "post-run-checks",
        "attempt-gate",
        "review",
        "approval",
        "merge",
    } <= {n["id"] for n in graph["nodes"]}
    retry = edge(graph, "attempt-gate", "implement")
    bound = next(b for b in graph["bounds"] if b["id"] == retry["bound"])
    assert bound == {"id": "attempts", "key": "general.max_attempts", "value": 2, "default": 2}


def test_req399_bound_values_from_repo(tmp_path):
    graph = level(config(tmp_path, general="[general]\nmax_review_rounds = 4"), "ticket")
    retry = edge(graph, "review", "implement", "changes_requested")
    bound = next(b for b in graph["bounds"] if b["id"] == retry["bound"])
    assert bound == {
        "id": "review-rounds",
        "key": "general.max_review_rounds",
        "value": 4,
        "default": 2,
    }


def test_req399_change_level_links_ticket(tmp_path):
    graph = level(config(tmp_path), "change")
    assert next(n for n in graph["nodes"] if n["id"] == "tickets")["sublevel"] == "ticket"


def test_req399_change_level_links_to_the_archive_level(tmp_path):
    graph = level(config(tmp_path), "change")
    assert next(n for n in graph["nodes"] if n["id"] == "archive")["sublevel"] == "archive"
    assert "decisions" not in {n["id"] for n in graph["nodes"]}
    assert level(config(tmp_path), "archive")["level"] == "archive"


def test_req399_change_merge_moves_the_base(tmp_path):
    graph = level(config(tmp_path), "change")
    merge = edge(graph, "change-merge", "done", "into base")
    assert merge["moves"] == "base"
    assert merge["guards"] == ["base-check", "merge-gate", "approval", "merge-into"]


def test_req399_ticket_level_links_review_level(tmp_path):
    graph = level(config(tmp_path), "ticket")
    assert next(n for n in graph["nodes"] if n["id"] == "review")["sublevel"] == "review"


def test_req399_review_level(tmp_path):
    graph = level(config(tmp_path), "review")
    assert [(n["id"], n["type"], n["actor"]) for n in graph["nodes"]] == [
        ("start", "start", "orch"),
        ("run", "task", "agent"),
        ("needs-human", "wait", "human"),
        ("approved", "end", "orch"),
        ("changes-requested", "end", "orch"),
        ("closed", "end", "human"),
    ]
    ids = {e["id"] for e in graph["edges"]}
    assert {
        "start>run:dispatched",
        "start>closed:base conflict",
        "run>run:failed",
        "run>needs-human:attempts used up",
        "run>needs-human:cannot run",
        "run>approved:approved",
        "run>changes-requested:changes requested",
        "needs-human>run:label removed",
        "needs-human>closed:closed",
    } <= ids
    assert edge(graph, "run", "run")["bound"] == "attempts"
    assert [b["id"] for b in graph["bounds"]] == ["attempts"]


def test_req399_ticket_edges_of_the_engine(tmp_path):
    graph = level(config(tmp_path), "ticket")
    ids = {e["id"] for e in graph["edges"]}
    assert {
        "implement>attempt-gate:failed",
        "post-run-checks>attempt-gate:failed",
        "implement>needs-human:cannot run",
        "implement>replan:questions routed",
        "attempt-gate>closed:no change",
        "attempt-gate>implement:escalated",
        "review>implement:escalated",
        "review>replan:rounds used up",
    } <= ids
    assert edge(graph, "review", "implement", "escalated")["bound"] == "escalations"
    # no orch.toml key; the value is the number of configured roles (here: one)
    bound = next(b for b in graph["bounds"] if b["id"] == "escalations")
    assert (bound["key"], bound["value"]) == (None, 1)
    notes = {n["id"]: n["label"] for n in graph["nodes"]}
    assert all("stays" in notes[node] for node in ("dispatch", "implement", "review", "merge"))


def test_req401_enumerations(tmp_path):
    cfg = config(
        tmp_path,
        [
            "close-candidates",
            "release",
            "propose",
            "approve-proposal",
            "plan",
            "command:install",
            "restart-self",
            "follow-up",
            "human:check",
            "unknown",
        ],
        extra="commands = {install = 'echo install'}\nhuman = {check = 'Check.'}",
    )
    doc = build(cfg, "sys")
    assert set(doc) == {"schema", "v", "repo", "levels", "instances", "relations"}
    assert (doc["schema"], doc["v"], doc["repo"]) == ("orch-flow", 1, "sys")
    assert doc["instances"] == doc["relations"] == []
    assert [g["level"] for g in doc["levels"]] == [
        "pipeline",
        "change",
        "ticket",
        "review",
        "archive",
    ]
    required = {
        "base": {"base-check", "merge-gate", "approval", "merge-into"},
        "integration": {"base-check", "merge-gate", "merge-into"},
        "release": {"release-gate", "merge-into"},
    }
    for graph in doc["levels"]:
        for node in graph["nodes"]:
            assert set(node) == {"id", "type", "actor", "label", "code", "sublevel"}
            assert node["type"] in {"start", "end", "task", "gate", "wait"}
            assert node["actor"] in {"orch", "agent", "human"}
        ids = [e["id"] for e in graph["edges"]]
        assert len(ids) == len(set(ids))
        for e in graph["edges"]:
            assert set(e) == {"id", "from", "to", "label", "condition", "guards", "moves", "bound"}
            assert e["id"] == f"{e['from']}>{e['to']}:{e['label']}"
            assert e["moves"] in {None, "base", "integration", "release"}
            if e["moves"]:
                assert required[e["moves"]] <= set(e["guards"])
    assert [g["level"] for g in build(cfg, "sys", ["ticket", "pipeline"])["levels"]] == [
        "pipeline",
        "ticket",
    ]


def test_req404_configured_order(tmp_path):
    graph = level(config(tmp_path, ["close-candidates", "propose", "plan"]), "pipeline")
    steps = [n for n in graph["nodes"] if n["id"][0].isdigit()]
    assert [n["id"] for n in steps] == ["1-close-candidates", "2-propose", "3-plan"]
    assert [n["sublevel"] for n in steps] == [None, "change", "change"]


def test_req404_hold_and_resume(tmp_path):
    steps = ["close-candidates", "propose", "plan"]
    graph = level(config(tmp_path, steps), "pipeline")
    for n, step in enumerate(steps, 1):
        node_id = f"{n}-{step}"
        next_id = f"{n + 1}-{steps[n]}" if n < len(steps) else "done"
        assert edge(graph, node_id, f"hold-{n}")["label"] == "fail"
        hold = next(node for node in graph["nodes"] if node["id"] == f"hold-{n}")
        assert (hold["type"], hold["actor"]) == ("wait", "human")
        assert edge(graph, f"hold-{n}", node_id)["label"] == "resume"
        assert edge(graph, f"hold-{n}", next_id)["label"] == "skip"
        assert edge(graph, node_id, next_id)["label"] == "done"


def test_req404_plugin_step(tmp_path):
    @hooks.step_kind("deploy")
    def deploy(ctx):
        return None

    try:
        graph = level(config(tmp_path, ["deploy"]), "pipeline")
        node = next(n for n in graph["nodes"] if n["id"] == "1-deploy")
        assert (node["type"], node["actor"], node["code"], node["label"]) == (
            "task",
            "orch",
            None,
            "deploy",
        )
    finally:
        del hooks.STEP_KINDS["deploy"]


def test_req404_no_pipeline_table(tmp_path):
    graph = level(config(tmp_path), "pipeline")
    assert [(n["id"], n["type"]) for n in graph["nodes"]] == [("start", "start"), ("done", "end")]
    assert len(graph["edges"]) == 1
    assert edge(graph, "start", "done")["label"] == "no [repos.sys.pipeline] table"


def test_req400_in_step():
    assert drift() == []


def test_req400_new_builtin_step_kind(monkeypatch):
    monkeypatch.setattr(hooks, "STEP_KINDS", hooks.STEP_KINDS.copy())
    monkeypatch.setattr(hooks, "BUILTIN_STEP_KINDS", hooks.BUILTIN_STEP_KINDS | {"deploy"})

    @hooks.step_kind("deploy", builtin=True)
    def deploy(ctx):
        return None

    assert any("deploy" in problem for problem in drift())


def test_req400_renamed_bound_key():
    bounds = (replace(DEFINITION.bounds[0], key="general.max_retries"), *DEFINITION.bounds[1:])
    problems = drift(replace(DEFINITION, bounds=bounds))
    assert not any("quoted key" in problem for problem in problems)
    assert any(
        "max_retries" in problem and "missing from templates" in problem for problem in problems
    )


def test_req400_missing_function():
    bounds = (
        replace(DEFINITION.bounds[0], code="app.gitops.no_such_function"),
        *DEFINITION.bounds[1:],
    )
    problems = drift(replace(DEFINITION, bounds=bounds))
    assert any("app.gitops.no_such_function" in problem for problem in problems)


def test_req400_engine_run_levels_are_not_checked_here():
    ticket, change, review, archive = DEFINITION.levels
    tnodes = (replace(ticket.nodes[0], code="app.gitops.no_such_function"), *ticket.nodes[1:])
    rnodes = (replace(review.nodes[0], code="kinds.no_such_function"), *review.nodes[1:])
    cnodes = (replace(change.nodes[0], code="app.gitops.no_such_function"), *change.nodes[1:])
    definition = replace(
        DEFINITION,
        levels=(
            replace(ticket, nodes=tnodes),
            replace(change, nodes=cnodes),
            replace(review, nodes=rnodes),
            archive,
        ),
    )
    assert drift(definition) == []


def test_req400_bound_default_differs():
    bounds = (replace(DEFINITION.bounds[0], default=3), *DEFINITION.bounds[1:])
    problems = drift(replace(DEFINITION, bounds=bounds))
    assert len(problems) == 1
    assert "max_attempts" in problems[0]
    assert "default 3" in problems[0]
    assert "value 2" in problems[0]


def test_req399_only_the_shadow_reads_the_definition():
    import ast
    from pathlib import Path

    import beads_orch

    src = Path(beads_orch.__file__).parent
    importers: set[str] = set()
    for path in src.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module = ".".join(path.relative_to(src).with_suffix("").parts)
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.ImportFrom):
                names = [(node.module or "")] + [a.name for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            if any(n.split(".")[-1] == "flowdef" for n in names):
                importers.add(module)
    # app/changeflow joins app/ticketflow once it exists (spec task 4.1); it may not be there yet.
    # app/flowdef builds the document from core/flowdef (ADR-0168: the definition is pure).
    assert importers - {"app.changeflow"} == {
        "app.cli.show",
        "app.graph",
        "app.flowdef",
        "app.readmodel",
        "app.ticketflow",
    }
