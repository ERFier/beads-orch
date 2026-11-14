# Change pipeline
Features: `change-pipeline`, `release-pipeline`, `follow-up`

## What it does

A repo with a pipeline takes a change from request to release in ordered steps: propose, approve the proposal, plan tickets, merge, then optionally release and follow up. Each step is a built-in kind, a command or a human gate.

## When it acts

On every loop pass, for each repo that lists `pipeline.steps`. A step runs once its predecessor is done; a human step waits for `orch approve` or an answer. A `plan` step that waits for a change slot gives way to an expedited batch: the run is parked, and the next `propose` takes it after any expedited batch.

## What you see

- A change ticket, then the proposal and the planned tickets below it.
- `orch pipeline` shows each repo's current step; `orch plan` turns a request or a spec into tickets.
- The `release` step builds the changelog, merges the release branch, creates the tag `v<version>` and never pushes. The follow-up ticket for a change's checks is filed at the change merge, keyed to its commit, retried each pass if filing fails, and versioned by the next release containing the commit. The `follow-up` step is just the opt-in, done at once.
- Log lines: `run <run> parked: batch <b> yields to expedited batch <x>`, `resumed parked proposal <ticket>`, `parked proposal <ticket> dropped: <reason>`. `orch pipeline` shows `parked: <batch> (<proposal ticket>)`.
- Log lines for the slots: `waiting for a change slot: <n> of <max> in flight (<names>)`, `<key>: change slot granted (<n> of <max>)`, and `(mini change, change slot <n> of <max>)` for a mini change.
- `orch pipeline` shows `In flight (<n> of <max>): <names>` and `Waiting for a slot: <names>`; `orch status` shows `Changes in flight: <db> <n>/<max> (<names>); waiting: <names>`.
- `propose` runs only into a free change slot, from the newest ranking: with `max_changes` or more units in flight (and no expedited candidate) a run skips `propose` through `plan` (`run <run> skips propose: <n> of <max> changes in flight (<names>)`). When a slot is free and a unit is in flight, orch starts a run for it (`run <run> started for a free change slot: <n> of <max> changes in flight`; `run <run> for a free slot ended: change <name> finished first`); `orch pipeline` shows `run <run> for a free slot, started <time>`. A run without a change merge skips `release` (`run <run> skips release: no change merge in this run`). `propose_early` and a `release` after `propose` are refused at load.
- Coverage is read only from a regular `proposal.md` or `spec.md`; other types stop the merge gate (`proposal coverage not readable`) and candidates stay open.
- A pause or a failed step ends in `needs-human` with a comment.
- Cross-change waits: planning never adds a wait that closes a dependency cycle or that makes the change that started first wait for a later one; it logs both tickets, the shared path and the existing chain instead.
- Deadlock alarm: when open tickets of in-flight changes exist, none can start, no job runs and no question is open for 10 minutes, orch logs and notifies `no work can start: dependency cycle <a -> b -> ...>` (or `no work can start: all open tickets blocked by <ids>`) and sets `needs-human` on one ticket of the cycle.

## What you can decide

- `repos.<db>.pipeline.steps` and the other `pipeline` keys choose the steps, release command and timeouts.
- Expedite a candidate or its batch to let its change pass a waiting one; a run of `orch pipeline start` never yields. The change ticket takes its candidates' best priority, their expedite mark and their release flag; see [Flag propagation](flag-propagation.md).
- `max_changes` (default 1) counts every unit that ends in its own merge into the base branch: planned changes, bug batches that hold a slot and open mini changes. A free slot goes to the most urgent waiting unit by priority, across kinds. A mini change (a replan of one ticket) and an expedited unit go over the limit and never wait; running work is never stalled by it.
- `repos.<db>.openspec_validate` is the command that checks a proposal.
- Keys: [Configuration](../../reference/configuration.md). `repos.<db>.release` configures the release pipeline. Commands `pipeline`, `plan` and `release`: [CLI](../../reference/cli.md).

## Details

[ADR-0026](../../adr/0026-change-pipeline.md), [ADR-0062](../../adr/0062-workflow-followups.md), [ADR-0103](../../adr/0103-release-pipeline.md), [ADR-0073](../../adr/0073-followup-at-release.md), [ADR-0150](../../adr/0150-coverage-blob-read.md) and the spec [change-pipeline](../../../openspec/specs/change-pipeline/spec.md).
