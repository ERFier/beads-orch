# Design

## Context

- Two places decide whether a merge into the base branch waits: `gitops.merge_or_hold` (after an approved review) and `loop._merge_pending_ready` (ready-to-merge tickets in repos without approval, and integration members). Both read `require_approval` as a bool. Members of an integration change merge into the integration branch without approval (ADR-0019); only the epic's change merge reaches the base branch.
- orch already has the signals: labels from `bd`, `gate_ok`/flaky records and `review_rounds`, `sendbacks` in state, and git for diff statistics (`git diff --numstat base...branch`).
- Agent roles are configured per kind; the bundled prompts are recognised by the fake agent through their first line.

## Goals / Non-Goals

**Goals:**
- One decision function used by both merge paths, pure over its inputs, so it is unit-testable.
- A score a human can read: few factors, fixed weights, every contribution named.

**Non-Goals:**
- Pushing or pull/merge requests (`beads-orch-4tn5`).
- Learning weights from history, or per-repo weight tables (a later change if the fixed weights misjudge).
- Changing ticket merges into an integration branch (they stay automatic).

## Decisions

### 1. `require_approval` takes a third value

`true | false | "policy"`. Keeping one key avoids two settings that can contradict each other; bools keep their meaning, so existing configs are untouched. `"policy"` reads `[repos.<db>.approval]` with defaults (`threshold = 40`, `labels = ["security-sensitive"]`, `paths = []`, `max_diff_lines = 400`).

*Alternative:* a new key `approval = "always" | "never" | "policy"` with `require_approval` deprecated. Rejected: a migration for every workspace for no gain.

### 2. Inputs, rules and score in `approval.py`

`inputs(db, unit, s) -> Inputs` gathers labels (all tickets of the unit), `numstat` of `base...branch`, touched paths, and from state the review rounds, send-backs and flaky gates of the unit's tickets. `decide(inputs, cfg) -> Decision(human: bool, score: int, rules: list[str], contributions: list[(factor, points)])`.

Weights (documented in the ADR and `docs/extending.md`):

| factor | points |
|---|---|
| configured label on any ticket | 40 |
| configured path touched | 30 (once) |
| ADR, security, schema dir or `orch.toml` touched | 25 (once) |
| dependency manifest touched (`pyproject.toml`, `package.json`, `go.mod`, …) | 20 |
| diff size | 1 per 25 changed lines, at most 30 |
| review rounds beyond the first | 5 each, at most 15 |
| send-backs | 10 each, at most 20 |
| flaky gate in the unit | 10 |
| code files changed without a test file changed | 10 |

Rules are checked separately and listed by name; a rule match needs a human whatever the score. Default threshold 40 means a configured label alone already needs a human through its rule, and a medium diff with rework reaches the threshold.

### 3. Both merge paths call `decide`

`merge_or_hold` and `_merge_pending_ready` call `needs_human_approval(db, unit, s)`, which returns `true` for mode `true`, `false` for `false`, and `decide(...).human` for `"policy"`. The decision and score are stored in the ticket's state entry (`approval`) and logged once per decision.

### 4. Summary as an agent kind

A new kind `summary` with a bundled prompt `summary.md`, configured like the review roles (`[roles.summary]`, read-only tool). orch creates no ticket for it: when a unit first needs a human, orch runs the role in the unit's worktree (or the integration branch's), with the diff stat, the tickets' titles and the decision as context. The result file field `summary` (string) is stored in state and as a Beads comment on the unit; `orch pending` reads it from state. Text beyond 4000 characters is cut with a note. If no `summary` role is configured, orch skips the summary and says so in `orch pending`.

*Alternative:* a summary ticket like a review. Rejected: it would go through dispatch order and WIP limits and delay the approval for no benefit.

### 5. Visibility

`orch status` adds the score line to each ready-to-merge entry; the notification includes `score n/threshold`, the matched rules and the first three lines of the summary.

## Risks / Trade-offs

- [Fixed weights misjudge some changes] → every decision shows its contributions, so a misjudgement is visible; the threshold is configurable; weights can become configurable later.
- [Summary costs one agent run per waiting merge] → only for merges that need a human; one run per unit, not per approval attempt.
- [The summary could mislead the human] → it is labelled as agent-written, never used for the decision, and the rules and score are shown next to it.

## Migration Plan

- Nothing changes for `true`/`false`. A workspace opts in with `require_approval = "policy"`.
- This repo stays at `false` until the user decides.
- Rollback: set `true` or `false` again; state entries `approval` are ignored by older versions.
