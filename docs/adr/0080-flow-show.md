# ADR-0080: The flow as data, and `orch flow show`

Status: Accepted · Date: 2026-10-30 · Candidate `beads-orch-skqr` · Spec `openspec/changes/flow-show` · Builds on [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md), [ADR-0035](0035-secrets.md) and [ADR-0058](0058-docs-site.md) (no runtime tool or dependency beyond the standard library) and ADR-0044 Decision 5 (functional rules go to OpenSpec specs)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0139](0139-flow-engine-shadow.md) (D1): shadow flow engine reads the definition while the flow runs; [ADR-0144](0144-flow-engine-tickets.md) (D1, D2): engine runs ticket and review levels; drift check leaves them; [ADR-0161](0161-flow-engine-changes.md) (D1, D2): engine runs change and archive levels; drift check leaves change level.

## Context

- **The user asked for the flow as a graph.** On 2026-10-28, watching orch's output, the user asked to see the path a change takes as a flow graph or BPMN process (`beads-orch-skqr`): propose, plan, architecture, security, tickets with implement, attempt gate, review, merge gate, merge into the feature branch, archive, change merge, release. The GUI and TUI of orch-ui (`beads-orch-izs`) are the main readers. The first step is to make today's flow data and show it.
- **The flow exists only as code and prose** (read from `develop` on 2026-10-30):
  - *Pipeline.* `pipeline.py` is a state machine. `pipeline.run_step` calls the function registered in `hooks.STEP_KINDS` for the current step; `hooks.BUILTIN_STEP_KINDS` holds the nine built-in names `command:`, `human:` (both prefixes), `close-candidates`, `release`, `follow-up`, `propose`, `approve-proposal`, `plan`, `restart-self`. `done` advances, `wait` keeps the step, `fail` holds with a hold ticket for a human; `orch pipeline resume` runs the step again, `orch pipeline skip` continues after it. A repo's order is `[repos.<db>.pipeline] steps`; plugins add step kinds.
  - *Change tree (ADR-0041).* `propose` creates the change ticket and the proposal ticket; `approve-proposal` makes the proposal merge wait for a human; `plan` calls `specs.plan_change`; the planner creates the tickets below the change ticket (decision tickets with `role:arch` and `role:security-arch` among them); a replan (`kinds.process_replan`) replaces a ticket; the archive ticket runs `archive.process_archive`; with an integration branch, `specs.sync_specs` hands the epic to `gitops.merge_or_hold` and `do_merge` merges the change into the base branch.
  - *One ticket.* A ticket's path is spread over `kinds.process_work`, `kinds.process_review`, `gitops.ensure_base`, `gitops.run_gate`, `gitops.hold_for_approval`, `gitops.do_merge` and `gitops.merge_into` ("A ticket's life", steps 1–7, in `docs/architecture.md`).
  - *Bounds.* The loops are bounded by four `[general]` keys read inline: `max_attempts` (default 2), `max_review_rounds` (2), `max_replans` (1) and `max_sendbacks` (3).
- **Every diagram of the flow is hand-written.** `docs/architecture.md` has one Mermaid diagram (the multi-repo plan flow) and the table "A ticket's life"; `docs/overview.md` has a parts diagram. Nothing checks them against the code, and nothing machine-readable describes the flow for a UI.
- **No graph document exists for orch-ui.** `orch pipeline --json`, `orch candidates --json` and `orch prompts show --json` give state, not structure. orch-graph (`beads-orch-fep`) will add the instance layer (tickets, changes, reviews, questions, work packages) and needs a step to link each instance to. flow-config (`beads-orch-gej3`) will make the flow configurable and needs validation rules for a flow first.
- **Runtime tools beyond Python are not allowed.** AGENTS.md and ADR-0058 ("ADR-0004 and ADR-0035 allow non-Python tools only for test fakes") rule out calling the Graphviz program for a layout. The rules of this change forbid a new dependency, so the candidate's fallback extra (for example `grandalf`) is out too; its maintenance was therefore not checked. The docs site already renders Mermaid fences (`sphinxcontrib-mermaid`).
- **Names and read-only precedent.** `flow.py` already holds the dispatch stages and `flow.one_line`, so the new module needs another name. `orch prompts show` and `orch pipeline` (without a writing form) read configuration and state without the instance lock.

This ADR takes the candidate `beads-orch-skqr`.

Goals: a machine-readable description of today's flow that a test keeps equal to the code; one document shape that orch-ui can read for the flow now and for instances later; validation rules that flow-config can reuse; human-readable output in the terminal and in the docs, and BPMN that opens in bpmn.io or Camunda Modeler. Non-goals: running the flow from the definition or configuring it (`beads-orch-gej3`); filling the instance layer (`beads-orch-fep`) and the UI itself (`beads-orch-izs`); any runtime dependency or non-Python program; the multi-repo plan flow (system-plan, work packages, delegate) as a level; showing the flow in onboarding skills (`beads-orch-b3d`).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirements have the reserved ids REQ-399..REQ-408 (class `spec` in the threat model's Requirement index).

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-399 | Today's flow is defined as data at three levels | flow-show | ADDED |
| REQ-400 | The flow definition stays in step with the code | flow-show | ADDED |
| REQ-401 | One versioned graph document for flow and instances | flow-show | ADDED |
| REQ-402 | Flow graphs are validated | flow-show | ADDED |
| REQ-403 | Instance nodes link to flow steps | flow-show | ADDED |
| REQ-404 | The pipeline level follows the repo's configured steps | flow-show | ADDED |
| REQ-405 | orch flow show prints the flow in five formats | flow-show | ADDED |
| REQ-406 | BPMN output carries a built-in layout | flow-show | ADDED |
| REQ-407 | orch flow show is read-only and escapes configured names | flow-show | ADDED |
| REQ-408 | The documented flow diagrams are generated | flow-show | ADDED |

## Decision

### Decision 1: A description next to the code, not a flow engine (REQ-399)

`src/beads_orch/flowdef.py` holds the definition as Python data (tuples of frozen dataclasses `Node`, `Edge`, `Bound`, `Guard`) and `build(cfg, db, levels=None) -> dict`, which returns the graph document of Decision 3 for one repo. The loop, the kinds and the pipeline keep their code; nothing in them reads `flowdef`. The definition only describes the flow, and Decision 2 keeps it honest.

*Amendment 2026-11-06:* amended by [ADR-0139](0139-flow-engine-shadow.md): while the flow runs, the definition is read only by the shadow flow engine (`app/flowshadow.py`), which decides nothing; the loop, the kinds and the pipeline still make every transition (MODIFIED REQ-399).

*Amendment 2026-11-07:* amended by [ADR-0144](0144-flow-engine-tickets.md): the flow engine runs the `ticket` level and the new `review` level of the definition and makes every ticket and review transition from the node stored in the record; the pipeline and change levels remain a description until F3 (MODIFIED REQ-399).

*Amendment 2026-11-09:* amended by [ADR-0161](0161-flow-engine-changes.md): the flow engine also runs the `change` level and the new `archive` level, so it runs four of the five levels; only the pipeline level remains a description (RENAMED and MODIFIED REQ-399).

**Level `ticket`** (one ticket of kind `work`):

| Node | Type | Actor | Code |
|---|---|---|---|
| `start` | start | orch | `loop.next_ticket` |
| `dispatch` | task | orch | `gitops.ticket_worktree` |
| `implement` | task | agent | `agents.run_agent` |
| `post-run-checks` | task | orch | `kinds.process_work` |
| `attempt-gate` | gate | orch | `gitops.run_gate` |
| `replan` | task | agent | `kinds.process_replan` |
| `review` | task | agent | `kinds.process_review` |
| `approval` | gate | orch | `gitops.hold_for_approval` |
| `human-approval` | wait | human | `cli.cmd_approve` |
| `merge` | task | orch | `gitops.do_merge` |
| `needs-human` | wait | human | `gitops.needs_human` |
| `merged` | end | orch | `gitops.do_merge` |
| `closed` | end | human | — |

Edges:

- `start → dispatch → implement → post-run-checks → attempt-gate`;
- `post-run-checks → implement` (base conflict, send-back, bound `max_sendbacks`);
- `attempt-gate → implement` (red, bound `max_attempts`); `attempt-gate → replan` (attempts used up, bound `max_replans`); `attempt-gate → needs-human` (replans used up, or an `env` failure); `replan → closed` (the sub-tickets carry the work; the change level shows them);
- `attempt-gate → review` (green, or `run_tests = false`); `attempt-gate → approval` (no `review_role`);
- `review → implement` (`changes_requested`, bound `max_review_rounds`); `review → implement` (base conflict before the review, send-back, bound `max_sendbacks`); `review → needs-human` (rounds used up without `escalate_to`); `review → approval` (`approved`);
- `approval → merge` (no human needed: `require_approval = false`, a clear `policy` decision, or a member of an integration change); `approval → human-approval → merge` (`orch approve`);
- `merge → implement` (conflict or red merge gate, send-back, bound `max_sendbacks`); `merge → needs-human` (send-backs used up);
- two edges `merge → merged`, labelled `into base` (moves `base`) and `into integration branch` (moves `integration`), each with the guards Decision 4 requires;
- `needs-human → dispatch` (label removed); `needs-human → closed`.

**Level `change`** (one OpenSpec change):

| Node | Type | Actor | Code |
|---|---|---|---|
| `start` | start | orch | `pipeline._propose` |
| `propose` | task | agent | `kinds.process_work` |
| `approve-proposal` | wait | human | `pipeline._approve_proposal` |
| `proposal-merge` | task | orch | `gitops.do_merge` |
| `plan` | task | agent | `kinds.process_plan` |
| `decisions` | task | agent | `kinds.process_work` |
| `tickets` | task | agent | `kinds.process_work` (sub-level `ticket`) |
| `replan` | task | agent | `kinds.process_replan` |
| `archive` | task | orch | `archive.process_archive` |
| `change-merge` | task | orch | `gitops.do_merge` |
| `done` | end | orch | `specs.sync_specs` |

`decisions` stands for the `role:arch` and `role:security-arch` tickets the planner creates when it needs them. The edges include the optional paths (`approve-proposal` only with that step; `decisions` only when created; `change-merge` only with an integration branch, with the guards of Decision 4) and `tickets → replan → tickets` (bound `max_replans`). The proposal merge moves `base` and carries the guards of Decision 4.

**Level `pipeline`** (one repo): Decision 6.

Rejected:

- **A flow engine that runs the definition** (for example SpiffWorkflow). It would be a runtime dependency and a second path past orch's guards; making the flow configurable is flow-config's job (`beads-orch-gej3`).
- **A JSON or TOML data file in the package.** It needs a loader and package data for no gain; Python data is type-checked by mypy and imports nothing.

### Decision 2: A drift check keeps the definition in step (REQ-400)

*Amendment 2026-11-07:* amended by [ADR-0144](0144-flow-engine-tickets.md) Decision 8: `drift()` no longer checks the `ticket` and `review` levels (their code references and the bound keys in module sources), because the engine's rule and effect tables are checked when it is built; it keeps checks 1 and 4, the change level's references and the bound defaults against the template (MODIFIED REQ-400).

*Amendment 2026-11-09:* amended by [ADR-0161](0161-flow-engine-changes.md) Decision 8: `drift()` no longer checks the change level's code references, which the effect-table test of `app/changeflow` resolves; it keeps the step templates, the guards, the bound code references and the bound defaults against the template (MODIFIED REQ-400).

`flowdef.drift(definition=None) -> list[str]` returns one line per mismatch (the argument, default the shipped definition, lets tests pass an altered copy). `tests/unit/test_flowdef.py` asserts it returns `[]`:

1. every name of `hooks.BUILTIN_STEP_KINDS` has a pipeline step template, and every template names a built-in step kind;
2. every `code` reference (`module.name`, below `beads_orch`) resolves with `importlib.import_module` and `getattr`;
3. every bound key appears as a quoted string (`"max_attempts"`) in the source of its `code` reference's module (`inspect.getsource`), and as a key, set or commented out, in the bundled template `templates/orch.toml` (read with `importlib.resources`; the source of the generated `docs/reference/configuration.md`), and the bound's `default` equals the template's value;
4. every guard's `code` resolves.

A renamed function, a renamed key or a new built-in step kind makes the test fail with a line naming it. Imports happen only inside `drift`, so `orch flow show` imports nothing extra.

Rejected:

- **Deriving the graph from the code** (AST walks over `kinds.py`). The branches are spread over many functions and conditions; a derived graph would be unreadable and break with every refactor.
- **Checking only by review.** The candidate asks for a test.

### Decision 3: The graph document `orch-flow` v1 (REQ-401, REQ-403)

```json
{"schema": "orch-flow", "v": 1, "repo": "beads-orch",
 "levels": [{"level": "ticket",
   "nodes": [{"id": "attempt-gate", "type": "gate", "actor": "orch",
              "label": "attempt gate", "code": "gitops.run_gate", "sublevel": null}],
   "edges": [{"id": "attempt-gate>implement:red", "from": "attempt-gate", "to": "implement",
              "label": "red", "condition": "gate failed (code)", "guards": [],
              "moves": null, "bound": "attempts"}],
   "bounds": [{"id": "attempts", "key": "general.max_attempts", "value": 2, "default": 2}],
   "guards": [{"id": "merge-gate", "label": "merge gate", "code": "gitops.run_gate"}]}],
 "instances": [], "relations": []}
```

- Node `type`: `start`, `end`, `task`, `gate`, `wait`. `actor`: `orch`, `agent`, `human`. `sublevel`: the level a node expands to (`change:tickets` → `ticket`), else `null`.
- Edge `moves`: `null`, `base`, `integration` or `release`. `guards`: guard ids. `bound`: a bound id or `null`. Edge ids are `<from>><to>:<label>`, unique per level.
- Bound `key`: the `orch.toml` path (`general.max_attempts`), or `null` for a fixed bound; `value`: the effective value for the repo; `default`: the built-in default.
- Instance layer: `instances` holds `{"id", "kind", "repo", "title", "status", "step"}` with `kind` one of `ticket`, `change`, `review`, `question`, `work-package` and `step` a `<level>:<node>` reference; `relations` holds `{"from", "to", "rel"}` between instance ids. orch emits both empty; orch-graph (`beads-orch-fep`) fills them, and its titles pass through `flow.one_line`.
- Compatibility: a reader ignores unknown keys; adding a key or an enum value keeps `v` 1; removing or renaming one raises `v` and needs a `changed` fragment. `docs/reference/flow-graph.md` is the contract. orch-ui (`beads-orch-izs`) reads `orch-flow` v1.

Rejected:

- **A JSON Schema file as the contract.** Testing it in orch needs a validator package (a new dev dependency at least) and still not the graph rules of Decision 4; the Markdown reference plus `validate` and the JSON output are enough for orch-ui's compatibility tests.
- **Two documents** (flow and instances). The UI would have to join them; one document with a `step` link is what the candidate asks for.

### Decision 4: Validation in the standard library (REQ-402, REQ-403)

`flowdef.validate(doc) -> list[str]` returns one line per problem (empty when valid). `build` output must always validate, and the unit tests run it on every level with default and non-default configuration. flow-config (`beads-orch-gej3`) reuses it for configured flows. The rules, per level:

1. Shape: the keys and enum values of Decision 3; ids unique; every edge's ends, bound and guards exist.
2. Exactly one `start` node and at least one `end` node.
3. Every node is reachable from `start`, and an `end` node is reachable from every node.
4. Every cycle passes an edge with a `bound` or a node with actor `human`. Checked per strongly connected component (Tarjan, iterative): a component with more than one node, or a self-loop, must contain such an edge or node.
5. Every edge with `moves` carries the guards its target needs: `base` needs `base-check`, `merge-gate`, `approval` and `merge-into`; `integration` needs `base-check`, `merge-gate` and `merge-into`; `release` needs `release-gate` and `merge-into`.
6. Instance layer: every `step` names an existing `<level>:<node>`, every relation names existing instances.

The guards map to code: `base-check` → `gitops.ensure_base`, `merge-gate` → `gitops.run_gate`, `approval` → `gitops.hold_for_approval`, `merge-into` → `gitops.merge_into`, `release-gate` → `gitops.release_gate`.

Rejected:

- **networkx** for reachability and cycles: a dependency for three small graph walks.

### Decision 5: `orch flow show`, five formats (REQ-405)

`orch flow show [--repo DB] [--level pipeline|change|ticket] [--format text|mermaid|dot|bpmn|json]`, rendered by the new module `src/beads_orch/flowrender.py`. `--repo` defaults to the system repo; an unknown repo exits 2 naming it. Without `--level` every level prints, in the order `pipeline`, `change`, `ticket`. `--format` defaults to `text`. The command validates the document before printing; a problem (a defect of the definition, which the unit tests catch first) prints the problems on stderr and exits 1.

- `text`: per level a heading line `<level> (<repo>)`, then one line per node in definition order, `  <id> [<actor>] <label>`, and below it one line per outgoing edge, `    → <to>  <label>` plus `  (bound <key> = <value>)` and `  (guards <ids>)` when set.
- `mermaid`: `flowchart LR` with one `subgraph` per level; node ids `<level>_<id>` with every character outside `[A-Za-z0-9_]` replaced by `_`; labels in double quotes with `"` written `#quot;`; shapes by type (start/end `([…])`, gate `{…}`, wait `[/…/]`, task `[…]`); bounded edges `-. "label" .->`.
- `dot`: `digraph orch_flow` with one `subgraph cluster_<level>`; every id and label a double-quoted string with `\` and `"` escaped and line breaks removed. A user can pipe it into Graphviz.
- `json`: the document of Decision 3, `json.dumps(..., indent=2, sort_keys=False)`.
- `bpmn`: Decision 7.

All renderers are pure functions of the document, so tests compare strings without a process.

Rejected:

- **`--format svg` or `png`.** Both need a renderer program (Decision 7).
- **One command per format.** Five commands for one document.

### Decision 6: The pipeline level is built from the repo's configuration (REQ-404)

The pipeline level of repo `db` has `start` (a finished change is queued), one node per entry of `C.pipelines[db]["steps"]` in order, and `end` (`done`). Each step node gets `id` `<n>-<step>` (its 1-based position, so the order shows in the id), the label of the step, the template of its kind (`command:` and `human:` by prefix; `actor` `human` for `human:` and `approve-proposal`), and the edges `→ next` (`done`) and `→ hold-<n>` (`fail`); a `wait` node `hold-<n>` (actor `human`) has the edges `→ <n>-<step>` (`resume`) and `→ next` (`skip`). A `wait` outcome is a self-loop label on the step, not an edge, because it is not a transition. The `release` step's `done` edge carries `moves = "release"` and the guards `release-gate` and `merge-into`; `propose` and `plan` carry `sublevel = "change"`.

A step name that resolves to a plugin step kind (looked up in `hooks.STEP_KINDS`) becomes a plain `task` node with actor `orch` and `code` `null`; a name that resolves to no kind is shown the same way, labelled `(unknown step kind)`, as `orch run` would refuse it. A repo without a pipeline table gets `start → end` labelled `no [repos.<db>.pipeline] table`.

Rejected:

- **One static pipeline of all built-in steps.** The order is configured per repo and the user watches a concrete repo.

### Decision 7: BPMN 2.0 with a built-in layered layout (REQ-406)

`--format bpmn` writes BPMN 2.0 XML with `xml.etree.ElementTree`: one `collaboration` with one `participant` (pool) per printed level, one `process` per pool with `isExecutable="false"`. Nodes map `start` → `startEvent`, `end` → `endEvent`, `gate` → `exclusiveGateway`, `task` → `serviceTask` (actor `orch`) or `task` (actor `agent`, with a `documentation` naming the agent), `wait` → `userTask`; edges map to `sequenceFlow` with `name` and, when set, a `documentation` naming the bound and guards. The `bpmndi:BPMNDiagram` holds a `BPMNShape` per pool and node and a `BPMNEdge` with waypoints per flow. All ids are `<level>_<sanitised id>`, so they are valid `xsd:ID` values.

The layout `flowrender.layout(level) -> (positions, waypoints)` is a small layered layout in the standard library, deterministic for one document:

1. Back edges: a depth-first walk from `start`, children in edge order, marks every edge to a node on the current path; they are the loop edges.
2. Layers: the longest path from `start` over the remaining edges.
3. Order in a layer: definition order, then one barycenter pass against the previous layer, ties by definition order.
4. Coordinates: fixed sizes (task and wait 100×80, gate 50×50, events 36×36), 160 px between layers, 120 px between rows; pools stacked vertically with 60 px between them.
5. Waypoints: forward edges leave a shape's right middle and enter the target's left middle with one horizontal–vertical–horizontal bend; back edges leave the bottom middle, run below the pool's lowest row and enter the target's bottom middle.

Rejected:

- **The Graphviz program** (`dot -Tjson`), as the candidate preferred: a non-Python runtime tool, which AGENTS.md and ADR-0058 allow only for test fakes.
- **A `[graph]` extra with `grandalf`**: a new dependency, which the rules of this change forbid; ADR-0035 would also need a new ADR for a third extra.
- **BPMN without diagram data**: bpmn.io would show an empty canvas.

### Decision 8: Read-only and safe output (REQ-407)

`orch flow show` reads only `orch.toml` (through the loaded `Config`). It takes no instance lock, reads no state, calls no `bd`, starts no process and writes nothing. Its text comes from orch's code; the only configured strings are the repo name and the pipeline step names. `config` already restricts step names to `STEP_NAME_RE`, but the renderers do not rely on it: flow-config and the instance layer will bring other strings, so every renderer escapes every label and id as in Decision 5 (XML through `ElementTree`) and passes labels through `flow.one_line`, which removes control characters and line breaks. Ticket titles do not appear in this change; when orch-graph adds instances, their titles pass through `flow.one_line` and the same escaping.

### Decision 9: Generated diagrams in the docs (REQ-408)

`docs/architecture.md`, section "Flow", gets a subsection "The flow as data" with three Mermaid blocks, each between `<!-- generated: flow <level> -->` and `<!-- end generated: flow <level> -->`: the output of `orch flow show --level <level> --format mermaid` for a repo with default `[general]` values. The pipeline block uses a repo whose steps are `close-candidates`, `propose`, `approve-proposal`, `plan`, `release`, `restart-self`; the text above the block names them. `tests/unit/test_flow_docs.py` builds the same output with `flowrender` in process, asserts the blocks are equal, and prints the regenerated block on failure. The hand-written multi-repo diagram stays (no level covers it), and the table "A ticket's life" stays as the prose reference with a link to the ticket diagram. `docs/guide/ticket-life.md` links to the generated ticket diagram.

Rejected:

- **Rendering diagrams at docs build time** through a Sphinx extension that imports `beads_orch`: the build must not depend on the package being importable, and the Markdown must still render on GitHub.

### Invariants

- **No push:** untouched; the command runs nothing.
- **Branch moves only through `merge_into`:** untouched; the definition describes the guards (Decision 4), and the drift check (Decision 2) fails when the named guard functions disappear.
- **Hooks never stop the loop:** no hook event is added; the command is outside the loop.
- **No `shell=True`, no subprocess:** the command starts no process.
- **Untrusted data:** configured names are escaped per format (Decision 8); no ticket text is read.

## Implementation guidance

The tasks of `openspec/changes/flow-show/tasks.md` (2–4) cut this into tickets; each names its tests.

- `src/beads_orch/flowdef.py` (new; imports `hooks` and `config` types only at module level, the referenced modules only inside `drift`):
  - frozen dataclasses `Node(id: str, type: str, actor: str, label: str, code: str | None, sublevel: str | None)`, `Edge(src: str, dst: str, label: str, condition: str, guards: tuple[str, ...], moves: str | None, bound: str | None)`, `Bound(id: str, key: str | None, default: int)`, `Guard(id: str, label: str, code: str)`; the `ticket` and `change` levels and the guards as module tuples (Decision 1); the pipeline step templates for the nine built-in step kinds (Decision 6).
  - `build(cfg: Config, db: str, levels: Sequence[str] | None = None) -> dict` (Decisions 3 and 6), bound values from `cfg.general` with the defaults when unset.
  - `drift(definition: ... | None = None) -> list[str]` (Decision 2).
  - `validate(doc: dict) -> list[str]` (Decision 4).
- `src/beads_orch/flowrender.py` (new; imports `flow` for `one_line`, never `flowdef` internals beyond the document): `render(doc: dict, fmt: str) -> str` and `layout(level: dict) -> tuple[dict[str, tuple[int, int, int, int]], dict[str, list[tuple[int, int]]]]` (Decisions 5 and 7).
- `src/beads_orch/cli.py`: the group `flow` with `show` and its options and help; `cmd_flow_show` loads the configuration like `orch prompts show`, returns 2 for an unknown repo (stderr names it), returns 1 with the problems on stderr when `validate` is not empty, else prints `render(...)` and returns 0. No lock, no state, no `bd`. The fixed choices complete like every other choice.
- Docs: `docs/architecture.md` (two module rows, the generated diagrams of Decision 9), `docs/reference/flow-graph.md` (new, in the toctree; the contract of Decision 3), `docs/reference/cli.md`, `README.md`, `docs/guide/ticket-life.md` (link), `docs/security/threat-model.md` (Requirement index and assessment, by the security architect), one fragment `changelog.d/+flow-show.added.md`.
- Tests, offline and in process: `tests/unit/test_flowdef.py`, `tests/unit/test_flowdef_validate.py`, `tests/unit/test_flowrender.py`, `tests/unit/test_flowrender_bpmn.py`, `tests/unit/test_flow_cli.py`, `tests/unit/test_flow_docs.py`, plus the help and completion tests. No integration or e2e test: nothing needs a process, git or a fake. No test is weakened.

## Consequences

- New: the CLI command `orch flow show`; the modules `flowdef.py` and `flowrender.py`; the JSON document `orch-flow` v1 (`--format json`), documented in `docs/reference/flow-graph.md`. No `orch.toml` key, no state field, no result-file field, no hook event, no label and no Feature is added; no kind, placeholder, environment variable or dependency either.
- **Not BREAKING:** nothing that orch runs changes.
- **Follow-ups:** `beads-orch-fep` (orch-graph) fills the instance layer; `beads-orch-gej3` (flow-config) makes the flow configurable and reuses `flowdef.validate`; `beads-orch-izs` (orch-ui) reads `orch-flow` v1.
- **Security.** The command is read-only (no state, lock, `bd`, process or write), its strings come from code and validated configuration, every renderer escapes ids and labels (REQ-407), and BPMN is marked not executable. The security architect adds the threat-model index lines REQ-399..REQ-408 and the assessment in a separate ticket.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | The definition can be right by name and wrong in meaning: the drift check catches renamed functions, keys and step kinds, not a changed branch inside `process_work`. | The docs diagrams are generated, so a reviewer sees the flow next to the prose of "A ticket's life"; flow-config later makes the definition the source. |
  | The layout is plain: long back edges run below the pool, and crossings are reduced by one barycenter pass only. | bpmn.io and Camunda Modeler can re-layout on open. Accepted for small graphs (at most about 20 nodes per level). |
  | `v` 1 binds orch-ui. | Changes to the document follow the compatibility rule of Decision 3. |

- **Migration:** none: a new command and a new document; nothing stored changes, and no workspace changes its `orch.toml`.
