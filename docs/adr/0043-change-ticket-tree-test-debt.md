# ADR-0043: Paying the test debt of the change change-ticket-tree

Status: Accepted · Date: 2026-10-26 · Candidate `beads-orch-1d4i` · Builds on ADR-0020 (test tiers, no wall-clock assertions), ADR-0028 (gate scope; Decision 7: removing, merging or moving a test is judged by coverage), ADR-0029 (test budget, tier rules) and ADR-0041 (one ticket tree per change and per ticket: `specs.outside_tree`, `kinds._spec_gap`, REQ-245, REQ-248, REQ-250)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Withdrawn: one-off test edits paying one change's test debt; no lasting decision.

## Context

The change `change-ticket-tree` (epic `beads-orch-jnlm`, ADR-0041) went over the e2e budget of beads-orch at its change merge. orch's budget check (ADR-0029) reported +6 e2e tests against `test_budget_e2e = 5`, and +6.7 s estimated gate time against `test_budget_s = 30` (wall -589.0 s, noise 121.0 s). The time is within its budget; the e2e count is not. orch filed the candidate `beads-orch-1d4i`. This ADR records the design of the change `change-ticket-tree-test-debt` (`openspec/changes/change-ticket-tree-test-debt/`), which takes that candidate.

- **Measured on 2026-10-26** (`pytest --collect-only -q tests/e2e` on `git archive` copies of the merge `41414d6` and its first parent): `tests/e2e` grew from 840 to 845 tests. All five new ones are in `tests/e2e/test_req_plan_coverage.py`:
  - `test_req245_planner_creates_its_own_epic` (1.15 s),
  - `test_req245_outside_tickets_closed_next_attempt` (1.71 s),
  - `test_req245_c_finding_lists_twenty_ids_and_a_count` (1.04 s),
  - `test_req245_max_attempts_with_outside_tickets_is_needs_human` (1.21 s),
  - `test_req245_e_req250_a_record_without_change_ticket` (0.77 s).

  The times are call times of one local run (`--durations=0`), 5.9 s in total. The sixth e2e test of orch's count is not in this change's diff: it was added between orch's reference gate and the change's base, and stays out of scope.
- **Repeated cases and cases at too high a tier.**
  - `test_req245_outside_tickets_closed_next_attempt` first runs the same planner and the same first attempt as `test_req245_planner_creates_its_own_epic`, through the same `_outside_body` hook and `_sent_back`. The first test is a prefix of the second.
  - `test_req245_c_…` checks the text of the finding: at most 20 sorted ids, `… and 5 more`, no rejected id. That text is built by `kinds._spec_gap` from `Gap.outside`, and `specs.outside_tree` only sees accepted ids. Both are plain functions; no loop pass is needed to show them.
  - `test_req245_max_attempts_…` checks that the second gap with outside tickets ends in `needs-human` with the reason `plan keeps tickets outside the change ticket <C>`. That branch is also inside `kinds._spec_gap`.
  - `tests/integration/test_ticket_tree.py::test_req248_review_of_labelled_work_ticket` runs `orch run --once` on a ticket labelled `role:impl-simple,branch:docs,security-sensitive,change:tree` and asserts the review's `create` argv. `test_req248_planted_hold_labels_are_not_passed` runs the same labels and asserts the same argv, plus planted hold labels.

Facts this ADR fits:

- The tree check is two plain functions: `specs.outside_tree(acc, C)` returns the sorted accepted ids outside `C`, and `kinds._spec_gap(db, i, role, rc, s, res, gap, created)` writes the finding, counts the attempt, logs, and calls `needs_human` at `max_attempts`. `kinds._spec_gap` reads `C.general["max_attempts"]` and calls `set_status`, `needs_human` and `log`, all module names a unit test can monkeypatch.
- Tier rules (ADR-0020, ADR-0029): unit by default; integration only for a real process, git or a fake; e2e only for loop behaviour no lower tier can show; one test per behaviour. ADR-0028 Decision 7: removing, merging or moving a test is judged by coverage. The `test-harness` requirement "A case shown in process is not repeated through processes" applies.
- `docs/security/threat-model.md` names the test files per REQ id (REQ-245 row and PI32–PI35). Moving a test changes that column.

## Decision

The change touches **only tests and docs**. It changes no code under `src/beads_orch`, no prompt and nothing in `tests/fakes/`; it adds no `orch.toml` key, state field, CLI command, result field, hook event, kind, module or dependency, needs no changelog fragment (nothing changes for users) and is **not BREAKING**. It brings the e2e tests that `change-ticket-tree` added from five to two, keeps every REQ id and every `ticket-tree` scenario covered by at least one test, and removes the integration test that repeats another one.

### 1. The two scenarios of one flow are one test (design Decision 1)

`test_req245_outside_tickets_closed_next_attempt` already runs `_plan` with `_outside_body` and `_sent_back`. These are the steps of `test_req245_planner_creates_its_own_epic`. After `_sent_back`, it gets that test's assertions: the finding contains `These tickets are not below the change ticket <C>: <outside>` and `--parent <C>`. Then it goes on as today: the next pass passes the plan, `attempts == 1`, and `rec["epic"] == rec["change_ticket"] == C`. `test_req245_planner_creates_its_own_epic` is removed. The scenarios "Planner creates its own epic" and "Outside tickets closed on the next attempt" map to the one test.

Rejected: **keeping both because they name two scenarios.** One test may show two scenarios of one flow; a second copy only repeats the first pass.

### 2. The finding text and the attempts are shown in process (design Decision 2)

A new unit test `test_req245_b_c_spec_gap_outside_finding_and_attempts` in `tests/unit/test_specs_plan.py` calls `kinds._spec_gap` with `Gap([], [], [], outside, "x-c")`. It monkeypatches `kinds.set_status`, `kinds.needs_human` and `kinds.log` to record calls, and sets `max_attempts = 2`. It is parametrized on the attempt count before the call:

- `0`: `findings` holds the REQ-245 (b) sentence with `x-c` and `--parent x-c`. With 25 outside ids it names the first 20 in the given order, then `… and 5 more`. The attempt count becomes 1, the ticket is set `open`, and `needs_human` is not called.
- `1`: the attempt count becomes 2, and `needs_human` is called once with `plan keeps tickets outside the change ticket x-c`.

This replaces `test_req245_c_finding_lists_twenty_ids_and_a_count` and `test_req245_max_attempts_with_outside_tickets_is_needs_human` in e2e; both are removed.

The case "a closed created id is not listed" depends on `outside_tree` seeing only accepted ids. It becomes one more assertion in `tests/unit/test_specs.py::test_req245_outside_tree`: an id not in `acc` is not in the result. That a closed created id is not accepted stays shown by the REQ-38 tests (`test_req38_c_closed_ticket_is_a_gap_and_gets_no_label`).

Rejected:

- **Keeping one of them in e2e "for safety".** The loop reaches the finding only through `specs.coverage` and `_spec_gap`, and the merged flow of Decision 1 already shows that the loop sends the plan back and passes it later. Driving the 20-id cap or `max_attempts` through processes tests the same function again.
- **A new unit file for `kinds`.** `tests/unit/test_specs_plan.py` already holds the plan unit tests of this change (REQ-244, REQ-250).

### 3. The REQ-250 flow stays in e2e (design Decision 3)

`test_req245_e_req250_a_record_without_change_ticket` edits a saved state to the shape of an earlier version and runs a plan through the loop. It asserts the epic inference, the `related` link and no `update --parent` in the fake `bd` log. That is loading and acting on an older state file across a loop pass, so it stays in e2e. The unit test `test_req250_record_from_earlier_version` shows only `plan_change`.

Rejected: **demoting it to `record_plan` and `coverage` unit tests.** Then no test would show an older state file passing a real loop pass without a tree check.

### 4. The repeated integration test is folded (design Decision 4)

`test_req248_planted_hold_labels_are_not_passed` runs the labels `role:impl-simple,security-sensitive,branch:docs,change:tree`, as `test_req248_review_of_labelled_work_ticket` does. It asserts `--no-inherit-labels` and the review labels `["role:security-review", "review", "change:tree"]`. `test_req248_review_of_labelled_work_ticket` is removed, and a comment names its scenario "Review of a labelled work ticket" on the kept test. Before removing it, the implementer compares its assertions with the kept test; any assertion missing there moves into the kept test.

Rejected: **parametrizing the planted test with a "no plant" case.** The planted cases already assert the same argv; a case without a plant adds no behaviour.

### 5. Coverage is checked, not gate time (design Decision 5)

Before the first test edit and after the last one, the implementer runs `pytest --collect-only -q --req-report`. No REQ id may lose its last test; only the counts of REQ-245 and REQ-248 may go down. The implementer also runs `pytest --collect-only -q tests/e2e` and checks the e2e count against the first run: Decisions 1 and 2 remove three e2e tests and add none, which brings the e2e tests added by `change-ticket-tree` from five to two (the proposal's "+5 to +2"). Every scenario of `ticket-tree` must still map to a named test. The integration task records this in the "Measurements" section of the change's `design.md`. Following the candidate, the implementer does not run the full merge gate to measure time; orch's budget check at this change's merge does that and notes the result on the change's epic (`Test debt measured`, shown by `orch metrics --tests`). This change makes no claim about gate time.

Rejected: **a test asserting test counts or durations.** Tests assert no wall-clock duration below 5 s (`test-harness`), and a count test would break on every new test.

Note on the count: the design's Decision 5 and task 6.1 say "two e2e tests fewer". With the three removals of Decisions 1 and 2 and no added e2e test, the drop is three tests, which is the proposal's "+5 to +2". The number to check is that, not a different removal set.

### Invariants (design "Invariants")

The change touches only tests and docs. No code under `src/beads_orch` changes. Branches still move only through `merge_into`, orch never pushes, and hooks still cannot stop the loop. The tests stay offline with the fakes, and `tests/fakes/` is unchanged.

### Non-goals

- Changing `orch` behaviour, the prompts, the fakes, `orch.toml` or the budget.
- Claiming a gate-time saving.
- The sixth e2e test of orch's count, which this change did not add.
- The other tests `change-ticket-tree` added in `tests/unit` and `tests/integration` that show one behaviour each, and the e2e flows it only extended (`test_flow.py`, `test_openspec.py`, `test_pipeline_propose.py`, `test_req_family_model.py`).
- Gate time of the whole suite (ADR-0028 `gate-debt`).

## Consequences and risks

- **The unit test of `_spec_gap` passes while the loop no longer calls it for outside tickets.** The merged e2e flow of Decision 1 still asserts the finding and the second pass, so the loop path stays covered.
- **Removing the integration test drops an assertion it had alone.** The comparison of Decision 4 moves any such assertion into the kept test before the removal.
- **The time saved is small:** about 3.4 s of call time in one local run (the removed e2e tests). This change aims at the e2e count; orch's budget check at its merge is the authoritative measurement.
- **Security:** none. No subprocess, git operation, agent-output parsing, gate or plugin loading in `src/beads_orch` changes, and no REQ is added or amended. Only the test column of the REQ-245 and REQ-248 rows and the REQ-245 task-map line in `docs/security/threat-model.md` change, to name the new test places.

## Implementation guidance

Tasks are in `openspec/changes/change-ticket-tree-test-debt/tasks.md`. Files per task:

| File | Change (task) |
|---|---|
| `docs/adr/0043-change-ticket-tree-test-debt.md`, `docs/decisions.md` | this ADR and its line (1.1) |
| `openspec/changes/change-ticket-tree-test-debt/design.md` | "Measurements" only: REQ report, e2e count and the five `test_req245_…` ids before (2.1); the comparison and the `ticket-tree` scenario-to-test map after (6.1) |
| `tests/e2e/test_req_plan_coverage.py` | finding assertions of `test_req245_planner_creates_its_own_epic` moved into `test_req245_outside_tickets_closed_next_attempt` after its first `_sent_back`, then the former removed (3.1); `test_req245_c_finding_lists_twenty_ids_and_a_count` and `test_req245_max_attempts_with_outside_tickets_is_needs_human` removed (3.2) |
| `tests/unit/test_specs_plan.py` | new `test_req245_b_c_spec_gap_outside_finding_and_attempts`, parametrized on attempt `0` and `1` (3.2) |
| `tests/unit/test_specs.py` | `test_req245_outside_tree` asserts that an id not in `acc` is not returned (3.2) |
| `tests/integration/test_ticket_tree.py` | `test_req248_review_of_labelled_work_ticket` removed after its assertions are compared; the kept `test_req248_planted_hold_labels_are_not_passed` names "Review of a labelled work ticket" in a comment (4.1) |
| `docs/security/threat-model.md` | test column of the REQ-245 and REQ-248 rows and the REQ-245 task-map line name the merged e2e test, the new unit test and the kept integration test (5.1) |
| `src/beads_orch/*`, prompts, templates, `tests/fakes/*`, `docs/extending.md`, `docs/architecture.md`, `changelog.d/` | no change |

**Proving tests:** `pytest tests/e2e/test_req_plan_coverage.py -k req245` (3.1), `pytest tests/unit/test_specs_plan.py tests/unit/test_specs.py` with no process started (3.2), `pytest tests/integration/test_ticket_tree.py` (4.1), and `pytest --collect-only -q --req-report` plus `pytest --collect-only -q tests/e2e` before and after (6.1); `openspec validate change-ticket-tree-test-debt --strict` and `ruff check . && ruff format --check . && mypy`.

## Migration

1. **Every workspace:** nothing to migrate. No `orch.toml` key, state field, result-file field, command, event, kind or module changes.
2. **This repo:** no `orch.toml` change. Close the candidate `beads-orch-1d4i` when the change is merged, and check the `Test debt measured` note on the change's epic or the `budget` table of `orch metrics --tests` (`added_e2e` at -3 or below).
3. Not BREAKING for `orch.toml` or result files. No changelog fragment.
