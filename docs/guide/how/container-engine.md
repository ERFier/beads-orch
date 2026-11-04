# Container engine
Features: `container-engine`

## What it does

orch drives a rootless or remote engine (podman or docker) itself, for the doctor check, the start clean-up and the sweep after each agent run. No agent or gate run is started in a container by this mechanism. It refuses an engine that would hand agents more power than you meant, such as a rootful local one.

## When it acts

Only when `[containers]` is set. Without it orch starts no container and never talks to an engine.

## What you see

- Start clean-up: at `orch run` start, orch removes the containers, pods, volumes and networks an earlier crashed or rebooted run left under its compose project label. A failure is logged and the loop starts.
- Agent sweep: after each agent run, orch lists the engine objects and handles the new ones the run left: removed (`agent_objects = "remove"`, recorded in the ticket's history) or only reported (`"report"`).
- A refusal with the reason (rootful engine, unsafe volume options, bad endpoint) instead of a silent start.
- `orch doctor` reports the engine it found and what it checked.

## What you can decide

- `containers.engine`: `podman` or `docker`.
- `containers.endpoint`: a local socket or a TCP endpoint; `containers.tls_dir` holds its TLS files.
- `containers.compose`: the compose command as an argument list.
- `containers.allow_rootful`: accept a rootful local engine on purpose.
- `containers.agent_objects`: whether the sweep removes (`remove`) or only reports (`report`) the engine objects an agent run left.
- All keys are in [Configuration](../../reference/configuration.md); `orch doctor` is in [CLI](../../reference/cli.md).

## Details

[ADR-0083](../../adr/0083-container-engine.md) and the `container-engine` spec in `openspec/specs/container-engine/spec.md`.
