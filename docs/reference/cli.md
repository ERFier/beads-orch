# CLI reference

This reference is generated from the bundled `orch` argument parser.

```{include} generated/cli.md
```

## orch config show

The options above are generated. `orch config show` prints one line per effective key in catalog
order, with the scope and source (file and line) that set it, what it overrides and the lock that
holds it, then one line per scope: `loaded`, `absent` or `ignored: <reason>`. Secret keys show only
their source and whether they resolve, never a value. It is read-only: it takes no lock and writes
nothing.

With `--json` it prints one object:

```
{"v": 1,
 "selection": {"repo", "role", "path", "ticket", "paths"},
 "scopes": [{"scope", "source", "state", "reason"}],
 "keys": [{"key", "value", "secret", "scope", "source", "line", "default", "allowed",
           "overrides", "locked_by"}],
 "components": [...]}
```

## orch flow

`orch flow show` prints orch's built-in flow, read-only. `--level` takes `pipeline`, `change`, `archive`, `ticket` or `review`; without it all five levels print. `--format` takes `text`, `mermaid`, `dot`, `bpmn` or `json`.

`orch flow drift` reports the transitions the flow engine refused (a ticket, review, change, bug batch, mini change or archive held with `flow: no edge for <outcome> at <node>`), grouped by signature and read from the run journal only. It takes `--repo DB` and `--format text|json`. Exit codes: 0 none (or the journal is off), 1 refused transitions recorded, 2 unknown repo. See [Flow engine](../guide/how/flow-engine.md).
