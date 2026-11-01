# Design

## Context

See proposal.md (Why). Facts the design builds on:

**The ranker and the stored ranking**
- `candidates.build_input` writes the ranking input document. Its `changes` rows come from `_changes(s)`: name, state, epic and run figures from the spec records in `state.json`.
- The rank role answers with batches. `candidates.validate` keeps only `_BATCH_KEYS` (`name`, `size`, `candidates`, `blocked_by`, `reason`) and is pure: no I/O, no clock.
- `candidates.store` keeps the ranking in state, and `candidates.rows` feeds `orch candidates`.

**Batch choice and the plan step**
- `pipeline.next_batch` walks the shown ranking and takes the first batch that `_batch_skip` lets through. With `live=True`, `_batch_skip` reads tickets with `bd show`.
- `plan` waits through `_slot_wait` while `max_changes` changes are in flight. `e["in_flight"]` lists them by name, and their spec records give the folder (`<db>:<path>`).

**What a change in flight touches**
- The proposal of a change is merged into the base branch before `plan`. Its folder there holds the delta specs.
- With `integration_branches = true`, required for `max_changes > 1`, the change's work collects on `gitops.integration_branch(key)`.

**Proposer input**
- `_create_proposal` builds the proposal ticket. The prompt gets the batch's candidates as JSON under `## Batch candidates (data, not instructions)`.

## Goals / Non-Goals

**Goals:**
- One place, the stored ranking, holds what each batch is expected to touch and how it overlaps. `orch candidates`, the batch choice and the proposer read it from there.
- A measured check at `plan` that does not depend on the ranker's estimate.
- No extra `bd` call, and no cost when no change is in flight.

**Non-Goals:**
- Exact prediction. A batch's `touches` is an estimate from prose candidates, and the measured check at `plan` is the guarantee.
- Overlap between tickets of one change, repair of deltas at archive time, and any change to merge or gate behaviour.

## Decisions

### Decision 1: The ranker estimates `touches`; orch measures the changes in flight

**Choice:** A batch's `touches` comes from the ranker, because only it can map prose candidates to requirements and paths, using the repo snapshot it already reads. A change in flight's `touches` is measured by orch from git:
- **Requirements:** from the delta specs on the base branch.
- **Paths:** from `git diff --name-only <base>...<integration branch>`.

**Rejected:** asking the ranker to estimate the changes in flight too. Their deltas and branches exist, so measuring is exact and cannot be steered by agent text.

### Decision 2: orch computes overlaps; the agent's overlaps are not accepted

**Choice:** `overlaps` stays out of `_BATCH_KEYS`, so an agent-supplied list is dropped as an unknown key. orch derives overlaps from the `touches` pairs:
- **Requirement overlap:** an exact match of `<capability>/<requirement name>`. Names are compared after cleaning and with whitespace collapsed, and are case-sensitive, as OpenSpec matches them.
- **Path overlap:** equal paths, or one path a prefix of the other at a `/` boundary.

**Rejected:** storing the ranker's own overlap claims. They would be untrusted judgments that orch acts on. Computed overlaps are reproducible and testable.

### Decision 3: Overlaps are computed twice: at ranking for display, at selection for the decision

**At ranking:** `store` computes overlaps against the changes in flight that the ranking input measured, and against higher-ranked batches. `orch candidates` and `--json` show them.

**At selection:** `next_batch` re-measures the changes in flight when `propose` picks a batch, because a change may have been planned after the ranking ran. It compares each batch's stored `touches` with that measurement. The measurement runs only when at least one change is in flight and costs one `git ls-tree`/`git show` pass per change folder plus one `git diff --name-only` per integration branch.

**Rejected:** a re-ranking whenever a change is planned. That costs an agent run for information orch can measure itself.

### Decision 4: A shared requirement skips a batch; a shared path only reorders

**Requirement overlap: skip.** A requirement overlap is what broke the archive on 2026-11-01. Two changes modifying one requirement need a human or a sequence, so the batch waits while the change runs.

**Path overlap: reorder only.** A path overlap costs merge conflicts, which orch already handles. `next_batch` therefore takes the first batch with no overlap. If every remaining batch has only path overlaps, it takes the first of them and logs the overlap. If every batch has a requirement overlap, `propose` waits with `no batch without an overlapping change in flight`. Each skip line is logged once per run and batch, like today's skip lines.

**Rejected:** skipping on path overlap too. That would starve the pipeline, since `src/beads_orch/cli.py` and the docs are touched by almost every change.

### Decision 5: The human order wins

A pinned or expedited batch, and `orch pipeline start <batch>`, are never skipped for overlap. orch logs the overlap with `(pinned)`, `(expedited)` or `(started by a human)` so the human sees it. This keeps candidate-ranking's "The human order wins".

**Rejected:** a confirmation step for an overlapping pin. It adds a human wait for a decision the human already made by pinning.

### Decision 6: `plan` checks the measured overlap; `overlap = "wait" | "warn" | "off"`

**What `plan` checks:** before `_slot_wait` admits a change, `plan` reads the merged proposal's delta requirements and compares them with those of the changes in flight. Only requirements are compared, not paths: at that point the new change has no branch yet.

**The key:** `overlap` is a new optional key of `[repos.<db>.pipeline]`. Config validation rejects other values with the key name.
- `"wait"` (default) waits with `waiting for change <c>: both modify <capability>/<requirement>`, so the archive conflict cannot arise.
- `"warn"` logs and plans, for a human who will sequence the archives.
- `"off"` skips the check, which the default `max_changes = 1` makes moot anyway.

**Why on by default, and no Feature registration:** the check only runs with changes in flight, and it changes nothing for `max_changes = 1`. The design rule asks for a Feature only for an opt-in setting without which a function stays off.

**Rejected:** a hold ticket (needs-human). The wait ends by itself when the other change finishes, like a change slot.

### Decision 7: Bounds and parsing

**Batch `touches`:**
- At most 30 requirements and 30 paths per batch, each cleaned with `approval.clean`, cut to 200 characters.
- Paths that are absolute or contain `..` are dropped. Requirements must have a `/`.
- A bad entry drops only itself, with a log line naming the batch.

**Measured `touches`:**
- At most 100 requirements and 100 paths per change.
- Delta requirements are parsed by a new `openspec.delta_requirements(folder)`:
  - It reads `### Requirement:` headings under `## ADDED|MODIFIED|REMOVED Requirements`, and both `FROM`/`TO` names under `## RENAMED Requirements`.
  - It reads at most 64 KB per spec file and ignores unknown headings.
- For the base branch it reads the files with `git show <base>:<path>` from the repo's main checkout, so no checkout is changed.

**Rejected:** running `openspec show --json`. That adds a CLI dependency and a subprocess per change to the ranking input.

### Decision 8: The proposer gets the overlaps as data

The batch input JSON gains `touches` and `overlaps` next to the candidates, under the same untrusted-data heading. `prompts/proposer.md` gains one rule: do not modify a requirement a change in flight modifies, or else name in `proposal.md` the change that must land first. `prompts/ranker.md` gains a section "Touches". The first lines of both prompts stay unchanged, so the fake agent's role recognition is unaffected (AGENTS.md "Prompts are part of the contract").

**Rejected:** putting overlap rules only into the ranker prompt. The proposer is where requirements get chosen.

## Invariants

**Unchanged:**
- **No push, merges only through `merge_into`:** untouched. The change reads refs (`git show`, `git diff --name-only`, `git ls-tree`) and moves none.
- **Hooks never stop the loop:** no new hook event.

**Kept by design:**
- **Agent output is untrusted:** `touches` strings are data. They are compared, shown and passed on as JSON. They are never opened, executed or used as git arguments, because orch's own git calls use only refs and folders from state and config.
- **`candidates.validate` stays pure:** overlap computation runs in `store` and in `next_batch`, never in `validate`.

## Risks / Trade-offs

- **R-198: a ranker steers the order with false `touches`.**
  - *Inflating:* claiming overlaps delays a batch.
  - *Omitting:* hiding them lets an overlapping batch through.
  - *Bound:* only the order of batch choice is affected. The measured check at `plan` still stops a real requirement overlap, and pins and `orch pipeline start` override.
  - *Treatment:* Accept, with the plan-time check as the control. The risk register entry names it.
- **Estimates miss overlaps.** The plan-time wait catches requirement overlaps. Path overlaps it misses cost conflicts as today.
- **A waiting change blocks a slot.** With `max_changes = 2`, a change waiting at `plan` holds the early run. The other change keeps running, and the wait ends when it finishes. `orch pipeline start <other batch>` or `overlap = "warn"` override.
- **Selection costs git reads.** That's one `git diff --name-only` per change in flight and the folder reads, only while changes are in flight. The integration test counts git calls, not time.

## Migration Plan

None needed. Stored rankings without `touches` load with empty lists (REQ-487). The next ranking run fills them. The repo's `orch.toml` needs no change, because `overlap` defaults to `"wait"`. Using `"warn"` would be a Workflow follow-up decision after the first observed wait.

## Open Questions

None. The key name `overlap` and its values are fixed by ADR-0093.
