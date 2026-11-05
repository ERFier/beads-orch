# ADR-0120: The ranking adds a shortlist step, so the final step gets full summaries of at most 20 candidates

Status: Accepted · Date: 2026-11-05 · Ticket `beads-orch-vokt` · Amends [ADR-0109](0109-rank-steps.md) Decision 2 (a third step runs between the bug step and the final step), Decision 3 (the final step's summaries cover the shortlist, not every candidate) and Decision 5 (a budget rule for the shortlist step) · Builds on [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

## Context

Measured on 2026-11-05 (v0.53.0) with 86 open candidates (50 P1, 29 blocked): the final step's input is mostly pins, the previous ranking and `changes`, so `candidates.summary_cap` falls to `SUMMARY_MIN` (200 bytes) for every candidate. At 200 bytes `summary` empties `title` and `batch`; the ranker ranked bare ids. The pipeline only proposes the top of the ranking, one batch per free slot.

The user decided on 2026-11-05: solve it with another rank step, never with a bigger input or a larger budget. `RANK_STEP_MAX` and `SUMMARY_MIN` stay.

## Decision

1. **A shortlist step** (`ranker-shortlist.md`, `candidates.build_shortlist_input`) runs after the bug step and before the final step. It runs only when the final step could not take every candidate: more than `SHORTLIST_MAX` (20) readable open candidates, or at least one blocked. Its input has one compact row per readable open candidate (`id`, `db`, `title` cut at `SUMMARY_TITLE_MAX`, `priority`, `blocked`, `blocked_by`, `batch`, at most 5 `links`) plus the ids of the pins and expedited tickets. It is trimmed to `RANK_STEP_MAX` from the last row; pins and marks stay. A blocked candidate (an open ticket behind a `blocks` link) appears only here.
2. **Result** (`candidates.validate_shortlist`, untrusted like every step): the known keys are `status` (must be `"done"`), `summary`, `shortlist`, an ordered list of ids, and `groups` (`name`, `candidates`, `reason`; at most 10 groups of 10 ids); other keys are ignored with a log line, and nothing in it becomes code or an argument. An unknown id, a blocked id and a duplicate are dropped with a log line. Expedited tickets, then pins, always pass first, in that order, and count toward `SHORTLIST_MAX`; the agent's picks follow up to the maximum. A step that fails (other than an `env` or `tool` failure, which ends the ticket as in the other steps) or leaves no usable entry falls back to the same expedited tickets and pins plus the first ready rows in priority order (`candidates.fallback_shortlist`, log line `shortlist step gave no usable entry, priority order used`). The shortlist step gets no detail files; its prompt does not use `$RANK_DETAILS`.
3. **The final step** (`build_final_input(shortlist=...)`) gets summaries and detail files only for the shortlisted candidates, in shortlist order, so the cap is the room divided by at most 20. The other ready candidates become compact `omitted` rows; blocked ones are left out. The groups go in as `shortlist_groups`.
4. **Stored order.** `candidates.combine` appends shortlisted candidates that the final step did not place as one last batch `shortlist-rest`, so the stored ranking and `orch candidates` show the final order first, then the remaining shortlist order. Its `where` comes from the untrimmed details, not from the agent-facing summaries.
5. **No new configuration key, command, label or hook event.** The journal field `step` gains the value `shortlist`. A custom `ranker.md` keeps working; a `prompts_dir` without `ranker-shortlist.md` uses the bundled one, and a custom one must keep its first line, `$RANK_INPUT` and the result keys `shortlist` and `groups`. The bundled `ranker-shortlist.md` starts with `You are the **candidate shortlister** of this workspace (ticket $TICKET).` and the fake agent recognises it by that line.

Rejected: raising `RANK_STEP_MAX` or lowering `SUMMARY_MIN` (against the user's goal of a small start context); one model run over all candidates (the cause of the problem).

## Consequences and risks

- A ranking with more than 20 candidates or a blocked one costs one more agent run; rows are small (about 100 bytes each), so the run is cheap.
- A shortlist that misses a good candidate hides it from the final step until the next ranking; the candidate stays in `omitted`, and a pin always passes (a blocked pinned or expedited candidate passes only the shortlist step).

## Implementation guidance

| Area | Files | Proving tests |
|---|---|---|
| Step, validation, narrowing, combine | `src/beads_orch/candidates.py`, `src/beads_orch/kinds.py` | `tests/unit/test_rank_steps_run.py` |
| Prompt, fake agent | `src/beads_orch/prompts/ranker-shortlist.md`, `tests/fakes/agent` | `tests/integration/test_prompts.py`, `tests/unit/test_req_prompt_rules.py` |
| Docs | `docs/architecture.md`, `docs/extending.md`, `docs/guide/candidates.md`, `docs/reference/result-file.md` | `tests/unit/test_docs_site.py` |
