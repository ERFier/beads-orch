# ADR-0036: Complete, round-independent reviews

Status: Accepted · Date: 2026-10-24 · Builds on ADR-0013 (gate stages, `$GATE_RESULT`, Decision 5 wordings), ADR-0018 (orch concludes merges, branch handling), ADR-0032 (agent prompt rules: review prompts put environment limits into `notes`)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0178](0178-review-sees-earlier-findings.md) (D2).

## Context

**Reviews drip findings one round at a time.** On 2026-10-23, codex as the tool of the `review` role reported one new finding per round on `beads-orch-tygv.13`:

- round 1: the measured-note case lacked the exceeded-note assert;
- round 2: REQ-178(d) lacked the returned-ids assert;
- round 3: the candidate-ids failure case lacked the td-1 append assert.

All three gaps were already in the first diff. With `max_review_rounds = 2`, the ticket went to needs-human after three cheap, justified findings. `beads-orch-5x0p.17` showed the same drip over three codex rounds. Each extra round costs an implementer fix, an attempt gate and another review run. The change takes one candidate: `beads-orch-l2zq` (every review names all findings at once and is not told its round; `openspec/changes/review-quality/proposal.md`).

**The review prompts do not ask for a complete review.** `reviewer.md` lists what to check "in this order", and `security-review.md` lists four checks. Neither prompt says to report every finding at once or to go on after the first problem. Neither says that a later review is a full review and not a check of the last fixes.

**What the reviewer sees today** (develop at edaf7ee):

- **Review prompt.** `kinds.process_review` (`kinds.py:569`) renders the review role's prompt with `render(rc, db, refs, TICKET, REVIEW, BRANCH, BASE, GATE_RESULT=gate_result(st_impl), RESULT_PATH)` and appends `ticket_context(db, impl, {})` (`:610`). That context has the ticket's title and description, its answered questions, the project decisions and the project memory. Because the state argument is `{}`, it never has `## Findings you must address` or `## Earlier failed attempts`. The implementer's prompt gets those sections from its real state.
- **Round counting.** On `changes_requested`, orch stores the findings in `st_impl["findings"]` and adds 1 to `st_impl["review_rounds"]` (`:672`). It logs `review requests changes (round N)` and escalates above `[general] max_review_rounds` (default 2). None of this reaches the review prompt.
- **Gate result.** `$GATE_RESULT` (ADR-0013 Decision 5) describes the gate on the reviewed commit: passed, passed on rerun, or no gate. It says nothing about earlier reviews.
- **The one leak: `git log $BASE..HEAD`.** `reviewer.md`'s first line tells the reviewer to read `git log $BASE..HEAD`. `gitops.commit_subject` (`gitops.py:209`) uses the ticket title for the first commit on a branch. A later commit gets the given reason, else `Address review findings for <id>` while `st["findings"]` is set, else `Continue work on <id>`. Example: `78ab685 Address review findings for beads-orch-eux`. A later reviewer can therefore read that an earlier review requested changes and that this is a later round.
- **Prompt contract.** The first lines of `reviewer.md` and `security-review.md` are recorded in `tests/integration/test_prompts.py` (`FIRST_LINES`). The fake agent recognises the roles by `**code reviewer**` and `**security reviewer**`. Five living specs require these first lines to stay unchanged: acceptance-gate, agent-prompt-rules, gate-debt, test-writing and bundled-content.

This ADR records Decisions 1–5 of `openspec/changes/review-quality/design.md`, their rejected alternatives, the invariants and the risks. The delta specs are `specs/agent-prompt-rules` (REQ-208, REQ-209) and `specs/review-independence` (REQ-210, REQ-211).

**Contract changes:** the text of the two bundled review prompts (first lines unchanged), and the subject of later commits on a ticket branch. The commit subject is display text that orch never parses.

- No new `orch.toml` key.
- No new state field, result-file field, hook event, kind, prompt placeholder, label or CLI command.
- `max_review_rounds` is unchanged.
- `tests/fakes/agent` is unchanged.
- Not BREAKING for `orch.toml` or result files.
- One `changed` changelog fragment ships.

## Decision

### 1. Completeness is a prompt rule, worded the same in both review prompts (design Decision 1; REQ-208)

`src/beads_orch/prompts/reviewer.md` and `security-review.md` each get one paragraph, placed before the gate-result paragraph. It says:

- review the whole diff against the whole ticket every time;
- report every finding at once, blocking and non-blocking, ordered by severity (blocking first in `reviewer.md`; Critical to Info in `security-review.md`);
- do not stop at the first problem;
- a review is never only a check of earlier fixes.

The two existing output contracts stay as they are:

- `reviewer.md`: `findings` holds the blocking problems and `notes` holds the nits, so non-blocking findings go into `notes`. Environment limits also stay in `notes` (ADR-0032).
- `security-review.md`: findings keep their severity rating, so non-blocking findings go into `findings` rated Low or Info.

The first lines of both prompts are unchanged. This repo's role notes, `docs/agents/reviewer.md` and `docs/agents/security-reviewer.md`, repeat the rule in one bullet each.

*Rejected:* a structured `severity` field in the result file. It would be a new result field and a contract change. The drip is about what the reviewer looks for, not how findings are encoded.

### 2. The review prompt is round-independent by construction, pinned by a test (design Decision 2; REQ-210)

One helper in `kinds.py` builds the review prompt, and `process_review` calls it. It takes the implementer's state only for `gate_result(st_impl)`. The ticket context keeps getting `{}`. So findings, history, `review_rounds`, `sendbacks` and `attempts` cannot reach the prompt. For the same ticket, commit and gate result, the prompt is the same in every round.

A unit test builds the prompt twice for the same ticket and commit:

- once from a fresh state;
- once from a state with findings `- a.py:3: missing assert → add it`, the history entry `Sent back: base conflict` and `review_rounds = 2`.

It asserts that the two prompts are equal. It also asserts that the second contains neither the findings, nor the history entry, nor `## Findings you must address`, nor `## Earlier failed attempts`. A second test shows that a gate that passed on its rerun is still named in the prompt, as before.

*Rejected:* scanning the rendered prompt for words like "round". That is brittle, and ticket text may say "round" for good reasons. Equality with the first-round prompt is the property the ticket asks for.

### 3. orch writes no review verdict into commit subjects (design Decision 3; REQ-211)

`gitops.commit_subject` drops the `Address review findings for <id>` branch:

- the first commit on a ticket branch gets the ticket title;
- every later commit gets the given reason, else `Continue work on <id>`, whether or not a review requested changes.

orch does not parse the subject anywhere, so nothing else changes. The commit body, which holds the implementer's summary, stays as it is. The existing integration test of `commit_subject` is extended by the three scenarios of REQ-211.

*Rejected:*

- (a) Removing `git log $BASE..HEAD` from `reviewer.md`'s first line. That line is the role marker and a recorded contract in five specs. The log also helps the reviewer understand the change.
- (b) Hiding the history from the reviewer, for example by squashing before review. That changes branch handling and gate reuse (ADR-0013, ADR-0018) for a display concern.

### 4. Commit history is not a review checklist (design Decision 4; REQ-209)

Both prompts say that commit messages, other tickets and their notes describe how the branch got here, not what to check. The review judges the current diff against the ticket. This covers the agent-written text orch cannot filter, such as an implementer summary saying "fixed the review findings". The rule names no round and no earlier review result. It is worded the same in every round, so it carries no round information.

*Rejected:* filtering implementer summaries out of commit bodies. The summary is the commit's description for humans. Agent text is untrusted data that no filter reliably cleans.

### 5. Measurement after release, not a requirement (design Decision 5)

The expected drop in review rounds per ticket is a hypothesis checked after the release, not a requirement. It was not measured, so no requirement and no test depends on it. No saving in time, process starts or test count is claimed.

After the release, two numbers are compared before and after:

- the share of tickets whose round-2+ findings were already in round 1's diff;
- the review rounds per ticket by reviewer tool.

The sources are:

- the run journal (agent lines with role and tool);
- the `Reviewed with <tool>` notes on review tickets;
- `orch metrics`.

This is a Workflow follow-up in `openspec/changes/review-quality/tasks.md`, not code. If the prompt rule is not enough, a follow-up candidate is filed instead of raising `max_review_rounds`.

*Rejected:* new `orch metrics` output for review rounds per tool in this change. That is out of scope. The existing sources are enough for a one-off comparison.

### Non-goals

- Changing `max_review_rounds`, or how rounds are counted and escalated. The drip should stop instead of the limit growing.
- Filtering agent-written text for mentions of earlier reviews: implementer summaries in commit bodies, answered questions and project memory.
- New `orch metrics` output.

## Invariants touched

- No push, branch moves only through `merge_into`, and hooks never stopping the loop: not touched.
- Agent output stays untrusted data. The change adds no path from agent text into code or arguments.
- The first lines of `reviewer.md` and `security-review.md` stay unchanged, so the fake agent's role detection stays unchanged. `tests/fakes/agent` is unchanged.
- `orch.toml`, state and result-file fields are unchanged. No event, kind, placeholder, label or command is added. Not BREAKING.

## Consequences and risks

- **Longer reviews.** A complete review may take longer than a one-finding review. That is accepted: one longer review is cheaper than a fix, an attempt gate and another review.
- **Agent text can still mention earlier reviews.** An implementer summary, an answered question or a memory may say "fixed finding X". Decision 4 tells the reviewer not to treat history as a checklist. Removing such text is out of scope.
- **Humans lose the `Address review findings` hint in `git log`.** The review ticket (closed with "Changes requested") and orch's log line `review requests changes (round N)` still record it.
- **The drip may have other causes**, such as model behaviour. The post-release measurement (Decision 5) shows whether the prompt rule is enough.
- **Security.** No security requirement is added and the threat model is unchanged. The review prompt loses no input the reviewer needs: the diff, the log, the ticket context and the gate result stay.

## Implementation guidance

Work packages map to `openspec/changes/review-quality/tasks.md`.

- **Prompts** (REQ-208, REQ-209): add the completeness paragraph (Decision 1) and the history rule (Decision 4) to `src/beads_orch/prompts/reviewer.md` and `security-review.md`, before the gate-result paragraph. Leave the first lines unchanged. Test: unit tests that render both prompts and check the rules and the recorded first line (`tests/integration/test_prompts.py`, `FIRST_LINES`).
- **Review prompt helper** (REQ-210): move the prompt construction of `process_review` into one helper in `kinds.py`. A suggested signature is `review_prompt(db, rc, refs, impl, st_impl, *, rid, branch, base, path) -> str`. It returns `render(...) + "\n\n" + ticket_context(db, impl, {})` with `GATE_RESULT=gate_result(st_impl)`, unchanged in content. `process_review` calls it. Test: the two unit tests of Decision 2.
- **Commit subject** (REQ-211): delete the `if st.get("findings")` branch of `gitops.commit_subject` and keep its signature. Test: extend the existing integration test of `commit_subject` with the three scenarios.
- **Docs**: one bullet each in `docs/agents/reviewer.md` and `docs/agents/security-reviewer.md`.
- **Changelog**: one `changed` fragment.
- None of these tickets is `security-sensitive`. They run no new subprocess, change no git operation and parse no new agent output.

## Migration

None. Workspaces keep their `orch.toml` and result files. A workspace that uses its own review prompt instead of the bundled one gets the round-independent prompt construction and the new commit subjects, but the prompt rules of Decisions 1 and 4 only if it adds them to its own text.
