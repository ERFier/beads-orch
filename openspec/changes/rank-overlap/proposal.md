# Proposal

## Why

- **Two changes in flight modified the same requirement, and the archive stopped.** On 2026-11-01 at 09:32 the archive ticket `beads-orch-o5mg.36` of `review-requests` set `needs-human`. After `openspec archive review-requests`, `openspec validate --all` refused `change/container-engine`. Its delta for `workspace-doctor` modifies "The built-in opt-in features are registered", and so did `review-requests`, which added two scenarios. `container-engine`'s block, written against the old spec, would have dropped them. A human rebased the block by hand (`03e02503`) and retried the archive at 09:40.
- **The batch choice knows nothing about overlap.** `pipeline.next_batch` walks the stored ranking and takes the first batch that `_batch_skip` lets through. The skip rules are: candidates in another repo, already proposed, all candidates closed, an open `blocks` dependency, an open `blocked_by` id. With `max_changes = 2` and `propose_early = true` (this repo since 2026-10-30), the next change is chosen while another is in flight, with no look at what either touches.
- **The ranker could know, but is not asked.** The ranker (`prompts/ranker.md`) reads read-only copies of all repos and already batches candidates "when they change the same code or contract". Its result has no field for what a batch touches. The ranking input's `changes` rows carry name, state and run figures, but not what a change in flight touches.
- **Overlap is the main cost of parallel changes.** Between 2026-10-30 and 2026-11-01 the changes `gate-backends`, `state-in-beads`, `gate-command-field` and `container-engine` had 2 to 3 base conflicts each. `container-engine` alone had base conflicts on about 10 tickets.
- **The candidate ranking is the source of all work selection** (`propose` takes its batches, `orch candidates` shows them). The user decided on 2026-11-01 that overlap information belongs there, so that the selection and later steps can build on it.

Candidates: beads-orch-s8yg

This change takes the candidate `beads-orch-s8yg` (spec-overlap). It covers the detection at ranking, selection and plan time. The archive-time repair (`s8yg` idea 2) stays out of scope.

## What Changes

- **A batch says what it touches (REQ-481).** A batch in the ranking result may carry `touches`: up to 30 spec requirements as `<capability>/<requirement name>` and up to 30 repo paths (files or directories). orch checks it like the other fields: known keys, bounded sizes, cleaned text, no absolute paths and no `..`. A batch without `touches` stays valid. The ranker prompt explains the field.
- **The ranking input measures the changes in flight (REQ-482).** Each row of the input's `changes` list whose change is in progress gets `touches`. The requirements come from the change's delta specs on the base branch: every `### Requirement:` under `ADDED`, `MODIFIED` or `REMOVED`, and both names of a `RENAMED` entry. The paths are those changed so far on its integration branch (`git diff --name-only <base>...<integration branch>`). Both lists are bounded. No `bd` call is added.
- **orch computes the overlaps itself (REQ-483).** From the batches' `touches` and the measured `touches` of the changes in flight, orch derives each batch's overlaps. Each overlap is with a change in flight or with a batch ranked higher, as `requirement` (same capability and requirement name) or `path` (same file, or one path inside the other). It stores them with the ranking. `orch candidates` shows them under each batch, and `orch candidates --json` includes them. orch never uses an overlap list from the agent.
- **The batch choice uses them (REQ-484).** With a change in flight, `propose` skips a batch that shares a requirement with it, with the log line `batch <b> skipped: overlaps change <c> on <capability>/<requirement>`. Among the remaining batches, one without a path overlap goes before one with. A pinned or expedited batch and `orch pipeline start <batch>` are never skipped for overlap. orch logs the overlap instead.
- **The plan step waits on a measured overlap (REQ-485).** After a proposal merged, `plan` compares the requirements of its delta specs with those of the changes in flight. On a shared requirement it waits with `waiting for change <c>: both modify <capability>/<requirement>`, like it waits for a change slot. The new optional pipeline key `overlap` sets the behaviour: `"wait"` (default), `"warn"` (log and plan), or `"off"`.
- **The proposer gets the overlaps (REQ-486).** The proposal ticket's batch input carries the batch's `touches` and the overlaps known at the time. The proposer prompt tells it not to modify a requirement that a change in flight modifies, or else to say in `proposal.md` which change must land first.
- **Old rankings and results keep working (REQ-487).** A stored ranking without `touches` or overlaps loads as before. Its batches count as having no known overlap, so selection is unchanged for them. A ranking result from an older prompt is valid.
- **Docs.** ADR-0093; `docs/guide/candidates.md` and `docs/guide/changes.md`; `docs/architecture.md`; the security docs (REQ-481 to REQ-487 in the requirement index, R-198); an `added` fragment.

New: the result field `batches[].touches` of the rank role, the ranking input field `changes[].touches`, the stored ranking fields `touches` and `overlaps` per batch, the pipeline key `overlap`, and the log and wait lines above. No new CLI command, hook event, Beads label or dependency.

Not breaking: every new field is optional, `overlap` defaults to `"wait"`, and a ranking without the new fields selects batches as today. With `max_changes = 1`, `plan` already waits for the slot, so the plan-time check applies only to parallel changes.

Out of scope:
- **Repairing another change's delta at archive time.** For example, rebasing a MODIFIED block on the archived version (`s8yg` idea 2). The plan-time wait prevents the case. A repair stays a human or replan task and a later candidate.
- **Serialising parallel tickets that edit the same docs inside one change** (`beads-orch-cxfo`).
- **Escalating repeatedly flaky tests** (`beads-orch-9tio`).
- **Using `touches` for the dispatch order of tickets within a change.** This change only orders whole changes.

## Capabilities

### New Capabilities

- `change-overlap`: what a batch and a change in flight touch, how orch computes overlaps from that, and how `plan` and the proposer use them (REQ-481, REQ-482, REQ-483, REQ-485, REQ-486, REQ-487).

### Modified Capabilities

- `change-pipeline`: a new requirement adds the overlap skip and order to the batch choice (REQ-484). The existing requirement "Which batch comes next" stays unchanged, so this change modifies no requirement another change might also modify.

`candidate-ranking` keeps its requirements: the optional `touches` field is specified in `change-overlap`.

## Impact

- **Code:**
  - `src/beads_orch/candidates.py`: validation of `touches`, input `changes[].touches`, storing and showing overlaps.
  - `src/beads_orch/pipeline.py`: `next_batch` and `_batch_skip`, `plan` overlap wait, proposal batch input.
  - `src/beads_orch/openspec.py`: delta requirement parsing.
  - `src/beads_orch/config.py`: the `overlap` pipeline key.
  - `src/beads_orch/cli.py`: `orch candidates` output.
- **Prompts:** `prompts/ranker.md` and `prompts/proposer.md`. Their first lines stay unchanged, so the fake agent's role recognition is unaffected. The fake agent's rank result may carry `touches`.
- **State:** the stored ranking gains optional per-batch `touches` and `overlaps`.
- **Tests:** unit tests next to `test_candidates_validate.py`, `test_candidates_input.py`, `test_pipeline_batch.py`, `test_pipeline_parallel.py` and `test_config_pipeline.py`, plus one integration test with two changes in flight in temporary git repos.
