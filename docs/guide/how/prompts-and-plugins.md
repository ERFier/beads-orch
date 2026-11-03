# Prompts and plugins

Features: `prompt-overrides`, `plugins`

## What it does

You can change what orch tells its agents and add behaviour of your own. Bundled prompts can be overridden per workspace, and Python plugins can register hooks, notification channels and similar extension points.

## When it acts

At start for plugins: orch imports them once. At each agent run for prompts: a file in the prompts directory replaces the bundled prompt of the same name.

## What you see

- Your prompt text in the agent's task instead of the bundled one.
- `orch prompts` lists the bundled prompts or copies them out for editing.
- A plugin that fails is logged; it never stops the loop.

## What you can decide

- `workspace.prompts_dir`: the directory of your prompt overrides.
- `plugins.modules`, `plugins.files`: Python modules and files to load.
- Keep a prompt's first line: orch and the test fakes recognise roles by it.
- Keys are in [Configuration](../../reference/configuration.md); `orch prompts` is in [CLI](../../reference/cli.md); bundled prompts are in [Prompts](../../reference/prompts.md).

## Details

[ADR-0001](../../adr/0001-standalone-package-with-extension-points.md) (extension points), [ADR-0063](../../adr/0063-prompt-show.md) and [Extending orch](../../extending.md).
