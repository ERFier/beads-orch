# Design

## Context

The decisions rely on these facts (`src/beads_orch/pipeline.py`, `src/beads_orch/kinds.py`, `src/beads_orch/gitops.py`, `src/beads_orch/specs.py`, `src/beads_orch/archive.py`, `src/beads_orch/hooks.py`, `src/beads_orch/flow.py`, `src/beads_orch/cli.py`, `docs/architecture.md`; ADR-0004, ADR-0019, ADR-0024, ADR-0026, ADR-0035, ADR-0041, ADR-0058; 2026-10-30):

- **Pipeline.** `pipeline.run_step` calls the function registered in `hooks.STEP_KINDS` for the current step; `hooks.BUILTIN_STEP_KINDS` holds the nine built-in names (`command:` and `human:` are prefixes). `done` advances, `wait` keeps the step, `fail` holds with a hold ticket for a human; `orch pipeline resume` runs the step again, `orch pipeline skip` continues after it. A repo's order is `[repos.<db>.pipeline] steps`; plugins add step kinds.
- **Change tree (ADR-0041).** `propose` creates the change ticket and the proposal ticket; `approve-proposal` makes the proposal merge wait for a human; `plan` calls `specs.plan_change`; the planner creates the tickets below the change ticket (decision tickets with `role:arch`, security plans with `role:security-arch` among them); a replan (`kinds.process_replan`, bounded by `max_replans`) replaces a ticket; the archive ticket runs `archive.process_archive`; with an integration branch, `specs.sync_specs` hands the epic to `gitops.merge_or_hold` and `do_merge` merges the change into the base branch.
- **One ticket (kind `work`).** `docs/architecture.md`, "A ticket's life", steps 1–7: `gitops.ticket_worktree`, the agent run, the post-run checks and attempt gate in `kinds.process_work` and `gitops.run_gate`, the review ticket and `kinds.process_review`, `gitops.hold_for_approval`, `gitops.do_merge` with `ensure_base`, the merge gate and `merge_into`. Loops: a red attempt gate (`max_attempts`, default 2, then a replan up to `max_replans`, default 1, else `needs-human`), `changes_requested` (`max_review_rounds`, default 2, then `escalate_to` or `needs-human`), a send-back through `gitops.send_back` (`max_sendbacks`, default 3, then `needs-human`).
- **Name taken.** `flow.py` already holds the dispatch stages and `flow.one_line`; the new module needs another name.
- **Runtime tools.** AGENTS.md: non-Python tools only for test fakes, never required to run orch. ADR-0058 rejected mermaid-cli at docs build time for that reason. The docs site already renders Mermaid fences (`sphinxcontrib-mermaid`).
- **Read-only commands.** `orch prompts show` and `orch pipeline` (without a writing form) read configuration and state without the instance lock.

Goals:
- A machine-readable description of today's flow that a test keeps equal to the code.
- One document shape that orch-ui can read for the flow now and for instances later (`beads-orch-fep`).
- Validation rules that flow-config (`beads-orch-gej3`) can reuse.
- Human-readable output in the terminal and in the docs, and BPMN that opens in bpmn.io or Camunda Modeler.

Non-goals:
- Running the flow from the definition, or configuring it.
- Filling the instance layer.
- Any runtime dependency or non-Python program.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the reserved ids REQ-399..REQ-408 (`orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index. The ADR number ADR-0080 is reserved.

| ID | Requirement | Capability |
|---|---|---|
| REQ-399 | Today's flow is defined as data at three levels | flow-show |
| REQ-400 | The flow definition stays in step with the code | flow-show |
| REQ-401 | One versioned graph document for flow and instances | flow-show |
| REQ-402 | Flow graphs are validated | flow-show |
| REQ-403 | Instance nodes link to flow steps | flow-show |
| REQ-404 | The pipeline level follows the repo's configured steps | flow-show |
| REQ-405 | orch flow show prints the flow in five formats | flow-show |
| REQ-406 | BPMN output carries a built-in layout | flow-show |
| REQ-407 | orch flow show is read-only and escapes configured names | flow-show |
| REQ-408 | The documented flow diagrams are generated | flow-show |

## Decisions

### Decision 1: A description next to the code, not a flow engine

`src/beads_orch/flowdef.py` holds the definition as Python data (tuples of frozen dataclasses `Node`, `Edge`, `Bound`, `Guard`) and `build(cfg, db) -> dict`, which returns the graph document of Decision 3 for one repo. The loop, the kinds and the pipeline keep their code; nothing in them reads `flowdef`. The definition is a description, and Decision 2 keeps it honest.

The levels:

**`ticket`** (one ticket of kind `work`):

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

Edges: `start → dispatch → implement → post-run-checks → attempt-gate`; `post-run-checks → implement` (base conflict, send-back, bound `max_sendbacks`); `attempt-gate → implement` (red, bound `max_attempts`); `attempt-gate → replan` (attempts used up, bound `max_replans`); `attempt-gate → needs-human` (replans used up, or an `env` failure); `replan → closed` (the sub-tickets carry the work; the change level shows them); `attempt-gate → review` (green, or `run_tests = false`); `attempt-gate → approval` (no `review_role`); `review → implement` (`changes_requested`, bound `max_review_rounds`); `review → implement` (base conflict before the review, send-back, bound `max_sendbacks`); `review → needs-human` (rounds used up without `escalate_to`); `review → approval` (`approved`); `approval → merge` (no human needed: `require_approval = false`, a clear `policy` decision, or a member of an integration change); `approval → human-approval → merge` (`orch approve`); `merge → implement` (conflict or red merge gate, send-back, bound `max_sendbacks`); `merge → needs-human` (send-backs used up); two edges `merge → merged`, labelled `into base` (moves `base`) and `into integration branch` (moves `integration`), each with the guards Decision 4 requires; `needs-human → dispatch` (label removed); `needs-human → closed`.

**`change`** (one OpenSpec change):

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

`decisions` stands for the `role:arch` and `role:security-arch` tickets the planner creates when it needs them. Edges include the optional paths (`approve-proposal` only with that step; `decisions` only when created; `change-merge` only with an integration branch, guards of Decision 4) and `tickets → replan → tickets` (bound `max_replans`). The proposal merge moves `base` (guards of Decision 4).

**`pipeline`** (one repo): Decision 6.

*Rejected:* **a flow engine that runs the definition** (for example SpiffWorkflow). It would be a runtime dependency and a second path past orch's guards; making the flow configurable is flow-config's job (`beads-orch-gej3`). **A JSON or TOML data file in the package.** It needs a loader and package data for no gain; Python data is type-checked by mypy and imports nothing.

### Decision 2: A drift check keeps the definition in step

`flowdef.drift() -> list[str]` returns one line per mismatch, and `tests/unit/test_flowdef.py` asserts it returns `[]`:

1. every name of `hooks.BUILTIN_STEP_KINDS` has a pipeline step template, and every template names a built-in step kind;
2. every `code` reference (`module.name`, below `beads_orch`) resolves with `importlib.import_module` and `getattr`;
3. every bound key appears as a quoted string (`"max_attempts"`) in the source of its `code` reference's module (`inspect.getsource`), and as a key, set or commented out, in the bundled template `templates/orch.toml` (the source of the generated `docs/reference/configuration.md`), and the bound's `default` equals the template's value;
4. every guard's `code` resolves.

A renamed function, a renamed key or a new built-in step kind makes the test fail with a line naming it. Imports happen only inside `drift`, so `orch flow show` imports nothing extra.

*Rejected:* **deriving the graph from the code** (AST walks over `kinds.py`). The branches are spread over many functions and conditions; a derived graph would be unreadable and break with every refactor. **Checking only by review.** The candidate asks for a test.

### Decision 3: The graph document `orch-flow` v1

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
- Compatibility: a reader ignores unknown keys; adding a key or an enum value keeps `v` 1; removing or renaming one raises `v` and needs a `changed` fragment. `docs/reference/flow-graph.md` is the contract.

*Rejected:* **a JSON Schema file as the contract.** Testing it in orch needs a validator package (a new dev dependency at least) and still not the graph rules of Decision 4; the Markdown reference plus `validate` and the JSON output are enough for orch-ui's compatibility tests. **Two documents** (flow and instances). The UI would have to join them; one document with a `step` link is what the candidate asks for.

### Decision 4: Validation in the standard library

`flowdef.validate(doc) -> list[str]` returns one line per problem (empty when valid); `build` output must always validate, and the unit tests run it on every level with default and non-default configuration. The rules, per level:

1. Shape: the keys and enum values of Decision 3; ids unique; every edge's ends, bound and guards exist.
2. Exactly one `start` node and at least one `end` node.
3. Every node is reachable from `start`, and an `end` node is reachable from every node.
4. Every cycle passes an edge with a `bound` or a node with actor `human`. Checked per strongly connected component (Tarjan, iterative): a component with more than one node, or a self-loop, must contain such an edge or node.
5. Every edge with `moves` carries the guards its target needs: `base` needs `base-check`, `merge-gate`, `approval` and `merge-into`; `integration` needs `base-check`, `merge-gate` and `merge-into`; `release` needs `release-gate` and `merge-into`.
6. Instance layer: every `step` names an existing `<level>:<node>`, every relation names existing instances.

The guards map to code: `base-check` → `gitops.ensure_base`, `merge-gate` → `gitops.run_gate`, `approval` → `gitops.hold_for_approval`, `merge-into` → `gitops.merge_into`, `release-gate` → `gitops.release_gate`.

*Rejected:* **networkx** for reachability and cycles: a dependency for three small graph walks.

### Decision 5: `orch flow show`, five formats

`orch flow show [--repo DB] [--level pipeline|change|ticket] [--format text|mermaid|dot|bpmn|json]` (`flowrender.py`). `--repo` defaults to the system repo; an unknown repo exits 2 naming it. Without `--level` every level prints, in the order `pipeline`, `change`, `ticket`. `--format` defaults to `text`. The command validates the document before printing; a problem (a defect of the definition, which the unit tests catch first) prints the problems on stderr and exits 1.

- `text`: per level a heading line `<level> (<repo>)`, then one line per node in definition order, `  <id> [<actor>] <label>`, and below it one line per outgoing edge, `    → <to>  <label>` plus `  (bound <key> = <value>)` and `  (guards <ids>)` when set.
- `mermaid`: `flowchart LR` with one `subgraph` per level; node ids `<level>_<id>` with every character outside `[A-Za-z0-9_]` replaced by `_`; labels in double quotes with `"` written `#quot;`; shapes by type (start/end `([…])`, gate `{…}`, wait `[/…/]`, task `[…]`); bounded edges `-. "label" .->`.
- `dot`: `digraph orch_flow` with one `subgraph cluster_<level>`; every id and label a double-quoted string with `\` and `"` escaped and line breaks removed.
- `json`: the document of Decision 3, `json.dumps(..., indent=2, sort_keys=False)`.
- `bpmn`: Decision 7.

All renderers are pure functions of the document, so tests compare strings without a process.

*Rejected:* **`--format svg` or `png`.** Both need a renderer program (Decision 7). **One command per format.** Five commands for one document.

### Decision 6: The pipeline level is built from the repo's configuration

The pipeline level of repo `db` has `start` (a finished change is queued), one node per entry of `C.pipelines[db]["steps"]` in order, and `end` (`done`). Each step node gets `id` `<n>-<step>` (its 1-based position, so the order shows in the id), the label of the step, the template of its kind (`command:` and `human:` by prefix, `actor` `human` for `human:` and `approve-proposal`), and edges `→ next` (`done`), `→ hold-<n>` (`fail`), a `wait` node `hold-<n>` (actor `human`) with `→ <n>-<step>` (`resume`) and `→ next` (`skip`). A `wait` outcome is a self-loop label on the step, not an edge, because it is not a transition. The `release` step's `done` edge carries `moves = "release"` and the guards `release-gate`, `merge-into`; `propose` and `plan` carry `sublevel = "change"`.

A step name that resolves to a plugin step kind becomes a plain `task` node with actor `orch` and `code` `null`; a name that resolves to no kind is shown the same way, labelled `(unknown step kind)`, as `orch run` would refuse it. A repo without a pipeline table gets `start → end` labelled `no [repos.<db>.pipeline] table`.

*Rejected:* **one static pipeline of all built-in steps.** The order is configured per repo and the user watches a concrete repo.

### Decision 7: BPMN 2.0 with a built-in layered layout

`--format bpmn` writes BPMN 2.0 XML with `xml.etree.ElementTree`: one `collaboration` with one `participant` (pool) per printed level, one `process` per pool with `isExecutable="false"`, nodes mapped `start` → `startEvent`, `end` → `endEvent`, `gate` → `exclusiveGateway`, `task` → `serviceTask` (actor `orch`) or `task` (actor `agent`, with a `documentation` naming the agent), `wait` → `userTask`; edges → `sequenceFlow` with `name` and, when set, a `documentation` naming the bound and guards. The `bpmndi:BPMNDiagram` holds a `BPMNShape` per pool and node and a `BPMNEdge` with waypoints per flow. All ids are `<level>_<sanitised id>`, so they are valid `xsd:ID` values.

The layout (`flowrender.layout(level) -> (positions, waypoints)`) is a small layered layout in the standard library, deterministic for one document:

1. Back edges: a depth-first walk from `start`, children in edge order, marks every edge to a node on the current path; they are the loop edges.
2. Layers: the longest path from `start` over the remaining edges.
3. Order in a layer: definition order, then one barycenter pass against the previous layer, ties by definition order.
4. Coordinates: fixed sizes (task and wait 100×80, gate 50×50, events 36×36), 160 px between layers, 120 px between rows; pools stacked vertically with 60 px between them.
5. Waypoints: forward edges leave a shape's right middle and enter the target's left middle with one horizontal–vertical–horizontal bend; back edges leave the bottom middle, run below the pool's lowest row and enter the target's bottom middle.

*Rejected:* **the Graphviz program** (`dot -Tjson`) as the candidate preferred: a non-Python runtime tool, which AGENTS.md and ADR-0058 allow only for test fakes. **A `[graph]` extra with `grandalf`**: a new dependency, which the rules of this change forbid; ADR-0035 would also need a new ADR for a third extra. **BPMN without diagram data**: bpmn.io would show an empty canvas.

### Decision 8: Read-only and safe output

`orch flow show` reads only `orch.toml` (through the loaded `Config`). It takes no instance lock, reads no state, calls no `bd`, starts no process and writes nothing. Its text comes from orch's code; the only configured strings are the repo name and pipeline step names. `config` already restricts step names to `STEP_NAME_RE`, but the renderers do not rely on it: flow-config and the instance layer will bring other strings, so every renderer escapes every label and id as in Decision 5 (XML through `ElementTree`) and passes labels through `flow.one_line`, which removes control characters and line breaks. Ticket titles do not appear in this change; when orch-graph adds instances, their titles pass through `flow.one_line` and the same escaping.

### Decision 9: Generated diagrams in the docs

`docs/architecture.md`, section "Flow", gets a subsection "The flow as data" with three Mermaid blocks, each between `<!-- generated: flow <level> -->` and `<!-- end generated: flow <level> -->`, the output of `orch flow show --level <level> --format mermaid` for a repo with default `[general]` values. The pipeline block uses a repo whose steps are `close-candidates`, `propose`, `approve-proposal`, `plan`, `release`, `restart-self`; the text above the block names them. `tests/unit/test_flow_docs.py` builds the same output with `flowrender` in process and asserts the blocks are equal, and prints the regenerated block on failure. The hand-written multi-repo diagram stays (no level covers it), and the table "A ticket's life" stays as the prose reference with a link to the ticket diagram. `docs/guide/ticket-life.md` links to the generated ticket diagram.

*Rejected:* **rendering diagrams at docs build time** through a Sphinx extension that imports `beads_orch`: the build must not depend on the package being importable, and the Markdown must still render on GitHub.

### Invariants

- **No push:** untouched; the command runs nothing.
- **Branch moves only through `merge_into`:** untouched; the definition describes the guards (Decision 4) and the drift check (Decision 2) fails when the named guard functions disappear.
- **Hooks never stop the loop:** no hook event is added; the command is outside the loop.
- **No `shell=True`, no subprocess:** the command starts no process.
- **Untrusted data:** configured names are escaped per format (Decision 8); no ticket text is read.

## Risks / Trade-offs

- **The definition can be right by name and wrong in meaning.** The drift check catches renamed functions, keys and step kinds, not a changed branch inside `process_work`. Mitigation: the docs diagrams are generated, so a reviewer sees the flow next to the prose of "A ticket's life"; flow-config later makes the definition the source.
- **The layout is plain.** Long back edges run below the pool; crossings are reduced by one barycenter pass only. bpmn.io and Camunda Modeler can re-layout on open. Accepted for small graphs (at most about 20 nodes per level).
- **`v` 1 binds orch-ui.** Changes to the document follow Decision 3's compatibility rule.

## Migration Plan

None: a new command and a new document; nothing stored changes.

## Open Questions

None.
