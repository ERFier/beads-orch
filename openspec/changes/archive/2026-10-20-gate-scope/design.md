# Design

## Context

- `gitops.test_cmd(i, db, merge=True)` returns the repo's `test_command`, else the ticket's `TEST:` line. `merge_ticket` calls `run_gate(..., merge=True)` with the ticket's merge target: the base branch, or the change's integration branch for a member of an integration change (ADR-0019). `_merge_change` runs the same merge gate on a detached worktree of the integration branch. `release_gate` runs `test_command` with stage `release` (ADR-0026).
- A passed gate is reused when the tree id and the fingerprint `sha256([*gate_shell, gate_setup, command])` match (ADR-0013 Decisions 2 and 6, REQ-46). `gate_rerun` runs once after a code failure.
- `_gate_once` already gives the gate shell one environment variable, `ORCH_GATE_STATUS`, which names a temporary file outside the worktree.
- `journal.append_gate` writes one line per gate run: ticket, repo, stage, rerun_of, command, start, end, duration_s, outcome, flaky (ADR-0022). `orch metrics` sums gate time per change, ticket and day.
- This repo's `test_command` runs ruff, then `pytest -n auto -m "not serial"`, then `pytest -m serial`. Its tests are in the tiers `tests/unit`, `tests/integration` and `tests/e2e` (ADR-0020), and `pytest --req-report` lists the REQ ids that have tests.

## Goals / Non-Goals

**Goals:**
- A change pays for the full suite once at its change merge, not once per ticket.
- Test cost is measured per test, file and group. A gate that grows past a target produces one ticket with the data.
- No change for a workspace that sets none of the new keys.

**Non-Goals:**
- Changing what agents write as tests (`beads-orch-7cdf`).
- A test-impact analysis inside orch. orch stays language-agnostic, and the repo's command selects tests.
- Sending a failed change merge gate back to the member ticket that caused the failure.
- Narrowing the attempt gate. `attempt_test_command` and `TEST:` stay as they are.

## Decisions

### 1. Gate scope from the merge target

A merge gate has one of two scopes:
- **`integration`**: a ticket merge whose target is an integration branch. It runs `integration_test_command`.
- **`full`**: a ticket merge into the base branch, the change merge, and the release gate. It runs `test_command`.

A missing or empty `integration_test_command` means `test_command`. The fallback to the ticket's `TEST:` line, used when `test_command` is empty, applies to both scopes as today. Attempt gates have the scope `attempt` and keep today's command rules. A non-string `integration_test_command` is a configuration error naming the repo and the key. `orch doctor --gate` runs it like the other gate commands.

*Alternative:* a list of test paths or markers per changed path in `orch.toml`. Rejected for two reasons: it ties orch to one test runner, and it duplicates the import structure in configuration that drifts.

### 2. Changed paths as a data file, never as arguments

For every merge gate orch writes a temporary file outside the worktree. The file holds the NUL-separated output of `git diff --name-only -z --no-renames <target>...HEAD`, taken after the target was merged into the branch. For the change merge it is `<base>...<integration branch>`. For the release gate it is empty. The gate shell gets:
- `ORCH_GATE_CHANGED` (the file's path);
- `ORCH_GATE_SCOPE` (`attempt`, `integration` or `full`).

orch removes the file after the run, and a failed removal is only logged. If the diff fails, the file holds the single entry `*`. A selector reads `*` as "select everything".

*Alternative:* substitute the paths into the command string. Rejected: path names come from agent-written trees, and a name like `$(…)` would be shell code.

### 3. Gate reuse and rerun

When the scope is `integration`, orch appends the scope name to the fingerprint's JSON list. For `full` and `attempt` the fingerprint stays as it is, so existing `gate_ok` records stay valid. An integration gate that passed is therefore never reused at the change merge, even when both commands are equal. `gate_rerun` stays unchanged for both scopes.

*Alternative:* add the scope to every fingerprint. Rejected: every existing record would be invalidated once, for no gain.

### 4. JUnit reports as an optional, untrusted summary

Merge and release gates (not attempts and not reruns) get `ORCH_GATE_REPORT`, an empty temporary directory outside the worktree. After the run, orch reads at most 16 regular files `*.xml` of at most 8 MiB each from it. It parses them with `xml.etree.ElementTree` and refuses any file that contains `<!DOCTYPE`. It uses only `testcase` elements and their attributes `name`, `classname`, `file` and `time`, and their child elements `failure`, `error` and `skipped`. A time that is not a finite non-negative number counts as 0.

From these orch builds the summary `tests`:
- `count`, `failed`, `skipped` and `seconds`;
- `slowest`: up to 20 `[name, seconds]`;
- `files`: up to 30 `[file, seconds, count]`, by time;
- `groups`: `[group, seconds, count]`.

The name is `<file or classname>::<name>`. The group is the first two path segments of the file, with `/` and `.` both counting as separators, so `tests/unit/test_x.py` and `tests.unit.test_x` both group as `tests/unit`. Strings are cut to 300 characters and control characters are removed. No report, an unreadable report or a refused report means no `tests` field and one log line. The gate's result never depends on the report.

*Alternative:* `pytest --durations=0` parsed from the gate output. Rejected: it is pytest-only, the output is cut to a tail, and it mixes with test output.

*Alternative:* one journal line per test. Rejected: about 4400 lines per gate.

### 5. Journal and metrics

Every gate line gets `scope`. A reader treats a line without `scope` as follows:
- stage `merge` or `release`: `full`;
- stage `rerun`: the scope of the stage it reruns;
- stage `attempt`: `attempt`.

`orch metrics` adds the table `scope`: the number of gates, the gate time, and the median of the non-reused gates.

`orch metrics --tests` replaces the normal tables with four:
- the 20 slowest tests, by mean time over the gates that reported them;
- the 20 slowest files;
- the time per group;
- per change, the median duration of its full merge gates, in order of the change's first gate.

Each table uses only the gate lines in the `--since` window. `--csv` writes these tables when given with `--tests`. Without reports the command says that no gate in the window reported tests.

*Alternative:* a separate `orch tests` command. Rejected: it reads the same journal over the same window as `metrics`.

### 6. Gate target and the debt ticket

`gate_target_s` (integer ≥ 1) turns the check on for a repo. `gate_target_window` (integer ≥ 1, default 10) sets how many gates count. `gate_debt_role` (default `test`) must name a configured role of kind `work` when `gate_target_s` is set. All three are validated at load.

After a merge pass, orch checks each repo with a target. It takes the last `gate_target_window` gate lines of that repo with:
- scope `full`;
- stage `merge`;
- outcome `passed`;
- a start after the repo's `gate_debt.filed` time.

When there are that many and their median exceeds the target, and the repo has no open ticket labelled `gate-debt`, orch creates one in that repo:
- type `task`, priority 2;
- labels `gate-debt` and `role:<gate_debt_role>`;
- title `Reduce gate time of <repo>`.

orch then records `gate_debt[<repo>] = {"ticket": id, "filed": now}`. Requiring gates newer than the last filing stops a re-filing from the same data right after the ticket closes.

The description is a fixed text from orch and has no `TEST:` line. It contains:
- the median, the target and the window;
- the pruning rules: merge, demote (e2e → integration → unit) or remove tests, keeping every spec scenario and requirement id covered at least once; check the repo's coverage report where it has one; report the gate time before and after;
- the data of the last report in the window, as a fenced JSON block written by `json.dumps`, so a test name can never start a line.

The check runs inside `try`/`except`, logs on failure and never stops the loop. With the journal off it does nothing. `orch doctor` warns when `gate_target_s` is set and `[general] journal = false`.

*Alternative:* file the ticket from `orch metrics`. Rejected: nobody would run it routinely, and a read-only command would gain a write.

*Alternative:* one ticket per slow test. Rejected: it floods the backlog and loses the duplicates view across tests.

### 7. Reviewer rule and this repo's suite

`reviewer.md` gains one sentence. When a change removes, merges or moves tests, the reviewer judges whether every spec scenario and requirement id is still covered, not how many tests there are. The first line stays the same.

`tests/conftest.py` gains `--orch-affected`. The option reads `ORCH_GATE_CHANGED` and decides as follows:
- Without the variable, with `*`, or with a changed path outside `src/beads_orch/**/*.py` and `tests/{unit,integration,e2e}/**/*.py`, every test is selected. Conftest files, fakes, prompts, templates and `pyproject.toml` all fall outside those patterns.
- Otherwise the selection is:
  - all unit tests;
  - every changed test file;
  - every integration or e2e test module that imports a changed `beads_orch` module directly, read with `ast` from the module's source.

The e2e `workspace` fixture builds the template workspace (git repos, fake `bd` database, `orch init`) once per session, then copies the tree per test.

*Alternative:* select through a coverage map recorded by a full run. Rejected: it needs `coverage` as a new dev tool and a stored map that goes stale.

### Invariants

- **Branches move only through `merge_into`:** unchanged. Only which command the gate runs changes.
- **No push, no tag:** untouched.
- **Hooks never stop the loop:** no new event. The debt check is guarded like `hooks.emit`.
- **Gate shell only:** the gate command still runs only through `gate_shell`. Changed paths and reports pass through files, never through the command string.
- **Untrusted data:** ticket text never selects a scope. JUnit content is parsed with limits and only known fields. Test names reach a ticket only inside escaped JSON.

## Risks / Trade-offs

- An integration failure shows up only at the change merge, so it is found later.
  - Mitigation: the change merge gate's finding already names the failing tests (acceptance-gate), and the full suite still runs before anything reaches the base branch.
  - The selector selects everything whenever shared test infrastructure changes.
- Direct imports miss tests that reach a module only indirectly, including e2e tests that only start `orch`. This is accepted: those tests run at the change merge. A repo that wants more can widen its own `integration_test_command`.
- JUnit files from xdist workers are written by the controller, and two pytest runs need two file names. The directory form allows that.
- A debt ticket may come at an unwelcome time. It is opt-in per repo, there is at most one open ticket, and it is filed again only after a new window of gates.

## Migration Plan

No migration is needed. Old journal lines read as described in Decision 5. Old `gate_ok` records stay valid. Rollback is removing the keys.

## Open Questions

None.
