# Layered configuration

Features: `team-config`, `repo-config`

## What it does

orch reads its settings from layers: a pinned team file, your own files and the workspace `orch.toml`. A repo may also carry its own settings file, read from its base branch. Each layer may set only the keys its scope allows.

## When it acts

Whenever orch loads the configuration: at every start and every pass. A team file is used only at its pinned commit or package version.

## What you see

- The same effective configuration on every machine that pins the same team file.
- A clear error when a layer sets a key it may not set, or a pin does not resolve.
- `orch config show` prints each value with the layer it came from.

## What you can decide

- `team.path`, `team.rev`, `team.file`: a local git source, the pinned commit and the file in it.
- `team.package`, `team.version`: a pinned installed distribution instead.
- `repos.*.repo_config`: opt a repo in to its own settings file.
- All keys are in [Configuration](../../reference/configuration.md); `orch config` is in [CLI](../../reference/cli.md).

## Details

[ADR-0086](../../adr/0086-layered-config.md) (Decisions 5 and 6) and the `layered-config` spec in `openspec/specs/layered-config/spec.md`.
