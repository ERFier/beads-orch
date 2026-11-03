# Doctor

Features: `doctor`

## What it does

`orch doctor` checks the host, the configuration and the tools before work starts: git and `bd`, the repos and their databases, the agent tools and their credentials, containers, and the configured gate. It reports each finding with a hint how to fix it.

## When it acts

When you run `orch doctor`. A check is a pure reader: it changes no repo and no ticket. Checks that need a tool you have not configured stay quiet.

## What you see

- One line per check, grouped, with a status: `ok`, `warn` or `fail`.
- A non-zero exit code when a check reports `fail`, so scripts and CI can stop early.
- `--list` shows the checks without running them.

## What you can decide

- Run it after changing `orch.toml` or a tool, and before a first `orch run`.
- Run one check with `--only NAME`, add the gate setup probe with `--gate` or run each agent tool once with `--live` (uses quota); all in [CLI](../../reference/cli.md).
- What it checks follows the keys in [Configuration](../../reference/configuration.md).

## Details

[ADR-0023](../../adr/0023-orch-doctor-and-check-registry.md) (check registry) and the [workspace-doctor spec](../../../openspec/specs/workspace-doctor/spec.md).
