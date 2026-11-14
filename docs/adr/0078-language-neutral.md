# ADR-0078: Language-neutral gate examples, JUnit recipes and init markers

Status: Accepted · Date: 2026-10-30 · Candidate `beads-orch-1ig9` · Spec `openspec/changes/language-neutral`

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0082](0082-gate-command-field.md) (D1): planner TEST: format line dropped; examples move to result field test_commands; [ADR-0181](0181-gate-command-only-from-metadata.md) (D1).

## Context

- **The question.** On 2026-10-23 the user asked whether orch is ready for non-Python projects (`beads-orch-1ig9`). orch's core is language-neutral: a gate is any shell command, and the gate data files `ORCH_GATE_CHANGED` and `ORCH_GATE_REPORT` are plain files. The Python assumptions sit in the examples, the detection and the docs.
- **Facts read from `develop` on 2026-10-30** (`src/beads_orch/cli.py`, `doctor.py`, `journal.py`, `gitops.py`, `prompts/planner.md`, `templates/`, `docs/extending.md`; ADR-0028, ADR-0029, ADR-0034, ADR-0061):
  - *Examples are pytest-only.* The planner's only `TEST:` example is `pytest tests/test_x.py` (`prompts/planner.md` line 54); no other bundled prompt names a test runner. `templates/orch.toml` says `# set test_command to your acceptance gate (e.g. "pytest" or "ruff check . && pytest")`, and both repos of `templates/orch-workspace.toml` set `test_command = "pytest"`.
  - *The JUnit requirement is not written down for other runners.* `docs/extending.md` names only `pytest --junitxml=…`. Without a JUnit file `journal.junit_summary` logs `no JUnit files`, the gate line gets no `tests` field, and the test budget (ADR-0029/ADR-0034) has no `est_s`, `added_tests` or `added_e2e`. The doctor check `test-budget` does not see this: it warns only about `journal = false` and missing integration branches.
  - *The JUnit reader.* `journal.junit_summary` reads at most 16 `.xml` files of at most 8 MiB each, directly in the report directory. A gate line gets `tests` only when the report held a test case. A report never changes the gate result. `tests` is read by `orch metrics --tests`, the test budget (`journal.test_budget` needs it on both gates) and the gate-debt ticket.
  - *`ORCH_GATE_REPORT` is unset in attempt gates and reruns.* Only merge and release gates get `ORCH_GATE_CHANGED` and `ORCH_GATE_REPORT`. `test_command` also runs as the attempt gate when a ticket has no `TEST:` line and the repo has no `attempt_test_command`, so a gate written as `--junitxml="$ORCH_GATE_REPORT/x.xml"` writes to `/x.xml` there.
  - *Failing-test ids are pytest-only and do not use JUnit.* `gitops.finding_test_ids` takes at most 10 ids from pytest summary lines (`FAILED `, `ERROR `). Other runners' failures get the command and the output tail without test ids.
  - *Affected-test selection is this repo's own pytest plugin.* `tests/affected.py` (`--orch-affected`) is test code of this repo, not shipped. Its input, `ORCH_GATE_CHANGED`, is generic; ADR-0061 gate rules already choose a command by changed paths for any language.
  - *`orch init` detects five markers.* `cli.detect_gate` knows `pyproject.toml` (with and without ruff), `.pre-commit-config.yaml`, `package.json` and `go.mod`. A Rust, Maven or Gradle repo gets an empty `test_command`; a `package.json` without a `test` script gets `npm test`, which fails. `cmd_init` fills `templates/orch.toml` through `string.Template.substitute`, so a literal `$` there is written `$$`.

This ADR takes the candidate `beads-orch-1ig9`.

Goals: a planner writes `TEST:` lines in the repo's own runner; a Go, TypeScript, Rust or Java user finds a working `test_command` with a JUnit report in the docs and templates; a user with a test budget learns from `orch doctor` that the budget gets no JUnit data; `orch init` writes a working gate for Rust, Maven and Gradle repos. Non-goals: failing-test ids from JUnit (backlog finding `beads-orch-llqf`), a new configuration key, raising the report limits, `pnpm`/`yarn` or further languages, removing `tests/affected.py`, and the pilot on a real non-Python repo (a Workflow follow-up that needs the human's approval, AGENTS.md must-do 6).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirements have the reserved ids REQ-379..REQ-382, class `spec` in the Requirement index. The MODIFIED requirements "Gate detection" (workspace-init) and "Planners write TEST lines as test selections" (acceptance-gate) have no id and get none.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-379 | `orch init` names the JUnit report | workspace-init | ADDED |
| REQ-380 | Shipped gate examples name several languages | bundled-content | ADDED |
| REQ-381 | The docs explain gates in other languages | acceptance-gate | ADDED |
| REQ-382 | Doctor warns when a budgeted repo writes no JUnit report | test-budget | ADDED |

## Decision

### Decision 1: Examples for five runners, and the repo's runner first (REQ-380)

The planner's `TEST:` format line becomes:

`TEST: <tests to run for this ticket in the repo's test runner, e.g. pytest tests/test_x.py, go test ./pkg/x/..., npx vitest run src/x.test.ts, cargo test x_, mvn -B test -Dtest=XTest; the repo's gate setup runs first; omit for documents-only tickets>`

The paragraph below it gets one sentence: use the runner of the repo's `test_command` (shown as `gate` in the repo overview), never a runner the repo does not use. The first line of the prompt is unchanged, so the fake agent still recognises the role. No other bundled prompt names a runner.

`templates/orch.toml` replaces the comment `# set test_command to your acceptance gate (e.g. …)` with a short comment block: one example per runner (pytest, gotestsum or `go test`, Vitest, `cargo test`, Maven), the JUnit guard of Decision 2 on the runners that support it, and a pointer to the docs section. Every `$` in it is written `$$` for `string.Template`. `templates/orch-workspace.toml` keeps `pytest` for `my-app` and sets `my-lib` to `go test ./...`, with the same pointer in a comment. Both files must still load.

Rejected:

- **A placeholder such as `<your test runner> <file>`.** A planner model copies the shape of a concrete example more reliably, and several concrete examples show that the runner varies.

### Decision 2: JUnit recipes that also run without `ORCH_GATE_REPORT` (REQ-381)

A new section "Gates in other languages" in `docs/extending.md`, after "Gate variables and files", holds one recipe per runner. Each recipe writes JUnit only when the variable is set, with POSIX parameter expansion:

- `pytest ${ORCH_GATE_REPORT:+--junitxml="$ORCH_GATE_REPORT/pytest.xml"}`
- `gotestsum ${ORCH_GATE_REPORT:+--junitfile "$ORCH_GATE_REPORT/go.xml"} -- ./...`
- `npx vitest run ${ORCH_GATE_REPORT:+--reporter=default --reporter=junit --outputFile.junit="$ORCH_GATE_REPORT/vitest.xml"}`
- Jest with `jest-junit`: `JEST_JUNIT_OUTPUT_DIR="$ORCH_GATE_REPORT"` and `--reporters=default --reporters=jest-junit`, both only when the variable is set.
- cargo-nextest: a profile with `[profile.<name>.junit] path = …`, then a copy of the file into `$ORCH_GATE_REPORT` that keeps the test run's exit status.
- Maven Surefire and Gradle: a copy of `TEST-*.xml` from `target/surefire-reports` or `build/test-results/test`, also keeping the exit status, with the warning that they write one file per test class and orch reads at most 16 files of 8 MiB.

The section also says what needs the report (`orch metrics --tests`, the test budget, the gate-debt ticket's summary) and what does not (the gate result); links to the reader's limits in "Gate variables and files"; and says that failing-test ids in a finding come from pytest summary lines only, other runners get the output tail. The task that writes the section checks each option against the runner's own documentation and states the runner version it was checked against. The README "Gates" section gets one sentence linking to it.

Rejected:

- **`--junitxml="$ORCH_GATE_REPORT/x.xml"` without a guard,** as this repo's `orch.toml` does. It works only because this repo sets `attempt_test_command`; without that key the attempt gate writes to `/x.xml`.
- **orch reading the runners' own report directories** (`target/surefire-reports`). That reads files inside the agent-written worktree and couples orch to runners.

### Decision 3: The doctor check `test-budget` looks for a JUnit sign (REQ-382)

When a repo sets `test_budget_s` or `test_budget_e2e` and neither existing warning applies, `doctor._test_budget` looks for a sign that the merge gate writes JUnit:

1. **Journal first.** It reads the journal with `journal.read` (the reader of `orch metrics`) and takes the repo's newest gate line with stage `merge`, scope `full`, outcome passed and no `rules` field. When there is one, its `tests` field decides: present means `ok`, missing means `warn`.
2. **Command text otherwise.** Without such a line, it checks whether `test_command`, `integration_test_command` or a `gate_rules` command of stage `integration` or `base` contains the text `ORCH_GATE_REPORT`. None means `warn`.

The `warn` line names the repo and the source (`the newest full merge gate wrote no JUnit report` or `no merge gate command names ORCH_GATE_REPORT`); its hint names the docs section. A gate that writes through a script (`make test`) without naming the variable gets a warning only until its first passed full merge gate with a report. The check never fails, writes nothing, and treats an unreadable journal as "no line" (step 2).

This adds an import of `journal` to `doctor.py`. It keeps the module dependency direction: `journal` imports only `config`, `util` and `state` (for `state_lock`) and sits below `gitops`, which `doctor` already imports.

Rejected:

- **Command text only.** It misses a wrong path in the command, and it warns forever about a script that writes the report.
- **Journal only.** It says nothing before the first change merge, which is when a user sets the budget.
- **A new doctor check.** The budget check already owns the budget's preconditions.

### Decision 4: Affected tests through `ORCH_GATE_CHANGED`, no new key (REQ-381)

The docs section shows, per runner, how a gate command selects tests from the changed-paths file with the existing safe reading (NUL-separated, after `--`, never `eval`; `*` or an empty file selects everything):

- Go: the package directories of the changed `.go` files as `./<dir>` arguments to `go test`, and `./...` for `*`, an empty file or a changed `go.mod`/`go.sum`. Go's test cache already skips unchanged packages, so the docs say this is often unnecessary.
- Vitest: `vitest related --run ./<path> ...`, every path positional and prefixed `./` so no argument starts with `-`; the `--` form does not work here, because Vitest's parser (cac) puts arguments after `--` into `options['--']` and `runRelated` reads only positionals, so it selects no tests and exits 0. Jest: `jest --findRelatedTests -- <paths>`.
- `gate_rules` (ADR-0061) when a path class needs a different command, such as docs only.

It says that this repo's `tests/affected.py` is one such selector for pytest, kept in the repo, not shipped.

Rejected:

- **A configured `affected_command` whose output becomes the test selection.** The selection would come from agent-written paths and would have to enter the gate's command line. The security model keeps changed paths out of the command string (ADR-0028); a selector inside the gate command keeps that rule.
- **Shipping `tests/affected.py` as a pytest plugin.** It is Python-only, the opposite of this change, and it encodes this repo's tiers.

### Decision 5: More init markers, and a JUnit hint (REQ-379)

`cli.detect_gate` checks, in this order, and returns the first match:

1. `pyproject.toml` that mentions ruff → `ruff check . && ruff format --check . && pytest` (unchanged);
2. `.pre-commit-config.yaml` → `pre-commit run --all-files` (unchanged);
3. `package.json` whose `scripts.test` is a non-empty string other than npm's placeholder (it contains `no test specified`) → `npm test`;
4. `go.mod` → `go test ./...` (unchanged);
5. `Cargo.toml` → `cargo test`;
6. `pom.xml` → `mvn -B test`;
7. `build.gradle` or `build.gradle.kts` → `./gradlew test` when a file `gradlew` exists, otherwise `gradle test`;
8. `pyproject.toml` without ruff → `pytest` (unchanged).

`package.json` is read only when it is a regular file of at most 1 MiB, with `json.loads`. Unreadable, invalid or oversized JSON counts as "no test script", so detection moves on. The detected commands are fixed strings; nothing from a marker file reaches `orch.toml` (workspace-init, "Detected values are written as data").

The detected commands stay plain, without JUnit options: they must run in attempt gates and need no extra tool (gotestsum, jest-junit, nextest). After a detected gate, `cmd_init` prints `Hint: write JUnit XML into $ORCH_GATE_REPORT for orch metrics --tests and test budgets; see docs/extending.md "Gates in other languages".` Without a detected gate it keeps the existing hint `Hint: set test_command in orch.toml.`

Rejected:

- **Detected commands with JUnit options.** They need tools the repo may not have, and a wrong guess breaks the first gate.
- **`npm test` for every `package.json`** (today). With npm's placeholder or no script it always fails, so the first gate fails for a reason the user did not cause.
- **pnpm/yarn detection by lock file.** Not asked for; out of scope.

### Invariants

- **No push, no merge, no branch move, no new hook event:** untouched.
- **The gate command is still only the configured text;** orch substitutes nothing into it. The docs recipes keep `ORCH_GATE_CHANGED` paths out of the command string.
- **Ticket text still never becomes a command,** except the `TEST:` line (security model). The new examples change only what the planner is shown.
- **The doctor check stays read-only** and never fails because of a budget.
- **`dependencies = []` stays.** No `orch.toml` key and no result-file field changes.

## Implementation guidance

The tasks of `openspec/changes/language-neutral/tasks.md` cut this into tickets; each names its tests.

- `src/beads_orch/prompts/planner.md`: the `TEST:` format line and the one sentence of Decision 1; first line unchanged.
- `src/beads_orch/templates/orch.toml` (comment block, `$$`) and `templates/orch-workspace.toml` (`my-lib` → `go test ./...`): Decision 1.
- `src/beads_orch/cli.py`:
  - `detect_gate(root: Path) -> str` with the eight rules of Decision 5, and a helper `_npm_test_script(path: Path) -> bool` (regular file, `st_size <= 1 << 20`, `json.loads`, `scripts.test` a non-empty `str` without `no test specified`; every `OSError`/`ValueError`/`UnicodeDecodeError` → `False`).
  - `cmd_init` prints the JUnit hint of Decision 5 after a detected gate.
- `src/beads_orch/doctor.py`: `_test_budget` gains the JUnit sign of Decision 3 and imports `journal` (module level is fine: `journal` does not import `schedule`). An `OSError` or malformed journal reads as "no line". Update the `doctor.py` row and the dependency-direction paragraph of `docs/architecture.md` to name `journal`.
- Docs: `docs/extending.md` ("Gates in other languages", Decisions 2 and 4), `README.md` ("Gates" link), changelog fragments `changelog.d/+language-neutral.added.md` and `changelog.d/+language-neutral.changed.md` (the `package.json` behaviour).
- Tests, offline: `tests/unit/test_init.py` (markers, `package.json` cases, hint: REQ-379), `tests/unit/test_test_budget.py` (journal and command-text signs: REQ-382), `tests/unit/test_prompts.py` and `tests/integration/test_prompts.py` (planner text and template examples: REQ-380), a unit doc test for the new docs section (REQ-381). No e2e test; `tests/fakes/` is unchanged.

## Consequences

- New: one `warn` reason of the existing doctor check `test-budget`, one `Hint:` line of `orch init`, three detected markers. No `orch.toml` key, state field, result-file field, journal field, CLI command or option, hook event, kind, label or dependency. **Not BREAKING** for `orch.toml`, `state.json` or the result file.
- **Changed behaviour:** `orch init` in a repo whose only marker is a `package.json` without a `test` script (or with npm's placeholder) writes an empty `test_command` and the hint to set it, instead of `npm test`. A changelog `changed` fragment says so.
- **Module dependency:** `doctor` newly imports `journal`; the direction holds (`journal` imports only `config`, `util`, `state`).
- **Security.** REQ-379..REQ-382 are class `spec`; no `security` REQ is added. `package.json` is size-bounded and parsed as data; detected commands are fixed strings. The recipes keep changed paths out of the command string (ADR-0028). The security architect owns the threat-model rows.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | Runner options drift (an option is renamed). | The docs name the version they were checked against; the pilot runs one recipe. |
  | The command-text sign is a heuristic. | A script-driven gate is warned about only until its first full merge gate with a report; the hint says so. |
  | More examples in the planner prompt add tokens to every plan prompt. | They replace guesses that otherwise produce pytest lines in non-Python repos. |
  | The `package.json` change surprises a user who relied on `npm test` with a script added later. | The `changed` fragment and the existing hint cover it. |

- **Migration:** none. Existing `orch.toml` files load and gate as before. A repo with a test budget and no JUnit report sees a new `warn` line in `orch doctor`. Rollback: revert the change; no data or state is written.
