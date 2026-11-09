# Roles and tools
Features: `roles-and-tools`

## What it does

A role is a job such as worker, reviewer or planner. Each role names a processor kind, a prompt and one or more tools. A tool is the program that runs the agent. The bundled `worker.md` prompt is the worker's instruction.

## When it acts

Whenever orch starts an agent: it looks up the ticket's role, picks the first usable tool and renders the role's prompt. A reviewer is chosen from another model family when `roles.*.cross_family` asks for it. The planner gives each ticket the smallest-scope role whose description fits and splits work so that as much as is reasonable fits it.

## What you see

- `orch status` and the run journal name the role and tool of each run.
- The agent works in its own worktree and answers with one result file.

## What you can decide

- `roles.*.kind`, `roles.*.prompt`, `roles.*.tools` and the other `roles.*` keys shape a role.
- `roles.*.description` sets what the planner is told a role takes.
- `tools.*.cmd`, `tools.*.model`, `tools.*.provider` and the other `tools.*` keys describe a tool.
- `tools.*.context_tokens` is the context window of the tool's model. The start prompt of a run is capped to `general.prompt_share_pct` of it (10 % by default), and `repos.*.prompt_caps` limit each growing part. Worked examples, what is cut and how to check it: [Context windows and the prompt budget](../operations.md#context-windows-and-the-prompt-budget); the rule is [ADR-0107](../../adr/0107-prompt-budget.md).
- Keys are in [Configuration](../../reference/configuration.md), commands in [CLI](../../reference/cli.md); the bundled prompts are listed in [Prompts](../../reference/prompts.md).

## Details

[ADR-0027](../../adr/0027-role-catalog-and-cross-family-review.md), [ADR-0016](../../adr/0016-tool-lists-and-codex.md) and the specs [role-catalog](../../../openspec/specs/role-catalog/spec.md) and [tool-selection](../../../openspec/specs/tool-selection/spec.md). The planner's choice of role is [ADR-0158](../../adr/0158-more-impl-simple.md).
