# Getting started

This page is the order of the first steps. Each step links to the section that holds the details.

1. **Install from a tag.** `pipx install` of the git tag gives you `orch`; check it with `orch --version`. Install the dispatcher you run from a tag, not editable from a checkout that orch works on. See [Install](../../README.md#install).
2. **Write the configuration.** `orch init` writes `orch.toml` for a single repo, `orch init --workspace` a multi-repo skeleton. Edit the gate, the tools and the coauthor trailers. Set `context_tokens` for each tool to the window of its model (the default 128 000 is conservative); see [Context windows and the prompt budget](operations.md#context-windows-and-the-prompt-budget). See [Set up a workspace](../../README.md#set-up-a-workspace) and the keys in [Extending orch](../extending.md).
3. **Create the Beads databases.** Run `bd init` in each repo of the workspace. See [Set up a workspace](../../README.md#set-up-a-workspace).
4. **Check the host.** `orch doctor` prints one line per check, with a hint for each failure. See [Check the host](../../README.md#check-the-host-orch-doctor) and [ADR-0023](../adr/0023-orch-doctor-and-check-registry.md).
5. **Plan and run.** `orch plan "<goal>"` plans at system level, `orch plan --repo <repo> "<goal>"` in one repo. `orch run` then works through the tickets, and `orch run --once` stops after one pass. See [Use](../../README.md#use) and follow a ticket through [A ticket's life](ticket-life.md).
6. **Get notified.** Install with the keyring extra, run `orch secret set ntfy-url` and point `ntfy_url` at the secret in `orch.toml`. See [Install](../../README.md#install) and [Secret keys](../extending.md#secret-keys-adr-0035).

## Layout keys

Step 2 sets the layout of the workspace in `orch.toml`. The defaults apply when a key is left out.

- `workspace.root` (default `..`): the workspace root, relative to `orch.toml`.
- `workspace.system_repo`: the Beads database name of the system repository.
- `workspace.worktree_root` (default `.orch-worktrees`), `workspace.snapshot_root` (`.orch-snapshot`), `workspace.temp_root` (`.orch-tmp`) and `workspace.data_dir` (`.orchestra`): the directories for agent worktrees, snapshots, disposable run files and dispatcher data.
- `host.name`: the operator's host label.
- `repos.*.path`: the repository path, relative to the workspace root.
- `repos.*.base_branch` (default `main`): the branch that receives approved merges.

The full list of keys is in [Configuration](../reference/configuration.md).

## Shell completion

`orch completion bash`, `orch completion zsh` or `orch completion fish` prints a completion script for that shell. Tab completion needs the `completion` extra: `pip install "beads-orch[completion]"`. See [Shell completion](../../README.md#shell-completion).

Before you run `orch` on a real workspace, read [Security assumptions](../../README.md#security-assumptions).

The [workflow pages](ticket-life.md) describe what happens after the first `orch run`.

For the mechanisms that work without configuration, such as dispatch, pauses and their limits, see the [How orch works](how/dispatch.md) pages.
