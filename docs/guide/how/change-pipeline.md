# Change pipeline
Features: `change-pipeline`, `release-pipeline`, `follow-up`

## What it does

A repo with a pipeline takes a change from request to release in ordered steps: propose, approve the proposal, plan tickets, merge, then optionally release and follow up. Each step is a built-in kind, a command or a human gate.

## When it acts

On every loop pass, for each repo that lists `pipeline.steps`. A step runs once its predecessor is done; a human step waits for `orch approve` or an answer. A `plan` step that waits for a change slot gives way to an expedited batch: the run is parked, and the next `propose` takes the parked proposal after any expedited batch.

## What you see

- A change ticket, then the proposal and the planned tickets below it.
- `orch pipeline` shows each repo's current step; `orch plan` turns a request or a spec into tickets.
- The `release` step builds the changelog, merges the release branch, creates the tag `v<version>` and never pushes. `follow-up` then files a ticket for the change's follow-up checks.
- Log lines: `run <run> parked: batch <b> yields to expedited batch <x>`, `resumed parked proposal <ticket>`, `parked proposal <ticket> dropped: <reason>`. `orch pipeline` shows `parked: <batch> (<proposal ticket>)`.
- A pause or a failed step ends in `needs-human` with a comment.

## What you can decide

- `repos.<db>.pipeline.steps` and the other `pipeline` keys choose the steps, the release command and the timeouts.
- Expedite a candidate or its batch to let its change pass a waiting one; a run of `orch pipeline start` never yields. `max_changes` and `propose_early` set how many changes wait.
- `repos.<db>.openspec_validate` is the command that checks a proposal.
- Keys: [Configuration](../../reference/configuration.md). `repos.<db>.release` configures the separate release pipeline. Commands `pipeline`, `plan` and `release`: [CLI](../../reference/cli.md).

## Details

[ADR-0026](../../adr/0026-change-pipeline.md) (the pipeline and its release step), [ADR-0062](../../adr/0062-workflow-followups.md) (follow-up), [ADR-0103](../../adr/0103-release-pipeline.md) (release pipeline), [ADR-0073](../../adr/0073-followup-at-release.md) and the spec [change-pipeline](../../../openspec/specs/change-pipeline/spec.md).
