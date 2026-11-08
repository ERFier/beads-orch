# Change pipeline
Features: `change-pipeline`, `release-pipeline`, `follow-up`

## What it does

A repo with a pipeline takes a change from request to release in ordered steps: propose, approve, plan tickets, merge, then optionally release and follow up. Each step is a built-in kind, command or human gate.

## When it acts

On every loop pass, for each repo listing `pipeline.steps`. A step runs once its predecessor is done; a human step waits for `orch approve` or an answer. A `plan` step waiting for a change slot gives way to an expedited batch: the run is parked; the next `propose` takes the parked proposal after it.

## What you see

- A change ticket, then the proposal and its planned tickets.
- `orch pipeline` shows each repo's current step; `orch plan` turns a request or a spec into tickets.
- The `release` step builds the changelog, merges the release branch, creates the tag `v<version>` and never pushes. The follow-up ticket for a change's checks is filed at the change merge, keyed to the merge commit, retried each pass until it succeeds, and versioned by the next release containing that commit. The `follow-up` step is only the opt-in, done at once.
- Log lines: `run <run> parked: batch <b> yields to expedited batch <x>`, `resumed parked proposal <ticket>`, `parked proposal <ticket> dropped: <reason>`. `orch pipeline` shows `parked: <batch> (<proposal ticket>)`.
- Slot log lines: `waiting for a change slot: <n> of <max> in flight (<names>)`, `<key>: change slot granted (<n> of <max>)`, and `(mini change, change slot <n> of <max>)` for a mini change.
- `orch pipeline` shows `In flight (<n> of <max>): <names>` and `Waiting for a slot: <names>`; `orch status` shows `Changes in flight: <db> <n>/<max> (<names>); waiting: <names>`.
- `propose` runs only into a free change slot, newest first: at `max_changes` units in flight (no expedited candidate) a run skips `propose` through `plan` (`run <run> skips propose: <n> of <max> changes in flight (<names>)`). A free slot with a unit in flight starts a run (`run <run> started for a free change slot: <n> of <max> changes in flight`; `run <run> for a free slot ended: change <name> finished first`), shown by `orch pipeline` as `run <run> for a free slot, started <time>`. A run without a change merge skips `release` (`run <run> skips release: no change merge in this run`). `propose_early` is removed and ignored with a warning.
- Coverage is read only from a regular `proposal.md` or `spec.md`; a directory, symbolic link or submodule of that name stops the merge gate (`proposal coverage not readable`) and leaves candidates open.
- A pause or failed step ends in `needs-human` with a comment.

## What you can decide

- `repos.<db>.pipeline.steps` and the other `pipeline` keys set steps, release command and timeouts.
- Expedite a candidate or its batch to let its change pass a waiting one; a run of `orch pipeline start` never yields. The change ticket takes its candidates' best priority, expedite mark and release flag ([Flag propagation](flag-propagation.md)).
- `max_changes` (default 1) counts every unit that ends in its own merge into the base branch: planned changes, bug batches that hold a slot and open mini changes. A free slot goes to the most urgent waiting unit by priority, across kinds. A mini change (a replan of one ticket) and an expedited unit go over the limit and never wait; running work is never stalled.
- `repos.<db>.openspec_validate` is the command that checks a proposal.
- Keys: [Configuration](../../reference/configuration.md). `repos.<db>.release` configures the separate release pipeline. Commands `pipeline`, `plan` and `release`: [CLI](../../reference/cli.md).

## Details

[ADR-0026](../../adr/0026-change-pipeline.md) (the pipeline and release step), [ADR-0062](../../adr/0062-workflow-followups.md) (follow-up), [ADR-0103](../../adr/0103-release-pipeline.md) (release pipeline), [ADR-0073](../../adr/0073-followup-at-release.md), [ADR-0150](../../adr/0150-coverage-blob-read.md) and the spec [change-pipeline](../../../openspec/specs/change-pipeline/spec.md).
