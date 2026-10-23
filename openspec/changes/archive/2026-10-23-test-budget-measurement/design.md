# Design

## Context

See proposal.md, "Why", for the measurements. The current state (develop at 9e4cd22):

- `journal.budget_gates(lines, repo, change_tickets)` returns (G, R) from passed full merge gate lines (`_budget_gate`). `journal.test_budget(lines, repo, change_tickets, e2e_group)` returns `gate_s`, `added_s`, `added_tests`, `added_e2e` and the four ticket/start strings (ADR-0029 Decision 5).
- `gitops._test_budget(db, tid, k, rec)` runs once per change after the change merge, before the epic is closed. It stores `rec["test_budget"]`, decides "over" on `added_s > test_budget_s` or `added_e2e > test_budget_e2e`, notes the epic, and then notes the first open `test-debt` ticket or creates a candidate whose text is `gitops.test_debt_text` (ADR-0029 Decisions 6–7). Steps 1–4, the epic note and the candidate step each have their own guard.
- `test_debt_text` asks the implementer to run the full merge gate on the base and on the change, and embeds the repo's `gate_setup` and `test_command`. `docs/agents/tester.md` repeats this for `gate-debt` and `test-debt` tickets.
- `pipeline.change_candidates(s, db, entry)` gives the ids `close-candidates` closes: the `proposed` record's candidates, or the `Candidates:` line of the proposal at the record's base commit (`_hand_written`). `pipeline` imports `gitops`, so `gitops` cannot import `pipeline` at module level.
- A `tests` summary has `count` and `groups` (`[group, seconds, count]`, the first two path segments, at most 30 entries, ADR-0028 Decision 4).

## Goals / Non-Goals

Goals: a time signal that does not move with machine load, wall time and its noise kept as information, the note never landing on a candidate the merging change closes, and orch's own before/after measurement for test-debt changes.

Non-goals: making the gate faster (`beads-orch-5wwl`); a new `orch.toml` key; per-test timings of the added tests; changing how `added_e2e` is counted.

## Decisions

### 1. The time budget compares an estimate from test counts

`est_s` = round(Σ_g (n_G,g − n_R,g) × (s_g / n_g) × (D_G / S_G), 1), where the sum runs over the groups of G and R (from `journal._entries(tests, "groups", 3)`), `s_g / n_g` is G's seconds per test of group g (R's when g is only in R, groups with count 0 skipped), D_G is G's `duration_s` and S_G is the sum of G's group seconds. `est_s` is None when either line has no summary or S_G is not > 0.

The factor D_G / S_G turns summed test seconds into wall seconds of the same run. A uniform load slowdown scales both sides of that ratio, so it moves `est_s` only in proportion to the (small) count change, not by hundreds of seconds. The exceed rule becomes `est_s is not None and est_s > test_budget_s`; the e2e rule is unchanged.

Measured on this repo's journal (proposal, "Why"): the largest estimate of the last 29 gates is +6.6 s, against wall differences from −206.5 s to +269.9 s.

Rejected:
- **Keep `added_s` with a higher budget.** A budget above the noise (about 150–340 s here) cannot see any realistic change.
- **The median of the last N gates as R plus a noise threshold** (candidate idea 2). Measured: it still files 2 of 29 gates, both without e2e changes.
- **Summed test seconds divided by the worker count** (candidate idea 1). The sums follow the load as much as wall time does (standard deviation 1140 s over 22 pairs), and orch does not know the worker count. G's own ratio replaces it.
- **Only counts, no seconds.** A count alone treats an e2e test like a unit test (about 4 s against 0.04 s per test here).

### 2. Wall time and its noise are information

`added_s` stays as it is. `noise_s` = round(2 × 1.4826 × MAD, 1) over the `duration_s` of the last 10 counting gates (the rule of `_budget_gate`) of other tickets that started before F (the change's first counting gate). It is None with fewer than 3 such gates. 1.4826 × MAD estimates one standard deviation and ignores a single outlier such as the 905 s `wcjw` gate. Both keys are added to the result dict, so `rec["test_budget"]` gains `est_s` and `noise_s`. The epic note becomes:

```text
Test budget exceeded: <est_s> s estimated gate time (budget <test_budget_s>), <added_e2e> e2e tests (budget <test_budget_e2e>); wall <added_s> s, noise <noise_s> s
```

The log line after a measured change gains the same `est_s` and `noise_s`.

Rejected: **file a candidate when `added_s > noise_s`**. That rule still files 2 of 29 gates (Decision 1). It also needs a second threshold that a repo cannot set.

### 3. The candidate choice skips the change's own candidates

`_test_budget` gets the change's candidate ids: the same ids `pipeline.change_candidates` returns for the change's pipeline entry, or the `Candidates:` line of the proposal at `rec["commit"]` for a hand-written change. The open ticket to annotate is the first open `test-debt` ticket whose id is not in that set. Without one, orch creates a new candidate as before. The ADR places the shared lookup so `gitops` does not import `pipeline` at module level: either move `_hand_written`/`parse_candidates_line` below `gitops`, or pass the ids in from the caller. Reading the ids is guarded like the rest of steps 1–4. When the lookup fails, orch logs it and uses the empty set, which is the current behaviour.

Rejected: **append to the closed ticket anyway, and let the ranking find it.** A closed candidate never reaches the ranking (ADR-0025).

### 4. orch writes the before/after of a test-debt change

When the change's candidate ids (Decision 3) include an open ticket labelled `test-debt`, `_test_budget` appends one note to the epic after storing the result, whether or not the change is over budget:

````text
Test debt measured: gate <R duration_s> s (<ref_ticket>) -> <G duration_s> s (<gate_ticket>), wall <added_s> s, noise <noise_s> s; tests <R count> -> <G count>; estimated <est_s> s

```json
{"after": <G tests.groups[:30]>, "before": <R tests.groups[:30]>, "result": <res>}
```
````

The JSON is written with `json.dumps(..., ensure_ascii=True, indent=1, sort_keys=True)`, like the existing data block. The note has its own guard. When the change is also over budget, the `Test budget exceeded` note follows it as today.

The epic is the place that survives the change: `close-candidates` closes the test-debt candidate, while the epic's notes stay readable after the change is merged. The note is written once, because `"test_budget" in rec` stops a second handling.

Rejected:
- **An agent task that runs two full gates** (the current test-debt text). Measured in `short-commands-test-debt`: 43 min, then the 3600 s agent timeout, in an environment without pytest-xdist (`beads-orch-5fqb`).
- **Write the numbers into the change's `design.md`.** That would need a commit on the base branch after the merge, which the dispatcher makes only through `merge_into`.
- **A planner time budget for measuring tasks** (candidate idea 2 of `beads-orch-5fqb`). It keeps a measurement that a single gate already contradicts.

### 5. Texts: the candidate and the planner rule

The third bullet of `test_debt_text` becomes exactly:

```text
- Do not run the full merge gate to measure the change: orch measures it at its change merge and notes the result on the change's epic (`Test debt measured`); `orch metrics --tests` shows it afterwards.
```

The fourth bullet ("Report both wall times …") and the embedded gate command are removed, so the candidate text no longer reads `gate_setup` or `test_command`. The data block is unchanged except for the two new result keys.

`planner.md`: after "… becomes a measuring step with that fallback, not a fixed constraint." one sentence is added: "Full merge gate time is measured by orch at the change merge (ADR-0029); a measuring step for it names that measurement as its check and never asks an agent to run the full gate." The first line and the spec-input headings stay unchanged, so `tests/fakes/agent` needs no change.

`docs/agents/tester.md`: the `gate-debt` and `test-debt` bullet is split. `gate-debt` keeps its text. `test-debt` says that orch measures the change at its merge and that the tester runs only the ticket's `TEST:` line and `--req-report` before and after.

### 6. The open test debt `beads-orch-h9i3`

Re-measured with Decision 1 from the journal: `agent-prompt-rules` (`beads-orch-5uxr`, R `beads-orch-u4yv`) `est_s` +0.1 s, `added_e2e` 0. `docs-only-gate` (`beads-orch-9fth`, R `beads-orch-nt0j`) `est_s` +0.1 s, `added_e2e` 0. Both are within `test_budget_s = 30` and `test_budget_e2e = 5`. This change pays `beads-orch-h9i3` by this measurement and changes no test for it. The integration task recomputes both values with the merged `journal.test_budget` on the journal lines named here and records them in the ADR.

## Measurements

Source: `.orchestra/runs.jsonl` of this workspace, read on 2026-10-23. It has 216 passed full merge gates of `beads-orch`, of which the last 30 (from `beads-orch-k70r`, 2026-10-20 21:18, to `beads-orch-wp60`, 2026-10-23 16:26) have a `tests` summary.

| Signal over consecutive gates | Range or spread | Would file at 30 s |
|---|---|---|
| `added_s` (ADR-0029), pairs with ≤ 5 changed tests | −204.7 … +269.9 s, median \|Δ\| 101.7 s | 6 of 22 |
| `added_s`, all pairs | — | 10 of 29 |
| G − median of last 5, threshold max(30, 2 × 1.4826 × MAD of last 10) | threshold 62.7 … 341.3 s | 2 of 29 |
| summed group seconds, pairs with ≤ 5 changed tests | standard deviation 1140 s (≈ 95 s on 12 workers) | — |
| `est_s` (Decision 1) | max +6.6 s (`wcsz`, +154 tests) | 0 of 29 |

The parallel pass used 55–70 % of 12 workers (sum of group seconds over wall × 12) in every one of the 30 gates.

## Invariants

- **Branches move only through `merge_into`:** unchanged; the check runs after the merge and moves nothing.
- **No push, no tag:** untouched.
- **Hooks never stop the loop:** no new event. The new note and the candidate lookup are guarded like the rest of the budget check, so they never change the merge result, the epic's close, `rec["done"]` or the `merged` event.
- **Untrusted data:** group and test names reach Beads only inside escaped JSON. Candidate ids come from orch's pipeline records or the `Candidates:` parser, which keeps only valid ids. No new line can start with `TEST:`.

## Risks / Trade-offs

- [A change that slows existing tests without adding any is not caught] → `added_s` and `noise_s` stay visible in the note and in `orch metrics --tests`; `gate-debt` (ADR-0028) still acts on the median full gate.
- [The estimate uses group means, so one very slow new e2e test counts as an average one] → the slowest tests stay in the candidate data; the reviewer rule against over-tiered tests (ADR-0029 Decision 4) is unchanged.
- [Without JUnit reports neither budget fires any more] → `docs/extending.md` says that both budgets need JUnit reports in `$ORCH_GATE_REPORT`; the doctor check is unchanged.
- [With `test_budget_s = 30` this repo's budget would have filed nothing in the measured window] → the human decides on the value after the release (Workflow follow-up); the e2e budget still fires on added e2e tests.

## Migration Plan

Nothing to migrate. Records measured before the release keep their `test_budget` without `est_s` and `noise_s`. The `budget` table computes every row from the journal, so old changes get the new columns too. `metrics-budget.csv` gains two columns, which a `changed` fragment names. Rollback: older versions ignore the two extra keys in `test_budget`.
