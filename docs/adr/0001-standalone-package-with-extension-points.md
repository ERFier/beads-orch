# ADR-0001: Standalone package with configuration discovery and extension points

Status: Accepted · Date: 2026-10-05
Clarified by ADR-0004 (stdlib-only scope applies to the runtime package).

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (D1): no runtime dependencies scoped to the installed package; Go allowed for test fakes; [ADR-0035](0035-secrets.md) (D1): optional runtime extra keyring (via ADR-0004 D1); [ADR-0077](0077-completion-ids.md) (D1): second optional extra completion/argcomplete (via ADR-0035); [ADR-0168](0168-legacy-dissolution.md) (D4): module split replaced by layer packages core/ports/services/platform/store/adapters/app.

## Context

The dispatcher started as `orchestra/orch.py` inside a workspace's system repo: one file, with its configuration and prompts next to it. Several workspaces would each carry a copy that drifts. Changing it with its own workflow is hard when one file holds everything. And a small local model can only work on tickets that touch a few files.

## Decision

1. **Packaging.** The dispatcher is the package `beads-orch` (import `beads_orch`, command `orch`), installed from git tags. The names `orch` and `orchestra` exist on PyPI as unrelated projects, so the distinct name avoids dependency confusion. There are no runtime dependencies.
2. **Workspace configuration.** It lives in `orch.toml` in the system repo and is found via `--config` → `$ORCH_CONFIG` → upward search. Runtime data goes next to it in `.orchestra/`.
3. **Prompts.** They are bundled as package data. A workspace may override them per file via `prompts_dir`. Project rules stay in each project's `role_notes_dir`.
4. **Module split.** The code is split into small modules with one-directional dependencies (docs/architecture.md).
5. **Extension points.** These are a kind registry (`@kind`), a fixed set of events (`@on`), and plugins loaded from `[plugins]`. Hooks cannot stop the loop.
6. **Self-hosting.** The repo is developed with its own workflow. The test suite runs the full flow with fake `bd` and fake agents, so the gate protects the dispatcher's own behaviour.

## Rejected alternatives

- **Keep the script in the system repo.** No versioning across workspaces, and no clean way to test.
- **Entry-point plugins (`importlib.metadata`).** More machinery than needed for a handful of operator-owned plugins; explicit `[plugins]` is visible in the config.
- **Arbitrary events.** A fixed list keeps the contract reviewable and testable.

## Consequences

- Workspaces must pin a tag and update deliberately.
- Changing a bundled prompt's first line or a result-file field is a contract change: fake agent, docs and changelog must follow.
- Plugins run with the operator's rights; they are part of the trusted configuration.
