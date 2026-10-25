# Design

## Context

- **Review run.** `kinds.process_review` renders the review role's prompt (`render(rc, db, refs, TICKET, REVIEW, BRANCH, BASE, GATE_RESULT, RESULT_PATH)`) and appends `ticket_context(db, impl, {})`. That context has the ticket's title and description, its answered questions, the project decisions and the project memory. Because the state argument is `{}`, it never has `## Findings you must address` or `## Earlier failed attempts`. The implementer's prompt gets those sections from its real state.
- **Round counting.** On `changes_requested`, orch stores the findings in the implementer's state (`st_impl["findings"]`), adds 1 to `st_impl["review_rounds"]`, logs `review requests changes (round N)` and escalates above `[general] max_review_rounds` (default 2). None of this reaches the review prompt.
- **Commit subjects.** `gitops.commit_subject` uses the ticket title for the first commit on a branch. Later commits get the given reason, else `Address review findings for <id>` while `st["findings"]` is set, else `Continue work on <id>`. `reviewer.md`'s first line tells the reviewer to read `git log $BASE..HEAD`, so a later review sees that subject.
- **Gate result.** `$GATE_RESULT` (ADR-0013 Decision 5) describes the gate on the reviewed commit (passed, passed on rerun, or no gate). It says nothing about earlier reviews.
- **Prompt contract.** The first lines of `reviewer.md` and `security-review.md` are recorded in `tests/integration/test_prompts.py` (`FIRST_LINES`). The fake agent recognises the roles by `**code reviewer**` and `**security reviewer**`. Five current specs (acceptance-gate, agent-prompt-rules, gate-debt, test-writing, bundled-content) require these first lines to stay unchanged.

## Goals / Non-Goals

**Goals:**
- Every review run is a complete, independent review that names all its findings at once.
- Nothing orch adds to the review input says which round it is or what an earlier review decided.
- A unit test pins both.

**Non-Goals:**
- Changing `max_review_rounds` or how rounds are counted and escalated.
- Filtering agent-written text for mentions of earlier reviews. This covers the implementer's summary in a commit body, answered questions and project memory.
- New `orch metrics` output.

## Decisions

### 1. Completeness is a prompt rule, worded the same in both review prompts

`reviewer.md` and `security-review.md` get one paragraph, placed before the gate-result paragraph. It says:

- review the whole diff against the whole ticket every time;
- report every finding at once, blocking and non-blocking, ordered by severity (blocking first in `reviewer.md`; Critical to Info in `security-review.md`);
- do not stop at the first problem;
- a review is never only a check of earlier fixes.

The two existing output contracts stay as they are: `findings` for blocking problems and `notes` for nits in `reviewer.md`, and the severity rating in `security-review.md`. "Non-blocking" findings therefore go into `notes` in `reviewer.md`, and into `findings` rated Low/Info in `security-review.md`. This repo's role notes repeat the rule in one bullet each.

*Rejected:* a structured `severity` field in the result file. That is a new result field and contract change, and the drip is about what the reviewer looks for, not how findings are encoded.

### 2. The review prompt is round-independent by construction, pinned by a test

The review prompt is built by one helper in `kinds.py`, which `process_review` calls. It takes the implementer's state only for `gate_result(st_impl)`. The ticket context keeps getting `{}`, so findings, history, `review_rounds`, `sendbacks` and `attempts` cannot reach the prompt. A unit test builds the prompt twice for the same ticket and commit: once from a fresh state and once from a state with findings, history and `review_rounds = 2`. It asserts that the two prompts are equal and that the second contains neither the findings, nor the history, nor a round number.

*Rejected:* scanning the rendered prompt for words like "round". That is brittle, and ticket text may say "round" for good reasons. Equality with the first-round prompt is the property the ticket asks for.

### 3. orch writes no review verdict into commit subjects

`commit_subject` drops the `Address review findings for <id>` branch. A later commit gets the given reason or `Continue work on <id>`. orch does not parse the subject anywhere, so nothing else changes. The commit body, which holds the implementer's summary, stays as it is.

*Rejected:*
- (a) Removing `git log $BASE..HEAD` from `reviewer.md`'s first line. That line is the role marker and a recorded contract in five specs. The log also helps the reviewer understand the change.
- (b) Hiding the history from the reviewer, for example by squashing before review. That changes branch handling and gate reuse (ADR-0013, ADR-0018) for a display concern.

### 4. Commit history is not a review checklist

Both prompts say that commit messages, other tickets and their notes describe how the branch got here, not what to check. The review judges the current diff against the ticket. This covers the agent-written text orch cannot filter, such as an implementer summary saying "fixed the review findings". The rule is worded the same in every round, so it carries no round information.

*Rejected:* filtering implementer summaries out of commit bodies. The summary is the commit's description for humans, and agent text is untrusted data that no filter reliably cleans.

### 5. Measurement after release, not a requirement

The expected drop in review rounds is not measured, so no requirement depends on it (proposer rule on claimed savings). After the release, the share of tickets whose round-2+ findings were already in round 1's diff, and the review rounds per ticket by reviewer tool, are compared before and after. The sources are the run journal (agent lines with role and tool), the `Reviewed with <tool>` notes on review tickets and `orch metrics`. This is a Workflow follow-up, not code.

## Invariants touched

- No push, branch moves only through `merge_into`, and hooks never stopping the loop are not touched.
- Agent output stays untrusted data. The change adds no path from agent text into code or arguments.
- First lines of `reviewer.md` and `security-review.md` stay unchanged. The fake agent is unchanged.
- `orch.toml`, state and result-file fields are unchanged. Not BREAKING.

## Risks / Trade-offs

- **Longer reviews.** A complete review may take longer than a one-finding review. That is accepted: one longer review is cheaper than a fix, an attempt gate and another review.
- **Agent text can still mention earlier reviews.** An implementer summary, an answered question or a memory may say "fixed finding X". Decision 4 tells the reviewer not to treat history as a checklist. Removing such text is out of scope.
- **Humans lose the `Address review findings` hint in `git log`.** The review ticket (closed with "Changes requested") and orch's log line `review requests changes (round N)` still record it.
- **The drip may have other causes** (model behaviour). The post-release measurement shows whether the prompt rule is enough. If it is not, a follow-up candidate is filed instead of raising the limit.
