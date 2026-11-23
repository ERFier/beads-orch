# Design

Amends: ADR-0025 D3 (the bug rows of a single-intake repo include bugs without a role), ADR-0025 D9 (triggers: in a single-intake repo a freed slot requests the ranking; `every_h` is removed everywhere), ADR-0025 D10 (`every_h` leaves the `[candidates]` keys), ADR-0097 D4 (folds and bug batches without a role; 1 to 10 bugs; `design-sized` ignored in single-intake repos), ADR-0097 D7 and D8 (in a single-intake repo a bug batch is proposed and planned as a change instead of applied as a `bugs` record), ADR-0097 D9 (a bug without a role becomes a task of the change), ADR-0105 (`candidates.due` no longer excludes mini changes in single-intake repos), ADR-0111 D1, D2 (no ranking on expedite or pin), ADR-0111 D4, D5 (a waiting plan no longer yields), ADR-0117 D6 (expedited units: one reserved slot instead of an unlimited one), ADR-0117 D7 (an expedited unit waits for the WIP limit; it goes first in the gate queue), ADR-0118 D3 (a run for a free slot starts only from a fresh ranking), ADR-0021 D4 (expedited tickets no longer skip the WIP hold), ADR-0026 (one run per repo: one expedited run may run beside it), REQ-558 and REQ-716 (flaky-debt in single-intake repos).

## Context

Work reaches the base branch of a repo on several paths today:

| Path | Rule today |
|---|---|
| Candidate (`openspec-candidate`) | ranked, proposed, planned in a change slot |
| Bug or role ticket without a parent | `bd ready` starts it directly (no slot) |
| Debt ticket with a role (`flaky-debt`) | started directly |
| Backlog ticket (`backlog`, no role) | only triaged by the bug step, never ranked |
| Replan of a direct ticket | mini change, takes a slot at once, also over `max_changes` (REQ-574) |
| Bug batch | needs bugs with a role; applied as a `bugs` record, waits for a slot |
| Expedited unit | over every limit; a waiting `plan` yields its run (REQ-554) |

Rankings come from `on_change_merged` (mini changes excluded, ADR-0105), `every_h`, and expediting or pinning an unranked candidate (REQ-552); `propose` and runs for a free slot use whatever ranking is stored (REQ-577).

The human's decisions of 2026-11-22 (candidate `beads-orch-qxhds`): one intake through the change pipeline for every unit that merges on its own; bugs found inside a running change stay its children (REQ-710); every unit counts toward `max_changes`, a replan inside a change belongs to its slot; expedite is a fast lane that runs every step; a ranking runs when a slot frees and the next unit comes only from it; migration of open tickets and filing rules is a manual follow-up.

Goals: the testable done-when of the candidate (a filed bug is not dispatched directly, appears in the next ranking and runs through propose, plan and merge in a slot; one ranking per merge and none on pin, expedite or a timer; an expedited bug runs every step, passes the slot wait, waits only for WIP and is first there; a replan inside a change does not raise the in-flight count).

Non-goals: see the proposal's Out of scope.

## Decisions

### Decision 1: Single intake is a property of a repo, derived from existing keys (REQ-763)

A repo has single intake when its `[repos.<db>.pipeline] steps` lists `propose` and `plan` and `[candidates] autonomy = 3`, read from the loaded configuration on every pass (a reload applies it at the next pass). One function `intake.single(cfg, db) -> bool` answers it; every rule of this change asks only it. The feature `single-intake` is registered in that module with `keys=()`, `applies` = some repo has single intake, docs `docs/guide/how/single-intake.md`.

*Rejected:* a new opt-in key (`intake = "single"`). Only a repo whose pipeline proposes and plans on its own can take bugs through it, so the condition exists already; a key would keep both paths alive in exactly the repos the human wants on one path. *Rejected:* single intake for every repo. A repo without a pipeline, or with autonomy below 3, has nothing that proposes a bug; its bugs would never run.

### Decision 2: The dispatcher holds top-level work tickets in a single-intake repo (REQ-764)

In `order.dispatchable`, for a single-intake repo, a ticket whose role has kind `work`, that has no parent, is in no plan record and carries no `question` label, and that is not a conflict-resolution ticket orch created, is filtered with the reason `intake` (`single intake: enters as a candidate or bug`). All other tickets pass as today: review, answer and rank kinds, children of a change or bug-batch epic (bugs filed inside a running change, REQ-710), plan-record members, fix tickets of a running unit. A ticket that is already started (has a branch or a `runs` entry) is not held, so the switch does not strand work in flight. The filter sits after the hold-label check, so `orch queue --all` shows `intake` with code `intake`.

*Rejected:* converting such tickets to candidates automatically (removing the role, adding the label). Migration is by hand (human decision); an automatic conversion would also rewrite tickets of other workspaces on upgrade.

### Decision 3: Every top-level bug and backlog ticket enters a batch (REQ-765, MODIFIED REQ-499, REQ-501, REQ-545)

In a single-intake repo `is_bug_row` keeps an open, unheld, parentless, non-candidate, unplanned ticket of type `bug` with or without a `role:` label, or with `backlog`. Folds and bug batches accept bugs without a role. A bug batch holds 1 to 10 bugs. After validation orch makes a single-bug batch `bug-<n>` (n the row's position in the bug input, never built from the id) for each bug row in no fold and no bug batch and not in `omitted_bugs`, with the reason `not grouped by the bug step`. A `triage` verdict `design-sized` is dropped with one log line: every bug is proposed now, so the verdict has nothing left to do. Repos without single intake keep the old rules (role needed, 2 to 10, triage applied).

*Rejected:* letting the final step rank bug batches. It would put bug rows back into the final step's 51 200-byte budget (ADR-0109) and change `ranker.md`; the priority placement of Decision 4 needs neither.

### Decision 4: Bug batches are placed by priority and proposed as changes (REQ-766, MODIFIED "Which batch comes next", "Bugs of a change batch go with its proposal")

When orch stores a ranking, it places the bug batches of single-intake repos into the batch order: expedited and pinned batches stay first (ADR-0025 D6); then a bug batch goes right before the first unpinned change batch whose priority (the best of its open candidates, non-int as 2) is worse than its own (the best of its bugs), bug batches among themselves by priority, then input order. At autonomy 3 nothing is "applied" for them: no epic, no `bugs` record. `propose` takes a bug batch like a change batch: `candidate_doc` holds `candidates: []` and the bug rows, and the proposer writes `Candidates: none`, the `Bugs:` line and `Coverage: <bug> full` per bug. `plan` moves each bug with a `role:` label below the change ticket as today (REQ-507); a bug without one stays where it is and is a task in the change's `tasks.md` (the proposer prompt says so), and `close-candidates` closes it with the change merge when its coverage is full. An open `bugs` record of older state finishes as before.

*Rejected:* keeping applied bug batches (epic plus `bugs` record without a proposal). That is the separate path the human removed; a proposal is what gives a bug batch its plan, review and merge in a slot. *Rejected:* giving a roleless bug a default role at `plan`. No repo key names one, and a new key only for this would duplicate the planner's routing.

### Decision 5: The expedite lane is one expedited run beside the active run, with one reserved slot (REQ-769, REQ-772, MODIFIED REQ-575, "Limit on unfinished work", "Expedited tickets go first")

- **Opening.** Only `orch expedite <id>` on an open candidate or bug of a single-intake repo opens the lane; no ranking is requested. At the next pass, if no expedited run of the repo is active and the unit is not proposed yet, orch starts a run of kind `expedited` at `propose`, logged `run <run> started for expedited <id>`, beside any active run. Its `propose` takes the stored batch that holds the id, else a batch of the id alone (`expedite-<n>`, n a counter, never built from the id), skipping only closed or Beads-blocked candidates.
- **Scope.** The expedited run runs the configured steps from `propose` through `plan` (proposal review, `approve-proposal` if listed, the architecture and security steps of the plan) and ends after `plan`. Its change merge starts the normal change-merge run, which runs the steps after `plan` (`close-candidates`, `follow-up`, ...). At most one expedited run per repo; a second expedited id waits until it ends.
- **Slots.** An expedited unit takes a free normal slot, else the reserved one if no other expedited unit holds it; with an expedited unit in flight the limit is `max_changes + 1`. Otherwise it waits first in line (REQ-572 order: expedited before any priority). It counts for the units after it (unchanged).
- **WIP and queues.** An expedited stage-4 ticket counts toward `wip_limit` and waits for it; when the WIP count allows one start, it is first. Stages 1 to 3 run as today. In job slots, the gate queue (`pool`) and the merge queue (`_expedite_first`) it goes first; nothing running is preempted.
- **Release.** `orch expedite --release <id>` also sets `release_after_merge` on the id (REQ-514 rules apply), so the existing `release-trigger` subscriber releases after the merge that takes it.
- **No yielding.** A waiting `plan` no longer parks its run for an expedited batch (REQ-554 removed): the expedited run does not need the active run's place. Parked proposals of older state are still resumed (REQ-555).

*Rejected:* expedited units over every limit (today). With bugs as changes, an unlimited lane lets many expedited bugs fill the repo again, the failure of 2026-11-13 to 2026-11-22. *Rejected:* parking the active run for the lane (REQ-554 widened to `approve-proposal`). A parked proposal would come back at a step its record never reached, and a run waiting for a human approval would still block the lane until it parks. *Rejected:* ignoring the WIP limit (today). The human decided the lane counts toward WIP and waits only for it.

Invariant touched: ADR-0026's "one pipeline run per repo at a time" is narrowed to "one normal and at most one expedited run". The expedited run never runs `close-candidates`, `follow-up`, `release`, `trigger-release`, `restart-self` or `command:` steps after `plan`, so the steps that need exclusive access to the base branch or the process still run one at a time.

### Decision 6: One ranking per freed slot, and propose uses only that fresh ranking (REQ-767, REQ-768, REQ-770, MODIFIED "Triggers", "orch starts a run for a free change slot")

- **Freed slots.** In a single-intake repo, a unit that leaves the in-flight set (a change, a legacy bug batch or a mini change whose record is `done`, or whose change ticket or epic is closed) appends one entry `{db, unit, at}` to `candidates.freed`. Two more cases count as freed, once each, so a repo cannot stall: at `orch run` start, each free slot of a repo with no pending or fresh entry; and a free slot whose last ranking gave `propose` nothing to take, when a candidate or bug of its repo appears that the last ranking input did not hold.
- **The trigger.** `_rank_triggers` creates a ranking ticket for the oldest pending entry when none is open (trigger `slot freed in <db>: <unit>`), and one at a time; each entry is used once. `candidates.due` no longer filters mini changes in single-intake repos (ADR-0105 exclusion), and there `on_change_merged` is not consulted (the freed-slot trigger replaces it). Repos without single intake keep `on_change_merged`.
- **Freshness.** When the ranking is stored, `candidates.fresh[db]` becomes its `at` for each repo with a pending entry it served (a manual `orch candidates rank` serves each repo with a free slot and no fresh ranking). `propose` of a change-merge run or a run for a free slot in a single-intake repo takes a batch only when `fresh[db]` is set; it then records `ranked_at` on the run and clears `fresh[db]`. Without it the step waits with `waiting for a fresh ranking` (and the open ranking ticket, if any). A run for a free slot starts only when `fresh[db]` is set, a slot is free and no run is active. A failed ranking keeps the wait; the ranking ticket's `needs-human` is the signal, and `orch candidates rank` or `orch pipeline skip propose` ends it.
- **Removed.** `every_h` everywhere: a `[candidates]` table that sets it does not load, with `orch.toml: [candidates] every_h was removed; delete it (rankings run when a change slot frees, ADR-0187)`. REQ-552 (ranking on expedite or pin of an unranked candidate) and `candidates.asked` (state tolerated and ignored). The REQ-577 start condition "or the last run skipped `propose`" goes; the REQ-578 refusal of `propose_early` stays.

*Rejected:* only merges count as freed slots (the human's wording). An abandoned change, the start of `orch run` and a slot left unfilled for lack of input would then wait for an unrelated merge, which is the stall the candidate reports for new candidates. Each extra case is counted once and journaled with its trigger, so the follow-up can still compare rankings with freed slots. *Rejected:* letting `propose` fall back to the stored ranking when the fresh one fails. That reintroduces old-ranking proposals (C4 of the inventory).

### Decision 7: A replan inside a change takes no slot; the mini-change kind stays (REQ-771)

A replan of a ticket that has a parent or is in a plan record happens in place (ADR-0041) and opens no record, so the in-flight count is unchanged; REQ-771 states it and a test proves it. A mini change still opens after a completed replan of a top-level ticket (ADR-0105 D1). In a single-intake repo such a ticket no longer starts (Decision 2) except one started before the switch; in repos without single intake the path is unchanged. Because a path remains, the kind, its slot rule (REQ-574) and its view stay; the Workflow follow-up counts mini changes and how long they hold a slot.

*Rejected:* removing the mini-change kind now. Repos without single intake rely on it, and the human made the removal conditional on no path remaining.

### Decision 8: flaky-debt files a bug without a role in single-intake repos (MODIFIED REQ-558, REQ-716)

`_labels_type_priority` of a `ticket` detector omits `role:<role>` when the repo has single intake: the ticket is type `bug`, priority 1, label `flaky-debt`, and enters the ranking as a bug row. Its text, key, cap and dedup stay. `flaky_debt_role` stays valid and is used in repos without single intake. Every other detector already files candidates.

*Rejected:* filing flaky tests as `openspec-candidate`. A flaky test is one defect with a fixed text; as a bug it can be folded into a change that touches the test or batched with other flaky-test bugs.

### Decision 9: State, compatibility and where the code lives

- New state, all optional, ignored by older versions and absent in older state: `candidates.freed` (list of `{db, unit, at}`, at most 50, oldest dropped with a log line), `candidates.fresh` (`{db: at}`), run field `ranked_at`, run kind `expedited` (an older orch that finds it treats the run as unknown and logs it; downgrade note in ADR-0187).
- `orch pipeline` shows the expedited run on its own line (`expedited run <run> for <id>: <step>`), `fresh ranking: <at>` or `waiting for a fresh ranking`, and the reserved slot as `In flight (4 of 3+1)`.
- Code: `app/intake.py` (new, `single`, Feature registration; stdlib plus `platform.config`); the rest in the modules named in the proposal's Impact. `candidates` still never imports `gitops` (ADR-0025 D1).

## Risks and trade-offs

- **Upgrade changes behaviour** for every workspace with autonomy 3 and a proposing pipeline: top-level role tickets stop starting. Mitigation: the `changed` fragment, the guide page, `orch queue --all` naming `intake`, and tickets already started keep running.
- **Single bugs pay for a proposal.** Each unbatched bug gets a proposal ticket and review. Accepted by the human's decision; the follow-up records proposal runs per bug batch.
- **A failed ranking blocks proposing** in its repo until a human acts. The ranking ticket gets `needs-human` and notifies; `orch pipeline skip propose` and `orch candidates rank` are the exits.
- **Two runs in one repo.** The expedited run and the normal run can both reach `plan`; the slot count is computed once per pass by the admission manager (ADR-0138), so the two cannot both take the last slot.

## Migration

1. Workspaces with single intake: open top-level bugs and role tickets are listed by `orch queue --all` with `intake`; convert them to candidates or bugs without a role (or close them). Started tickets finish on the old path.
2. Delete `[candidates] every_h` before upgrading.
3. This repo: the manual migration of tickets and filing rules is the Workflow follow-up.
4. Rollback: an older orch ignores the new state fields; `[candidates] every_h` can be set again.
