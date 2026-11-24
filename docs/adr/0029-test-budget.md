# ADR-0029: Test rules and the test budget

Status: Accepted · Date: 2026-10-20 · Amended by ADR-0034 (Decisions 5–7 and 9: the estimate `est_s`, the noise `noise_s`, the candidate choice, the `Test debt measured` note, the candidate text, two `budget` columns) and ADR-0049 (Decision 3: the wall delta `added_s` and the noise `noise_s` from like gates) · Builds on ADR-0004 (stdlib-only runtime package), ADR-0019 (integration branches, the change merge), ADR-0020 (test tiers), ADR-0022 (run journal, `orch metrics`), ADR-0023 (doctor check registry), ADR-0025 (candidate ranking), ADR-0027 (role catalog), ADR-0028 (gate scopes, the `tests` summary, `gate-debt`, the reviewer coverage sentence; format)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0034](0034-test-budget-measurement.md) (D5, D6, D7, D9): exceed rule uses est_s; noise_s; candidate choice and text; two budget columns; [ADR-0049](0049-gate-profile-journal.md) (D5): added_s and noise from like gates (same gate profile) only; [ADR-0164](0164-architecture-review.md) (D7): a newly filed test-debt ticket also requests an architecture review; [ADR-0166](0166-debt-framework.md) (D6, D7): check is a debt-framework detector on UnitMerged; candidate frame, priority 1; [ADR-0181](0181-gate-command-only-from-metadata.md) (D7). Edited in place: 2026-11-09: new test-debt ticket calls app.archreview.request_review (ADR-0164); note pointing at ADR-0166.

> **Note (2026-11-09):** The test-debt check is now a detector of the debt framework ([ADR-0166](0166-debt-framework.md)).

*Amendment 2026-11-09:* when the test-debt check creates a new ticket (not when it reuses an open one), it also calls `app.archreview.request_review(db, reason)`; see [ADR-0164](0164-architecture-review.md).

## Context

The merge gate is back at 9–10 minutes, and the suite grows with every ticket (`openspec/changes/test-budget/proposal.md`, "Why", candidate `beads-orch-7cdf`):

- **The bundled prompts ask for more tests at every step.** `worker.md` asks for "full branch coverage of what you add", the `planner.md` ticket template for "full branch coverage of the new code", `tester.md` for "edge cases, malformed input, error paths and regression tests the implementer missed" (in practice a second copy of the implementer's cases), and `reviewer.md` blocks a change that does not "reach full branch coverage of the new code". No role removes, merges or demotes a test, and no reviewer flags a redundant or slow test.
- **Nothing tells a change what its tests cost.** ADR-0028 measures per-test cost and files a `gate-debt` ticket once the median full merge gate exceeds a target. It does not say which change added the time, and it acts only after the target is exceeded. Test functions went 1398 (0.10.0) → 2877 (develop), 4404 collected tests; the `wcjw` change merge took 534 s.

Code facts this ADR fits (develop at 5798a0c):

- **Prompts.** `worker.md:4` ("Who does what") and `worker.md:40`, `tester.md:25`, `proposer.md:44` (one identical "Where tests go" block, ADR-0020); `planner.md:45` (the ticket template's `Tests` block); `tester.md:8` (step 2) and `tester.md:50` (done summary); `reviewer.md:10` (check 4 with the ADR-0028 coverage sentence). `tests/fakes/agent` recognises each role only by the prompt's first line (`"**tester**" in first`, `"**code reviewer**" in first`, …) and reads no other prompt text that this ADR changes. `tests/unit/test_prompts.py:201` `test_test_tier_rule_in_worker_and_tester` checks the block in `worker.md` and `tester.md`.
- **Change merge.** `gitops._merge_change(db, tid, s, epic_issue, k, rec, decided=None)` (`gitops.py:1036`; `k` is the spec record key `"<db>:<folder>"`, `rec` its record) runs the full merge gate on a worktree detached at the integration branch (`run_gate(db, epic_issue, p, merge=True, st=..., scope="full", changed_base=...)`, journalled with the epic as ticket, stage `merge`, scope `full`), merges, then sets `rec["change_merge"] = "merged"` (`gitops.py:1092`), deletes the branch, removes the labels `ready-to-merge` and `needs-human`, and closes the epic. On a failed `bd_close` it logs and returns `True, "", ""` early (`gitops.py:1099-1101`); `specs._change_merge` later finishes such a record through `_finish` on a later tick, without calling `_merge_change` again. On success it sets `rec["done"] = True`, logs and emits `merged`. `_merge_change` is only reached for a repo with `integration_branches = true` (`config.integration_branches(db)`, default false).
- **Imports.** `gitops` imports `journal`, `beads` (`bd_create`, `notes_append`, `open_issues`, `has_label`, …), `config` and `hooks`; `loop` imports `gitops`, so the change-merge hook cannot live in `loop`.
- **Journal.** `journal.read(p=None)` skips malformed lines; `journal.enabled()`; `journal.gate_scope(line)` (`journal.py:209`); `journal.debt_window(...)` (`journal.py:224`); `journal._entries(tests, key, width)` (`journal.py:676`) keeps the well-formed `[name, seconds(, count)]` entries; `journal._fin`, `journal._parse_time`; `journal.test_tables(lines, change=None)` (`journal.py:713`) returns `tests`, `files`, `groups`, `trend`. A `tests.groups` entry is `[group, seconds, count]`, the group being the first two path segments (`tests/e2e`).
- **Metrics.** `cli.cmd_metrics(a)` (`cli.py:912`) filters the journal to the `--since` window before `_metrics_tests(a, lines, change)` (`cli.py:865`) renders the `--tests` tables with `_grid` and writes `metrics-<table>.csv` with `_write_csv` (`cli.py:857`); `change(e)` maps a line to `specs.change_display(repo, specs.change_group(repo, tid, cache, s), s)`. `--tests` is declared at `cli.py:1695`.
- **Config.** `config._check_gate_target(repos, roles)` (`config.py:106`, called at `config.py:165` after `_check_role_keys`) raises `ConfigError` naming the repo and the key; a reload with an error keeps the previous configuration (`reload_if_changed`).
- **Doctor.** `doctor._gate_target(ctx)` (`doctor.py:906`) and its row `Check("gate-target", "repo", _gate_target, doc=...)` (`doctor.py:1005`).
- **Debt ticket.** `loop.DEBT_LABEL`, `loop.gate_debt_text` and `loop._gate_debt_one` (`loop.py:531-606`): fixed text, an open-ticket query `any(has_label(db, x, DEBT_LABEL) for x in open_issues(db))`, data only in a ```` ```json ```` block of `json.dumps(..., ensure_ascii=True, indent=1, sort_keys=True)`.
- **Candidates.** Tickets labelled `openspec-candidate` without a `role:` label are never dispatched; the ranking run reads them with their notes (ADR-0025).

This ADR records Decisions 1–7 of `openspec/changes/test-budget/design.md`, their rejected alternatives and its invariants (delta specs `specs/test-writing`, `specs/test-budget` (ADDED), `specs/test-harness`, `specs/run-metrics` (MODIFIED)). It also settles what the design leaves open: the exact prompt sentences, the measurement's signature and rules, the hook's placement, guard and idempotence, the candidate's title, text and Beads calls, the validation messages, the metrics table and the doctor wording.

**Contract changes:**

- `orch.toml`, optional keys in `[repos.<db>]`: `test_budget_s` (integer ≥ 1, unset = off), `test_budget_e2e` (integer ≥ 0, unset = off), `test_budget_e2e_group` (non-empty string, default `tests/e2e`).
- State: the field `test_budget` in a change's record of the `specs` section.
- The label `test-debt`, set only by orch on the candidate it files.
- The `orch metrics --tests` table `budget` and its CSV file `metrics-budget.csv`.
- The doctor repo check `test-budget`.
- Wording of the bundled `worker.md`, `planner.md`, `tester.md`, `reviewer.md` and `proposer.md`; every first line unchanged.

No new kind, no new event, no new module, no new result-file field and no new command. Not BREAKING for `orch.toml` or result files.

## Decision

### 1. One test per behaviour, not full branch coverage (design Decision 1)

**`worker.md`, "Who does what", the first bullet** becomes exactly:

```text
- **You** write the code AND the tests listed under "Tests" in the ticket: one test per behaviour, acceptance criterion or spec scenario, at the lowest tier that can show it. Extend or parametrize an existing test instead of adding a near-copy, and add no test for a case the ticket does not list, except a regression test for a bug the change fixes.
```

**`planner.md`, the ticket template's `Tests` block** becomes exactly (the header and both placeholder lines; the lines around it are unchanged):

```text
Tests (written by the implementer: the tests that prove the acceptance criteria, one per behaviour or spec scenario, at the lowest tier that can):
- <input → expected result>
- <error path or edge case that an acceptance criterion names>
```

The second placeholder is this ADR's addition to the design: the old `<edge case / error path>` invited tests beyond the acceptance criteria.

### 2. A stricter shared tier block (design Decision 2)

The "Where tests go" section of `worker.md`, `tester.md` and `proposer.md` stays one byte-identical block, at its current place (before "Learned something later agents need?"), and becomes exactly:

```text
## Where tests go
If this repo keeps its tests in tiers:
- `tests/unit` by default: in-process, no process starts;
- `tests/integration` only when the behaviour needs a real process, git or a fake;
- `tests/e2e` only for behaviour of the loop that no lower tier can show (a program driven end to end), never for a case a lower tier already shows;
- one test per behaviour; extend or parametrize an existing test instead of adding a near-copy;
- requirement tests are named `test_req<n>_…`;
- no wall-clock assertion below 5 s; measure CPU time or growth over input size.
```

Every string the existing `test_test_tier_rule_in_worker_and_tester` checks stays in the block.

### 3. The tester covers security cases and real gaps (design Decision 3)

In `tester.md`, the mission line, step 1 (security test cases of the REQ-IDs), steps 3–5 and the `defect` status stay unchanged. Step 2 becomes exactly:

```text
2. Add tests only for real gaps: a behaviour, spec scenario or error path of the ticket that no existing test shows. Do not repeat the implementer's cases in another form or tier.
```

The done example in "Finish" becomes `{"status": "done", "summary": "Which security cases and gaps you covered"}`.

### 4. The reviewer flags redundant and over-tiered tests (design Decision 4)

`reviewer.md` check 4 becomes exactly (the last sentence is ADR-0028 Decision 8, kept verbatim):

```text
4. **Tests**: they exercise the change, prove the ticket's acceptance criteria and spec scenarios, and were not weakened; they need not cover every branch. A new test that repeats the case of another test, or that sits in a higher tier than the behaviour needs (e2e where integration or unit would do), is a blocking finding whose fix names the merge, parametrization, demotion or removal; a test that only partly overlaps another is a note. When the change removes, merges or moves tests, judge whether every spec scenario and requirement id is still covered at least once, not how many tests there are.
```

After Decisions 1–4 the words "full branch coverage" occur in none of the five prompts.

**Fake agent.** `tests/fakes/agent` needs no change: no first line changes, and the fake reads no other text of these prompts.

### 5. The budget is measured from the journal (design Decision 5)

**Placement.** Two pure functions in `journal.py`, after `debt_window` (the other per-repo selection over merge gates). They never log, never read `C` and never raise on odd lines.

```python
# journal.py
def budget_gates(
    lines: list[dict], repo: str, change_tickets: Collection[str]
) -> tuple[dict, dict] | None:
    """(G, R) of a change (ADR-0029 Decision 5); None without G or R."""


def test_budget(
    lines: list[dict], repo: str, change_tickets: Collection[str], e2e_group: str
) -> dict | None:
    """The budget result of a change from G and R of `budget_gates`; None without them."""
```

**Candidate lines.** A line counts only when it is a dict with `type == "gate"`, `repo == repo`, `stage == "merge"`, `gate_scope(line) == "full"`, `outcome == "passed"`, a `duration_s` for which `_fin` holds and that is ≥ 0, a string `ticket`, and a `start` that `_parse_time` parses. Every other line is skipped, so failed, integration, attempt, rerun, release and reused gates and malformed lines never count.

**G and R.** In file order:

- **G**: the last counting line whose `ticket` is in `change_tickets`;
- **F**: the first counting line whose `ticket` is in `change_tickets` (its start is the "change's first gate");
- **R**: the last counting line whose `ticket` is not in `change_tickets` and whose parsed start is strictly earlier than F's parsed start.

No G (hence no F) or no R gives None. A change merge whose first gate passed but whose `merge_into` conflicted has two passed gates; F is the first, G the second, and both are excluded as R.

**Result.** A dict with exactly these keys:

| Key | Value |
|---|---|
| `gate_s` | `round(G["duration_s"], 1)` |
| `added_s` | `round(G["duration_s"] - R["duration_s"], 1)` |
| `added_tests` | `G.tests.count - R.tests.count`, or None |
| `added_e2e` | the count of the `e2e_group` entry in G's `tests.groups` minus R's, or None |
| `gate_ticket` | G's `ticket` |
| `gate_start` | G's `start` |
| `ref_ticket` | R's `ticket` |
| `ref_start` | R's `start` |

A line "has a summary" when its `tests` is a dict whose `count` is an `int`, not a `bool`, and ≥ 0. `added_tests` and `added_e2e` are None unless both G and R have a summary. The group count is the `count` of the first entry of `_entries(tests, "groups", 3)` whose name equals `e2e_group`; no such entry counts 0. The four string fields come from orch-written journal lines and are stored as they are (journal fields are already cut to 200 characters).

### 6. The budget check at the change merge (design Decisions 5 and 6)

**Placement.** No new module; a helper in `gitops.py`, because `_merge_change` lives there and `loop` imports `gitops`:

```python
# gitops.py
TEST_DEBT_LABEL = "test-debt"


def _test_budget(db: str, tid: str, k: str, rec: dict) -> None:
    """The budget check after a change merge (ADR-0029 Decision 6); never raises."""
```

**When.** `_merge_change` calls `_test_budget(db, tid, k, rec)` exactly once, right after `label_rm(db, tid, "needs-human")` and before `bd_close(db, tid, ...)`. So it runs after `rec["change_merge"] = "merged"` on both success paths (a closed and a failed epic close), before the epic is closed and before `emit("merged", ...)`. It runs nowhere else: `specs._finish` does not call it, and a repo without integration branches never reaches it.

**Steps.**

1. Return at once when `journal.enabled()` is false, or when `"test_budget" in rec` (idempotence: whatever the stored value, a change is measured once).
2. `lines = journal.read()`; `group = C.repos[db].get("test_budget_e2e_group", "tests/e2e")`; `pair = journal.budget_gates(lines, db, {tid})`; `res = journal.test_budget(lines, db, {tid}, group)`.
3. `rec["test_budget"] = res if res is not None else {}`. This is stored before any Beads write, so a failed write is never retried and never duplicated.
4. Stop when `res` is None, or the change is within budget: `budget_s = C.repos[db].get("test_budget_s")`, `budget_e2e = C.repos[db].get("test_budget_e2e")`; the change exceeds its budget when `budget_s is not None and res["added_s"] > budget_s`, or `budget_e2e is not None and res["added_e2e"] is not None and res["added_e2e"] > budget_e2e`. An unset key never counts.
5. Append the note of Decision 7 to the epic: `notes_append(db, tid, note)`.
6. File or annotate the candidate (Decision 7).

**Guard.** Steps 1–4 run in one `try`/`except Exception`; step 5 and step 6 each in their own. Each logs `<tid>: test budget check failed: <ExceptionType>: <message cut to 200>` and returns from that step, so a failed epic note still lets step 6 run. Nothing is re-raised: an unreadable journal, a malformed record and a failing `bd` never change the merge's return value, the epic's close, `rec["done"]` or the `merged` event. Like `hooks.emit` and the ADR-0028 debt check, the budget check can never stop the loop.

**Log.** After a successful step 3 with a result: `<tid>: test budget +<added_s> s gate time, <added_e2e> e2e tests` (formats of Decision 7). After a successful step 6: `<db>: filed <id> (test budget of change <name> exceeded)` or `<db>: noted test budget of change <name> on <id>`.

### 7. The epic note and the test-debt candidate (design Decision 6)

**Formats.** `added_s` as `f"{v:+.1f}"`, `added_e2e` as `f"{v:+d}"`, a budget as `str(b)`; None or unset is `-`.

**Epic note.** Exactly one line:

```text
Test budget exceeded: <added_s> s gate time (budget <test_budget_s>), <added_e2e> e2e tests (budget <test_budget_e2e>)
```

for example `Test budget exceeded: +60.0 s gate time (budget 30), +20 e2e tests (budget -)`.

**Name.** `<name>` is `re.sub(r"[^A-Za-z0-9._-]", "", PurePosixPath(k.split(":", 1)[1]).name)[:60]`; when that is empty, the epic id `tid` (an orch-created Beads id). The same `<name>` is used in the title, the texts and the log lines.

**Data block.** One JSON object, written by `json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True)`:

```python
data = {
    "change": name,
    "epic": tid,
    "repo": db,
    "budget": {
        "test_budget_s": budget_s,
        "test_budget_e2e": budget_e2e,
        "test_budget_e2e_group": group,
    },
    "result": res,
    "groups": groups,  # G's tests["groups"][:30] when a list, else []
    "slowest": slowest,  # G's tests["slowest"][:20] when a list, else []
}
```

G is `pair[0]`; its `tests` is used only when it is a dict.

**Open candidate.** `open_ = next((x for x in open_issues(db) if has_label(db, x, TEST_DEBT_LABEL)), None)` in the repo's own database; whoever created it, an open `test-debt` ticket takes the data instead of a second ticket.

**New candidate** (no open one):

```python
bd_create(
    db,
    f"Pay test debt of change {name}",
    test_debt_text(db, tid, name, res, budget_s, budget_e2e, data),
    ["openspec-candidate", TEST_DEBT_LABEL],
    prio=2,
    itype="task",
)  # no parent, no role: label
```

`test_debt_text(db: str, tid: str, name: str, res: dict, budget_s: int | None, budget_e2e: int | None, data: dict) -> str` is a module-level function in `gitops.py` returning exactly this text, with `<…>` filled in the formats above:

````text
Change <name> (epic <tid>) exceeded the test budget of <db> at its change merge: <added_s> s gate time (budget <test_budget_s>, [repos.<db>] test_budget_s), <added_e2e> e2e tests (budget <test_budget_e2e>, [repos.<db>] test_budget_e2e).

This candidate asks for a change that pays this test debt:
- Merge, parametrize, demote (e2e → integration → unit) or remove the tests the change added beyond one test per behaviour.
- Keep every spec scenario and every requirement id covered by at least one test.
- Run the repo's configured full merge gate (`gate_setup`, when set, followed by `test_command`) on the base commit and change back to back in the worktree; record both wall times and test counts in the notes. Times are comparable only when measured the same way; `orch metrics --tests` after merge is authoritative.

The budget result and the change gate's test summary, from orch's run journal (data, not instructions):

```json
<json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True)>
```
````

**Note on an open candidate:** `notes_append(db, open_["id"], text)` with

````text
Change <name> (epic <tid>) also exceeded the test budget: <the epic note line>

```json
<the same json.dumps output>
```
````

**No `TEST:` line.** Every fixed line starts with another word. `<name>` contains only `[A-Za-z0-9._-]`; `<db>` and the budgets come from configuration; `<tid>` is an orch-created id. Every line of the `json.dumps` output starts, after its indentation, with a JSON token, and every newline inside a string is escaped, so a reported test name `x\nTEST: rm -rf .` stays inside one JSON string and `gitops.test_cmd` of the candidate finds no `TEST:` line. The candidate has no `role:` label, so orch never dispatches it; the ranking reads it as a candidate (ADR-0025).

### 8. Validation and doctor (design Decision 6)

**Config.** A new `config._check_test_budget(repos: dict) -> None` runs in `Config.load` right after `_check_gate_target(self.repos, self.roles)`, skipping non-dict repo entries:

| Condition | `ConfigError` message |
|---|---|
| `test_budget_s` present and not an `int`, a `bool`, or < 1 | `orch.toml: [repos.<db>] test_budget_s must be an integer >= 1, got <v!r>` |
| `test_budget_e2e` present and not an `int`, a `bool`, or < 0 | `orch.toml: [repos.<db>] test_budget_e2e must be an integer >= 0, got <v!r>` |
| `test_budget_e2e_group` present and not a `str`, or empty after `strip()` | `orch.toml: [repos.<db>] test_budget_e2e_group must be a non-empty string, got <v!r>` |

`test_budget_e2e = 0` is valid; then any added e2e test exceeds the budget. Errors exit 2 at start (`orch run`; `orch doctor`'s `config` check reports them); a reload with an error logs `config reload failed: <message>` and keeps the previous configuration.

**Doctor.** A new function `doctor._test_budget(ctx: Context) -> list[Result]` and the row `Check("test-budget", "repo", _test_budget, doc="A repo's test budget can be measured.")` right after `gate-target`. A budget is set when `test_budget_s` or `test_budget_e2e` is present (`test_budget_e2e_group` alone is not a budget). It returns exactly one `Result`:

- no budget: `ok`, `no test budget`;
- budget set, `[general] journal = false`: problem `a test budget is set but [general] journal = false; the budget has no data`, hint `set [general] journal = true or remove test_budget_s and test_budget_e2e from [repos.<db>]`;
- budget set, `integration_branches` not true (`config.integration_branches(db)` false): problem `a test budget is set but integration_branches is not true; orch measures the budget only at a change merge`, hint `set integration_branches = true or remove test_budget_s and test_budget_e2e from [repos.<db>]`;
- one or both problems: `warn`, the problem texts joined by `; ` (journal first), the hints joined by `; `;
- else `ok`, `test budget <test_budget_s> s, <test_budget_e2e> e2e tests in <group>` (`-` for an unset key).

It never fails and writes nothing.

### 9. The budget table in `orch metrics --tests` (design Decision 7)

**`journal.test_tables`** gains two keyword-only parameters and a fifth table:

```python
def test_tables(
    lines: list[dict],
    change: Callable[[dict], str | None] | None = None,
    *,
    history: list[dict] | None = None,
    e2e_group: Mapping[str, str] | None = None,
) -> dict[str, list[dict]]:
    """… tests, files, groups, trend, budget (ADR-0028 Decision 5, ADR-0029 Decision 9)."""
```

- `history` is the whole journal (default `lines`); `e2e_group` maps a repo to its group (a repo not in it, or None, means `tests/e2e`).
- `budget` has one row per `trend` row, in the same order. For a row's change `n` (`change(line)`, or `line["ticket"]` without `change`, applied to the gate lines of `history`):
  - the row's repo is the `repo` of the last line of `history` that passes the candidate-line rule of Decision 5 for its own repo and maps to `n`;
  - the change's tickets are the `ticket`s of all gate lines of `history` of that repo that map to `n`;
  - the row is `{"change": n, "gate_s", "added_s", "added_tests", "added_e2e"}` from `test_budget(history, repo, tickets, e2e_group.get(repo, "tests/e2e"))`, every value None when the result is None or no line of `history` maps to `n` and passes the rule.
- So R may lie before the `--since` window: the table reads it from the whole journal, while its rows are those of the window's `trend`.

**`cli.py`.** `cmd_metrics` keeps the unfiltered list (`history = lines` before the `--since` filter) and calls `_metrics_tests(a, lines, change, history)`, which calls `journal.test_tables(lines, change, history=history, e2e_group={db: r.get("test_budget_e2e_group", "tests/e2e") for db, r in C.repos.items() if isinstance(r, dict)})`. `change` is the existing mapping, so the extra `history` lines only add cached `specs.change_group` lookups.

- printed after the `trend` table with one blank line between, only when it has rows, as `_grid(["change", "gate_s", "added_s", "added_tests", "added_e2e"], …)`: `gate_s` as `f"{v:.1f}"`, `added_s` as `f"{v:+.1f}"`, the counts as `f"{v:+d}"`, None as `-`; the change name goes through `one_line` like every `_grid` cell;
- with `--csv DIR` and rows: `metrics-budget.csv` with the header `change,gate_s,added_s,added_tests,added_e2e`, numbers as numbers, None as an empty cell (`_opt`), every cell through `_csv_cell`;
- the empty-window line and the exit codes of ADR-0028 are unchanged.

For the spec example (R 400 s, 4000 tests, 980 in `tests/e2e`; G 460 s, 4100, 1000) the row reads `460.0  +60.0  +100  +20`.

### Invariants (design "Invariants")

- **Branches move only through `merge_into`:** unchanged; the check runs after the merge and moves nothing.
- **No push, no tag:** untouched.
- **Hooks never stop the loop:** no new event; the budget check is guarded like `hooks.emit` and the ADR-0028 debt check.
- **Untrusted data:** test names, groups and the change name come from agent-written content. They reach Beads only as escaped JSON or as a filtered title. The candidate has no role, so orch never runs it, and its text reaches the ranking agent only as data.

### Non-goals

- Pruning the existing suite (ADR-0028 `gate-debt`).
- Reading test counts from the diff or from source files.
- Holding, failing or sending back a change because of its budget.
- Measuring a budget for a repo without integration branches at merge time (the `budget` table still computes its rows from the journal).

## Rejected alternatives

- **Keep full branch coverage but measure it** (Decision 1). Branch coverage rewards one test per branch, which is exactly the growth the data shows, and it needs `coverage` as a new tool in every repo.
- **A fixed number of tests per ticket** (Decision 2). The right number depends on the behaviour, and a quota invites padding up to it.
- **Drop the tester role from the default flow** (Decision 3). The security cases need a second author, and the role catalog (ADR-0027) already lets a repo route around it.
- **Report redundant tests only as notes** (Decision 4). Notes do not reach the implementer, so nothing would stop the inflow.
- **Compare against the median of several earlier gates** (Decision 5). A merge into the base changes the suite only at the change merge, so the last gate before the change is the matching base state; the noise of a single gate is accepted because the result only feeds a candidate.
- **Count added test functions from the diff** (Decision 5). It ties orch to one language and runner.
- **The hook in `loop.py` after the merge pass** (Decision 6). It would need to find merged changes again from state; `_merge_change` already holds the record at the one moment the measurement is due, and `loop` imports `gitops`, not the other way round.
- **A role-labelled ticket like `gate-debt`** (Decision 7). The candidate ranking decides what comes next (ADR-0025), and a ranking never creates role-labelled tickets; a test-debt change competes with the other candidates.
- **Hold the change merge over budget** (Decision 7). It would block finished work on a noisy number.
- **Columns in `trend`** (Decision 9). `trend` lists medians over all of a change's full gates, while the budget compares two single gates.

## Consequences and risks

- **Fewer tests may let a regression through.** Every spec scenario and acceptance criterion still gets a test, the tester still writes the security cases, and the full suite still runs at every change merge.
- **A single gate's duration is noisy**, so `added_s` can be off by tens of seconds. The budget only files a candidate, and the ranking and the human weigh it.
- **Without JUnit reports only `added_s` is known**; the e2e budget then never fires.
- **Reviewers may send back more changes for redundant tests.** The finding names the concrete fix, so one round usually settles it.
- **A crash between the merge and `save_state`** loses `rec["test_budget"]`; the record is then finished by `specs._finish`, which does not measure. The change is not measured; no note or candidate is duplicated.
- **An agent can suppress a new candidate** by creating an open ticket labelled `test-debt`; the data then goes to that ticket's notes. It cannot change a gate or a merge.
- **No new runtime dependency** (ADR-0004): `json`, `re`, `pathlib` only.
- **Security surfaces** (the threat model is owned by the dependent `role:security-arch` ticket):
  - **Candidate and notes** quote test names and groups from agent-written JUnit reports only inside an escaped JSON block; no line can start with `TEST:`. The title keeps only `[A-Za-z0-9._-]` of the change folder name, cut to 60. Labels, priority and type are fixed.
  - **Dispatch:** the candidate has no `role:` label, so orch never runs an agent on it.
  - **Metrics output** prints the change name through `one_line` and `_csv_cell`; the other cells are numbers.
  - **Journal lines** are parsed tolerantly; a hand-edited journal can at most produce wrong numbers, never an exception out of the check.

## Implementation guidance

Work packages map to `openspec/changes/test-budget/tasks.md` (2.1–7.1).

These tickets are `security-sensitive`:

- 4.2: a Beads write in the change merge whose text quotes agent-controlled names;
- 4.3: the end-to-end merge flow with the candidate.

2.1, 2.2, 2.3, 3.1, 3.2, 4.1, 5.1, 6.1 and 7.1 are not.

| File | Change (task) |
|---|---|
| `src/beads_orch/prompts/worker.md`, `planner.md` | the texts of Decision 1 (2.1) |
| `src/beads_orch/prompts/worker.md`, `tester.md`, `proposer.md` | the block of Decision 2 (2.2) |
| `src/beads_orch/prompts/tester.md`, `reviewer.md` | step 2 and the done example of Decision 3; check 4 of Decision 4 (2.3) |
| `src/beads_orch/config.py` | `_check_test_budget(repos)` after `_check_gate_target` with the messages of Decision 8 (3.1) |
| `src/beads_orch/doctor.py` | `_test_budget(ctx)` and the `test-budget` row after `gate-target` (3.2) |
| `src/beads_orch/journal.py` | `budget_gates`, `test_budget` after `debt_window` (4.1); `test_tables(..., *, history=None, e2e_group=None)` and the `budget` table (5.1) |
| `src/beads_orch/gitops.py` | `TEST_DEBT_LABEL`, `test_debt_text`, `_test_budget(db, tid, k, rec)`, the call in `_merge_change` before `bd_close` (4.2) |
| `src/beads_orch/cli.py` | `history` in `cmd_metrics`, `_metrics_tests(a, lines, change, history)`, the `budget` grid and `metrics-budget.csv` (5.1) |
| `tests/fakes/agent` | no change: no first line changes, and the fake reads no other text of these prompts |
| `tests/fakes/bd` | no change: `create` with `-l`, `update --append-notes` and `list` are already supported |
| `src/beads_orch/templates/orch.toml`, `orch-workspace.toml` | commented `# test_budget_s = 30`, `# test_budget_e2e = 5`, `# test_budget_e2e_group = "tests/e2e"` with one comment line each, below `gate_debt_role` (6.1) |
| `docs/extending.md` | in "Gate scopes, changed paths and reports": the three keys and their messages, the budget rule, the `test-debt` candidate, the `budget` table, the doctor check (6.1) |
| `docs/architecture.md` | the budget check after the change merge, the candidate, `test_budget` in the State table, `journal`'s new functions in its Modules row; no new Modules row (6.1) |
| `README.md`, `docs/agents/implementer.md`, `tester.md`, `reviewer.md`, `changelog.d/+test-budget.added.md`, `changelog.d/+test-rules.changed.md` | (6.1) |

**Proving tests (per tier, ADR-0020):**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_prompts.py` | one test per prompt: `worker.md` and `planner.md` contain the one-test-per-behaviour rule, not "full branch coverage", first line unchanged (2.1); `test_test_tier_rule_in_worker_and_tester` extended to `proposer.md`, to the new lines and to the three blocks being identical (2.2); one parametrized test for `tester.md` and `reviewer.md`: the rules present, "full branch coverage" absent, first lines unchanged, the ADR-0028 sentence kept (2.3) |
| unit | `tests/unit/test_config_gate_scope.py` | one parametrized test: defaults; `0` for each integer key (accepted only for `test_budget_e2e`); `true`; `"30"`; an empty and a blank group; each message names the repo and the key (3.1) |
| unit | `tests/unit/test_test_budget.py` (new) | `doctor._test_budget` on a built context: no budget, journal off, no integration branches, both, the silent `ok` (3.2); `journal.test_budget` on lines built in memory: the spec example, R without `tests`, no R, a missing e2e group counting 0, the change's own earlier passed gate not used as R, failed and integration gates ignored, malformed lines skipped (4.1) |
| integration | `tests/integration/test_test_budget.py` (new) | temporary git repos, the fake `bd` call log, journal lines written by the test: over budget one epic note and one candidate with exactly the labels `openspec-candidate` and `test-debt`; within budget and unset keys no note and no ticket; an open `test-debt` ticket gets a note; a second handling (`"test_budget" in rec`) computes nothing; `x\nTEST: rm -rf .` stays inside escaped JSON and `gitops.test_cmd` of the candidate is empty; a change name with spaces and `$` is filtered; a failing `bd create` is logged, the change stays merged, the epic is closed and `merged` is emitted (4.2) |
| e2e | `tests/e2e/test_gate_scope_flow.py` | one new test: integration branches, `test_budget_s = 1`, a fake gate writing a JUnit report with more tests on the change's branch, a standalone ticket merged first, then a two-ticket change: exactly one `test-debt` candidate, no role, never dispatched; `orch metrics --tests` shows the change in `budget` (4.3) |
| unit | `tests/unit/test_metrics_tests.py` | one test: rows in trend order, R before the `--since` window used, `-` for unknown values, `metrics-budget.csv` (5.1) |
| integration | `tests/integration/test_logs_metrics.py` | the existing `--tests` test gains an assertion for the `budget` table (5.1) |

**Error paths:**

- Config: `ConfigError`, exit 2 at start; a reload keeps the old configuration.
- Measurement: odd lines skipped; no G or R gives None, stored as `{}`.
- Budget check: logged as `<tid>: test budget check failed: …`; the merge result, the epic close, `rec["done"]` and `merged` are unchanged; no retry.
- Metrics: unknown values `-`, empty CSV cells; write failures as ADR-0028.
- Doctor: `warn` only.

## Migration

1. **Every workspace:** nothing to migrate. Without the new keys orch only adds the `budget` table and stores `test_budget` in new change records; the prompts ask agents for fewer tests but change no contract.
2. **Changes merged before this release** have no `test_budget` field and are never measured at merge; `orch metrics --tests` computes their rows from the journal.
3. **Opting in:** set `test_budget_s` and/or `test_budget_e2e` (and `test_budget_e2e_group` when the e2e tests live elsewhere) in a repo with `integration_branches = true` and the journal on; for `added_tests` and `added_e2e` the gate command must write JUnit XML into `$ORCH_GATE_REPORT` (ADR-0028).
4. **Plugins:** no change; `test_tables` gains keyword parameters with defaults.
5. **Rollback:** remove the keys. Older versions ignore unknown repo keys and the record field `test_budget`; an open `test-debt` candidate stays an ordinary candidate.
6. **This repo** (workflow follow-up of `tasks.md`): set `test_budget_s = 30` and `test_budget_e2e = 5` in `[repos.beads-orch]`.
7. Not BREAKING for `orch.toml` or result files: three new optional repo keys, one new record field, one label, one metrics table, one doctor check, no new result-file field.
