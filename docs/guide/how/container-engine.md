# Container engine

Features: `container-engine`

## What it does

When a repo's agents or gates run in containers, orch drives a rootless or remote engine (podman or docker) itself. It refuses an engine that would hand agents more power than you meant, such as a rootful local one.

## When it acts

Only when `[containers]` is set. Without it orch starts no container and never talks to an engine.

## What you see

- Containers for agent and gate runs, named by orch and removed when the run ends.
- A refusal with the reason (rootful engine, unsafe volume options, bad endpoint) instead of a silent start.
- `orch doctor` reports the engine it found and what it checked.

## What you can decide

- `containers.engine`: `podman` or `docker`.
- `containers.endpoint`: a local socket or a TCP endpoint; `containers.tls_dir` holds its TLS files.
- `containers.compose`: the compose command as an argument list.
- `containers.allow_rootful`: accept a rootful local engine on purpose.
- `containers.agent_objects`: which engine objects an agent may use.
- All keys are in [Configuration](../../reference/configuration.md); `orch doctor` is in [CLI](../../reference/cli.md).

## Details

[ADR-0083](../../adr/0083-container-engine.md) and the `container-engine` spec in `openspec/specs/container-engine/spec.md`.
