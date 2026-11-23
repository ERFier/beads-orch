# Proposal

## Why

- **Bugs bypass the change limit and stall features.** Since 2026-11-12, 19 of 44 top-level bugs (43 %; since 2026-11-20, 12 of 25) ended in a replan mini change: a failed first attempt, then a replan. A mini change takes a change slot at once, also over `max_changes` (REQ-574), and counts when `propose` checks for a free slot (REQ-577). Four bug mini changes (`beads-orch-cx32s`, `-sm5bo`, `-t0ato`, `-tis1u`) kept the pipeline of `beads-orch` from proposing a feature change from 2026-11-13 to 2026-11-22.
- **Bug batches practically never form.** One bug batch was ever applied (2026-11-05). A P1 bug with a role starts at once on the direct path, so the bug step rarely sees it: at ranking `c63o7` (2026-11-21) only 1 of 23 bug rows had a role, and folds and bug batches accept only bugs with a role (REQ-501, REQ-545).
- **Rankings run on the wrong triggers.** A finished mini change triggers none (ADR-0105 exclusion in `candidates.due`), new candidates and bugs trigger none, and `propose` can take a batch from a stored ranking of any age (a run for a free slot, REQ-577). Candidates filed after 2026-11-22 11:46 (review findings `tnqa1`, `q72rk`, `6sdm8`, `shn3o`; debt `q0o8j`, `vgzcy`; `xxt1c`, `n49pa`, `g222d`) sat unranked.
- **Expedite waits behind mini changes.** An expedited candidate only passes full slots inside a run something else started; with only mini changes in flight it waits (`gate-selection`/`beads-orch-9q8f`, 2026-11-22).
- **The human decided (2026-11-22, candidate `beads-orch-qxhds`):** one intake for every unit that ends in its own merge into the base (features, debt, bugs); bugs found inside a running change stay its children (REQ-710); `max_changes` counts every unit, and a replan inside a change belongs to that change's slot; expedite is a fast lane inside the pipeline; a ranking runs when a slot frees, and the next unit comes only from that fresh ranking.

No time saving is claimed. The Workflow follow-up measures how often units start outside the pipeline, how often mini changes still occur, and the count of rankings against freed slots.

Candidates: beads-orch-qxhds

Coverage: beads-orch-qxhds full

## What Changes

- **Single intake (new capability `single-intake`, REQ-763, REQ-764).** A repo has single intake when its pipeline lists `propose` and `plan` and `[candidates] autonomy = 3`. There, the dispatcher starts no work ticket that has no parent and is in no plan record; `orch queue --all` lists it with the reason code `intake`. Questions, review tickets, the ranking ticket, conflict-resolution tickets and every ticket of a running unit (children, plan-record members, fix tickets) still run. Repos without single intake keep the direct path unchanged.
- **Bugs are ranked and proposed like changes (REQ-765, REQ-766).** In a single-intake repo the bug step sees every open top-level bug (type `bug`, with or without a role) and backlog ticket; folds and bug batches no longer need a role; a bug batch may hold 1 to 10 bugs, and every bug row the step leaves out becomes a single-bug batch. orch places each bug batch in the batch order by priority. `propose` proposes a bug batch like a change batch: the proposal has a `Bugs:` line; `plan` moves the bugs with a role below the change ticket (REQ-507), and a bug without a role is a task of the change's `tasks.md`. The `design-sized` triage verdict is ignored there with one log line (fold and batch replace it).
- **Debt detectors file into the intake.** In a single-intake repo `flaky-debt` files `Fix flaky test <test>` as type `bug` without a `role:` label (MODIFIED REQ-558, REQ-716); gate, size, boundary, path and test debt already file candidates.
- **A ranking per freed slot (REQ-767, REQ-770).** In a single-intake repo every unit that finishes or is abandoned (change, legacy bug batch, mini change) frees a slot and requests exactly one ranking; a free slot that the last ranking left unfilled requests one more when a candidate or bug of its repo appears. Removed: `[candidates] every_h` (refused at load), the ranking requested by expediting or pinning an unranked candidate (REQ-552), and the runs for a free slot from an old ranking. `orch candidates rank` stays; pins stay as an ordering tool.
- **Propose only from a fresh ranking (REQ-768).** `propose` in a single-intake repo takes a batch only from a ranking stored after the slot freed and not yet used by another `propose` of that repo; until then it waits with `waiting for a fresh ranking`.
- **Expedite as a fast lane (REQ-769, MODIFIED REQ-575, REQ-772).** Only `orch expedite` opens the lane, and it needs no ranking: expediting an open candidate or bug starts an expedited run at `propose` for it, beside an active run (at most one expedited run per repo). It runs every step from `propose` through `plan`; its change merge runs the steps after `plan` as for every change. One reserved slot: with an expedited unit in flight the limit is `max_changes + 1`; a second expedited unit waits for the reserved or a normal slot, first in line. The expedited unit's new work counts toward `wip_limit` and waits only for it, first in line; it goes first in job slots, the gate queue and the merge queue, without preemption. `orch expedite --release <id>` also sets the release-after-merge flag. A waiting `plan` no longer yields its run (REQ-554 removed).
- **Mini changes.** A replan inside a change never opens a unit or raises the in-flight count (REQ-771). The mini-change kind stays, because repos without single intake and tickets started before the switch still open one; the Workflow follow-up measures how often.
- **Docs and prompts.** ADR-0187; guide pages `single-intake.md` (new), `candidates.md`, `change-pipeline.md`, `dispatch-order.md`, `flaky-debt.md`; the bundled `proposer.md` (bugs without a role become tasks; a batch without candidates writes `Candidates: none`) and `ranker-bugs.md` (single-bug batches, no role needed).

New:
- feature `single-intake`; queue reason code `intake`; `orch expedite --release`;
- state fields `candidates.freed` (pending freed slots), `candidates.fresh` (per repo, the stored ranking a `propose` may still use), the run record field `ranked_at` and the run kind `expedited`; older state loads without them;
- requirement ids REQ-763 to REQ-772.

Removed: `[candidates] every_h` (load error naming the removal; `removed` fragment), REQ-552, REQ-554.

No other `orch.toml` key, result-file field, hook event or dependency is added.

Out of scope:
- Migrating open bugs and backlog tickets with roles, and the filing rules (supervisor memory and handover rules, `orch backlog` usage, the every-bug-P1-with-a-role rule, the bundled prompts' filing hints): done by hand after the release (Workflow follow-up).
- Removing the mini-change kind and ADR-0105's slot rule: a path remains (design Decision 7); decided by the follow-up measurement.
- Repos without single intake: their dispatch, bug batches, mini changes and ranking triggers (`on_change_merged`) stay as they are.
- Preempting running jobs, gates or merges for expedited work.
- The `propose_early` refusal (REQ-578) stays; only its mention in REQ-578's sibling rule goes.

## Capabilities

### New Capabilities

- `single-intake`: REQ-763 (which repos have single intake), REQ-764 (no top-level work ticket starts there).

### Modified Capabilities

- `bug-triage`: ADDED REQ-765 (every bug enters a batch), REQ-766 (bug batches are placed and proposed); MODIFIED REQ-499, REQ-501, REQ-545, "Bug batches and verdicts are shown and applied by autonomy and origin".
- `candidate-ranking`: ADDED REQ-767 (a freed slot requests one ranking), REQ-770 (`every_h` refused); MODIFIED "Triggers"; REMOVED REQ-552.
- `change-pipeline`: ADDED REQ-768 (fresh ranking), REQ-769 (expedited run); MODIFIED "Which batch comes next", "orch starts a run for a free change slot", "Parallel changes need integration branches and a plan step", "Bugs of a change batch go with its proposal"; REMOVED REQ-554.
- `change-slots`: ADDED REQ-771 (a replan inside a change takes no slot); MODIFIED REQ-575 (one reserved slot).
- `dispatch-order`: ADDED REQ-772 (`orch expedite --release`); MODIFIED "Limit on unfinished work", "Expedited tickets go first".
- `dispatch-queue`: MODIFIED "orch queue shows why tickets wait" (reason `intake`).
- `flaky-debt`: MODIFIED REQ-558.
- `debt-framework`: MODIFIED REQ-716.

## Impact

- **Runtime code:** `app/candidates.py` (bug rows, bug batch rules, placement, `due`, triggers), `core/candidates.py` (validation), `app/loop/housekeeping.py` (freed-slot trigger), `app/loop/order.py` (intake hold, expedite order under WIP), `app/admission.py` (reserved slot, WIP rule), `app/pipeline/propose.py` and `app/pipeline/run.py` (fresh ranking, expedited run, no yielding), `app/debt.py` (flaky-debt filing), `app/gate.py` or the gate queue (expedite first), `app/cli/` (`expedite --release`, queue reason, pipeline view), `platform/config.py` (`every_h` refusal), `store/runs.py`, `store/ranking.py`.
- **Prompts:** `proposer.md`, `ranker-bugs.md` (first lines unchanged; the fake agent keeps recognising them).
- **Invariants:** no push, no tag, branches move only through `merge_into`, hooks never stop the loop: untouched. ADR-0026's one run per repo is narrowed: one expedited run may run beside it, covering only `propose` through `plan` (design Decision 5).
- **Workspaces:** a workspace with `autonomy = 3` and a pipeline with `propose` and `plan` changes behaviour on upgrade (bugs and role tickets without a parent stop starting directly); a workspace that sets `[candidates] every_h` must delete it. Both are in the `changed`/`removed` fragments and ADR-0187.
