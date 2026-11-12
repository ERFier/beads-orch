# ADR-0034: The test budget estimates test cost from counts; orch measures test-debt changes

Status: Accepted · Date: 2026-10-23 · Amended by ADR-0049 (Decision 3: added_s and noise_s from like gates) · Amends ADR-0029 Decision 5 (two result keys), Decision 6 (the exceed rule, the candidate choice, the step order), Decision 7 (the epic note, the candidate text, a second note) and Decision 9 (two `budget` columns) · Builds on ADR-0004 (stdlib-only runtime package), ADR-0019 (the change merge), ADR-0025 (candidates), ADR-0026 (change pipeline, `close-candidates`), ADR-0028 (the `tests` summary, `gate-debt`), ADR-0032 (planner measuring-step rule), ADR-0029 (format)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0049](0049-gate-profile-journal.md) (D2, D4): noise and wall reference from like gates only; [ADR-0166](0166-debt-framework.md) (D3, D4, D5): filing via debt framework: ensure_ticket per epic key, candidate frame, P1. Edited in place: Measurements row filled by task 2.2 of the same change (allowed by D6).

## Context

ADR-0029 compares the wall seconds of one change gate G with one reference gate R and files test debt when `G - R > test_budget_s` (30 s for beads-orch). On this repo's journal that number follows machine load, not tests (`openspec/changes/test-budget-measurement/proposal.md`, "Why"; the table under "Measurements" below). The change takes three candidates:

- `beads-orch-6b2w`: the budget is below the noise floor, and the note landed on a candidate the change closed seconds later;
- `beads-orch-5fqb`: orch, not an agent, measures a test-debt change (the measuring task `beads-orch-5qhn.6` took 43 min, then hit the 3600 s agent timeout, without pytest-xdist);
- `beads-orch-h9i3`: the test debt of `agent-prompt-rules` and `docs-only-gate`, paid by re-measuring it (Decision 6).

Code facts this ADR fits (develop at cf436bc):

- **Journal.** `journal._budget_gate(line, repo)` (`journal.py:247`) is the counting-line rule of ADR-0029 Decision 5. `budget_gates(lines, repo, change_tickets)` (`:263`) returns (G, R); F, the change's first counting gate, is local to it. `test_budget(lines, repo, change_tickets, e2e_group)` (`:279`) returns `gate_s`, `added_s`, `added_tests`, `added_e2e`, `gate_ticket`, `gate_start`, `ref_ticket`, `ref_start`; `added_tests` and `added_e2e` are computed only when both lines "have a summary" (`tests` a dict with an `int` `count` ≥ 0, not a `bool`). `_entries(tests, key, width)` (`:744`) keeps the well-formed `[name, seconds, count]` entries. `_budget_rows` (below `test_tables`, `:781`) builds the `budget` table from `test_budget` with the four value keys. `statistics` is already imported.
- **Budget check.** `gitops._merge_change(db, tid, s, epic_issue, k, rec, ...)` calls `_test_budget(db, tid, k, rec)` (`gitops.py:1284`) once, after `label_rm(db, tid, "needs-human")` and before `bd_close`. `_test_budget` computes, stores `rec["test_budget"]`, decides "over" on `added_s` or `added_e2e`, builds the epic note and the data block in one guard, then appends the epic note and annotates or files the candidate in two more guards. The open ticket is `next(x for x in open_issues(db) if has_label(db, x, TEST_DEBT_LABEL))`. `test_debt_text(db, tid, name, res, budget_s, budget_e2e, data)` (`:1241`) reads `C.repos[db]["gate_setup"]` and `["test_command"]` and embeds them as an indented command block. The only direct test call is `gitops._test_budget("db", "epic", K, e.rec)` in `tests/integration/test_test_budget.py:352`.
- **Candidates of a change.** `pipeline.parse_candidates_line(text)` (`pipeline.py:1058`, with `CANDIDATES_LINE_RE`, `CANDIDATES_MAX`) keeps only ids that fullmatch `gitops._ID_OK` and do not start with `-`. `pipeline._hand_written(db, e, rec)` (`:1109`) runs `git show <rec["commit"]>:<folder>/proposal.md` (`spec.md` for Spec Kit) after checking the commit against `_COMMIT_RE` and the folder for `/`, `-` and `..`. `pipeline.change_candidates(s, db, entry)` (`:1132`) returns the ids of the last `entry["proposed"]` record whose `change` equals `entry["name"]`, else `_hand_written`. `close-candidates` calls it with the normalised pipeline entry, whose `change` is the spec record key `k` and whose `name` is `check_change_name(k.rsplit("/", 1)[-1])` (`_begin`). `tests/unit/test_pipeline_state.py:920-968` test `change_candidates` and patch `pipeline.git`.
- **Imports.** `gitops` imports `approval`, `flow`, `journal` (`gitops.py:21`), `state.OID_RE` (the same 40/64-hex language as `pipeline._COMMIT_RE`) and `util.git`; `pipeline` imports from `.gitops` (`pipeline.py:30`). `docs/architecture.md` ("Dependency direction"): nothing below `pipeline` imports it, and places below it that must know about a run read plain state.
- **Metrics.** `cli._metrics_tests` prints the `budget` grid `["change", "gate_s", "added_s", "added_tests", "added_e2e"]` and writes `metrics-budget.csv` with the same header (`cli.py` around :950–1025).
- **Texts.** `src/beads_orch/prompts/planner.md:58` holds the ADR-0032 measuring-step rule ending "… becomes a measuring step with that fallback, not a fixed constraint." `docs/agents/tester.md:7` has one bullet for `gate-debt` and `test-debt` tickets that asks for two full-gate runs. The template `orch.toml:56` describes `test_budget_s` as "more than this many seconds to the full merge gate".

This ADR records Decisions 1–6 of `openspec/changes/test-budget-measurement/design.md`, their rejected alternatives, its "Measurements" table and its invariants (delta specs `specs/test-budget`, `specs/run-metrics`, `specs/agent-prompt-rules`, all MODIFIED or ADDED requirements). It also settles what the design leaves open: the exact estimate and noise rules, the result key order, the place of the candidate-id lookup, the step order and guards of the budget check, every new text, and the security-sensitive tickets.

**Contract changes:**

- **State:** two keys in a change record's `test_budget`: `est_s` and `noise_s` (each a float or null). Records stored before this release keep `test_budget` without them.
- **Metrics:** the `budget` table of `orch metrics --tests` gains the columns `noise_s` and `est_s`; `metrics-budget.csv` gets the header `change,gate_s,added_s,noise_s,est_s,added_tests,added_e2e`.
- **Meaning of `test_budget_s`:** same name, type and range, now compared with `est_s` instead of `added_s` (a `changed` fragment says so).
- **Texts:** the `Test budget exceeded` epic note line, the budget log line, the new `Test debt measured` epic note and its log line, the first sentence and the third bullet of the `test-debt` candidate text (the gate command and the fourth bullet are removed), the lookup-failure log line, one sentence in the bundled `planner.md` (first line and spec-input headings unchanged).

No new `orch.toml` key, command, label, kind, event, placeholder, result-file field or module. Not BREAKING for `orch.toml` or result files.

## Decision

### 1. The time budget compares an estimate from test counts (design Decision 1)

**Placement.** A private pure function in `journal.py`, right after `test_budget`, called only by it:

```python
# journal.py
def _estimate(gate_tests: dict, ref_tests: dict, duration_s: float) -> float | None:
    """`est_s` of ADR-0034 Decision 1: the added tests' cost in G's wall seconds; None without
    group seconds."""
```

`test_budget` calls it inside its existing "both lines have a summary" branch, as `_estimate(summaries[0], summaries[1], gate["duration_s"])`. Outside that branch `est_s` is None.

**Rule.**

1. `g_entries = _entries(gate_tests, "groups", 3)`, `r_entries = _entries(ref_tests, "groups", 3)`. Per side, the first entry of a name wins and later duplicates are skipped (the same "first entry" rule as the `added_e2e` count).
2. `S_G` = the sum of the seconds of G's kept entries. When `S_G` is not `> 0`, return None.
3. For each name in G's kept entries, then each name only in R's, in entry order: `delta` = G's count (0 when missing) minus R's count (0 when missing). The rate is the entry's seconds over its count, taken from G's entry when the name is in G, else from R's. When that entry's count is 0 the group is skipped (it contributes 0, whatever `delta` is).
4. `total = Σ delta × rate`; `est_s = round(total * duration_s / S_G, 1) or 0.0` (the `or 0.0` turns `-0.0` into `0.0`, so a change without test changes prints `+0.0`).

So a group only in R (all its tests removed) counts at R's own seconds per test, and the result is negative when tests are removed. `_entries` already drops non-finite or negative seconds and non-int counts, so `_estimate` never raises on odd lines.

The spec example: G 500 s, `tests/e2e` 1000 tests in 4000 s, `tests/unit` 2000 tests in 1000 s; R 980 and 1960. `total = 20 × 4 + 40 × 0.5 = 100`, `S_G = 5000`, `est_s = round(100 × 500 / 5000, 1) = 10.0`.

**Exceed rule** (replaces ADR-0029 Decision 6 step 4): the change exceeds its budget when `budget_s is not None and res["est_s"] is not None and res["est_s"] > budget_s`, or `budget_e2e is not None and res["added_e2e"] is not None and res["added_e2e"] > budget_e2e`. `added_s` never counts. An unset key never counts.

Why this works: `D_G / S_G` turns summed test seconds into wall seconds of the same run. A uniform load slowdown scales both, so it moves `est_s` only in proportion to the (small) count change.

### 2. Wall time and its noise are information (design Decision 2)

**Selection.** `budget_gates` keeps its signature and result; its body moves into a private helper it calls:

```python
# journal.py
NOISE_GATES = 10
NOISE_MIN = 3


def _budget_pick(
    lines: list[dict], repo: str, change_tickets: Collection[str]
) -> tuple[dict, list[dict]] | None:
    """(G, earlier) of a change: `earlier` holds, in file order, the counting lines of other
    tickets that started strictly before F; None without G."""


def _noise(earlier: list[dict]) -> float | None:
    """`noise_s` of ADR-0034 Decision 2 over `earlier[-NOISE_GATES:]`; None below NOISE_MIN."""
```

`budget_gates` returns `(G, earlier[-1])` when `earlier` is non-empty, else None, so R is unchanged and is the last of the noise lines. `test_budget` calls `_budget_pick` once and uses the same `earlier` for R and for the noise.

**Rule.** The noise lines are `earlier[-10:]`: lines that pass `_budget_gate(line, repo)`, whose `ticket` is not in `change_tickets` and whose parsed start is strictly earlier than F's. With fewer than 3 of them `noise_s` is None. Else, with `d` their `duration_s` values: `med = statistics.median(d)` (the mean of the two middle values for an even count), `mad = statistics.median(abs(x - med) for x in d)`, `noise_s = round(2 * 1.4826 * mad, 1)`. `noise_s` is computed whether or not the lines have a `tests` summary.

The spec example: 400, 420, …, 580 s gives `med = 490`, deviations 10, 10, 30, 30, 50, 50, 70, 70, 90, 90, `mad = 50`, `noise_s = round(148.26, 1) = 148.3`.

**Result dict** of `test_budget`, exactly these keys in this order (every ADR-0029 key and value kept):

| Key | Value |
|---|---|
| `gate_s`, `added_s` | as ADR-0029 Decision 5 |
| `noise_s` | Decision 2, or None |
| `est_s` | Decision 1, or None |
| `added_tests`, `added_e2e` | as ADR-0029 Decision 5 |
| `gate_ticket`, `gate_start`, `ref_ticket`, `ref_start` | as ADR-0029 Decision 5 |

**Formats** (extend ADR-0029 Decision 7): `est_s` and `added_s` as `f"{v:+.1f}"`, `noise_s` and wall seconds as `f"{v:.1f}"`, counts as `f"{v:+d}"` for differences and `f"{v:d}"` for totals; None or unset is `-`.

**Epic note** (replaces the ADR-0029 Decision 7 line), exactly one line:

```text
Test budget exceeded: <est_s> s estimated gate time (budget <test_budget_s>), <added_e2e> e2e tests (budget <test_budget_e2e>); wall <added_s> s, noise <noise_s> s
```

for example `Test budget exceeded: +60.0 s estimated gate time (budget 30), +0 e2e tests (budget 5); wall +210.8 s, noise 148.3 s`. The note on an open candidate (`Change <name> (epic <tid>) also exceeded the test budget: <the epic note line>` and its data block) embeds this line unchanged.

**Log line** after a stored result (replaces ADR-0029 Decision 6 "Log", first line):

```text
<tid>: test budget <est_s> s estimated gate time, <added_e2e> e2e tests; wall <added_s> s, noise <noise_s> s
```

### 3. The candidate choice skips the change's own candidates (design Decision 3)

**Placement: the lookup moves down into `gitops.py`.** `CANDIDATES_LINE_RE`, `CANDIDATES_MAX`, `parse_candidates_line`, `_hand_written` and `change_candidates` move unchanged in behaviour from `pipeline.py` to `gitops.py` (next to `_ID_OK`, which they already use). `pipeline.py` imports `CANDIDATES_LINE_RE, CANDIDATES_MAX, change_candidates, parse_candidates_line` from `.gitops`, so `pipeline.change_candidates` and `pipeline.parse_candidates_line` keep resolving for `_close_candidates` and the tests. In the moved code:

- `_COMMIT_RE.fullmatch(commit)` becomes `OID_RE.fullmatch(commit)` (the same language);
- `clean` is `approval.clean`, `one_line` is `flow.one_line`;
- `_id_or_none(x)` becomes `isinstance(x, str) and _ID_OK.fullmatch(x) and not x.startswith("-")`; `pipeline._id_or_none` stays for pipeline's own use;
- `change_candidates` reads a record's `candidates` only when it is a list (a string is no longer iterated per character); with the normalised entry `close-candidates` passes, its result is unchanged;
- the `dropped from the Candidates line` log line keeps its text.

The two tests in `tests/unit/test_pipeline_state.py` that patch `pipeline.git` for `change_candidates` patch `gitops.git` instead. `gitops` never imports `pipeline`, so the dependency direction and the architecture rule ("nothing below `pipeline` imports it") stay as they are.

**The lookup:**

```python
# gitops.py
def change_candidate_ids(s: dict, db: str, k: str) -> list[str]:
    """The ids `close-candidates` closes for the change of spec record `k` (ADR-0034
    Decision 3); reads plain state, never free text."""
```

It reads `proposed = s["pipeline"][db]["proposed"]` as plain state (a non-dict level or a non-list value counts as `[]`), derives `name = check_change_name(k.rsplit("/", 1)[-1])` (None on `ValueError`), and returns `change_candidates(s, db, {"change": k, "name": name, "proposed": proposed})`. So it gives the ids of orch's `proposed` record of that change, else the `Candidates:` line of the proposal at `s["specs"][k]["commit"]`, the same ids `close-candidates` closes for that change, and also for a change merged outside a pipeline run.

**The call.** `_test_budget` gains a keyword parameter: `_test_budget(db: str, tid: str, k: str, rec: dict, s: dict | None = None) -> None`; `_merge_change` calls `_test_budget(db, tid, k, rec, s=s)`. With `s=None` (only direct test calls) the set is empty and nothing is logged.

**Guard.** The lookup runs in its own `try`/`except Exception` after the result is stored: `own = set(change_candidate_ids(s, db, k))`. On an exception orch logs

```text
<tid>: test budget: candidate ids unreadable, none skipped: <ExceptionType>: <message cut to 200>
```

(`flow.one_line(str(e), 200)`) and uses `own = set()`, which is the ADR-0029 behaviour.

**The choice** (replaces ADR-0029 Decision 7 "Open candidate"): `open_ = next((x for x in open_issues(db) if has_label(db, x, TEST_DEBT_LABEL) and x.get("id") not in own), None)`. Without one, orch creates a new candidate as before.

Rejected: **append to the closed ticket anyway, and let the ranking find it.** A closed candidate never reaches the ranking (ADR-0025). Also rejected for the placement:

- **A function-local `from . import pipeline` in `gitops`.** It breaks the documented rule that nothing below `pipeline` imports it, and hides a cycle the import graph should show.
- **Pass the ids in from `_merge_change`'s callers.** `do_merge` has several callers (merge pass, `orch approve`), each would compute ids outside the budget guard, and a failing lookup could then change the merge.

### 4. orch writes the before/after of a test-debt change (design Decision 4)

**Condition.** After the lookup, when `own` is not empty and `res` is not None: `paid = [x["id"] for x in open_issues(db) if x.get("id") in own and has_label(db, x, TEST_DEBT_LABEL)]` (the list row's labels, as for the candidate choice; `bd list` is called only when `own` is not empty). When `paid` is not empty, orch appends one note to the epic, within budget too.

**Note**, exactly (R = `pair[1]`, G = `pair[0]` of `journal.budget_gates`):

````text
Test debt measured: gate <R duration_s> s (<ref_ticket>) -> <G duration_s> s (<gate_ticket>), wall <added_s> s, noise <noise_s> s; tests <R count> -> <G count>; estimated <est_s> s

```json
<json.dumps({"after": after, "before": before, "result": res}, ensure_ascii=True, indent=1, sort_keys=True)>
```
````

- durations as `f"{v:.1f}"`; counts as `f"{v:d}"` when that line has a summary, else `-`; `added_s`, `noise_s`, `est_s` in the formats of Decision 2;
- `<ref_ticket>` and `<gate_ticket>` are shown only when they fullmatch `_ID_OK` (no whitespace, so no newline), else `?`;
- `after` is G's `tests["groups"][:30]` and `before` R's, each when `tests` is a dict and `groups` a list, else `[]`.

For the spec example of Decision 1 with R `x-1` (400 s, 2940 tests) and G `x-2` (500 s, 3000 tests) and the noise example of Decision 2: `Test debt measured: gate 400.0 s (x-1) -> 500.0 s (x-2), wall +100.0 s, noise 148.3 s; tests 2940 -> 3000; estimated +10.0 s`.

**Guard, order, once.** The note has its own `try`/`except Exception` that logs through `_budget_failed(tid, e)`. After a successful append orch logs `<tid>: test debt measured for <paid joined by ", ">`. Step order of `_test_budget` (replaces ADR-0029 Decision 6 "Steps"):

1. guard A: return when the journal is off or `"test_budget" in rec`; compute `pair`, `res`; store `rec["test_budget"] = res if res is not None else {}`; return when `res` is None; log (Decision 2); compute `over` (Decision 1), the epic note and `data` (ADR-0029 Decision 7, unchanged keys);
2. the lookup (Decision 3, own guard);
3. the `Test debt measured` note (own guard);
4. return when not `over`;
5. the `Test budget exceeded` note (own guard, as today);
6. annotate or file the candidate (own guard, as today, with the choice of Decision 3).

So when the change is also over budget the `Test budget exceeded` note follows the measured note. Since `rec["test_budget"]` is stored in step 1 before any Beads call, a second handling returns at once and the note is written at most once per change.

The epic is the place that survives the change: `close-candidates` closes the test-debt candidate, the epic's notes stay readable after the merge.

Rejected:
- **An agent task that runs two full gates** (the ADR-0029 candidate text). Measured in `short-commands-test-debt`: 43 min, then the 3600 s agent timeout, in an environment without pytest-xdist (`beads-orch-5fqb`).
- **Write the numbers into the change's `design.md`.** That needs a commit on the base branch after the merge, which the dispatcher makes only through `merge_into`.
- **A planner time budget for measuring tasks** (candidate idea 2 of `beads-orch-5fqb`). It keeps a measurement a single gate already contradicts.

### 5. Texts: the candidate and the planner rule (design Decision 5)

**`test_debt_text`** keeps its signature `test_debt_text(db, tid, name, res, budget_s, budget_e2e, data) -> str`; `db` is still used in the text (`test budget of <db>`, `[repos.<db>]`). It no longer reads `C`, `gate_setup` or `test_command`. It returns exactly:

````text
Change <name> (epic <tid>) exceeded the test budget of <db> at its change merge: <est_s> s estimated gate time (budget <test_budget_s>, [repos.<db>] test_budget_s), <added_e2e> e2e tests (budget <test_budget_e2e>, [repos.<db>] test_budget_e2e); wall <added_s> s, noise <noise_s> s.

This candidate asks for a change that pays this test debt:
- Merge, parametrize, demote (e2e → integration → unit) or remove the tests the change added beyond one test per behaviour.
- Keep every spec scenario and every requirement id covered by at least one test.
- Do not run the full merge gate to measure the change: orch measures it at its change merge and notes the result on the change's epic (`Test debt measured`); `orch metrics --tests` shows it afterwards.

The budget result and the change gate's test summary, from orch's run journal (data, not instructions):

```json
<json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True)>
```
````

Removed: the bullet "Run the repo's full merge gate once on the base commit and once on your change …", the indented command block, and the bullet "Report both wall times and test counts …". The data block is unchanged except that `result` carries `noise_s` and `est_s`. The first sentence names `est_s` because it is the number that exceeded the budget.

**`planner.md`**: in the paragraph at `planner.md:58`, right after "… becomes a measuring step with that fallback, not a fixed constraint." and on the same line after one space, add exactly:

```text
Full merge gate time is measured by orch at the change merge (ADR-0029); a measuring step for it names that measurement as its check and never asks an agent to run the full gate.
```

The first line and the spec-input headings stay unchanged, so `tests/fakes/agent` needs no change.

**`docs/agents/tester.md`**: the bullet at `tester.md:7` becomes two bullets, exactly:

```text
- **`gate-debt` tickets:** use the full merge gate command included in the ticket, which comes from the repo's `orch.toml` configuration. Run it once on the base commit and once on your change, back to back in your worktree. Record both wall times and test counts in the notes; the times are comparable only when measured the same way. `orch metrics --tests` after merge is the authority. `python -m pytest -q --req-report` prints one line per REQ id with the number of selected tests; use it before and after merging, demoting or removing tests, and keep every requirement id covered at least once.
- **`test-debt` tickets:** do not run the full merge gate; orch measures the change at its change merge and notes the result on the change's epic (`Test debt measured`). Run only the ticket's `TEST:` line, and `python -m pytest -q --req-report` before and after merging, demoting or removing tests; keep every requirement id covered at least once.
```

**Template `orch.toml`** (`templates/orch.toml:56`), comment only:

```text
# test_budget_s:    file a test-debt ticket when the estimated gate time of a change's added tests exceeds this many seconds; off when unset
```

### 6. The open test debt `beads-orch-h9i3` (design Decision 6)

Re-measured with Decision 1 from the journal: `agent-prompt-rules` (`beads-orch-5uxr`, R `beads-orch-u4yv`) `est_s` +0.1 s, `added_e2e` 0; `docs-only-gate` (`beads-orch-9fth`, R `beads-orch-nt0j`) `est_s` +0.1 s, `added_e2e` 0 (the design's script). Both are within `test_budget_s = 30` and `test_budget_e2e = 5`. This change pays `beads-orch-h9i3` by this measurement and changes no test for it.

Task 2.2 recomputes `est_s`, `added_e2e` and `noise_s` of both changes with the merged `journal.test_budget`, read-only on a copy of `.orchestra/runs.jsonl`, and writes them into the marked row of "Measurements" below. That fill-in of the placeholder, within this change, is the one edit of this ADR after it is written. If the numbers differ from the script's, task 2.2 records them as measured; if either exceeds a budget, `beads-orch-h9i3` stays open and the planner asks the human (fallback: keep the current behaviour and record the numbers).

### 7. The `budget` table gains two columns (amends ADR-0029 Decision 9)

`journal._budget_rows` builds each row as `{"change": n, **{k: … for k in ("gate_s", "added_s", "noise_s", "est_s", "added_tests", "added_e2e")}}`, every value None when the result is None. `cli._metrics_tests` prints `_grid(["change", "gate_s", "added_s", "noise_s", "est_s", "added_tests", "added_e2e"], …)` with `noise_s` as `f"{v:.1f}"` and `est_s` as `f"{v:+.1f}"`, `-` for None, and writes `metrics-budget.csv` with the header `change,gate_s,added_s,noise_s,est_s,added_tests,added_e2e`, None as an empty cell (`_opt`). A row of an old change gets both values computed from the journal like its other values.

### Measurements (design "Measurements")

Source: `.orchestra/runs.jsonl` of this workspace, read on 2026-10-23. It has 216 passed full merge gates of `beads-orch`, of which the last 30 (from `beads-orch-k70r`, 2026-10-20 21:18, to `beads-orch-wp60`, 2026-10-23 16:26) have a `tests` summary.

| Signal over consecutive gates | Range or spread | Would file at 30 s |
|---|---|---|
| `added_s` (ADR-0029), pairs with ≤ 5 changed tests | −204.7 … +269.9 s, median \|Δ\| 101.7 s | 6 of 22 |
| `added_s`, all pairs | — | 10 of 29 |
| G − median of last 5, threshold max(30, 2 × 1.4826 × MAD of last 10) | threshold 62.7 … 341.3 s | 2 of 29 |
| summed group seconds, pairs with ≤ 5 changed tests | standard deviation 1140 s (≈ 95 s on 12 workers) | — |
| `est_s` (Decision 1) | max +6.6 s (`wcsz`, +154 tests) | 0 of 29 |
| `beads-orch-h9i3` re-measured with the merged `journal.test_budget` (task 2.2) | `5uxr`: `est_s` +0.1, `added_e2e` +0, `noise_s` 341.3; `9fth`: `est_s` +0.1, `added_e2e` +0, `noise_s` 151.2 | 0 of 2 |

The parallel pass used 55–70 % of 12 workers (sum of group seconds over wall × 12) in every one of the 30 gates.

### Invariants (design "Invariants")

- **Branches move only through `merge_into`:** unchanged; the check runs after the merge and moves nothing.
- **No push, no tag:** untouched.
- **Hooks never stop the loop:** no new event. The lookup and the new note each have their own guard, like the rest of the budget check, so they never change the merge result, the epic's close, `rec["done"]` or the `merged` event.
- **Untrusted data:** group and test names reach Beads only inside escaped JSON. Candidate ids come from orch's pipeline records or `parse_candidates_line`, which keeps only `_ID_OK` ids, never from free text; they are only compared, never written. Journal ticket ids in the new note are shown only when they fullmatch `_ID_OK`. No new line can start with `TEST:`.

### Non-goals

- Making the gate faster or finding what bounds the parallel pass (`beads-orch-5wwl`).
- Per-test timings of the added tests; the estimate uses group means.
- Holding or sending back a change because of its budget (ADR-0029 non-goal).
- A new `orch.toml` key, a second threshold on `noise_s`, or changing how `added_e2e` is counted.
- Changing `test_budget_s = 30` in this repo's `orch.toml` (the human decides after the release).

## Rejected alternatives

- **Keep `added_s` with a higher budget** (Decision 1). A budget above the noise (about 150–340 s here) cannot see any realistic change.
- **The median of the last N gates as R plus a noise threshold** (Decision 1, candidate idea 2). Measured: it still files 2 of 29 gates, both without e2e changes.
- **Summed test seconds divided by the worker count** (Decision 1, candidate idea 1). The sums follow the load as much as wall time (standard deviation 1140 s over 22 pairs), and orch does not know the worker count; G's own ratio replaces it.
- **Only counts, no seconds** (Decision 1). A count alone treats an e2e test like a unit test (about 4 s against 0.04 s per test here).
- **File a candidate when `added_s > noise_s`** (Decision 2). It still files 2 of 29 gates and needs a second threshold a repo cannot set.
- **Note on the closed candidate and let the ranking find it**, **a function-local `pipeline` import**, **ids passed in by the callers** (Decision 3, see there).
- **An agent task that runs two full gates**, **numbers in `design.md`**, **a planner time budget for measuring tasks** (Decision 4, see there).
- **Rate from R for every group** (Decision 1, this ADR). G is the state that gets merged; R is used only where G has no entry.

## Consequences and risks

- **A change that slows existing tests without adding any is not caught.** `added_s` and `noise_s` stay visible in the note, the candidate data and `orch metrics --tests`; `gate-debt` (ADR-0028) still acts on the median full gate.
- **Group means hide one very slow new test.** The slowest tests stay in the candidate data; the reviewer rule against over-tiered tests (ADR-0029 Decision 4) is unchanged.
- **Without JUnit reports neither budget fires any more**, since `est_s` is then None. `docs/extending.md` says both budgets need JUnit reports in `$ORCH_GATE_REPORT`; the doctor check is unchanged.
- **With `test_budget_s = 30` this repo's budget would have filed nothing in the measured window.** The human decides on the value after the release; the e2e budget still fires on added e2e tests.
- **The e2e flow test needs a deterministic trigger.** Its fake gate adds 4 e2e tests of 0.1 s, so `est_s` may stay below `test_budget_s = 1`; the test also sets `test_budget_e2e = 0` (task 3.4).
- **One more `bd list` per measured change** when it names candidates; none for an ordinary change.
- **No new runtime dependency** (ADR-0004): `statistics`, `json`, `re` only.
- **Security surfaces** (the threat model is owned by the dependent `role:security-arch` ticket):
  - **The new note** quotes journal data: group names (from agent-written JUnit reports) only inside escaped JSON; ticket ids only when they fullmatch `_ID_OK`; the rest are numbers. Its first line starts with `Test debt measured:`, so `gitops.test_cmd` of the epic finds no `TEST:` line from it.
  - **The candidate choice** reads the proposal's `Candidates:` line at the record's base commit through `git show` (argument list, checked commit and folder, moved unchanged). A proposal could name an open `test-debt` ticket to make orch skip it (a new candidate is filed instead) or to trigger a measured note on its own epic. Neither moves a branch, changes a gate or dispatches an agent; the proposal is reviewed before it merges.
  - **The candidate text** no longer embeds `gate_setup` or `test_command`, so configuration no longer reaches a ticket text that a ranking agent reads.
  - The accepted limit of ADR-0029 (an agent can absorb the data by creating an open `test-debt` ticket) stays.

## Implementation guidance

Work packages map to `openspec/changes/test-budget-measurement/tasks.md` (2.1–6.1).

These tickets are `security-sensitive`:

- 3.2: moves the `git show` reader of the `Candidates:` line into `gitops` and uses its ids to choose the Beads ticket that receives journal data;
- 3.3: a new Beads write on the epic that quotes journal data (group names from agent-written reports, ticket ids).

3.1 is not (it changes the decision rule and two lines of fixed text with numbers only). 3.4 is not (it removes configuration from the candidate text and keeps the data block and its escaping; its test keeps the existing "no `TEST:` line" assertions). 2.1, 2.2, 3.5, 4.1, 5.1 and 6.1 are not.

| File | Change (task) |
|---|---|
| `src/beads_orch/journal.py` | `NOISE_GATES`, `NOISE_MIN`, `_budget_pick`, `_noise`, `_estimate`; `budget_gates` through `_budget_pick`; `est_s`, `noise_s` in `test_budget` in the key order of Decision 2 (2.1); the two keys in `_budget_rows` (4.1) |
| `src/beads_orch/gitops.py` | the exceed rule on `est_s`, the epic note and log line of Decision 2, the step order of Decision 4 (3.1); `CANDIDATES_LINE_RE`, `CANDIDATES_MAX`, `parse_candidates_line`, `_hand_written`, `change_candidates` moved here, `change_candidate_ids`, `_test_budget(..., s=None)`, `s=s` in `_merge_change`, the choice and the lookup-failure log (3.2); the `Test debt measured` note and its log (3.3); `test_debt_text` of Decision 5 (3.4) |
| `src/beads_orch/pipeline.py` | the five names removed, imported from `.gitops` (3.2) |
| `src/beads_orch/cli.py` | the two columns in the `budget` grid and CSV (4.1) |
| `src/beads_orch/prompts/planner.md` | the sentence of Decision 5 (5.1) |
| `tests/fakes/agent`, `tests/fakes/bd`, `tests/fakes/bd-go` | no change: no first line or heading changes; `list`, `update --append-notes` and `create -l` exist |
| `src/beads_orch/templates/orch.toml` | the `test_budget_s` comment of Decision 5 (3.5); no key |
| `docs/extending.md` | "The test budget": the estimate and noise, the exceed rule on `est_s`, both budgets need JUnit reports, the new note and log lines, the skipped candidates, the candidate text without gate command, the two `budget` columns and the CSV header, the accepted limits (3.5) |
| `docs/architecture.md` | the `journal.py` and `gitops.py` rows (the `Candidates:` reader now in `gitops`), `est_s`/`noise_s` in the State table row of `test_budget`, the change-merge paragraph; dependency direction unchanged, no new Modules row (3.5) |
| `README.md`, `docs/agents/tester.md` | the gate section; the two bullets of Decision 5 (3.5) |
| `docs/security/threat-model.md` | the security-arch ticket |
| `changelog.d/+test-budget-measurement.changed.md` | (3.5) |

**Proving tests (per tier, ADR-0020):**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_test_budget.py`, `test_req180_test_budget` (parametrized, extended) | the 10.0 s example; removed tests give a negative `est_s`; a missing summary and zero group seconds give None; the ten-gate example gives `noise_s` 148.3; two earlier gates give None; the change's own gates never count for the noise; every ADR-0029 case keeps its values (2.1) |
| integration | `tests/integration/test_test_budget.py` | the over-, within-budget and note-line tests parametrized over "Gate time over budget", "Within budget", "Wall time alone", "Unknown estimate" (3.1); one parameter of `test_req178_ac_…` (the only open `test-debt` ticket is the change's own candidate: a new candidate gets the data, the own one no note) and one of `test_req179_e_…` (a failing lookup is logged, the merge is unchanged) (3.2); one parametrized test for the measured note: within budget one note with R's and G's seconds and counts, an ordinary change none, a second handling none, a hostile group name inside escaped JSON and no `TEST:` line (3.3); `test_test_debt_names_configured_full_gate_with_setup` asserts "Candidate text" (3.4) |
| unit | `tests/unit/test_pipeline_state.py`, `tests/unit/test_pipeline_candidates.py` | pass with `gitops.git` patched instead of `pipeline.git` in the two `change_candidates` tests; no other change (3.2) |
| e2e | `tests/e2e/test_gate_scope_flow.py::test_over_budget_change_files_one_undispatched_test_debt_candidate` | still one candidate, with `test_budget_e2e = 0` added (3.4) |
| unit | `tests/unit/test_metrics_tests.py`, `test_req181_budget_table` | "Estimate and noise per change" (4.1) |
| integration | `tests/integration/test_logs_metrics.py` | the `--tests` assertion has the two columns (4.1) |
| unit | `tests/unit/test_prompts.py`, `test_planner_fallback_rule_is_rendered_before_commands` | the new sentence; first line unchanged (5.1) |

`TEST:` lines: 2.1 `python -m pytest -q tests/unit/test_test_budget.py`; 3.1, 3.3 `python -m pytest -q tests/integration/test_test_budget.py`; 3.2 `python -m pytest -q tests/integration/test_test_budget.py tests/unit/test_pipeline_state.py tests/unit/test_pipeline_candidates.py`; 3.4 the integration file and the e2e test above; 4.1 `python -m pytest -q tests/unit/test_metrics_tests.py tests/integration/test_logs_metrics.py`; 5.1 `python -m pytest -q tests/unit/test_prompts.py`. 2.2 and 3.5 change only documents and have none.

**Error paths:**

- Measurement: odd lines and groups skipped; no G or R gives None (stored as `{}`); no summary or `S_G ≤ 0` gives `est_s` None; fewer than 3 noise lines give `noise_s` None.
- Lookup: any exception is logged with the line of Decision 3 and counts as no candidates.
- Measured note: a failing `bd list` or `notes_append` is logged as `<tid>: test budget check failed: …`; the exceeded note and the candidate step still run.
- Every failure leaves the merge result, the epic close, `rec["done"]` and `merged` unchanged; nothing is retried.

## Migration

1. **Every workspace:** nothing to migrate. No new key. Records measured before the release keep their `test_budget` without `est_s` and `noise_s`; the `budget` table computes every row from the journal, so old changes get both columns too.
2. **Workspaces with `test_budget_s`:** the value is now compared with `est_s`, which is usually far smaller than `added_s`; review the value with `orch metrics --tests` after the release. Without JUnit reports in `$ORCH_GATE_REPORT` the time budget no longer fires.
3. **CSV readers:** `metrics-budget.csv` gains `noise_s` and `est_s` between `added_s` and `added_tests`; a reader by header name is unaffected, a reader by position must adapt (the `changed` fragment names it).
4. **Plugins:** no change; no event, and `pipeline.change_candidates`/`parse_candidates_line` keep resolving.
5. **Rollback:** older versions ignore the two extra keys in `test_budget` and read the CSV by their own header.
6. **This repo:** no `orch.toml` change; the human decides on `test_budget_s = 30` after the release (workflow follow-up of `tasks.md`).
7. Not BREAKING for `orch.toml` or result files: two new keys in a state record, two metrics columns, new texts, no new key, command, label, kind, event, placeholder, result-file field or module.
