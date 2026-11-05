# ADR-0128: The final ranking step trims its context before it shortens a summary title, and keeps `previous` as batch names

Status: Accepted · Date: 2026-11-05 · Ticket `beads-orch-ovdvu` · Amends [ADR-0109](0109-rank-steps.md) Decision 5 (the final step's trim order: summaries outrank the context, and `previous` is no longer kept whole) · Builds on [ADR-0120](0120-rank-shortlist.md) (shortlist step, no change to its budget) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

## Context

Measured on 2026-11-05 (v0.54.0) with a read-only preview built from orch's own functions: the final rank step's prompt was 50 245 of the 51 200 bytes allowed (template 6 045 bytes). Its input held 81 candidate summaries of 189 to 195 bytes each, and every one of them had an empty `title`. The context held about 24 KB: `closed_recently` (10 353 bytes, 30 rows), `previous` (7 777 bytes), `changes` (6 159 bytes, 30 rows) and `pinned` (915 bytes).

ADR-0109 Decision 5 trims `closed_recently` and `changes` only when the input does not fit even with every summary at the floor (`SUMMARY_MIN` = 200 bytes). With 81 candidates it fits, so the context is kept, `summary_cap` gives every summary the floor, and `summary()` empties `title` and `batch` first. The ranker ranked bare ids: about 24 KB of context won over 81 titles. ADR-0120 adds a shortlist step, which cuts the number of candidates that reach the final step, but it does not change the order in which the final step gives up room.

The user's goal is a low agent start context. The budget (`RANK_STEP_MAX` = 51 200 bytes) and the floor (`SUMMARY_MIN` = 200 bytes) stay as they are; no bigger input is allowed.

## Decision

### Decision 1: Summaries outrank the context in the final step

The final step's trim order is: summaries keep their full title first, and the context gives up room for that. Concretely, `trim_final` runs these steps while the prompt is over the budget, or while a kept summary would lose its title at the cap the room allows:

1. `closed_recently`, one row at a time from the oldest;
2. `changes`, one row at a time from the oldest;
3. `previous`, in its shortest form (Decision 2).

It stops at the first moment when the input fits and every kept summary keeps its whole `title` (cut at `SUMMARY_TITLE_MAX`). If the context is used up and a title is still cut, the step goes on to the existing rules: the lowest-priority summaries move into `omitted` below the floor, `omitted` is cut from its end, and the summary cap is lowered toward `SUMMARY_MIN`. A title proven whole at some cap is never cut below that cap by the later rules.

`expedited` and `pinned` are never trimmed (unchanged). Bug rows still never take room from the final step (ADR-0109 Decision 1).

### Decision 2: `previous` is kept as batch names, in order

ADR-0109 Decision 5 said that `previous` is never trimmed. That is amended: when Decision 1 needs the room, `previous` keeps only the batch names, in their stored order, and drops each batch's `candidates` list and `reason`. The form is `{"batches": [{"name": ...}]}`. It is used only when the earlier steps of Decision 1 did not make the titles whole; a `previous` that fits stays in full.

The names keep the ranker's continuity between runs: it still sees which batches existed and in what order. The candidate lists go, because the candidate summaries of this step already show each id's batch.

### Decision 3: The summary cap and the other rules are unchanged

`summary_cap(room, n) = min(SUMMARY_MAX, max(SUMMARY_MIN, room // n))`, the floor of 200 bytes, the empty `age_d`, `batch`, `links` and `bugs` keys at the floor, the `OMITTED_SHARE` rule, and the 600-byte maximum all stay as ADR-0109 Decision 3 and Decision 5 give them. The budget stays at `RANK_STEP_MAX` = 51 200 bytes.

## Rejected

- **Raising `RANK_STEP_MAX` or lowering `SUMMARY_MIN`.** The user decided against a bigger budget or smaller summaries (the same decision as ADR-0120).
- **Dropping `previous` entirely when it is large.** The batch names keep the ranker's order between runs for almost no room, so the names stay.
- **Trimming summaries before the context.** This was ADR-0109's rejected alternative for `closed_recently`: candidates are what the ranker ranks. Decision 1 keeps that: summaries are never cut to make room for a context row, only context is cut to make room for summary titles.

## Consequences and risks

- A final step with many candidates now shows fewer closed tickets, recent changes and previous-batch details. The ranker still has the full candidate summaries and the detail files of ADR-0109 Decision 7.
- The rule is measured by the test `test_req543_summaries_keep_their_titles_before_the_context_is_cut` (81 candidates, 30 closed rows, 30 changes, a previous ranking near the limit) and by `test_req543_titles_stay_whole_at_the_rounding_boundary`.
- The trim order is a functional rule of the `candidate-ranking` behaviour and is documented in [docs/extending.md](../extending.md) ("Budget" of the final step). That text and this ADR change together.

## Implementation guidance

`candidates.trim_final` runs the title check after each removal; `_short_previous` is the batch-name form. The code is in `src/beads_orch/candidates.py`.
