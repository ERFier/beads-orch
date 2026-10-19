# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0024-approval-policy-and-risk-score.md` with design Decisions 1–5, the weights table and the rejected alternatives (a new `approval` key, a summary ticket). Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0023 and states that the decision uses no agent output.

## 2. Config

- [ ] 2.1 Accept `require_approval = "policy"` and the `[repos.<db>.approval]` table with its defaults and validation (Decision 1); update the `orch init` templates and `docs/extending.md`.
  - Verify with tests in `tests/unit`: bools unchanged; `"policy"` without a table uses the defaults; `"sometimes"`, a negative `threshold`, a non-list `labels` and `max_diff_lines = 0` are rejected with a message naming the key; in `tests/e2e`, `orch run` with an invalid value exits 2 before any `bd` write.

## 3. Decision

- [ ] 3.1 Add `approval.py` with `inputs`, the rules and the score (Decision 2) as pure code over prepared inputs.
  - Verify with tests in `tests/unit` for each rule and each weight, the caps, determinism (same inputs give the same result), and the scenarios "Security-sensitive ticket", "Small docs change" and "Rework raises the score".
- [ ] 3.2 Gather the inputs from git (`--numstat` of `base...branch`, argument lists only), labels and state for a ticket and for a change's epic.
  - Verify with tests in `tests/integration` on temporary repos: touched paths and line counts for a ticket branch and for an integration branch with several tickets.
- [ ] 3.3 Call the decision from `merge_or_hold` and `_merge_pending_ready` (Decision 3); store and log it once.
  - Verify with e2e tests on the fixture workspace: with `"policy"`, a low-score ticket merges and the log names its score; a `security-sensitive` ticket waits; a change whose epic decides "human" waits for `orch approve <epic>`; `true` and `false` behave as before.

## 4. Summary

- [ ] 4.1 Add the `summary` kind, the bundled prompt `summary.md` (with a first line the fake agent recognises), the result field `summary`, storage in state and as a Beads comment, the 4000-character cut, and the "no summary" path (Decision 4).
  - Verify with e2e tests with the fake agent: a waiting merge runs the summary once and `orch pending` shows it; a failed summary run leaves the merge waiting with "no summary available"; without a `summary` role no run happens.

## 5. Visibility and docs

- [ ] 5.1 Show score, threshold, matched rules and top contributors in `orch status` and the ready-to-merge notification, and the summary's first lines in the notification (Decision 5).
  - Verify: an integration test on prepared state for the scenario "Waiting ticket".
- [ ] 5.2 Document the approval modes, rules, weights and summary in `docs/architecture.md`, `docs/extending.md` and the README; add `changelog.d/+approval-policy.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 6. Integration

- [ ] 6.1 Run the merge gate command and `openspec validate approval-policy --strict`.
  - Verify: both pass on the integration branch.

## Workflow follow-up

- After archive, close `beads-orch-xfl`. This repo keeps `require_approval = false` until the user switches it (decision of 2026-10-17); do not change it in the release step.
- `beads-orch-4tn5` (review-requests) builds on this change's decision and summary.
