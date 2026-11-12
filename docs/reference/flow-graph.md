# Flow graph

`orch flow show --format json` and `orch graph --format json` print the `orch-flow` document, version 1 ([ADR-0080](../adr/0080-flow-show.md)). It describes the built-in flow of one repo as a graph: the `pipeline`, `change` and `ticket` levels, plus an instance layer for tools that show live work. This page is the contract for readers such as orch-ui. The command is read-only; see [The flow as data](../architecture.md#the-flow-as-data) for the generated diagrams.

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

## Document

| Key | Type | Meaning |
|---|---|---|
| `schema` | string | always `orch-flow` |
| `v` | integer | document version, `1` |
| `repo` | string | the repo the levels were built for |
| `levels` | array of level | one entry per level: `pipeline`, `change`, `ticket` |
| `instances` | array of instance | live items; `orch flow show` emits `[]`, `orch graph` fills it |
| `relations` | array of relation | links between instances; `orch flow show` emits `[]`, `orch graph` fills it |

## Level

| Key | Type | Meaning |
|---|---|---|
| `level` | string | `pipeline`, `change` or `ticket` |
| `nodes` | array of node | |
| `edges` | array of edge | |
| `bounds` | array of bound | the bounds the edges use |
| `guards` | array of guard | the guards the edges use |

## Node

| Key | Type | Meaning |
|---|---|---|
| `id` | string | unique in the level |
| `type` | string | `start`, `end`, `task`, `gate` or `wait` |
| `actor` | string | `orch`, `agent` or `human` |
| `label` | string | display text |
| `code` | string or `null` | the function that does the work, for example `gitops.run_gate` |
| `sublevel` | string or `null` | the level the node expands to (`change:tickets` expands to `ticket`), else `null` |

## Edge

| Key | Type | Meaning |
|---|---|---|
| `id` | string | `<from>><to>:<label>`, unique in the level |
| `from`, `to` | string | node ids |
| `label` | string | short outcome name |
| `condition` | string | when orch takes the edge |
| `guards` | array of string | guard ids |
| `moves` | string or `null` | the branch the edge moves: `base`, `integration` or `release` |
| `bound` | string or `null` | a bound id, or `null` |

## Bound

| Key | Type | Meaning |
|---|---|---|
| `id` | string | unique in the level |
| `key` | string or `null` | the `orch.toml` path, for example `general.max_attempts`; `null` for a fixed bound |
| `value` | integer | the effective value for the repo |
| `default` | integer | the built-in default |

## Guard

| Key | Type | Meaning |
|---|---|---|
| `id` | string | unique in the level |
| `label` | string | display text |
| `code` | string | the guarding function |

The guards map to code: `base-check` is `gitops.ensure_base`, `merge-gate` is `gitops.run_gate`, `approval` is `gitops.hold_for_approval`, `merge-into` is `gitops.merge_into`, `release-gate` is `gitops.release_gate`.

## Instance layer

`instances` and `relations` are lists of records. `orch flow show` emits both empty; `orch graph` ([ADR-0085](../adr/0085-orch-graph.md)) fills them from Beads, orch's state and the run journal, read-only, across all repos. The document version stays 1. Every key in the first table of each record is required and is a non-null string; the optional keys are listed after it.

### Instance

| Key | Type | Meaning |
|---|---|---|
| `id` | string | unique among the instances; `orch graph` writes `<repo>:<bead id>` |
| `kind` | string | one of `ticket`, `change`, `review`, `question` or `work-package` |
| `repo` | string | the repo the instance belongs to |
| `title` | string | display text |
| `status` | string | the instance's status; no fixed enumeration in v1 |
| `step` | string | links the instance to a node as `<level>:<node>`, for example `ticket:attempt-gate` |

Optional keys, written by `orch graph` and absent when there is nothing to show:

| Key | Type | Meaning |
|---|---|---|
| `role` | string or `null` | the ticket's role (`beads.role_of`) |
| `loops` | object | bound id of the `ticket` level (`attempts`, `review-rounds`, `sendbacks`, `conflict-sendbacks`, `replans`) to an integer ≥ 0, so a reader can put a count on the edge that carries the bound |
| `path` | array of record | measured past steps from the run journal, in journal order: `{step, start, end, duration_s, outcome}`; `step` is an existing `<level>:<node>`, `start`, `end` and `outcome` are strings, `duration_s` is a number ≥ 0 |
| `queue` | integer ≥ 1 | the 1-based dispatch queue position, as `orch queue` prints it; absent for items the loop would not start now; a ticket below a running ticket has no `queue`, as in `orch queue` |

The `kind` of an instance is the first rule that applies: `question` (a question file names the row), `work-package` (a key of the state's `wps`), `change` (a top-level epic labelled `change:<name>`), `review` (a review role, or a recorded review of its parent), else `ticket`. The `step` follows a fixed table per kind (a question's step is `ticket:closed`, `ticket:needs-human` or `ticket:implement`; a change's step is `change:done`, a pipeline step, `change:plan`, `change:replan`, `change:security-review` (the stored node while the change security review runs, ADR-0165), `change:archive`, `change:change-merge` or `change:tickets`). For a ticket, the first rule that applies: merged (`ticket:merged`), a hold label (`needs-human` to `ticket:needs-human`, `awaiting-review` to `ticket:review`, `ready-to-merge` to `ticket:human-approval` when a human must approve, `ticket:merge` when none must, `ticket:approval` while undecided or without a decision, `awaiting-repo` to `ticket:implement`), closed (`ticket:closed`), a review, replan, plan or archive role (`ticket:review`, `ticket:replan`, `change:plan`, `change:archive`), status `in_progress` (`ticket:implement`), else `ticket:start`. The full tables are in [ADR-0085](../adr/0085-orch-graph.md), Decisions 3 and 4. A wrong step changes the picture, never an action.

### Relation

| Key | Type | Meaning |
|---|---|---|
| `from` | string | the id of an instance |
| `to` | string | the id of an instance |
| `rel` | string | the kind of relation; no fixed enumeration in v1 |

A relation reads "`from` `rel` `to`". `orch graph` writes these `rel` values:

| `rel` | From → to |
|---|---|
| `parent` | child → parent |
| a Beads dependency type (`blocks`, `discovered-from`, `related`, …, never `parent-child`) | the row holding the dependency → its target |
| `reviews` | review → the reviewed ticket |
| `plans` | change → a ticket of its plan |
| `delegates` | work package → the repo epic it was delegated to |
| `asks` | question → the ticket it blocks |
| `mirrors` | mirror row → question |

Titles and dependency types pass through `core.text.one_line` and the same escaping as every label.

## Validation rules

`flowdef.validate(doc)` returns one line per problem, and the output of `orch flow show` always validates. Per level:

1. Shape: the keys and enumeration values above; ids are unique; every edge's ends, bound and guards exist.
2. Exactly one `start` node and at least one `end` node.
3. Every node is reachable from `start`, and an `end` node is reachable from every node.
4. Every cycle passes an edge with a `bound` or a node with actor `human`.
5. Every edge with `moves` carries the guards its target needs: `base` needs `base-check`, `merge-gate`, `approval` and `merge-into`; `integration` needs `base-check`, `merge-gate` and `merge-into`; `release` needs `release-gate` and `merge-into`.
6. Instance layer: every `step` names an existing `<level>:<node>`, and every relation names existing instances. When present, `role` is a string or `null`; `loops` keys are bound ids of the `ticket` level and values integers ≥ 0; `path` records have an existing `step`, string `start`, `end` and `outcome`, and a finite `duration_s` ≥ 0; `queue` is an integer ≥ 1. Booleans are never numbers.

## Compatibility

A reader ignores unknown keys. Adding a key or an enumeration value keeps `v` at 1. Removing or renaming one raises `v` and needs a `changed` changelog fragment. This page is the contract.
