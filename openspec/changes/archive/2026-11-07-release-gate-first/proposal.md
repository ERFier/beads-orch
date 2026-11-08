# Proposal

## Why

- **Release gates wait behind ticket gates (candidate `beads-orch-2serp`, evidence on `beads-orch-uyhw`).** Measured from the console log, release requested → release done, while the release step itself usually takes 8m37s:
  - 2026-11-04/05: 8, 24, 16, 33, 8 and 11 min;
  - 2026-11-06: 25 min (v0.55.0) and 30 min (v0.56.0); vokt's run took about 10 h (a separate stuck case, out of scope);
  - 2026-11-07: 28 min (v0.57.0). v0.58.0 (run `0574cd67daf1`, requested 06:37:50) still waited at 06:52 with `max_gates 2 reached`, then `cpu: gates 4.0 of 6.0 cores, need 4.4, gate share 60 %`, then `waiting for earlier start`, while `beads-orch-z7opo.6` started its rerun merge gate at 06:48:09 ahead of it.
- **Why it happens (develop `d2293c66`).** `pool.Admission.admit` serves waiting starts first in, first out, and starts the first waiting start whose checks pass (REQ-268, ADR-0046 Decision 7). A release gate needs about 4.4 cores. Smaller attempt and merge gates pass the gate share while it does not, start, and keep the share full. When the release does pass, an earlier start that also passes goes first (`waiting for earlier start`).
- **ADR-0138 keeps this on purpose.** The admission manager (step D1) promises "outside a drain the loop starts, holds and merges exactly what it does today" and lists "a new order of starts" as a non-goal. Changing the order needs its own decision.
- **Cost of the wait.** Every minute a release waits, fixes that are already merged (for example the `bd ready` limit fix `beads-orch-rffou`, which unblocks dispatch) wait to be installed too.

**Saving is a hypothesis.** The change orders gate starts; it claims no time. The shorter release wait is checked in the Workflow follow-up by measuring "release requested → release gate start" over the next releases. Where it does not save, the behaviour of every other start stays as today.

Candidates: beads-orch-2serp

Coverage: beads-orch-2serp full

## What Changes

- **A waiting release gate goes first (REQ-673).** Among the waiting gate starts, a release gate (gate stage `release`) is served before every other gate, whatever the order they began to wait. Several release gates keep their order among themselves; every other start keeps its order behind them.
- **No other gate starts while a release gate waits for gate room (REQ-674).** While a release gate waits because of `max_gates` or the gate CPU share, no other gate (attempt, rerun, merge, pipeline command) is admitted. They wait with the new reason `waiting for release gate`. Running gates are not stopped; the release starts when enough of them have finished. For any other reason of the release gate (memory, swap, CPU target, no estimate) the other gates are admitted as today, so a release that cannot start for a reason gates do not cause never holds the gates.
- **First-in, first-out stays for the rest (REQ-268 modified).** Starts that are not release gates are served in the order they began to wait, as today.
- **The manager holds the rule (REQ-644 modified).** The order and the hold are rules of `AdmissionManager` in `services/admission.py`; `pool.Admission` keeps the waiting, the parking and the queue file and asks the manager.
- **Docs.** ADR-0146, `docs/guide/how/dispatch.md`, `docs/extending.md` (the reason list and the order), a `changed` changelog fragment.

New:
- the waiting reason `waiting for release gate` (log line, `<data>/pool.json`, `orch status`).

No new `orch.toml` key, state field, CLI command, hook event, label, metadata key, result-file field or dependency. The behaviour belongs to the existing feature `parallel-dispatch` (`pool.py`); its guide page `docs/guide/how/dispatch.md` is updated, and its registration needs no change because no key, command or prompt is added.

## Out of scope

- Stopping or pausing running gates or agents for a release (no preemption, ADR-0117 Decision 7 stays).
- Holding agent runs, job slots or new jobs for a release; the existing slot rule of a parked admitted start (REQ-509) is unchanged.
- The stuck release of vokt on 2026-11-06 (a different cause).
- Faster release gates (gate scope, reuse, workers) and new `orch.toml` keys for the order.
- The order of unit starts (`decide`, `room`, the dispatch order); only the resource admission of gate starts changes.
