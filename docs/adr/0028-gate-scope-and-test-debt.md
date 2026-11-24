# ADR-0028: Gate scopes and test debt

Status: Accepted · Date: 2026-10-20 · Amended by ADR-0049 (Decision 4: the debt window holds only gates with the profile of the newest counted gate) · Builds on ADR-0004 (stdlib-only runtime package), ADR-0011 (gate shell, `gate_setup`, `ORCH_GATE_STATUS`), ADR-0013 (gate stages, reuse fingerprint, `gate_rerun`), ADR-0019 (integration branches, the change merge), ADR-0020 (test tiers, the parallel suite), ADR-0022 (run journal, `orch metrics`), ADR-0023 (doctor check registry), ADR-0026 (release gate; format), ADR-0027 (format)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0042](0042-per-run-temp-dirs.md) (D2): changed-paths file and report dir in per-run files-* dir under temp_root; [ADR-0049](0049-gate-profile-journal.md) (D6): debt window holds only gates with the newest counted gate's profile; [ADR-0061](0061-path-gates.md) (D1): path gate rules choose the merge command from changed paths; [ADR-0164](0164-architecture-review.md) (D6): a new debt ticket also requests an architecture review; [ADR-0166](0166-debt-framework.md) (D6, D7): debt filed as P1 openspec-candidate; gate_debt_role ignored, doctor warns; [ADR-0175](0175-gate-selection.md) (D1, D2, D3, D8); [ADR-0176](0176-gate-debt-trend.md) (D6); [ADR-0180](0180-attempt-pass-reuse.md) (D3); [ADR-0185](0185-gate-selection-by-home.md) (D8). Edited in place: 2026-10-21 (beads-orch-g2f5): selector keeps CLI-driving tests when the CLI import closure changes (D8); v0.23.0 (docs-only-gate, beads-orch-cjnm): documentation paths select only their readers (D8); undated (beads-orch-h4ie): debt text opens with ## Gate debt, no measured gate times, tester mode (D6); 2026-11-09: notes on ADR-0163 code move, ADR-0166 debt framework, ADR-0164 review request.

> **Note (2026-11-09):** These rules stand unchanged; their code now lives in `services/gate.py`, `adapters/gate.py` and `app/gate.py` ([ADR-0163](0163-gitops-gate-split.md)).

> **Note (2026-11-09):** Amended by [ADR-0166](0166-debt-framework.md): the gate-debt check is now a detector of the debt framework; its output is a P1 `openspec-candidate` instead of a `role:` ticket, and `gate_debt_role` is accepted and ignored (`orch doctor` warns).

> **Note (2026-11-13):** Amended by [ADR-0176](0176-gate-debt-trend.md) (Decision 6): a gate-debt finding is also filed, opt-in by `gate_trend_pct`, when the median rises by more than that percentage while still at most the target.

*Amendment 2026-11-09:* when the gate-debt check creates a new ticket (not when it reuses an open one), it also calls `app.archreview.request_review(db, reason)`; see [ADR-0164](0164-architecture-review.md).

> **Amendment (2026-11-12):** Amended by [ADR-0175](0175-gate-selection.md) (D1, D2, D3, D8 and the non-goal "Narrowing the attempt gate"): a fourth scope `standalone` for ticket merges into the base branch outside a change in repos that opt in, with a periodic full gate on the base branch (D1); attempt gates also get the changed-paths file (D2); a standalone pass has its own fingerprint and is never reused as a full gate (D3); this repo's selector narrows `attempt`, `integration` and `standalone` by component, never `full` (D8).

> **Amendment (2026-11-23):** Amended by [ADR-0185](0185-gate-selection-by-home.md) (D8): this repo's selector drops the rule that keeps tests driving the CLI when the CLI import closure changed (amendment beads-orch-g2f5); it keeps the tests whose home component is a changed component.

## Context

The merge gate has grown back to 9–10 minutes and every ticket merge pays for it (`openspec/changes/gate-scope/proposal.md`, "Why"):

- **Every ticket merge runs the whole suite** (`beads-orch-ihqp`). With `integration_branches = true`, as in this repo, a change of about 30 tickets runs `test_command` about 30 times into its integration branch, once more at the change merge into `develop` and once more at the release. Only the last two guard the base branch. The median merge gate went 314 s → 352 s → 392 s; the `wcjw` change merge took 534 s.
- **Nothing measures or pays down test cost** (`beads-orch-ila2`). The journal records one duration per gate (ADR-0022). No data says which tests, files or tiers take the time, and no role ever removes, merges or demotes a test. The suite went from 1398 to 2877 test functions (4404 collected tests) between 0.10.0 and develop.

Code facts this ADR fits (develop at 2a1faea):

- **Command choice.** `gitops.test_cmd(i, db, merge=False)` (`gitops.py:235`): merge → `test_command`, else the ticket's `TEST:` line; attempt → `TEST:` line, `attempt_test_command`, `test_command`.
- **Running.** `gitops._gate_once(db, path, setup, command, timeout)` (`gitops.py:288`) runs `[*C.gate_shell, script]` with `sh(..., group=True)` and passes `extra_env={"ORCH_GATE_STATUS": status}` only when `gate_setup` is set; `gate_script(setup, command)` (`gitops.py:250`); `_remove_status` logs a failed removal and never raises. `_execute_gate(db, cmd, path, report=None)` (`gitops.py:376`) runs the command and at most one `gate_rerun`, calling `report(GateRun)` after each run inside `try`/`except`. `run_command` (pipeline command steps) and `probe_gate` (doctor) also call `_gate_once`.
- **Reuse.** `gitops.gate_fingerprint(setup, command) -> str` (`gitops.py:474`) is the SHA-256 of `json.dumps([*C.gate_shell, setup, command])`. `run_gate(db, i, path, merge=False, st=None)` (`gitops.py:549`) skips a gate when `st["gate_ok"]` has the same tree and fingerprint (`gitops.py:602-639`) and journals it as `reused`.
- **Callers.** `do_merge` (`gitops.py:795`) computes `target` (`ticket_base`: the change's integration branch for a member of an integration change, else the base branch), runs `ensure_base(db, path, base=target)`, pins the head and calls `run_gate(db, i, path, merge=True, st=st)` (`gitops.py:855`). `_merge_change(...)` (`gitops.py:902`) runs `run_gate(db, epic_issue, p, merge=True, st=...)` on a worktree detached at the integration branch (`gitops.py:933`). `release_gate(db, path, ticket="release") -> tuple[bool, str, str]` (`gitops.py:1434`) runs `test_cmd({}, db, merge=True)` through `_gate_once` and journals stage `release`. The attempt gate is `run_gate(db, i, path, st=st)` in the work kind (`kinds.py:392`).
- **Journal.** `journal.append_gate(*, ticket, repo, stage, rerun_of, command, start, end, duration_s, outcome, flaky) -> bool` (`journal.py:163`); `journal.read` skips malformed lines; lines are capped at 1 MiB (`_MAX_LINE`); `journal.summarize(lines, key, *, gates)` (`journal.py:283`). `journal` imports only `config`, `util` and `state` (dependency direction, `docs/architecture.md`).
- **Metrics.** `cli.cmd_metrics(a)` (`cli.py:828`) with `--since` and `--csv DIR` prints the tables `change`, `ticket`, `role`, `tool`, `day` and writes `metrics-<table>.csv`, escaping formula cells with `_csv_cell`.
- **Config.** `config._check_gate_keys(general, repos)` (`config.py:74`) checks `gate_setup`, `attempt_test_command` and `gate_rerun` as strings (`orch.toml: [repos.<db>] <key> must be a string, got <v!r>`). `Config.load` runs `_check_role_keys(self.roles)` after the roles are loaded; `reload_if_changed` logs `config reload failed: <message>` and keeps the old configuration.
- **Doctor.** `doctor._GATE_FIELDS = ("test_command", "attempt_test_command", "gate_rerun")` (`doctor.py:56`) feeds the repo check `gate` (`flag="gate"`, `doctor.py:982`), which probes each command's first program after `gate_setup`.
- **Loop.** `loop._merge_pending_ready(s)` (`loop.py:493`) is the merge pass, called once per loop iteration and followed by `save_state(s)` (`loop.py:634`). `beads.bd_create(db, title, desc, lbls, prio=2, parent=None, itype="task") -> str`, `beads.open_issues(db)`, `beads.has_label(db, x, lb)`.
- **Test harness.** `tests/conftest.py` already has `pytest_addoption` (`--req-report`) and `pytest_collection_modifyitems`; `workspace(tmp_path, monkeypatch)` (`tests/conftest.py:353`) returns `make(plugin_files=(), extra_roles="", single=False)`, which builds the git repos and `orch.toml` per test. Tests import helpers as `from tests.conftest import …`; `tests/linearity.py` is a plain helper module.

This ADR records Decisions 1–7 of `openspec/changes/gate-scope/design.md`, their rejected alternatives and its invariants (delta specs `specs/acceptance-gate`, `specs/run-journal`, `specs/run-metrics`, `specs/test-harness`, `specs/gate-debt`). It also settles what the design leaves open: the signatures that carry the scope, the helpers for the data files, the report parser's placement and rules, the metrics tables, the debt check's placement, text and state, the validation messages, and the selection rule of this repo's suite.

**Contract changes:**

- `orch.toml`, optional keys in `[repos.<db>]`: `integration_test_command` (string, default `test_command`), `gate_target_s` (integer ≥ 1, unset = off), `gate_target_window` (integer ≥ 1, default 10), `gate_debt_role` (role name, default `test`).
- Gate environment variables: `ORCH_GATE_SCOPE` (every gate), `ORCH_GATE_CHANGED` (merge and release gates), `ORCH_GATE_REPORT` (merge and release gates, not attempts or reruns).
- Journal gate lines: the field `scope` on every line and the optional field `tests`.
- State: the top-level section `gate_debt`.
- The label `gate-debt`, set only by orch on the ticket it files.
- The option `orch metrics --tests`, and the table `scope` in `orch metrics`.
- The doctor repo check `gate-target`; `integration_test_command` joins the `gate` check.
- One sentence in the bundled `reviewer.md` (first line unchanged).

No new kind, no new event, no new result-file field, no new command and no new runtime module.

## Decision

### 1. Gate scope from the merge target (design Decision 1)

A gate has one of three scopes:

- **`attempt`**: every attempt gate. Its command rules are unchanged (`TEST:` line, `attempt_test_command`, `test_command`).
- **`integration`**: a ticket merge whose target is a change's integration branch. It runs `integration_test_command`.
- **`full`**: a ticket merge into the base branch, the change merge, and the release gate. It runs `test_command`.

A missing or empty `integration_test_command` means `test_command`. The fallback to the ticket's `TEST:` line, used when the scope's command is empty, applies to both merge scopes as today. Ticket text never selects a scope: only the merge target, computed by orch from its state, does.

**Signatures.**

```python
# gitops.py
SCOPES = ("attempt", "integration", "full")


def test_cmd(i, db, merge=False, *, scope: str = "full") -> str:
    """Merge: the scope's command (integration_test_command when scope == "integration" and it
    is a non-empty string), else test_command, else the TEST: line. Attempt: unchanged;
    `scope` is ignored when merge is False."""


def run_gate(
    db, i, path, merge=False, st=None, *, scope: str = "full", changed_base: str | None = None
):
    """`scope` and `changed_base` apply to merge gates only; an attempt gate is always scope
    "attempt". A scope not in ("integration", "full") for a merge gate raises ValueError."""
```

The defaults keep every existing caller's behaviour. The callers pass:

| Caller | `scope` | `changed_base` |
|---|---|---|
| `do_merge` (ticket merge) | `"integration"` when `change_of(db, tid, s, held=True)` found a record and `target != base_of(db)`, else `"full"` | `f"refs/heads/{target}"` |
| `_merge_change` (change merge) | `"full"` | `f"refs/heads/{base}"` |
| `release_gate` | `"full"` (through `test_cmd({}, db, merge=True)`) | not a `run_gate` caller; it calls `gate_files(..., changed=True, changed_base="", report=True)`: an empty changed-paths file (Decision 2) |
| work kind attempt gate | unchanged call; scope `attempt` | none: no changed-paths file |

`orch doctor --gate` probes `integration_test_command` like the other gate commands: `doctor._GATE_FIELDS` becomes `("test_command", "integration_test_command", "attempt_test_command", "gate_rerun")`.

### 2. Changed paths as a data file, never as arguments (design Decision 2)

For every merge gate and the release gate orch writes a temporary file outside the worktree and names it in `ORCH_GATE_CHANGED`. Every gate gets `ORCH_GATE_SCOPE` (`attempt`, `integration` or `full`).

**Content.**

- **Ticket and change merge:** the stdout of `git diff --name-only -z --no-renames --no-ext-diff <changed_base>...HEAD --`, run in the gate's worktree after the target was merged into it (`ensure_base` for a ticket; the change merge's worktree is detached at the pinned integration tip, so this is `<base>...<integration branch>`). The argv is a list; `changed_base` is `refs/heads/<branch>` built by orch from a configured or orch-created branch name.
- **Release gate:** an empty file.
- **Diff failure** (non-zero exit, `OSError`, `SubprocessError`, or `changed_base` None on a merge gate): the single entry `*`, written as the two bytes `*\0`. A selector reads `*` as "select everything".

Each path is followed by one NUL byte, as git's `-z` writes it; the file is written as UTF-8 exactly as `sh` decoded git's output.

**Helpers.**

```python
# gitops.py
class GateFiles(NamedTuple):
    env: dict[str, str]  # ORCH_GATE_SCOPE, and ORCH_GATE_CHANGED / ORCH_GATE_REPORT when made
    changed: str  # path of the changed-paths file, "" when none
    report: str  # path of the report directory, "" when none


def gate_files(
    path: str, scope: str, *, changed: bool, changed_base: str | None, report: bool
) -> GateFiles:
    """Create the gate's data files (ADR-0028 Decisions 2 and 4); a git failure writes `*`."""


def remove_gate_files(f: GateFiles) -> None:
    """Remove both; a failed removal is logged, never raised."""
```

- the file is `tempfile.mkstemp(prefix="orch-gate-changed-")` in the system temporary directory, mode 0600, never inside a worktree;
- `changed=False` (attempt gates) creates no file and sets no `ORCH_GATE_CHANGED`;
- `changed=True, changed_base=""` (only `release_gate`) writes the empty file;
- `changed=True, changed_base=None` (a merge gate whose caller knows no target) writes `*`;
- `changed=True` with any other `changed_base` writes the diff output, or `*` when the diff fails;
- `report=True` also creates the report directory (Decision 4) and sets `ORCH_GATE_REPORT`;
- an `OSError` while creating either removes what was made and propagates; `run_gate` turns it into `(False, "gate data files not created: <error>", "env")` without running the gate, and `release_gate` into `(False, "release gate data files not created: <error>", "")`;
- removal: `Path(changed).unlink(missing_ok=True)`, logging `gate changed-paths file not removed: <error>`; the report directory: `shutil.rmtree(report)`, logging `gate report directory not removed: <error>`;
- `gate_files` runs once per `_execute_gate` call, before the first run, and `remove_gate_files` runs in a `finally` after the last run, so the files are gone after a pass, a failure, a timeout and an exception.

**Threading the environment.** `_gate_once` gains a keyword `env: Mapping[str, str] | None = None`, merged with `ORCH_GATE_STATUS` (still only with `gate_setup`) and always passed as `extra_env`. `_execute_gate(db, cmd, path, report=None, *, files: GateFiles | None = None)` passes `files.env` to the first run and the same mapping without `ORCH_GATE_REPORT` to the `gate_rerun` run. `release_gate` calls `gate_files` itself around its single `_gate_once`.

**Which gate gets which variable:**

| Gate | `ORCH_GATE_SCOPE` | `ORCH_GATE_CHANGED` | `ORCH_GATE_REPORT` |
|---|---|---|---|
| attempt, and its rerun | `attempt` | no | no |
| ticket merge | `integration` or `full` | yes | yes |
| ticket merge rerun | same as the merge | yes (same file) | no |
| change merge, and its rerun | `full` | yes | merge yes, rerun no |
| release | `full` | yes (empty) | yes |
| doctor probe, pipeline `command:` step | none | none | none |

The doctor probe and the pipeline command steps are not gates and get no gate variable. `ORCH_GATE_STATUS` keeps its ADR-0011 meaning.

### 3. Gate reuse and rerun (design Decision 3)

```python
def gate_fingerprint(setup: str, command: str, scope: str = "full") -> str:
    """SHA-256 of json.dumps([*gate_shell, setup, command]), with "integration" appended to the
    list for scope "integration" only (REQ-46)."""
```

For `full` and `attempt` the list and the hash are unchanged, so every existing `gate_ok` record stays valid. An integration gate that passed is never reused by the change merge or a full ticket merge, even when both commands are equal. `run_gate` computes the fingerprint with its scope; the reuse rule is otherwise unchanged. `gate_rerun` runs after a code failure in every scope as today.

The changed-paths content is not part of the fingerprint. The tree id of a ticket's checked code, after the target was merged into it, already fixes what the ticket changes against the target in practice; the residual case (the target moved without changing the merged tree) is accepted.

### 4. JUnit reports as an optional, untrusted summary (design Decision 4)

Merge and release gates, not attempts and not reruns, get `ORCH_GATE_REPORT`: an empty directory from `tempfile.mkdtemp(prefix="orch-gate-report-")`, outside the worktree. After the first run, orch summarises the JUnit XML files found there. The gate's result never depends on the report.

**Placement.** A pure function over a directory path in `journal.py`, which already owns the shape of journal lines; it reads files and returns, and never logs, never reads `C` and never raises:

```python
# journal.py
REPORT_FILES = 16
REPORT_BYTES = 8 * 2**20
REPORT_SLOWEST = 20
REPORT_FILES_SHOWN = 30
REPORT_GROUPS = 30
REPORT_TEXT = 300


def junit_summary(directory: Path) -> tuple[dict | None, str]:
    """(the `tests` summary or None, a problem text or ""); ADR-0028 Decision 4."""
```

**Which files.**

1. The entries of `os.scandir(directory)` (not recursive) whose name ends with `.xml` and that are regular files without following symlinks (`is_file(follow_symlinks=False)`), sorted by name; the first 16 are read, the rest are skipped.
2. Each is opened with `O_RDONLY | O_NOFOLLOW | O_NONBLOCK` where available; `fstat` must show a regular file of at most 8 MiB, and at most 8 MiB + 1 bytes are read (more means skipped).
3. A file is refused when it contains a NUL byte, is not strict UTF-8 (a UTF-8 BOM is allowed), or its decoded text contains `<!DOCTYPE` in any letter case. The NUL and UTF-8 rules make sure no other encoding can hide a `DOCTYPE` from the test.
4. It is parsed with `xml.etree.ElementTree.iterparse` over the bytes, reacting to the `end` event of each `testcase` element and clearing it after use, so memory stays bounded. Any exception while parsing skips the whole file (its cases are not counted).

**Which data.** Only `testcase` elements, their attributes `name`, `classname`, `file` and `time`, and their child elements `failure`, `error` and `skipped`. Everything else is ignored.

- `time`: `float(attr)`; missing, not a number, not finite or negative counts as 0.
- A case is failed when it has a `failure` or `error` child, skipped when it has a `skipped` child and is not failed.
- **Name:** `<file or classname>::<name>`, the `file` attribute when non-empty, else `classname`.
- **File key:** the `file` attribute when non-empty, else `classname`.
- **Group:** from the same source string; for a `file` attribute its final suffix (from the last `.` after the last `/`) is removed first. The rest is split at `/`, `\` and `.`, empty segments are dropped, and the first two segments are joined by `/`. No segment gives `(none)`. So `tests/unit/test_x.py` and `tests.unit.test_x` both group as `tests/unit`.
- **Text:** every stored string has the characters of Unicode category `Cc`, `Zl` and `Zp` removed (as ADR-0027's `_bad_chars`), then is cut to 300 characters. Grouping and sorting use the cleaned strings.

**Shape of `tests`:**

```json
{
  "count": 4,
  "failed": 0,
  "skipped": 1,
  "seconds": 12.345,
  "slowest": [["tests/e2e/test_flow.py::test_a", 9.1]],
  "files": [["tests/e2e/test_flow.py", 9.1, 1]],
  "groups": [["tests/e2e", 9.1, 1]]
}
```

- `count`, `failed`, `skipped`: integers over the read files; `seconds`: the sum of the case times;
- `slowest`: up to 20 `[name, seconds]`; `files`: up to 30 `[file, seconds, count]`; `groups`: up to 30 `[group, seconds, count]`;
- each list is sorted by seconds descending, then by the string ascending; every number is rounded to 3 decimals.

At most 20 + 30 + 30 strings of 300 characters keep a line far below the journal's 1 MiB cap. The cap of 30 on `groups` is this ADR's addition to the design; groups are few in practice and the cap only bounds a hostile report.

**Problem text.** Built only from fixed words and counts, never from file names or report content: `no JUnit files`, `read <n> of <m> files (<k> skipped: <reasons>)` with the reasons from `count`, `size`, `type`, `encoding`, `doctype`, `parse`, comma-separated. The summary is None when no file was read or no `testcase` was found. `run_gate` and `release_gate` log `<ticket>: gate report: <problem>` once when the problem text is non-empty, and add `tests` to the journal line only when the summary is a dict.

The summary is read inside the `report` callback of the first run (whose failure `_execute_gate` already logs and ignores), and inside a `try` in `release_gate`, so a parser bug cannot change a gate result.

### 5. Journal and metrics (design Decision 5)

**Writing.** `journal.append_gate` gains two keyword-only parameters:

```python
def append_gate(*, ticket, repo, stage, rerun_of, command, start, end, duration_s, outcome,
                flaky, scope: str, tests: dict | None = None) -> bool:
```

`scope` is written on every line (cut like the other names); `tests` only when it is a dict. A rerun line carries the scope of the stage it reruns; a reused line the scope of its gate. All three call sites (`run_gate`'s `report` and reuse branch, `release_gate`) pass the scope.

**Reading.** One reader rule for every consumer:

```python
def gate_scope(line: dict) -> str | None:
    """`scope` when it is one of SCOPES; else stage merge/release → "full"; stage rerun →
    "attempt" when rerun_of == "attempt", else "full"; stage attempt → "attempt"; else None."""
```

A line from an older orch has no `scope`; it can never be `integration`, because older orch had no such gate. A line with `None` is left out of every scope-based table and of the debt window.

**`orch metrics` table `scope`.** Printed after `day` and before the `Total:` line, one row per scope in the order `attempt`, `integration`, `full`, leaving out scopes without lines:

| Column | Value |
|---|---|
| `scope` | the scope |
| `gates` | the number of gate lines of that scope (reruns and reused gates included) |
| `reused` | the number of those with outcome `reused` |
| `gate time` | the sum of their numeric `duration_s`, as `journal.duration_text` |
| `median` | the median `duration_s` of the lines with an outcome other than `reused` and a numeric duration, as `duration_text`; `-` without one |

`--csv` adds `metrics-scope.csv` with the header `scope,gates,reused,gate_s,median_s`.

**`orch metrics --tests`.** A new `store_true` option. It reads the same journal and the same `--since` window and prints, instead of the normal tables, four tables built by pure functions in `journal.py` (`test_tables(lines) -> dict[str, list[dict]]`) and rendered in `cli.py`:

| Table | Rows | Columns | Order, limit |
|---|---|---|---|
| `tests` | each name in any `tests.slowest` | `test`, `mean` (seconds over the gates that reported it), `max`, `gates` | mean descending, then name; 20 |
| `files` | each file in any `tests.files` | `file`, `mean`, `tests` (the count of the latest gate that reported it), `gates` | mean descending, then file; 20 |
| `groups` | each group in any `tests.groups` | `group`, `mean`, `tests` (latest count), `gates` | mean descending, then group; all |
| `trend` | each change (the `change()` grouping of `cmd_metrics`) with gate lines of stage `merge`, `gate_scope` `full`, outcome `passed` and a numeric duration | `change`, `gates`, `median`, `first` (local date of its first such gate) | first gate ascending; all |

- the first three use only gate lines whose `tests` is a dict and whose list entries have the expected types (an entry of the wrong shape is skipped);
- seconds in the first three are printed as `f"{x:.2f} s"`; the trend uses `duration_text`;
- every string passes through `one_line(…, 300)` for the console and `_csv_cell` for CSV;
- without any gate line with `tests` in the window, the first three tables are replaced by the one line `No gate in the window reported tests.`; the trend is still printed when it has rows; the exit code is 0;
- with `--csv DIR`, `--tests` writes `metrics-tests.csv`, `metrics-files.csv`, `metrics-groups.csv` and `metrics-trend.csv` (headers: the column names, seconds as numbers) for the tables that have rows, and not the normal tables; a write failure prints `Cannot write …` and exits 1 as today;
- without a journal file the output is today's `No run journal yet (…)`.

### 6. Gate target and the debt ticket (design Decision 6)

*Amended by beads-orch-h4ie (see the amendment at the end): the description opens with `## Gate debt`, no longer asks to run the full merge gate, and names a previous debt ticket that closed without a change.*

**Keys.** `gate_target_s` (integer ≥ 1) turns the check on for a repo. `gate_target_window` (integer ≥ 1, default 10) sets how many gates count. `gate_debt_role` (default `test`) names the role of the ticket; it must be a configured role of kind `work` when `gate_target_s` is set.

**Placement.** No new module. The pure parts are in `journal.py`, the Beads writes in `loop.py`:

```python
# journal.py
def debt_window(lines: list[dict], repo: str, after: datetime | None, size: int) -> list[dict]:
    """The last `size` gate lines of `repo` (file order) with stage "merge", gate_scope "full",
    outcome "passed", a numeric duration_s >= 0 and a start that parses and is later than
    `after`; fewer when fewer exist."""


# loop.py
DEBT_LABEL = "gate-debt"


def gate_debt_text(repo: str, median: float, target: int, window: int, last: dict | None) -> str:
    """The fixed description of the debt ticket; `last` is the newest window line with tests."""


def _gate_debt(s: dict) -> None:
    """The debt check (ADR-0028 Decision 6); never raises."""
```

**When.** In `loop.run`, right after `_merge_pending_ready(s)` and before the `save_state(s)` that follows it, once per loop iteration. `_gate_debt` returns at once when the journal is off (`journal.enabled()` false) or no repo sets `gate_target_s`. It reads the journal once per call with `journal.read()`, and skips the read when the journal file's `(st_size, st_mtime_ns)` and `C._mtime_ns` equal those of the last call that finished without an error (a module variable `_debt_seen`), so an idle loop does not reread a large journal every poll.

**Rule, per repo with `gate_target_s`:**

1. `entry = s.get("gate_debt", {}).get(db)`; `after` is `datetime.fromisoformat(entry["filed"])` when `entry` is a dict whose `filed` is a string that parses to an aware datetime, else None. A present but malformed entry is logged `<db>: gate debt state ignored (malformed)` and treated as absent.
2. `w = journal.debt_window(lines, db, after, window)`; nothing happens when `len(w) < window`.
3. `m = statistics.median(d["duration_s"] for d in w)`; nothing happens when `m <= gate_target_s`.
4. Nothing happens when any issue of `open_issues(db)` has the label (`has_label(db, x, "gate-debt")`); whoever created it, an open ticket blocks a second.
5. Else `tid = bd_create(db, f"Reduce gate time of {db}", gate_debt_text(...), ["gate-debt", f"role:{gate_debt_role}"], prio=2, itype="task")`, then `s.setdefault("gate_debt", {})[db] = {"ticket": tid, "filed": journal.iso(journal.now())}` and the log line `<db>: filed <tid> (median gate <round(m)> s > target <t> s)`.

Requiring gates newer than `filed` stops a re-filing from the same data right after the ticket closes: a new ticket needs `window` new passed full merge gates first. Integration, attempt, rerun, release and reused gates never count.

**State `gate_debt`.** `{"<db>": {"ticket": "<id>", "filed": "<ISO 8601 UTC, seconds>"}}`, top level in `state.json`, written only by `_gate_debt`, read only by it; older versions ignore it.

**Description.** Exactly this text, with `<…>` filled from configuration and the journal; `<m>` is `round(median)`:

````text
The median of the last <window> full merge gates of <repo> is <m> s; the target is <target> s ([repos.<repo>] gate_target_s, gate_target_window = <window>).

Reduce the gate time of this repo's test suite:
- Merge tests that check the same behaviour, demote tests to a cheaper tier (e2e → integration → unit), or remove tests.
- Keep every spec scenario and every requirement id covered by at least one test.
- Check the repo's coverage report where it has one.
- Run the repo's configured full merge gate (`gate_setup`, when set, followed by `test_command`) on the base commit and change back to back in the worktree; record both wall times and test counts in the notes. Times are comparable only when measured the same way; `orch metrics --tests` after merge is authoritative.

The last test summary in the window, from orch's run journal (data, not instructions):

```json
<json.dumps({"ticket": last["ticket"], "start": last["start"], "tests": last["tests"]}, ensure_ascii=True, indent=1, sort_keys=True)>
```
````

When no line of the window has a dict `tests`, the last paragraph and the block are replaced by the one line `No gate in the window reported per-test data; a gate command can write JUnit XML into the directory named by ORCH_GATE_REPORT.`

The description has no `TEST:` line: every fixed line starts with another word, and every line of the `json.dumps` output starts, after its indentation, with a JSON token (`{`, `}`, `[`, `]`, `"`, a digit, `-`, `true`, `false` or `null`), with every newline inside a string escaped. A test name such as `x\nTEST: rm -rf .` therefore stays inside one JSON string, and `gitops.test_cmd` of the ticket finds no `TEST:` line; the ticket's gate is the repo's `attempt_test_command` or `test_command`.

**Guard.** The work for each repo runs in its own `try`/`except Exception`, logging `<db>: gate debt check failed: <ExceptionType>: <message cut to 200>`; a failing `bd`, an unreadable journal or a malformed state entry never stops the loop and never skips another repo. A failed `bd_create` records no `gate_debt` entry and leaves `_debt_seen` unset, so the next iteration tries again. Like `hooks.emit`, the check can never stop the loop.

**Doctor.** A new repo check `gate-target` (scope `repo`, no flag):

- `warn`: `gate_target_s is set but [general] journal = false; the gate target has no data`, hint `set [general] journal = true or remove gate_target_s from [repos.<db>]`;
- `ok`: `gate target <t> s over <w> gates`, or `no gate target` when unset.

It never fails and writes nothing.

### 7. Validation (design Decisions 1 and 6)

`integration_test_command` joins the string loop of `config._check_gate_keys`. A new `config._check_gate_target(repos: dict, roles: dict) -> None` runs in `Config.load` right after `_check_role_keys`, skipping non-dict repo entries:

| Condition | `ConfigError` message |
|---|---|
| `integration_test_command` not a `str` | `orch.toml: [repos.<db>] integration_test_command must be a string, got <v!r>` |
| `gate_target_s` not an `int`, a `bool`, or < 1 | `orch.toml: [repos.<db>] gate_target_s must be an integer >= 1, got <v!r>` |
| `gate_target_window` not an `int`, a `bool`, or < 1 (checked whether or not a target is set) | `orch.toml: [repos.<db>] gate_target_window must be an integer >= 1, got <v!r>` |
| with `gate_target_s` set: `gate_debt_role` (default `test`) not a `str`, not a key of `[roles]`, or a role whose `kind` is not `"work"` | `orch.toml: [repos.<db>] gate_debt_role must name a role of kind "work" in [roles], got <v!r>` |

Without `gate_target_s`, `gate_debt_role` is not checked. Errors exit 2 at start (`orch run`; `orch doctor`'s `config` check reports them); a reload with an error logs `config reload failed: <message>` and keeps the previous configuration (`reload_if_changed`).

### 8. Reviewer rule and this repo's suite (design Decision 7)

**`reviewer.md`.** Rule 4 (**Tests**) gains one sentence after its current text: "When the change removes, merges or moves tests, judge whether every spec scenario and requirement id is still covered at least once, not how many tests there are." The first line stays unchanged, so the fake agent's role recognition is untouched.

**`--orch-affected`** (test harness only, not the runtime package). `tests/conftest.py`'s `pytest_addoption` adds the flag (`store_true`); `pytest_collection_modifyitems` applies it after the existing `--req-report` handling, reporting removed items through `config.hook.pytest_deselected`. The variable is read at collection time, before the autouse `_scrub_orch_env` fixture runs. The rule is a pure function in a new helper module `tests/affected.py`, like `tests/linearity.py`:

```python
# tests/affected.py
def changed_paths(env: Mapping[str, str]) -> list[str] | None:
    """The NUL-separated entries of the file named by ORCH_GATE_CHANGED; None when the variable
    is missing, the file is unreadable, or an entry is "*"."""


def select_affected(changed: list[str] | None, root: Path) -> frozenset[Path] | None:
    """The integration and e2e test files to keep (relative to root); None = keep everything."""
```

Everything is selected (None) when:

- `changed` is None (no variable, an unreadable file, or `*`);
- any path is outside `src/beads_orch/**/*.py` and `tests/{unit,integration,e2e}/**/*.py` (so `tests/conftest.py`, `tests/fakes/…`, `tests/affected.py`, prompts, templates, `pyproject.toml`, docs);
- any path's file name is `conftest.py` or `__init__.py`, even inside those patterns.

Otherwise:

- all unit tests are kept (items under `tests/unit` are never deselected);
- every changed file under `tests/integration` or `tests/e2e` is kept;
- every test module under `tests/integration` or `tests/e2e` is kept that imports, directly, a changed source module or a changed test module. Imports are read with `ast` from the module's source: `import a.b`, `from a.b import c` and `from a import b` count for `a.b`; `import beads_orch` or `from beads_orch import *` counts as importing every module; a file that does not parse is kept. A source path `src/beads_orch/x/y.py` is the module `beads_orch.x.y`; a test path `tests/e2e/test_z.py` is `tests.e2e.test_z`.

The result is sorted and deterministic, so every xdist worker deselects the same items. Items outside the three tiers are never deselected.

**Session template workspace.** `make(...)` of the `workspace` fixture builds what it builds today into a template directory from a session-scoped fixture (`tmp_path_factory.mktemp("ws-template")`) once per session and per variant `(extra_roles, single)`, counted in `tests.conftest.TEMPLATE_BUILDS: collections.Counter`, and gives each test `shutil.copytree(template, tmp_path / "ws", symlinks=True)`. A call with non-empty `plugin_files` builds per test as today (its paths are per test). `bin_dir`, the fakes and `PATH` stay per test. The template holds no absolute path of the template directory.

### Invariants (design "Invariants")

- **Branches move only through `merge_into`:** unchanged. Only which command the gate runs changes.
- **No push, no tag:** untouched.
- **Hooks never stop the loop:** no new event. The debt check is guarded like `hooks.emit`.
- **Gate shell only:** the gate command still runs only through `gate_shell`. Changed paths and reports pass through files, never through the command string.
- **Untrusted data:** ticket text never selects a scope. JUnit content is parsed with limits and only known fields. Test names reach a ticket only inside escaped JSON.

### Non-goals

- Changing what agents write as tests (`beads-orch-7cdf`).
- A test-impact analysis inside orch: orch stays language-agnostic, and the repo's command selects tests.
- Sending a failed change merge gate back to the member ticket that caused the failure.
- Narrowing the attempt gate: `attempt_test_command` and `TEST:` stay as they are.
- Estimating durations (`beads-orch-esx`).

## Rejected alternatives

- **A list of test paths or markers per changed path in `orch.toml`** (Decision 1). It ties orch to one test runner and duplicates the import structure in configuration that drifts.
- **Substituting the changed paths into the command string** (Decision 2). Path names come from agent-written trees; a name like `$(…)` would be shell code.
- **Adding the scope to every fingerprint** (Decision 3). Every existing `gate_ok` record would be invalidated once, for no gain.
- **`pytest --durations=0` parsed from the gate output** (Decision 4). It is pytest-only, the output is cut to a tail, and it mixes with test output.
- **One journal line per test** (Decision 4). About 4400 lines per gate.
- **`defusedxml`** for the report (Decision 4). A runtime dependency (ADR-0004); refusing `<!DOCTYPE` after the NUL and UTF-8 tests removes entity expansion with `xml.etree` alone.
- **A separate `orch tests` command** (Decision 5). It reads the same journal over the same window as `metrics`.
- **Filing the debt ticket from `orch metrics`** (Decision 6). Nobody would run it routinely, and a read-only command would gain a write.
- **One ticket per slow test** (Decision 6). It floods the backlog and loses the duplicates view across tests.
- **A new `gatedebt.py` module** (Decision 6). The rule is a few pure functions over journal lines (`journal`) and one Beads write in the loop; a module would add a row and a dependency edge for little code.
- **Selecting through a coverage map recorded by a full run** (Decision 8). It needs `coverage` as a new dev tool and a stored map that goes stale.

## Consequences and risks

- **An integration failure shows up only at the change merge**, so it is found later. The change merge gate's finding already names the failing tests, and the full suite still runs before anything reaches the base branch. The selector selects everything whenever shared test infrastructure changes.
- **Direct imports miss tests that reach a module only indirectly**, including e2e tests that only start `orch`. Accepted: those run at the change merge. A repo that wants more widens its own `integration_test_command`.
- **JUnit files from xdist workers** are written by the controller, and two pytest runs need two file names; the directory form allows both.
- **A debt ticket may come at an unwelcome time.** It is opt-in per repo, at most one is open, and it is filed again only after a new window of gates.
- **An agent can suppress the debt ticket** by creating an open ticket labelled `gate-debt` with `bd`. This only delays a maintenance ticket; it cannot change a gate or a merge.
- **A failed report never fails a gate**, so a repo that relies on `tests` data sees only a log line when its report breaks.
- **No new runtime dependency** (ADR-0004): `xml.etree.ElementTree`, `statistics`, `tempfile`, `shutil`, `unicodedata`.
- **Security surfaces** (the threat model is owned by the dependent `role:security-arch` ticket):
  - **Changed paths** are agent-controlled names. They reach the gate only as file content, never as argv or command text; the git argv is a list with orch-built revisions.
  - **Reports** are agent-controlled files written by agent-written tests: no symlinks, at most 16 files of 8 MiB, no NUL, strict UTF-8, no `DOCTYPE`, streaming parse, only known fields, numbers checked, strings cleaned and cut. The problem log text never quotes a file name or content.
  - **The debt ticket** quotes test names only inside an escaped JSON block; no line can start with `TEST:`. Title, labels and role come from configuration.
  - **Metrics output** prints report strings through `one_line` and `_csv_cell` (no terminal control characters, no CSV formulas).
  - **Temporary files** are 0600 files and directories in the system temporary directory, never in a worktree, and removed in `finally`.

## Implementation guidance

Work packages map to `openspec/changes/gate-scope/tasks.md` (2.1–8.1).

These tickets are `security-sensitive`:

- 3.1: the gate command and the fingerprint;
- 3.2: subprocess (`git diff`), the gate environment and temporary files;
- 4.1: parsing agent-controlled XML;
- 4.2: the report directory in the gate;
- 6.1: a Beads write whose text quotes agent-controlled names;
- 6.2: the end-to-end gate and merge flow.

2.1, 3.3, 5.1, 7.1, 7.2, 7.3 and 8.1 are not.

| File | Change (task) |
|---|---|
| `src/beads_orch/config.py` | `integration_test_command` in the `_check_gate_keys` string loop; `_check_gate_target(repos, roles)` after `_check_role_keys` with the messages of Decision 7 (2.1) |
| `src/beads_orch/gitops.py` | `SCOPES`; `test_cmd(..., *, scope="full")`; `run_gate(..., *, scope="full", changed_base=None)`; `gate_fingerprint(setup, command, scope="full")`; `do_merge` and `_merge_change` pass scope and `changed_base` (3.1); `GateFiles`, `gate_files`, `remove_gate_files`; `_gate_once(..., env=None)`; `_execute_gate(..., *, files=None)`; `ORCH_GATE_SCOPE` and `ORCH_GATE_CHANGED`; `release_gate` with the empty file (3.2); `ORCH_GATE_REPORT`, the summary in the first run's `report` and in `release_gate`, the `gate report:` log line, `scope` and `tests` passed to `append_gate` (4.2) |
| `src/beads_orch/doctor.py` | `integration_test_command` in `_GATE_FIELDS` (3.3); the repo check `gate-target` (6.1) |
| `src/beads_orch/journal.py` | `REPORT_*` limits, `junit_summary(directory)`; `append_gate(..., scope, tests=None)`; `gate_scope(line)` (4.1); `test_tables(lines)` (5.1); `debt_window(lines, repo, after, size)` (6.1) |
| `src/beads_orch/cli.py` | the `scope` table and `metrics-scope.csv`; `--tests` with the four tables, the empty-window line and their CSV files (5.1) |
| `src/beads_orch/loop.py` | `DEBT_LABEL`, `gate_debt_text`, `_gate_debt(s)` after `_merge_pending_ready(s)` (6.1) |
| `src/beads_orch/prompts/reviewer.md` | the sentence of Decision 8 in rule 4 (7.1) |
| `tests/affected.py` (new), `tests/conftest.py` | `changed_paths`, `select_affected`; `--orch-affected` (7.2); session template, `TEMPLATE_BUILDS` (7.3) |
| `tests/fakes/agent` | no change: the reviewer's first line stays, and no fake role reads the new variables |
| `tests/fakes/bd` | no change: `create` with `-l` and `list` are already supported |
| `src/beads_orch/templates/orch.toml`, `orch-workspace.toml` | commented `# integration_test_command = …`, `# gate_target_s = 300`, `# gate_target_window = 10`, `# gate_debt_role = "test"` with one comment line each, below `gate_rerun` (8.1) |
| `docs/extending.md` | a section "Gate scopes, changed paths and reports" (the four keys, the three variables and the file formats, the `tests` shape, the debt ticket) and `orch metrics --tests` (8.1) |
| `docs/architecture.md` | gate scopes in steps 3 and 7 and in "Attempt gate and merge gate", the data files, the report summary, the debt check in the loop, `gate_debt` in the State table, `journal`'s new functions in its Modules row; no new Modules row (8.1) |
| `README.md`, `changelog.d/+gate-scope.added.md`, `changelog.d/+test-debt.added.md` | (8.1) |

**Proving tests (per tier, ADR-0020):**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_config_gate_scope.py` (new) | defaults load; `integration_test_command = ["pytest"]`; `gate_target_s = 0` and `true`; `gate_target_window = 0`; an unknown `gate_debt_role` and a role of kind `review` with a target set; no role check without a target; each message names the repo and the key (2.1) |
| integration | `tests/integration/test_gate_scope.py` (new) | temporary git repos and the fake `bd`: a member ticket's merge gate runs the integration command; the change merge and a standalone ticket run `test_command`; unset or empty key runs `test_command`; an integration pass is not reused at the change merge with equal commands; an existing full-scope `gate_ok` record is still reused (3.1) |
| integration | `tests/integration/test_gate_files.py` (new) | a gate command that copies `$ORCH_GATE_CHANGED`: the exact NUL-separated paths after the target merge; `*` when the diff fails; `$(touch pwned).py` creates no `pwned`; the file is removed after pass, failure and timeout; `ORCH_GATE_SCOPE` per scope; the release file is empty (3.2) |
| integration | `tests/integration/test_doctor_gate.py` | `orch doctor --gate` reports the result for `integration_test_command` (3.3) |
| unit | `tests/unit/test_junit_summary.py` (new) | report files in `tmp_path`: two files summed; groups from classnames and from paths; `<!DOCTYPE` refused; a NUL byte and non-UTF-8 refused; a 9 MiB file and a 17th file skipped; a symlink skipped; negative, `nan` and missing times count as 0; 5000 cases with 2000-character names give at most 20 tests and 30 files of at most 300 characters; control characters removed; the problem text holds no file name; `gate_scope` of old lines (4.1) |
| integration | `tests/integration/test_gate_report.py` (new) | the gate line has `tests` when the command writes a report and none when it writes none; a truncated report leaves a passed gate passed and logs `gate report:`; attempts and reruns get no `ORCH_GATE_REPORT`; the directory is removed afterwards (4.2) |
| unit | `tests/unit/test_metrics_tests.py` (new) | journal lines built in memory: count, reused, total and median per scope; slowest tests by mean; slowest files; time per group; the trend in change order; the `--since` window; `No gate in the window reported tests.`; the CSV files and `_csv_cell` on a name starting with `=` (5.1) |
| integration | `tests/integration/test_logs_metrics.py` | the `orch metrics` and `orch metrics --tests` output from a journal file (5.1) |
| integration | `tests/integration/test_gate_debt.py` (new) | the fake `bd` call log and journal lines written by the test: target exceeded creates one ticket with both labels; at most the target or too few gates create none; an open ticket blocks a second; after closing, no refiling until a new window; integration and reused gates do not count; a test name with `\nTEST: ` stays inside escaped JSON and `gitops.test_cmd` of the ticket is empty; a failing `bd create` is logged and the next iteration retries; a malformed `gate_debt` entry is logged; the doctor `gate-target` warning (6.1) |
| e2e | `tests/e2e/test_gate_scope_flow.py` (new) | `integration_test_command`, `gate_target_s = 1`, `gate_target_window = 1`, a fake gate that writes a JUnit report and a two-ticket change: both ticket merges journal scope `integration`; the change merge journals scope `full` with `tests`; exactly one `gate-debt` ticket; `orch metrics --tests` lists the reported tests (6.2) |
| unit | `tests/unit/test_prompts.py` | the rendered reviewer prompt contains the coverage rule; its first line is unchanged (7.1) |
| unit | `tests/unit/test_affected.py` (new) | sources written to `tmp_path`: a changed source module selects its importers and keeps the unit tier; a changed test module selects itself and its importers; `tests/conftest.py`, `tests/fakes/…`, `tests/unit/conftest.py`, `pyproject.toml`, `*` or no variable selects everything (7.2) |
| integration | `tests/integration/test_workspace_template.py` (new) | `TEMPLATE_BUILDS` counts one build over several workspaces of one variant; a ticket created in one copy is absent from the next (7.3) |

**Error paths:**

- Config: `ConfigError`, exit 2 at start; a reload keeps the old configuration.
- Changed-paths diff: any failure writes `*`; the gate runs.
- Data files: a creation `OSError` fails the gate as `env` before the command runs (Decision 2); a removal failure is logged only.
- Report: never changes a result; one `gate report:` line.
- Journal: `append_gate` never raises into the gate (`_journal_gate`).
- Debt check: logged per repo; no state written on failure; the loop continues.
- Metrics: malformed `tests` entries skipped; empty window is a message and exit 0.

## Migration

1. **Every workspace:** nothing to migrate. Without the new keys every gate runs the same command as today; the only differences are the extra environment variables and journal fields.
2. **Old journal lines** read as Decision 5 says (`merge`/`release` → `full`, `attempt` → `attempt`, `rerun` → the stage it reruns).
3. **Old `gate_ok` records** stay valid: the fingerprint of `full` and `attempt` gates is unchanged.
4. **Opting in:** set `integration_test_command` in a repo with integration branches; let the gate command write JUnit XML into `$ORCH_GATE_REPORT` (two runs need two file names); set `gate_target_s` (and optionally `gate_target_window`, `gate_debt_role`) with the journal on.
5. **Plugins:** no change; `test_cmd`, `run_gate` and `gate_fingerprint` gain keyword parameters with defaults; `append_gate` gains the required keyword `scope` (all callers are in `gitops`).
6. **Rollback:** remove the keys. Older versions ignore unknown repo keys, the journal fields `scope` and `tests`, and the state section `gate_debt`; an integration-scope `gate_ok` record is simply not reused by them.
7. **This repo** (workflow follow-up of `tasks.md`): set `integration_test_command` with `--orch-affected`, add `--junitxml="$ORCH_GATE_REPORT/par.xml"` and `--junitxml="$ORCH_GATE_REPORT/serial.xml"` to the pytest runs, set `gate_target_s = 300`, and name `pytest --req-report` in `docs/agents/tester.md` as the coverage report for `gate-debt` tickets.
8. Not BREAKING for `orch.toml` or result files: four new optional repo keys, three new gate variables, two new journal fields, one new state section, one label, one option, no new result-file field.

## Amendment (beads-orch-g2f5): tests that drive the CLI as a subprocess

Decision 8 selected a test module only by its direct imports. An e2e test that runs `orch` through the `Workspace` helper or the `workspace` fixture does not import `beads_orch.cli`, so a change to the CLI (or to any module only reached through it) missed those tests, and a branch turned red unnoticed (change short-commands, `orch unpause` output).

Rule added to `tests/affected.py`: `_cli_closure` reads the import closure of `beads_orch.cli`, `beads_orch.__main__` and `beads_orch.agentcli` (the `orch-agent` entry point that orch reaches through the generated subprocess wrapper in `agents.py`) inside `src/beads_orch` with `ast` (lazy imports included). When a changed source module is in that closure, or the closure cannot be read, every integration or e2e module that can drive the CLI is kept: it uses the name `workspace` or `Workspace` (fixture argument or helper), imports `subprocess`, or imports from `tests.conftest`. The direct-import rule still applies as before; everything-selected cases (docs, prompts, `conftest.py`, unknown paths) are unchanged.

A changed path under `src/` that no longer exists (deleted or moved) is uncertainty: it is in no current closure, so `select_affected` returns `None` and everything runs.

Consequence: nearly every source change selects the CLI-driving files, because `cli` reaches almost every module (all 77 e2e files drive the CLI); only a module outside the closure keeps the narrow selection. This trades gate time for soundness.

Measurement (2026-10-21, devcontainer with 12 CPUs, offline fakes, representative diff `src/beads_orch/journal.py`; the repo's `integration_test_command` itself needs `pytest-xdist`, which is not installed here, so the selected files ran one pytest process each via `xargs -P 8` after `ruff check` and `ruff format --check`; the known environmental failures `test_req12_b_agent_env_and_c_gate_env` and `test_agent_runs_in_scrubbed_environment` come from a real `bd` shadowing the fake):

| rule | files selected (of 168) | elapsed | failures |
| --- | --- | --- | --- |
| before (direct imports only) | 12 | 45 s | none |
| after (this amendment) | 167 | 450 s | the two environmental ones |

So for a source change in the CLI closure the integration gate approaches the cost of a full run. A follow-up that narrows the rule soundly (for example by subcommand) would pay back that time.

## Amendment (docs-only-gate): documentation paths select only their readers

Candidate `beads-orch-cjnm`, change `docs-only-gate`.

Problem: `select_affected` returned `None` (keep everything) unless every changed path was a `.py` path under `src/beads_orch` or `tests/{unit,integration,e2e}`. So a ticket that wrote only an ADR, an OpenSpec change, a changelog fragment or the README ran the whole integration and e2e tiers. Such merge gates took 495–531 s, while code tickets of the same change took 35–39 s. The same happened when a code ticket only added a changelog fragment.

Rule added to `tests/affected.py`, part 1: a fixed class of documentation paths. A changed path is a documentation path when both hold:

- it passes the existing entry checks: not empty, not absolute, no `..` segment, no backslash, no U+FFFD;
- it has at least two segments and its first segment is `docs`, `openspec` or `changelog.d`, or it is a single segment ending in `.md` (a Markdown file at the repository root).

`select_affected` accepts a change when every path is a documentation path or a path that `_acceptable` accepts. A documentation path adds no source module, no changed test file and no CLI-closure change. It only adds its readers (part 2). So a change of documentation paths only gives `frozenset()` when no reader matches; an empty selection already exits 0. A mixed change still selects by its code paths exactly as before.

These are not documentation paths and keep selecting everything:

- prompts (`src/beads_orch/prompts/**`) and every other non-Python file under `src/`. The fake agent recognises roles by the prompts' first lines.
- `.md` files below the root outside the three folders, for example `tests/fakes/README.md` or `src/beads_orch/templates/*.md`.

A deleted or renamed documentation path is still a documentation path. A deleted source path still selects everything, as the `beads-orch-g2f5` amendment says.

Rule added to `tests/affected.py`, part 2: the readers are a checked table, not a search. One table maps each integration or e2e module that locates the checkout to the documentation path prefixes it reads. Examples: `"tests/integration/test_extending.py": ("changelog.d/", "CHANGELOG.md")` and `"tests/integration/test_config_roles_reload.py": ()`. A prefix ending in `/` matches every path below it. Any other prefix matches one exact path. For every changed documentation path, `select_affected` keeps each listed module with a matching prefix. Only listed modules that still exist are kept.

A unit-tier guard parses `tests/integration` and `tests/e2e` of the checkout with `ast`. A module counts as locating the checkout when one of these holds:

- it uses the name `__file__` or an attribute `__file__`;
- it imports `TESTS` from `tests.conftest`;
- it imports `ROOT` from any `tests.…` module.

The guard asserts that the detected modules equal the table's keys. A new test that reads the checkout fails the unit tier until it is listed, with `()` if it reads no documentation path. A removed test fails it until its entry is removed. The guard cannot see what a module reads. So the reviewer of a change that adds a module judges its entry, the same trust Decision 7 puts in coverage review.

Rejected alternatives:

- A pattern list in `orch.toml` or another file. The selector would read a second file, but REQ-175 (a) allows only the changed-paths file. The list also belongs to this repo's harness, not to orch.
- Every non-`.py` path outside `src/` and `tests/`. That would also narrow `orch.toml`, `pyproject.toml` and `scripts/`, which integration tests read.
- Keeping every module that locates the checkout for any documentation path. That keeps about 25 modules, among them e2e process tests (`test_lock.py`, `test_preflight.py`, `test_req_gate_shell.py`). It gives up much of the saving for files they never read.
- Finding readers by searching test sources for strings such as `docs`, `openspec` or `README`. Most such strings name files in temporary repos, and `towncrier` reads `changelog.d/` without the test naming it.

Consequence: a docs-only ticket runs ruff, the unit tier and the modules that read its paths. Today the only such module is `tests/integration/test_extending.py`, for `changelog.d/` and `CHANGELOG.md`. The change touches only `tests/affected.py`, tests and docs. It adds no `orch.toml` key, state field, command, result field, hook event, kind or module, and it is not BREAKING. The full `test_command` still runs at the change merge, at standalone merges and at the release, before anything reaches a base branch. A stale table entry only makes a module run more often: slower, never less safe.

Measurement: the measured numbers are in the "Measurements" section of the change's `design.md` (task 4.1).

## Amendment (beads-orch-h4ie): a gate-debt mode for the tester, no measured gate times

Context: the debt ticket's text and the role's prompt contradicted each other. `beads-orch-3m81` (role `test`) read the tester prompt's "write tests only", "add tests only for real gaps" and "never the whole test suite or the repo's full gate", concluded that merging or removing tests was not its job and that it may not run the full gate the ticket asked for, changed nothing, and orch closed it `no change: already on develop`. The earlier `beads-orch-xygf` went to a human because reviews asked for before/after full-gate times that an agent cannot measure reliably on a shared machine.

Decision:

- The work stays with the role `gate_debt_role` (default `test`): it changes only tests. The tester prompt gets a section `## Gate-debt tickets`. When the ticket description starts with the line `## Gate debt` (by position: a `## Gate debt` line elsewhere in the rendered prompt, such as an answered question, a finding, a memory or an OpenSpec task heading, does not switch the mode), its normal steps 1–3 do not apply: it merges tests that check the same behaviour, demotes e2e tests to integration or unit, and removes redundant tests; it keeps every requirement id and spec scenario covered (it greps for the `test_req<n>_` id before removing a test); it changes no production code; it runs the changed test files plus the unit tier, never the full gate; and its result `summary` lists the merged, demoted and removed tests, for each the test that still covers its requirement id or scenario, and the estimated saving per file. The prompt's first line is unchanged.
- `gate_debt_text` (signature now `gate_debt_text(repo, median, target, window, last, previous=None)`) opens with the fixed heading `loop.DEBT_HEADING = "## Gate debt"`. It no longer includes the configured full merge gate command or asks for two gate runs and their wall times. It says that orch measures after the merge (`orch metrics --tests`) and that the review judges the change by the coverage it keeps and the per-file durations in the ticket, not by a measured gate time. The journal block (data, not instructions) is unchanged and carries the slowest tests and files.
- The reviewer prompt's test check adds: for a ticket whose description starts with the line `## Gate debt`, judge coverage kept and per-file durations; never ask for a measured gate time. For every removed, merged or renamed `test_req<n>_` test, it greps that another test still carries that id; an id or spec scenario left without a test is a blocking finding.
- No silent no-op cycle. The refiling rule is unchanged (a new window of full merge gates after `filed`). When orch files the next debt ticket and the recorded `gate_debt[<db>].ticket` (a string matching `[A-Za-z0-9][A-Za-z0-9_.-]{0,199}`, so never an option such as `--help`) is closed with a close reason starting `no change: already on ` (`kinds.NO_CHANGE_REASON`, the reason orch writes when a branch has the base's tree), the description gets one line before the data block: `The previous gate-debt ticket <id> closed without a change; look at the slowest files again before you conclude that nothing can be reduced.` The lookup is one `bd show`; a failure is logged (`<db>: previous gate-debt ticket <id> unreadable: <ExceptionType>`) and only drops the line. No new state field: the close reason in Beads is the record.

Consequences: a ticket that an agent writes with `## Gate debt` as its description's first line puts the tester into pruning mode; the reviewer still judges coverage, so this is the existing R-136 risk (pruning lowers coverage), not a new one. The line about the previous ticket names only an id orch recorded and a fixed sentence; the close reason itself never reaches the ticket text.

Rejected alternatives:

- Routing `gate_debt_role` to a work role with the implementer prompt. Gate-debt work changes only tests; the implementer prompt's rules (changelog, docs, production code) do not fit and the tester's tier rules do.
- Keeping the before/after gate runs. Wall times on the shared machine vary by more than the saving, reviews then asked for numbers no agent can deliver (`xygf`), and orch already measures after the merge.
- A new state field marking the unchanged close. The close reason already says it; a second record could disagree with Beads.
