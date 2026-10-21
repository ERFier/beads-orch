# Design

## Context

- The bundled prompts set the test rules for every role.
  - `worker.md`: "the tests listed under "Tests" in the ticket, enough for full branch coverage of what you add".
  - `planner.md`: the ticket template's block `Tests (written by the implementer, enough for full branch coverage of the new code):`.
  - `tester.md`, step 2: "Add edge cases, malformed input, error paths and regression tests the implementer missed." The done summary asks for the "coverage of the changed code".
  - `reviewer.md`, check 4: tests "reach full branch coverage of the new code". Its coverage sentence for removed, merged or moved tests comes from ADR-0028 Decision 7.
  - `worker.md`, `tester.md` and `proposer.md` carry the same "Where tests go" block (ADR-0020): unit by default, integration for processes, git or fakes, e2e only for loop behaviour.
  - The fake agent recognises a role by the first line of its prompt.
- ADR-0028 gives every merge and release gate an optional `tests` summary in its journal line: `count`, `failed`, `skipped`, `seconds`, `slowest`, `files` and `groups` (`[group, seconds, count]`, the group being the first two path segments). `orch metrics --tests` shows the tables `tests`, `files`, `groups` and `trend`. `loop._gate_debt` files one `gate-debt` ticket when the median of the last full merge gates exceeds `gate_target_s`.
- With integration branches (ADR-0019), `gitops._merge_change` runs the full merge gate of a change on its integration branch and journals it with the change's epic as ticket, stage `merge` and scope `full`. It then merges into the base branch, records `change_merge = "merged"` in the change's state record, closes the epic and emits `merged`.
- Candidates are tickets labelled `openspec-candidate` without a role; the ranking run reads them with their notes (ADR-0025).

## Goals / Non-Goals

**Goals:**
- Agents write one test per behaviour, at the lowest tier that can show it, and reviewers flag redundant and over-tiered tests.
- Each change sees what its tests cost in gate time and e2e tests, and a change over a configured budget becomes a candidate for the ranking.
- No change for a workspace without the new keys, except the extra metrics table and the prompt wording.

**Non-Goals:**
- Pruning existing tests (ADR-0028 `gate-debt`).
- Reading test counts from the diff or from source files.
- Holding, failing or sending back a change because of its budget.

## Decisions

### 1. One test per behaviour, not full branch coverage

`worker.md` says: write the tests listed under "Tests" in the ticket, one per behaviour, acceptance criterion or spec scenario, at the lowest tier that can show it; extend or parametrize an existing test instead of adding a near-copy; add no test for a case the ticket does not list, except a regression test for a bug the change fixes.

The `planner.md` template block becomes `Tests (written by the implementer: the tests that prove the acceptance criteria, one per behaviour or spec scenario, at the lowest tier that can):`.

*Alternative:* keep full branch coverage but measure it. Rejected: branch coverage rewards one test per branch, which is exactly the growth the data shows, and it needs `coverage` as a new tool in every repo.

### 2. A stricter shared tier block

The "Where tests go" block stays one identical block in `worker.md`, `tester.md` and `proposer.md`, with these lines:
- `tests/unit` by default: in-process, no process starts;
- `tests/integration` only when the behaviour needs a real process, git or a fake;
- `tests/e2e` only for behaviour of the loop that no lower tier can show (a program driven end to end), never for a case a lower tier already shows;
- one test per behaviour; extend or parametrize an existing test instead of adding a near-copy;
- requirement tests are named `test_req<n>_…`;
- no wall-clock assertion below 5 s; measure CPU time or growth over input size.

*Alternative:* a fixed number of tests per ticket. Rejected: the right number depends on the behaviour, and a quota invites padding up to it.

### 3. The tester covers security cases and real gaps

`tester.md` step 1 (the security test cases of the ticket's REQ-IDs) stays. Step 2 becomes: add tests only for real gaps, a behaviour, spec scenario or error path of the ticket that no existing test shows; do not repeat the implementer's cases in another form or tier. The done summary asks for "which security cases and gaps you covered". The `defect` status and the mission line stay unchanged.

*Alternative:* drop the tester role from the default flow. Rejected: the security cases need a second author, and the role catalog (ADR-0027) already lets a repo route around it.

### 4. The reviewer flags redundant and over-tiered tests

`reviewer.md` check 4 becomes: the tests exercise the change, prove the ticket's acceptance criteria and spec scenarios, and were not weakened; full branch coverage is not required. A new test that repeats the case of another test, or that sits in a higher tier than the behaviour needs (e2e where integration or unit would do), is a blocking finding whose fix names the merge, parametrization, demotion or removal. Overlap that is only partial is a note. The ADR-0028 sentence on removed, merged or moved tests stays.

*Alternative:* report redundant tests only as notes. Rejected: notes do not reach the implementer, so nothing would stop the inflow.

### 5. The budget is measured from the journal at the change merge

`journal.test_budget(lines, repo, change_tickets, e2e_group)` computes, for one change:
- **G**: the last passed full merge gate (stage `merge`, scope `full`, outcome `passed`, numeric `duration_s`) of the repo whose ticket is one of the change's tickets (the epic for a change merge);
- **R**: the last passed full merge gate of the same repo that started before the change's first such gate and whose ticket is not one of the change's tickets;
- `gate_s` (G's duration), `added_s` (G − R, rounded to 0.1);
- `added_tests` (G's `tests.count` − R's) and `added_e2e` (the count of `e2e_group` in G's `tests.groups` − R's, a missing group counting 0), both only when both lines have a `tests` summary, else `None`.

Without G or R the result is `None`. The function never raises on odd lines.

After `_merge_change` has merged and set `change_merge = "merged"`, and only when the change's record has no `test_budget` field, orch reads the journal, computes the budget with the epic as the change's ticket and stores the result (or `{}` for `None`) as `rec["test_budget"]`.

*Alternative:* compare against the median of several earlier gates. Rejected: a merge into the base changes the suite only at the change merge, so the last gate before the change is the matching base state; the noise of a single gate is accepted because the result only feeds a candidate.

*Alternative:* count added test functions from the diff. Rejected: it ties orch to one language and runner.

### 6. Budget keys, the epic note and the test-debt candidate

`test_budget_s` (integer ≥ 1), `test_budget_e2e` (integer ≥ 0) and `test_budget_e2e_group` (non-empty string, default `tests/e2e`) are validated at load in `config._check_test_budget`; a bool or a wrong type exits 2 naming the repo and the key, and a reload keeps the previous configuration.

A change exceeds its budget when `added_s > test_budget_s`, or when `added_e2e` is known and `> test_budget_e2e`; an unset key never counts. Then orch:
- appends to the epic's notes one line `Test budget exceeded: +<added_s> s gate time (budget <b>), +<added_e2e> e2e tests (budget <e>)`, with `-` for unknown or unset values;
- creates, if the repo has no open ticket labelled `test-debt`, a ticket of type `task`, priority 2, labels `openspec-candidate` and `test-debt`, no `role:` label, title `Pay test debt of change <name>`;
- otherwise appends the same data to the open `test-debt` ticket's notes.

`<name>` is the change name with every character outside `[A-Za-z0-9._-]` removed, cut to 60 characters. The description is a fixed orch text without a `TEST:` line: what was exceeded, that the candidate asks for a change that merges, demotes or removes the change's surplus tests while keeping every spec scenario and requirement id covered, and the data as a fenced JSON block written by `json.dumps(..., ensure_ascii=True)` with the budget result and G's `tests.groups` and `tests.slowest`.

The whole check runs in `try`/`except`, logs a failure, and never changes the merge's return value, the epic's close or the `merged` event. With the journal off it does nothing. The doctor repo check `test-budget` warns when a budget key is set while `[general] journal = false` or the repo has no integration branches, never `fail`.

*Alternative:* file a role-labelled ticket like `gate-debt`. Rejected: the candidate ranking decides what comes next (ADR-0025), and a ranking never creates role-labelled tickets; a test-debt change competes with the other candidates.

*Alternative:* hold the change merge over budget. Rejected: it would block finished work on a noisy number.

### 7. The budget table in `orch metrics --tests`

`orch metrics --tests` adds the table `budget`, one row per change of the `trend` table in the same order: `change`, `gate_s`, `added_s`, `added_tests`, `added_e2e`, using the same mapping from gate lines to changes and each repo's `test_budget_e2e_group`. The reference gate R may lie before the `--since` window; the table reads it from the whole journal. `--csv` writes `metrics-budget.csv`.

*Alternative:* add columns to `trend`. Rejected: `trend` lists medians over all of a change's full gates, while the budget compares two single gates.

### Invariants

- **Branches move only through `merge_into`:** unchanged; the check runs after the merge and moves nothing.
- **No push, no tag:** untouched.
- **Hooks never stop the loop:** no new event; the budget check is guarded like `hooks.emit` and the ADR-0028 debt check.
- **Untrusted data:** test names, groups and the change name come from agent-written content. They reach Beads only as escaped JSON or as a filtered title. The candidate has no role, so orch never runs it, and its text reaches the ranking agent only as data.

## Risks / Trade-offs

- Fewer tests may let a regression through. Mitigation: every spec scenario and acceptance criterion still gets a test, the tester still writes the security cases, and the full suite still runs at every change merge.
- A single gate's duration is noisy, so `added_s` can be off by tens of seconds. The budget only files a candidate, and the ranking and the human weigh it.
- Without JUnit reports only `added_s` is known; the e2e budget then never fires.
- Reviewers may now send back more changes for redundant tests. The finding names the concrete fix, so one round usually settles it.

## Migration Plan

No migration. Changes merged before this release have no `test_budget` record and are never measured at merge; `orch metrics --tests` computes their rows from the journal. Rollback is removing the keys.

## Open Questions

None.
