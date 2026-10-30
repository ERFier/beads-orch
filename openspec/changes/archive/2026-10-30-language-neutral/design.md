# Design

## Context

The decisions rely on these facts (`src/beads_orch/cli.py`, `src/beads_orch/doctor.py`, `src/beads_orch/journal.py`, `src/beads_orch/gitops.py`, `src/beads_orch/prompts/planner.md`, `src/beads_orch/templates/`, `docs/extending.md`; ADR-0028, ADR-0029, ADR-0034, ADR-0061; 2026-10-30):

- **Gate data files.** Every gate gets `ORCH_GATE_SCOPE`. Merge and release gates get `ORCH_GATE_CHANGED` (NUL-separated changed paths, `*` for "everything", empty at release) and `ORCH_GATE_REPORT` (an empty directory). Attempt gates and reruns get neither. `test_command` runs as the attempt gate when a ticket has no `TEST:` line and the repo has no `attempt_test_command`.
- **The JUnit reader.** `journal.junit_summary` reads at most 16 `.xml` files of at most 8 MiB each, directly in the report directory. Without a file it logs `no JUnit files`. A gate line gets the field `tests` only when the report held a test case. A report never changes the gate result.
- **Who reads `tests`.** `orch metrics --tests`, the test budget (`journal.test_budget`: `added_tests`, `added_e2e` and `est_s` need `tests` on both gates), and the gate-debt ticket (it quotes the newest summary, or says that a gate can write JUnit).
- **Failing-test ids.** `gitops.finding_test_ids` takes at most 10 ids from pytest summary lines (`FAILED `, `ERROR `) of the gate output. JUnit is not used for it.
- **The doctor check `test-budget`** (`doctor._test_budget`, repo scope) returns `ok` without a budget; `warn` when the journal is off or `integration_branches` is not true; `ok` with the budget values otherwise. It never fails.
- **`orch init`.** `detect_gate` returns the first match of five rules. `cmd_init` fills `templates/orch.toml` through `string.Template.substitute`, so a literal `$` in that template must be written `$$`. It prints `Hint: set test_command in orch.toml.` when nothing matched.
- **Prompts.** The planner prompt's first line marks the role for the fake agent; the `TEST:` example sits in its ticket format (line 54). `tests/unit/test_prompts.py` and `tests/integration/test_prompts.py` assert that example text.
- **Affected tests.** `tests/affected.py` (this repo's pytest plugin, behind `--orch-affected`) reads `ORCH_GATE_CHANGED`. `docs/extending.md` already shows the safe bash reading of that file. Gate rules (ADR-0061) choose a stage's command when every changed path matches a glob.

Goals:
- A planner writes `TEST:` lines in the repo's own test runner.
- A user of Go, TypeScript, Rust or Java finds a working `test_command` with a JUnit report in the docs and templates.
- A user with a test budget learns from `orch doctor` that the budget gets no JUnit data.
- `orch init` writes a working gate for Rust, Maven and Gradle repos.

Non-goals:
- Failing-test ids from JUnit (backlog finding).
- A new configuration key.
- Running a pilot on a real repo inside this change.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the reserved ids REQ-379..REQ-382 (`orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index. The MODIFIED requirements "Gate detection" and "Planners write TEST lines as test selections" have no id and get none. The ADR number ADR-0078 is reserved.

| ID | Requirement | Capability |
|---|---|---|
| REQ-379 | `orch init` names the JUnit report | workspace-init |
| REQ-380 | Shipped gate examples name several languages | bundled-content |
| REQ-381 | The docs explain gates in other languages | acceptance-gate |
| REQ-382 | Doctor warns when a budgeted repo writes no JUnit report | test-budget |

## Decisions

### Decision 1: Examples for five runners, and the repo's runner first

The planner's `TEST:` format line becomes:

`TEST: <tests to run for this ticket in the repo's test runner, e.g. pytest tests/test_x.py, go test ./pkg/x/..., npx vitest run src/x.test.ts, cargo test x_, mvn -B test -Dtest=XTest; the repo's gate setup runs first; omit for documents-only tickets>`

The paragraph below it gets one sentence: use the runner of the repo's `test_command` (shown as `gate` in the repo overview), never a runner the repo does not use. The first line of the prompt is unchanged. No other bundled prompt names a runner.

`templates/orch.toml` replaces the comment `# set test_command to your acceptance gate (e.g. …)` with a short comment block: one example per runner (pytest, gotestsum or `go test`, Vitest, `cargo test`, Maven), the JUnit guard of Decision 2 on the runners that support it, and a pointer to the docs section. Every `$` in it is written `$$` for `string.Template`. `templates/orch-workspace.toml` keeps `pytest` for `my-app` and sets `my-lib` to `go test ./...`, with the same pointer in a comment. Both files must still load (workspace-init).

*Rejected:* **a placeholder such as `<your test runner> <file>`.** A planner model copies the shape of a concrete example more reliably, and several concrete examples show that the runner varies.

### Decision 2: JUnit recipes that also run without `ORCH_GATE_REPORT`

A new section "Gates in other languages" in `docs/extending.md`, after "Gate variables and files", holds one recipe per runner. Each recipe writes JUnit only when the variable is set, with POSIX parameter expansion, for example:

- `pytest ${ORCH_GATE_REPORT:+--junitxml="$ORCH_GATE_REPORT/pytest.xml"}`
- `gotestsum ${ORCH_GATE_REPORT:+--junitfile "$ORCH_GATE_REPORT/go.xml"} -- ./...`
- `npx vitest run ${ORCH_GATE_REPORT:+--reporter=default --reporter=junit --outputFile.junit="$ORCH_GATE_REPORT/vitest.xml"}`
- Jest with `jest-junit`: `JEST_JUNIT_OUTPUT_DIR="$ORCH_GATE_REPORT"` and `--reporters=default --reporters=jest-junit`, both only when the variable is set.
- cargo-nextest: a profile with `[profile.<name>.junit] path = …`, then a copy of the file into `$ORCH_GATE_REPORT` that keeps the test run's exit status.
- Maven Surefire and Gradle: the copy of `TEST-*.xml` from `target/surefire-reports` or `build/test-results/test`, also keeping the exit status, with the warning that they write one file per test class and orch reads at most 16 files.

The section also says:
- what needs the report and what does not (Context, "Who reads `tests`");
- the reader's limits, by link to "Gate variables and files";
- that failing-test ids in a finding come from pytest summary lines only; other runners get the output tail.

The task that writes the section checks each option against the runner's own documentation. It states the runner version it was checked against. The pilot (Workflow follow-up) runs one recipe for real.

The README "Gates" section gets one sentence that links to the new section.

*Rejected:*
- **`--junitxml="$ORCH_GATE_REPORT/x.xml"` without a guard,** as this repo's `orch.toml` does. It works only because this repo sets `attempt_test_command`. Without that key the attempt gate writes to `/x.xml`.
- **orch reading the runners' own report directories** (`target/surefire-reports`). That reads files inside the agent-written worktree and couples orch to runners.

### Decision 3: The doctor check `test-budget` looks for a JUnit sign

When a repo sets `test_budget_s` or `test_budget_e2e` and neither existing warning applies, `_test_budget` looks for a sign that the merge gate writes JUnit:

1. **Journal first.** It reads the journal with `journal.read` (the reader of `orch metrics`) and takes the repo's newest gate line with stage `merge`, scope `full`, outcome passed and no `rules` field. When there is one, its `tests` field decides: present means `ok`, missing means `warn`.
2. **Command text otherwise.** Without such a line, it checks whether `test_command`, `integration_test_command` or a `gate_rules` command of stage `integration` or `base` contains the text `ORCH_GATE_REPORT`. None means `warn`.

The `warn` line names the repo and the source (`the newest full merge gate wrote no JUnit report` or `no merge gate command names ORCH_GATE_REPORT`). Its hint names the docs section. A gate that writes through a script (`make test`) without naming the variable gets a warning only until its first passed full merge gate with a report. The check never fails, writes nothing, and treats an unreadable journal as "no line" (step 2).

*Rejected:*
- **Command text only.** It misses a wrong path in the command, and it warns forever about a script that writes the report.
- **Journal only.** It says nothing before the first change merge, which is when a user sets the budget.
- **A new doctor check.** The budget check already owns the budget's preconditions.

### Decision 4: Affected tests through `ORCH_GATE_CHANGED`, no new key

The docs section shows, per runner, how a gate command selects tests from the changed-paths file with the existing safe reading (NUL-separated, after `--`, never `eval`, `*` or empty selects everything):
- Go: the package directories of the changed `.go` files, as `./<dir>` arguments to `go test`, and `./...` for `*`, an empty file or a changed `go.mod`/`go.sum`. Go's test cache already skips unchanged packages, so the docs say this is often unnecessary.
- Vitest: `vitest related --run ./<path> ...`, every path positional and prefixed `./` so no argument starts with `-`; the `--` form does not work here, because Vitest's parser (cac) puts arguments after `--` into `options['--']` and `runRelated` reads only positionals, so it selects no tests and exits 0. Jest: `jest --findRelatedTests -- <paths>`.
- `gate_rules` when a path class needs a different command, such as docs only.
It says that this repo's `tests/affected.py` is one such selector for pytest, kept in the repo, not shipped.

*Rejected:*
- **A configured `affected_command` whose output becomes the test selection.** The selection would come from agent-written paths and would have to enter the gate's command line. The security model keeps changed paths out of the command string (ADR-0028); a selector inside the gate command keeps that rule.
- **Shipping `tests/affected.py` as a pytest plugin.** It is Python-only, which is the opposite of this change, and it encodes this repo's tiers.

### Decision 5: More init markers, and a JUnit hint

`detect_gate` checks, in this order:
1. `pyproject.toml` that mentions ruff → `ruff check . && ruff format --check . && pytest` (unchanged);
2. `.pre-commit-config.yaml` → `pre-commit run --all-files` (unchanged);
3. `package.json` whose `scripts.test` is a non-empty string other than npm's placeholder (it contains `no test specified`) → `npm test`;
4. `go.mod` → `go test ./...` (unchanged);
5. `Cargo.toml` → `cargo test`;
6. `pom.xml` → `mvn -B test`;
7. `build.gradle` or `build.gradle.kts` → `./gradlew test` when a file `gradlew` exists, otherwise `gradle test`;
8. `pyproject.toml` without ruff → `pytest` (unchanged).

`package.json` is read only when it is a regular file of at most 1 MiB, with `json.loads`. Unreadable, invalid or oversized JSON counts as "no test script", so detection moves on. The detected commands are fixed strings; nothing from a marker file reaches `orch.toml` (workspace-init, "Detected values are written as data").

The detected commands stay plain, without JUnit options: they must run in attempt gates and need no extra tool (gotestsum, jest-junit, nextest). After a detected gate, `cmd_init` prints `Hint: write JUnit XML into $ORCH_GATE_REPORT for orch metrics --tests and test budgets; see docs/extending.md "Gates in other languages".` Without a detected gate it keeps the existing hint.

*Rejected:*
- **Detected commands with JUnit options.** They need tools the repo may not have, and a wrong guess breaks the first gate.
- **`npm test` for every `package.json`** (today). With npm's placeholder or no script it always fails, so the first gate fails for a reason the user did not cause.
- **pnpm/yarn detection by lock file.** Not asked for; out of scope.

## Invariants

- No push, no merge, no branch move, no new hook event: untouched.
- The gate command is still only the configured text; orch substitutes nothing into it. The docs recipes keep `ORCH_GATE_CHANGED` paths out of the command string.
- Ticket text still never becomes a command, except the `TEST:` line (security model). The new examples change only what the planner is shown.
- The doctor check stays read-only and never fails because of a budget.
- `dependencies = []` stays. No `orch.toml` key and no result-file field changes.

## Risks / Trade-offs

- **The runner options can drift.** A runner may rename an option. The docs name the version they were checked against, and the pilot runs one recipe.
- **The command-text test is a heuristic.** A script-driven gate gets a warning until its first full merge gate with a report. The hint says so.
- **More examples in the planner prompt** add a few tokens to every plan prompt. They replace guesses that otherwise produce pytest lines in non-Python repos.
- **The `package.json` change can surprise a user** who relied on `npm test` with a script added later. The `changed` fragment and the existing hint cover it.

## Migration Plan

Nothing to migrate. Existing `orch.toml` files load and gate as before. A repo with a test budget and no JUnit report sees a new `warn` line in `orch doctor`. Rollback: revert the change; no data or state is written.
