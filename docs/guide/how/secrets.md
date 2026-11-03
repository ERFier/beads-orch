# Secrets

Features: `secrets`

## What it does

Tokens and passwords stay out of `orch.toml`. A key that needs one holds a reference instead, and orch looks the value up in an environment variable or in the system keyring when it needs it.

## When it acts

When a key with a secret reference is read, and when you run `orch secret`. Agents and gates do not inherit the secrets orch uses itself.

## What you see

- `orch secret` stores, removes and checks references; values are never printed.
- `orch doctor` lists references that do not resolve, without showing a value.
- Without the optional `keyring` extra, orch still runs and names the extra when a keyring reference needs it.

## What you can decide

- `secrets.keyring_service`: the keyring service name (default `beads-orch`).
- Which keys hold a reference: any key documented as a secret, such as `notify.ntfy_token`.
- Install `beads-orch[keyring]` to use the keyring.
- Keys are in [Configuration](../../reference/configuration.md); `orch secret` is in [CLI](../../reference/cli.md).

## Details

[ADR-0035](../../adr/0035-secrets.md) and the `secrets` spec in `openspec/specs/secrets/spec.md`.
