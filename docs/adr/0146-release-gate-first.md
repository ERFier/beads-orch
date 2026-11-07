# ADR-0146: A waiting release gate goes first, and other gates wait while it waits for gate room

Status: Accepted · Date: 2026-11-07 · Candidate `beads-orch-2serp` (coverage: full) · Ticket `beads-orch-p5uot.3` · Spec `openspec/changes/release-gate-first` · Capabilities `admission` (ADDED REQ-673 and REQ-674, MODIFIED REQ-644) and `parallel-dispatch` (MODIFIED REQ-268) · Amends [ADR-0138](0138-admission-manager.md) (its goal "starts exactly what it does today" and its non-goal "a new order of starts", for gate admission only), [ADR-0046](0046-parallel-dispatch.md) Decision 7 and [ADR-0098](0098-pool-admission.md) Decision 7 (first in, first out, except a waiting release gate) · Builds on [ADR-0138](0138-admission-manager.md) Decision 5 (resource admission is a rule of the manager), [ADR-0098](0098-pool-admission.md) (parking, the gate share counts only gates), [ADR-0103](0103-release-pipeline.md) (the release step and its gate), [ADR-0119](0119-target-architecture.md) (layers) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

## Context

**Release gates wait behind ticket gates** (candidate `beads-orch-2serp`, evidence on `beads-orch-uyhw`). Measured from the console log, release requested → release done, while the release step itself usually takes 8m37s:

- 2026-11-04/05: 8, 24, 16, 33, 8 and 11 min;
- 2026-11-06: 25 min (v0.55.0) and 30 min (v0.56.0); vokt's run took about 10 h (a separate stuck case, out of scope);
- 2026-11-07: 28 min (v0.57.0). v0.58.0 (run `0574cd67daf1`, requested 06:37:50) still waited at 06:52 with `max_gates 2 reached`, then `cpu: gates 4.0 of 6.0 cores, need 4.4, gate share 60 %`, then `waiting for earlier start`, while `beads-orch-z7opo.6` started its rerun merge gate at 06:48:09 ahead of it.

**Why it happens (develop `d2293c66`).** `pool.Admission.admit` keeps the waiting starts in the order they began to wait, asks `AdmissionManager.resource` for each, and starts the first one whose reason is empty; the others get `waiting for earlier start` (REQ-268, [ADR-0046](0046-parallel-dispatch.md) Decision 7, [ADR-0098](0098-pool-admission.md) Decision 7). A release gate needs about 4.4 cores on this host. Under `max_gates 2` and a 60 % gate share, smaller attempt and merge gates pass the checks while it does not, start, and keep the share full. When the release does pass, an earlier start that also passes goes first.

A gate start's need already says what it is: `ResourceNeed.gate` is true and `work` is the gate stage (`attempt`, `rerun`, `merge`, `release`, `pipeline`; `gatebackends` builds it with `gitops.pool_need(stage, …, gate=True)`). A release gate is a waiting start with `gate` true and `work == "release"`; no new field is needed.

**[ADR-0138](0138-admission-manager.md) keeps the order on purpose.** The admission manager (step D1) promises "outside a drain the loop starts, holds and merges exactly what it does today" and lists "a new order of starts" as a non-goal. Changing the order needs its own decision; this is it.

**Cost of the wait.** Every minute a release waits, fixes that are already merged (for example the `bd ready` limit fix `beads-orch-rffou`, which unblocks dispatch) wait to be installed too.

**No saving is claimed.** The change orders gate starts; it claims no time. The Workflow follow-up of `openspec/changes/release-gate-first/tasks.md` measures "release requested → release gate start" (and → release done) over the first three releases after the change, compares it with the waits above, and counts the gates held with `waiting for release gate` and the longest such hold. Where the change does not save, every other start behaves as today.

Goals: a waiting release gate is served before every other start; while it waits for room that gates take, no other gate takes that room; every limit still applies to the release gate.

Non-goals (out of scope):

- Stopping or pausing running gates or agents for a release (no preemption, [ADR-0117](0117-work-limits.md) Decision 7 stays).
- Holding agent runs, job slots or new jobs for a release; the slot rule of a parked admitted start (REQ-509) is unchanged.
- The stuck release of vokt on 2026-11-06 (a different cause).
- Faster release gates (gate scope, reuse, workers) and new `orch.toml` keys for the order.
- The order of unit starts (`decide`, `room`, the dispatch order); only the resource admission of gate starts changes.

## Decision

### Decision 1: Release gates go first in the admission order (REQ-673)

`AdmissionManager.order(waiting)` returns the waiting starts sorted by `(rank, position)`: rank 0 for a release gate, 1 for every other start; position is the order they began to wait (a stable sort). `pool.Admission.admit` takes the first start of this order whose reason is empty, instead of the first of the raw list; the others whose reason is empty get `waiting for earlier start`, and `waiting for a job slot` keeps its meaning in the new order. Several release gates keep their order among themselves; every other start keeps its order behind them. `<data>/pool.json` lists the waiting starts in this order.

Rejected: **ranking by the unit's admission class (`finishing` for a release run, REQ-643).** The pool start knows only its need, not its unit; reviews and archives are `finishing` too and would also jump ahead of merge gates, which the candidate does not ask for.

### Decision 2: Other gates wait while a release gate waits for gate room (REQ-674)

`resource` gets one more input, the keyword `release_waits: bool = False`, which `pool.Admission` sets when a release gate waits whose own reason is `max_gates <n> reached` or the gate CPU share (`cpu: gates …`). With it set, `resource` refuses every other gate start (attempt, rerun, merge, pipeline command) first, before any other check, with `waiting for release gate`. Agent runs are not refused. Running gates are never stopped; the release gate starts when the running gates have left room.

Rejected: **holding every start, agents included.** Agents do not count against `max_gates` or the gate share, so holding them does not make room for the gate, and it would stop reviews and answers that finish work.

### Decision 3: The hold applies only to waits that gates cause

When the release gate waits for another reason (memory, swap growth, the machine CPU target, no estimate), other gates are admitted as today. Holding them would not make room the release can use while agents or outside load are the cause, and a repo's first release (no estimate, waits until nothing else runs) could hold all gates as long as agents keep starting.

Rejected: **hold on any reason of the release gate.** It can stop every merge for an unbounded time without helping the release.

### Decision 4: Pipeline command gates are held too

A pipeline step's command (`stage="pipeline"`, `gitops.run_command`) is a gate start and counts against `max_gates`. It is held like attempt, rerun and merge gates; otherwise it could take the room the release waits for.

Rejected: **holding only attempt and merge gates, as the candidate words it.** The candidate names the gates it saw; a rerun or pipeline gate takes the same room.

### What this amends

- [ADR-0138](0138-admission-manager.md) Context: the goal "outside a drain the loop starts, holds and merges exactly what it does today" and the non-goal "a new order of starts" no longer hold for gate admission: a waiting release gate goes first and holds other gates while it waits for gate room. Everything else of ADR-0138 stays, including Decision 5 (the checks, their order and texts), which gains the release order and hold as rules of the manager (REQ-644 modified). ADR-0138 carries an amendment note.
- [ADR-0046](0046-parallel-dispatch.md) Decision 7: waiting starts are served first in, first out, except that a waiting release gate goes first (REQ-673) and holds other gates while it waits for gate room (REQ-674); the reason list gains `waiting for release gate` (REQ-268 modified). ADR-0046 carries an amendment note.
- [ADR-0098](0098-pool-admission.md) Decision 7: "in the order they began to wait" and the FIFO bound of its rejected "age-based priority" apply after the release order of Decision 1; an admitted parked release gate becomes the head with `waiting for a job slot` as any other start. ADR-0098 carries an amendment note.

## Requirements

| Id | Requirement | Capability | Delta |
|----|-------------|------------|-------|
| REQ-673 | A waiting release gate goes first | admission | ADDED |
| REQ-674 | Other gates wait while a release gate waits for gate room | admission | ADDED |
| REQ-644 | Resource admission is decided by the manager (gains the release order and hold) | admission | MODIFIED |
| REQ-268 | A waiting start is logged once per reason (first in, first out except a waiting release gate) | parallel-dispatch | MODIFIED |

New contract surface: the waiting reason `waiting for release gate` (log line `<label> waits: waiting for release gate`, `<data>/pool.json`, `orch status`), and the order of the rows in `<data>/pool.json`.

No new `orch.toml` key, state field, CLI command, hook event, kind, Beads label, metadata key, prompt placeholder, result-file field or dependency, so this is not a contract change in the sense of the architect rule; the behaviour belongs to the existing feature `parallel-dispatch` (`pool.py`), whose registration needs no change.

## Invariants

- **No push, branch moves only through `merge_into`, tags:** untouched; the change orders process starts only.
- **Hooks never stop the loop:** no hook event is added.
- **Every limit stays:** `max_gates`, the gate share, memory, swap and CPU checks still apply to the release gate (REQ-644); the release never starts over a limit.
- **One place for limits (REQ-645):** the order and the hold live in `services/admission.py`; the AST guard stays green. `pool.py` compares nothing against `max_gates`.
- **Parking and slots (REQ-508, REQ-509):** unchanged. A held gate's job parks as for any other wait.
- **Drain (REQ-646):** releases continue during a drain, as today.
- **Layers ([ADR-0119](0119-target-architecture.md)):** `services/admission.py` stays pure (no thread, no wait, no I/O); `pool.py` keeps the loop.

## Consequences and risks

- **Merge gates wait longer while a release waits.** Bounded: the hold lasts only while the release waits for gate room, which ends when the running gates finish (Decision 3). The Workflow follow-up measures it.
- **Two releases of different repos.** They keep their order among themselves; the second holds the gates after the first started only while it waits for gate room.
- **The reasons in `orch status` change.** A gate that waited with `waiting for earlier start` or a CPU reason now shows `waiting for release gate`. The `changed` fragment of the docs ticket names it.
- **A release gate whose estimate exceeds the whole gate share** (for example 4.4 cores against a share of 3.6) is refused with the gate-share reason even when no gate runs, as long as an agent runs. Gates do not cause that wait, so by Decision 3 it does not hold them: `pool.Admission` sets `release_waits` only while at least one gate runs (Implementation guidance, step 2). Without this, such a release could hold every gate as long as agents keep running. The release itself still starts as today, when nothing else runs.
- **Security:** none added. The change orders process starts only: no new subprocess, git operation, push, branch move, tag, parsed input or plugin-loading path, and every resource limit (`max_gates`, the gate CPU share, memory, swap, the CPU target) still applies to the release gate. The requirement index gets lines for REQ-673 and REQ-674; no risk id and no STRIDE row are added.

## Implementation guidance

Order (one ticket each, from `openspec/changes/release-gate-first/tasks.md`):

1. **Manager** — `src/beads_orch/services/admission.py`:
   - `RELEASE_STAGE = "release"` and `HOLD_REASON = "waiting for release gate"`.
   - `def is_release_gate(need: ResourceNeed) -> bool`: `need.gate and need.work == RELEASE_STAGE`.
   - `def holds_gates(reason: str) -> bool`: true for `max_gates <n> reached` and the gate CPU share reason (`cpu: gates …`), false for every other reason, including `""` (Decision 3).
   - `AdmissionManager.order(self, waiting: Sequence[ResourceNeed]) -> list[int]`: the positions of `waiting`, sorted by `(0 if is_release_gate(n) else 1, position)`.
   - `AdmissionManager.resource(..., swap: bool, *, release_waits: bool = False) -> str`: when `release_waits` and `start.gate` and not `is_release_gate(start)`, return `HOLD_REASON` before the `max_gates` check; otherwise unchanged. A release gate never holds itself.
   - Tests: `tests/unit/test_admission.py` (`test_req673_release_first`: two releases, a merge gate and an agent run, stable otherwise; `test_req674_hold_reasons`: the hold for `max_gates` and the gate share only, agents never held, a release gate never held); the existing `test_req644_…` tests and `tests/unit/test_admission_boundary.py` pass unchanged.
2. **Pool** — `src/beads_orch/pool.py`, `pool.Admission.admit`: compute the reasons of all waiting starts as today; set `release_waits` when any waiting release gate's reason satisfies `holds_gates` and at least one running need has `gate` true (a gate-share refusal with no running gate is not caused by gates, Decision 3); recompute the reasons of the other gates with it; take `first` as the first start of `manager().order(...)` whose reason is empty; mark the others whose reason is empty `waiting for earlier start` and the head with a reserved slot `waiting for a job slot`, as today; `_write_waiting` writes the rows in that order. Parking, `slot_for_parked` and the slot queue are unchanged; `pool.py` compares nothing against `max_gates` (REQ-645). Tests: `tests/unit/test_pool.py` (`test_req673_release_passes_earlier_merge_gate`, `test_req674_gate_share_holds_attempt_gate` with the numbers of the spec scenario and one log line, `test_req674_agents_not_held`, `test_req674_memory_wait_does_not_hold`, `test_req674_running_gates_finish`, and a case of `test_req674_memory_wait_does_not_hold` where the release estimate exceeds the gate share, no gate runs and an agent runs: a merge gate that passes starts); `test_req268_fifo` and the other pool tests pass unchanged.
3. **Docs** — `docs/guide/how/dispatch.md` ("What it does", "What you see", ADR-0146 under "Details"), `docs/extending.md` (the release exception to first in, first out, and the reason `waiting for release gate`), fragment `changelog.d/+<ticket>.changed.md`.
4. **Integration** — the full gate and `openspec validate release-gate-first --strict`; `tests/e2e/test_release_pipeline_flow.py` passes unchanged.

Error paths:

- A need whose `work` is not a known stage is ranked 1 and never holds gates; nothing is refused for an unknown stage.
- A release gate that leaves the waiting list (it starts, is cancelled by a stop request, or its job fails) ends the hold at the next check, because `release_waits` is computed afresh each check.
- No new exception type; `resource` stays a pure function of its inputs.

## Migration

None. No `orch.toml`, state or result-file change. A running orch picks up the order after the update and a restart. Workspaces need no action.

Rollback: an older orch serves waiting starts first in, first out again; `<data>/pool.json` has the same row format.
