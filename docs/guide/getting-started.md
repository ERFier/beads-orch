# Getting started

This page is the order of the first steps. Each step links to the section that holds the details.

1. **Install from a tag.** `pipx install` of the git tag gives you `orch`; check it with `orch --version`. Install the dispatcher you run from a tag, not editable from a checkout that orch works on. See [Install](../../README.md#install).
2. **Write the configuration.** `orch init` writes `orch.toml` for a single repo, `orch init --workspace` a multi-repo skeleton. Edit the gate, the tools and the coauthor trailers. See [Set up a workspace](../../README.md#set-up-a-workspace) and the keys in [Extending orch](../extending.md).
3. **Create the Beads databases.** Run `bd init` in each repo of the workspace. See [Set up a workspace](../../README.md#set-up-a-workspace).
4. **Check the host.** `orch doctor` prints one line per check, with a hint for each failure. See [Check the host](../../README.md#check-the-host-orch-doctor) and [ADR-0023](../adr/0023-orch-doctor-and-check-registry.md).
5. **Plan and run.** `orch plan "<goal>"` plans at system level, `orch plan --repo <repo> "<goal>"` in one repo. `orch run` then works through the tickets, and `orch run --once` stops after one pass. See [Use](../../README.md#use) and follow a ticket through [A ticket's life](ticket-life.md).
6. **Get notified.** Install with the keyring extra, run `orch secret set ntfy-url` and point `ntfy_url` at the secret in `orch.toml`. See [Install](../../README.md#install) and [Secret keys](../extending.md#secret-keys-adr-0035).

Before you run `orch` on a real workspace, read [Security assumptions](../../README.md#security-assumptions).

The [workflow pages](ticket-life.md) describe what happens after the first `orch run`.

For the mechanisms that work without configuration, such as dispatch, pauses and their limits, see the [How orch works](how/dispatch.md) pages.
