---
name: orch-operate
description: Operate a running orch workspace day to day: status, queue, questions, holds, metrics and safe config changes.
---

# orch-operate

Use this when you run orch interactively and the workspace is already set up. Point to orch's own output instead of copying it; run the command and read the result.

## Look first

- `orch status` shows the dispatcher, tickets in review and running steps.
- `orch queue` shows what starts next; `orch queue --all` also says why other tickets wait.
- `orch pending` lists tickets waiting for approval; `orch approve <id>` records the human's approval.
- `orch metrics` sums the run journal per change, ticket, role, tool and day. Narrow it with `--since YYYY-MM-DD`, write the tables as CSV with `--csv DIR`, or show the slowest tests and the gate trend with `--tests`. `cost_usd` per role and tool comes from the run journal; codex runs carry no cost, so their cost column is empty.

## Questions and who answers them

`orch questions` lists open questions for a human; `orch questions --all` includes those for `opus` and `system`. Answer with `orch answer <qid> <answer>`.

You may answer a question only when the answer follows from the ticket, the ADRs or the decision records (`orch decisions list --repo <db>`). Say which one you used in `--note`.

Send these to the human and do not answer them yourself:

- risk acceptance (ADR-0044);
- outward-facing actions: push, tag, publish, and use of real external services or real repos;
- product questions;
- priority questions.

If unsure, leave the question open and tell the human. Never push, tag or publish yourself; ask first (AGENTS.md, must-do 6).

## Holds, skip and resume

- `orch pipeline` shows each repo's change pipeline and any held step. A failing step holds it with a `needs-human` ticket: fix the cause, then `orch pipeline resume`.
- `orch pipeline pause` stops before the next step; `orch pipeline skip <step>` passes the current step without running it. Skipping a step the human configured is their decision: ask first.
- `orch pause <provider>` and `orch unpause` control provider and dispatch pauses.
- `orch expedite <ticket>` runs a ticket tree first; `orch unexpedite <ticket>` removes the mark.

## After a release

The `follow-up` pipeline step files the `## Workflow follow-up` of the archived change as a human task. It is guidance for the human; do not turn it into tickets of the change. See docs/extending.md for the step.

## Change `orch.toml` safely

Never edit the live file first.

1. Copy it, change the copy.
2. Run `orch --config <copy> doctor`; fix what it reports.
3. Only then replace the live file, and run `orch doctor` once more.

Keys with trust class `policy` or `exec` change what agents may do; the human decides those. See the `orch-configure` skill.
