# Pauses
Features: `provider-pause`

## What it does

When an agent run is refused because a provider's usage limit is reached, orch pauses that provider. Tickets are not failed: they go back to the queue and run with another tool, or wait until the pause ends.

## When it acts

When a run's output shows a quota or rate limit, and when you pause by hand. A pause ends at the reset time, a default time, or `orch unpause`.

## What you see

- `orch status` lists paused providers and their end time.
- A `provider-paused` notification and the `provider_paused` hook event.
- The refused attempt does not count against the ticket's attempts.

## What you can decide

- `tools.*.provider` groups tools that share one limit; it is inferred when unset.
- `orch pause <provider>` pauses by hand, `orch pause --all` holds every new ticket, `orch unpause` ends the pauses.
- `orch pause --all` holds every new agent run, including reviews and rework. To finish what has started and start nothing new, use `orch drain` instead; see [Drain](drain.md).
- The key is in [Configuration](../../reference/configuration.md), the commands `pause` and `unpause` in [CLI](../../reference/cli.md).

## Details

[ADR-0015](../../adr/0015-agent-strategies-and-failure-classes.md), [ADR-0030](../../adr/0030-short-commands-and-manual-pause.md) and the specs [manual-pause](../../../openspec/specs/manual-pause/spec.md) and [agent-failure-handling](../../../openspec/specs/agent-failure-handling/spec.md).
