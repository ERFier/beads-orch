# Proposal

## Why

- **Reviews drip findings one round at a time.** On 2026-10-23 codex, as tool of the `review` role, reported one new finding per round on `beads-orch-tygv.13`: round 1 the measured-note case lacked the exceeded-note assert, round 2 REQ-178(d) lacked the returned-ids assert, round 3 the candidate-ids failure case lacked the td-1 append assert. All three gaps were already in the first diff. With `max_review_rounds = 2` the ticket went to needs-human after three cheap, justified findings. `beads-orch-5x0p.17` showed the same drip (three codex rounds). Each extra round costs an implementer fix, an attempt gate and another review run.
- **The review prompts do not ask for a complete review.** `reviewer.md` lists what to check "in this order" and `security-review.md` lists four checks. Neither prompt says to report every finding at once, to go on after the first problem, or that a later review is a full review rather than a check of the last fixes.
- **What a reviewer sees about earlier rounds today.** `kinds.process_review` builds the prompt from the rendered role prompt and `ticket_context(db, impl, {})`. That context is built with an empty state, so it has no `## Findings you must address`, no `## Earlier failed attempts` and no round count. One leak remains. `reviewer.md` tells the reviewer to read `git log $BASE..HEAD`, and `gitops.commit_subject` gives every later commit made while findings are open the subject `Address review findings for <id>` (example: `78ab685 Address review findings for beads-orch-eux`). So the reviewer can read that an earlier review requested changes and that this is a later round.

The expected drop in review rounds per ticket is a hypothesis; it was not measured. No requirement depends on it. It is checked after the release (Workflow follow-up in `tasks.md`). No time, process-start or test-count saving is claimed.

Candidates: beads-orch-l2zq

## What Changes

- **Complete reviews.** `reviewer.md` and `security-review.md` tell the reviewer to review the whole diff against the whole ticket on every run and to report every finding at once, blocking and non-blocking, ordered by severity. The reviewer does not stop at the first problem. A review is never only a check of earlier fixes. This repo's role notes `docs/agents/reviewer.md` and `docs/agents/security-reviewer.md` say the same.
- **The review judges the current diff, not the history.** Both prompts say that commit messages, other tickets and their notes describe how the branch got here, not what to check. The review judges the diff as it is now against the ticket.
- **No round and no earlier verdict in the review input.** orch builds the review prompt the same way in every round. It contains no findings, no earlier attempts, no round count and no earlier verdict. A later commit on a ticket branch gets the subject `Continue work on <id>` (or the given reason), also after a review requested changes. orch no longer writes `Address review findings for <id>`.
- **A unit test shows it.** The review prompt for a ticket in its third round, with findings and history in its state, equals the prompt for the same ticket in its first round. It contains neither the findings, the history nor a round number.

The first lines of both prompts stay unchanged, so the fake agent's role detection stays unchanged too. No new `orch.toml` key, state field, result field, event, kind, placeholder, label or CLI command. `max_review_rounds` stays unchanged (out of scope: the drip should stop instead of the limit growing). Not BREAKING for `orch.toml` or result files.

Out of scope: changing `max_review_rounds`; filtering agent-written text (implementer summaries in commit bodies, answered questions, project memory) for mentions of earlier reviews; new `orch metrics` output for review rounds per tool.

## Capabilities

### New Capabilities

- `review-independence`: every review run gets the same input regardless of its round. Its prompt carries no findings, earlier attempts, round count or earlier verdict, and orch writes no review verdict into the subjects of later commits.

### Modified Capabilities

- `agent-prompt-rules`: the bundled review prompts ask for a complete review that reports all findings at once, and judge the current diff rather than the commit history.

## Impact

- **Code:** `kinds.py`: the review prompt is built by one helper used by `process_review`, unchanged in content apart from the prompt text. `gitops.commit_subject`: drops the `Address review findings for <id>` subject.
- **Prompts:** `src/beads_orch/prompts/reviewer.md` and `security-review.md` (first lines unchanged).
- **Tests:** offline. Unit tests for the prompt text and for the round-independent review prompt; the existing integration test of `commit_subject` is extended. The fake agent is unchanged.
- **Docs:** ADR-0036 and its line in `docs/decisions.md`, `docs/agents/reviewer.md`, `docs/agents/security-reviewer.md`, and a `changed` changelog fragment.
- **Invariants:** no push, branch moves only through `merge_into`, and hooks never stopping the loop are not touched. The commit subject is display text. It is not parsed by orch.
