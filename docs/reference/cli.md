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
