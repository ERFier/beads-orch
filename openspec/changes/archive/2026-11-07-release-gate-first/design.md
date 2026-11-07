# Design

## Context

`pool.Admission.admit` (develop `d2293c66`) keeps a list of waiting starts in the order they began to wait. On each check it asks `AdmissionManager.resource` for every waiting start and starts the first one whose reason is empty; the others get `waiting for earlier start`. A gate start's need carries `work` = the gate stage (`attempt`, `rerun`, `merge`, `release`, `pipeline`; `gatebackends` builds it with `gitops.pool_need(stage, …, gate=True)`). So a release gate is a waiting start with `gate` true and `work == "release"`; no new field is needed.

The release gate is the largest gate (about 4.4 cores on this host). Under `max_gates 2` and a 60 % gate share, smaller gates keep passing the checks while it does not, and first-in, first-out lets them go first even when it does pass.

## Decision 1: Release gates go first in the admission order (REQ-673)

`AdmissionManager.order(waiting)` returns the waiting starts sorted by `(rank, position)`: rank 0 for a release gate, 1 for every other start; position is the order they began to wait (a stable sort). `pool.Admission.admit` takes the first start of this order whose reason is empty, instead of the first of the raw list. `<data>/pool.json` lists the waiting starts in this order.

Rejected: **ranking by the unit's admission class (`finishing` for a release run, REQ-643).** The pool start knows only its need, not its unit; reviews and archives are `finishing` too and would also jump ahead of merge gates, which the candidate does not ask for.

## Decision 2: Other gates wait while a release gate waits for gate room (REQ-674)

`resource` gets one more input, `release_waits: bool`, which `pool.Admission` sets when a release gate waits whose own reason is `max_gates <n> reached` or the gate CPU share (`cpu: gates …`). With it set, `resource` refuses every other gate start first with `waiting for release gate`. Agent runs are not refused. Running gates are never stopped; the release gate starts when the running gates have left room.

Rejected: **holding every start, agents included.** Agents do not count against `max_gates` or the gate share, so holding them does not make room for the gate, and it would stop reviews and answers that finish work.

## Decision 3: The hold applies only to waits that gates cause

When the release gate waits for another reason (memory, swap growth, the machine CPU target, no estimate), other gates are admitted as today. Holding them would not make room the release can use while agents or outside load are the cause, and a repo's first release (no estimate, waits until nothing else runs) could hold all gates as long as agents keep starting.

Rejected: **hold on any reason of the release gate.** It can stop every merge for an unbounded time without helping the release.

## Decision 4: Pipeline command gates are held too

A pipeline step's command (`stage="pipeline"`, `gitops.run_command`) is a gate start and counts against `max_gates`. It is held like attempt, rerun and merge gates; otherwise it could take the room the release waits for.

Rejected: **holding only attempt and merge gates, as the candidate words it.** The candidate names the gates it saw; a rerun or pipeline gate takes the same room.

## Invariants

- **No push, branch moves only through `merge_into`, tags:** untouched; the change orders process starts only.
- **Hooks never stop the loop:** no hook event is added.
- **Every limit stays:** `max_gates`, the gate share, memory and CPU checks still apply to the release gate (REQ-644); the release never starts over a limit.
- **One place for limits (REQ-645):** the order and the hold live in `services/admission.py`; the AST guard stays green. `pool.py` compares nothing against `max_gates`.
- **Parking and slots (REQ-508, REQ-509):** unchanged. A held gate's job parks as for any other wait.
- **Drain (REQ-646):** releases continue during a drain, as today.

## Risks

- **Merge gates wait longer while a release waits.** Bounded: the hold lasts only while the release waits for gate room, which ends when the running gates finish (Decision 3). The Workflow follow-up measures it.
- **Two releases of different repos.** They keep their order among themselves; the second holds the gates after the first started only while it waits for gate room.
- **The reason order of `orch status` changes.** A gate that waited with `waiting for earlier start` or a CPU reason now shows `waiting for release gate`. The `changed` fragment names it.

## Migration

No `orch.toml`, state or result-file change. A running orch picks up the order after the update and a restart.

## ADR

ADR-0146 records Decisions 1–4. It amends ADR-0138 (its goal "starts exactly what it does today" and the non-goal "a new order of starts", for gate admission only), ADR-0046 Decision 7 and ADR-0098 Decision 7 (first in, first out, with the release exception).
