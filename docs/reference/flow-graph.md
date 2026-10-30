# Flow graph

`orch flow show --format json` prints the `orch-flow` document, version 1 ([ADR-0080](../adr/0080-flow-show.md)). It describes the built-in flow of one repo as a graph: the `pipeline`, `change` and `ticket` levels, plus an instance layer for tools that show live work. This page is the contract for readers such as orch-ui. The command is read-only; see [The flow as data](../architecture.md#the-flow-as-data) for the generated diagrams.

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
| `instances` | array of instance | live items; orch emits `[]` |
| `relations` | array of relation | links between instances; orch emits `[]` |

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

`instances` and `relations` are lists of records. Every key below is required and is a non-null string.

### Instance

| Key | Type | Meaning |
|---|---|---|
| `id` | string | unique among the instances |
| `kind` | string | one of `ticket`, `change`, `review`, `question` or `work-package` |
| `repo` | string | the repo the instance belongs to |
| `title` | string | display text |
| `status` | string | the instance's status; no fixed enumeration in v1 |
| `step` | string | links the instance to a node as `<level>:<node>`, for example `ticket:attempt-gate` |

### Relation

| Key | Type | Meaning |
|---|---|---|
| `from` | string | the id of an instance |
| `to` | string | the id of an instance |
| `rel` | string | the kind of relation; no fixed enumeration in v1 |

orch emits both lists empty; orch-graph ([`beads-orch-fep`](https://github.com/tommylehmann/beads-orch)) fills them, and its titles pass through `flow.one_line` and the same escaping as every label.

## Validation rules

`flowdef.validate(doc)` returns one line per problem, and the output of `orch flow show` always validates. Per level:

1. Shape: the keys and enumeration values above; ids are unique; every edge's ends, bound and guards exist.
2. Exactly one `start` node and at least one `end` node.
3. Every node is reachable from `start`, and an `end` node is reachable from every node.
4. Every cycle passes an edge with a `bound` or a node with actor `human`.
5. Every edge with `moves` carries the guards its target needs: `base` needs `base-check`, `merge-gate`, `approval` and `merge-into`; `integration` needs `base-check`, `merge-gate` and `merge-into`; `release` needs `release-gate` and `merge-into`.
6. Instance layer: every `step` names an existing `<level>:<node>`, and every relation names existing instances.

## Compatibility

A reader ignores unknown keys. Adding a key or an enumeration value keeps `v` at 1. Removing or renaming one raises `v` and needs a `changed` changelog fragment. This page is the contract.
