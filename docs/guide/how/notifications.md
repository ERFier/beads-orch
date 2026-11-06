# Notifications
Features: `notifications`

## What it does

orch tells you when something needs you: a ticket waits for review, a question is open, a ticket stopped for a human. It sends these events to channels such as ntfy, or to a channel a plugin adds.

## When it acts

When an event fires in the loop (for example `needs_human` or `merged`). Events of one kind are sent at most once per repeat interval.

## What you see

- A message per event on each channel, with a short title and one line of text.
- A subscriber of the event bus sends `change-merged`, `pipeline-started`, `pipeline-step`, `pipeline-finished` and `released`; no new event is added.
- Nothing at all when no channel is set up: orch works without notifications.
- `orch doctor` warns when a named channel is not registered.

## What you can decide

- `notify.ntfy_url`, `notify.ntfy_token`: the ntfy topic and its token (a secret reference is allowed).
- `notify.channels`: the default channels.
- `notify.events.*.enabled`, `.priority`, `.channels`, `.repeat_minutes`: switch an event or group on or off, rank it, route it, rate-limit it.
- All keys are in [Configuration](../../reference/configuration.md); `orch doctor` is in [CLI](../../reference/cli.md).

## Details

[ADR-0067](../../adr/0067-notification-routing.md) (routing and rate limits) and the `notifications` spec in `openspec/specs/notifications/spec.md`.
