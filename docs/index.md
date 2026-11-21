# beads-orch

`orch` is a dispatcher for multi-repo development with coding agents. It reads tickets from
Beads databases, one per repo, runs a coding agent per ticket in its own git worktree, checks
the result with an acceptance gate and merges after approval. It never pushes. Start with the
[README](/README.md).

```{toctree}
:caption: Getting started
:hidden:

/README
/docs/guide/getting-started
```

```{toctree}
:caption: Workflows
:hidden:

/docs/guide/ticket-life
/docs/guide/questions
/docs/guide/approvals
/docs/guide/changes
/docs/specs
/docs/guide/candidates
/docs/guide/skills
/docs/guide/operations
```

```{toctree}
:caption: How orch works
:hidden:
:glob:

/docs/guide/how/*
```

```{toctree}
:caption: Architecture
:hidden:

/docs/overview
/docs/architecture
/docs/architecture-target
/docs/beads
/docs/security/threat-model
/docs/security/security-requirements
/docs/security/requirements/README
/docs/security/risk-register
/docs/security/dfd
/docs/run-statistics
```

```{toctree}
:caption: Dependencies
:hidden:

/docs/dependencies
```

```{toctree}
:caption: Ideas and decisions
:hidden:
:glob:

/docs/ideas
/docs/adr/*
```

```{toctree}
:caption: Reference
:hidden:
:glob:

/docs/reference/labels
/docs/reference/cli
/docs/reference/configuration
/docs/reference/prompts
/docs/reference/result-file
/docs/reference/flow-graph
/docs/extending
/openspec/specs/*/spec
```

```{toctree}
:caption: Contributing
:hidden:
:glob:

/CONTRIBUTING
/AGENTS
/docs/development
/docs/agents/*
/CHANGELOG
```
