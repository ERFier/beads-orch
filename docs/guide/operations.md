# Operating orch

How to steer a running dispatcher and what to do when it stops.

- **Expedite.** `orch expedite <ticket>` or `--change <name>` runs a ticket tree or an OpenSpec change first, and it also orders the merge queue (expedited units merge first within a target); `orch unexpedite` removes the mark. New work waits while more tickets than `wip_limit` are in review or merge. See [Use](../../README.md#use) and [ADR-0021](../adr/0021-dispatch-order-wip-limit-and-expedite.md).
- **Pauses.** A provider that hits a usage limit pauses by itself; `orch pause <provider>` and `orch pause --all` pause by hand, `orch unpause` ends a pause. See [Provider pauses](../architecture.md#provider-pauses) and [ADR-0030](../adr/0030-short-commands-and-manual-pause.md).
- **Office hours.** A machine-local `machine.toml` gives your own work more of the machine during set hours. See [Office hours](../../README.md#office-hours), [Office hours](../extending.md#office-hours-machine-local-machinetoml-adr-0045) and [ADR-0045](../adr/0045-office-hours.md).
- **What is running.** `orch status` shows running jobs and waiting starts, and `orch queue` the dispatch order. See [Runtime progress and the dispatch queue](../extending.md#runtime-progress-and-the-dispatch-queue-adr-0057) and [ADR-0057](../adr/0057-runtime-visibility.md).
- **Recovery.** Ctrl+C is two-step, and the next run recovers an interrupted ticket after a crash. See [Dispatcher lifecycle](../architecture.md#dispatcher-lifecycle), [Crash recovery](../architecture.md#crash-recovery) and [Possibly-orphaned tickets](../architecture.md#possibly-orphaned-tickets).
- **Releases.** The release step of the pipeline makes the version, the release commit, the merge into the release branch and a new annotated tag. orch never pushes; you do. See [The release](../extending.md#the-release) and [ADR-0026](../adr/0026-change-pipeline.md).
