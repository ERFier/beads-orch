# Proposal

## Why

- **The user asked on 2026-10-23 whether orch is ready for non-Python projects** (`beads-orch-1ig9`). orch's core is language-neutral: a gate is any shell command, and the gate data files `ORCH_GATE_CHANGED` and `ORCH_GATE_REPORT` are plain files. The Python assumptions sit in the examples, the detection and the docs. Facts read from `develop` on 2026-10-30:
- **The planner's only `TEST:` example is pytest.** `src/beads_orch/prompts/planner.md` line 54: `TEST: <tests to run for this ticket, e.g. pytest tests/test_x.py; …>`. No other bundled prompt names a test runner. The template `templates/orch.toml` says `# set test_command to your acceptance gate (e.g. "pytest" or "ruff check . && pytest")`. Both repos of `templates/orch-workspace.toml` set `test_command = "pytest"`.
- **The JUnit requirement is not written down for other runners.** `docs/extending.md` names only `pytest --junitxml=…`. Without a JUnit file, `journal.junit_summary` logs `no JUnit files`, the gate line gets no `tests` field, and the test budget (ADR-0029/ADR-0034) has no `est_s`, `added_tests` or `added_e2e`. The doctor check `test-budget` does not see this: it warns only about `journal = false` and missing integration branches.
- **`ORCH_GATE_REPORT` is unset in attempt gates and reruns.** `test_command` also runs as the attempt gate when there is no `attempt_test_command`. A gate written as `--junitxml="$ORCH_GATE_REPORT/x.xml"` then writes to `/x.xml`. A documented recipe must work with and without the variable.
- **The failing-test list is pytest-only, and does not use JUnit.** `gitops.finding_test_ids` reads pytest summary lines (`FAILED `, `ERROR `). Other runners' failures get the command and the output tail, without test ids (acceptance-gate, "Output without summary lines"). The candidate assumes this list needs JUnit; it does not.
- **Affected-test selection is this repo's own pytest plugin.** `tests/affected.py` and `--orch-affected` are test code of this repo, not shipped. The input they read, `ORCH_GATE_CHANGED`, is generic. ADR-0061 gate rules already choose a command by changed paths for any language.
- **`orch init` detects five markers.** `cli.detect_gate` knows `pyproject.toml` (with and without ruff), `.pre-commit-config.yaml`, `package.json` and `go.mod`. A Rust, Maven or Gradle repo gets an empty `test_command`. A `package.json` without a `test` script gets `npm test`, which fails.

This change takes the candidate `beads-orch-1ig9`.

Candidates: beads-orch-1ig9

## What Changes

- **Language-neutral `TEST:` examples.** The planner's ticket format names examples for Python, Go, TypeScript, Rust and Java, and tells the planner to use the repo's test runner, as `test_command` in the repo overview shows. The templates show commented `test_command` examples for the same runners.
- **The JUnit requirement is documented.** A new section "Gates in other languages" in `docs/extending.md`:
  - what needs JUnit XML in `$ORCH_GATE_REPORT` (`orch metrics --tests`, the test budget, the gate-debt ticket's summary) and what does not (the gate result);
  - the JUnit options of pytest, gotestsum, Vitest, jest-junit, cargo-nextest, Maven Surefire and Gradle, written so the command also runs where `ORCH_GATE_REPORT` is unset;
  - the report limits that matter for one-file-per-class runners (16 files of 8 MiB);
  - that failing-test names in findings come from pytest summary lines only.
  The README "Gates" section links to it.
- **Doctor warns when a budget gets no JUnit.** The repo check `test-budget` warns when a test budget is set and orch has no sign of a JUnit report: the newest passed full merge gate in the journal has no `tests` field, or, before such a gate, no merge gate command names `ORCH_GATE_REPORT`. It never fails.
- **Affected tests without a plugin.** No new key. The same docs section shows how a gate command for Go, Vitest or Jest selects affected tests from `ORCH_GATE_CHANGED`, and when `gate_rules` are enough.
- **`orch init` detects more markers.** New markers: `Cargo.toml` → `cargo test`, `pom.xml` → `mvn -B test`, `build.gradle` or `build.gradle.kts` → `./gradlew test` (with a `gradlew` file) or `gradle test`. `package.json` counts only with a real `scripts.test`. After a detected gate, `orch init` prints a hint about JUnit and the docs section.

New: no `orch.toml` key, state field, result-file field, journal field, CLI command or option, hook event, kind or label. One new `warn` reason of the existing doctor check `test-budget`, and one new `Hint:` line of `orch init`.

Changed (not BREAKING for `orch.toml`, `state.json` or the result file): `orch init` in a repo whose only marker is a `package.json` without a `test` script writes an empty `test_command` and the hint to set it, instead of `npm test`. A changelog `changed` fragment says so.

Out of scope:
- Failing-test names from JUnit reports for runners other than pytest (backlog finding `beads-orch-llqf`).
- A configured affected-test command (design Decision 4 rejects it).
- Raising the report limits (16 files, 8 MiB).
- Detection of package managers other than npm (`pnpm`, `yarn`), and of further languages.
- Removing this repo's `tests/affected.py`: it stays this repo's selector.
- The pilot on a small non-Python repo: it runs real agents against a real repo, so it is a Workflow follow-up that needs the human's approval (AGENTS.md, must-do 6).

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `acceptance-gate`:
  - "Planners write TEST lines as test selections" (modified): examples for several runners, the repo's runner;
  - REQ-381: the docs explain gates in other languages.
- `bundled-content`:
  - REQ-380: shipped gate examples name several languages.
- `workspace-init`:
  - "Gate detection" (modified): Rust, Maven and Gradle markers, `package.json` only with a test script;
  - REQ-379: `orch init` names the JUnit report.
- `test-budget`:
  - REQ-382: doctor warns when a budgeted repo writes no JUnit report.

## Impact

- **Code:** `cli.py` (`detect_gate`, `cmd_init`), `doctor.py` (`_test_budget`), `prompts/planner.md`, `templates/orch.toml`, `templates/orch-workspace.toml`.
- **Tests:** offline. `tests/unit/test_init.py` (detection, hint), `tests/unit/test_test_budget.py` (doctor), `tests/unit/test_prompts.py` and `tests/integration/test_prompts.py` (planner text), a unit doc test for the new docs section. No e2e test. `tests/fakes/` is unchanged: the planner prompt's first line stays.
- **Docs:** ADR-0078, `docs/decisions.md`, `docs/extending.md`, `README.md`, the threat model's requirement index, `changelog.d/+language-neutral.added.md`, `changelog.d/+language-neutral.changed.md`.
- **Invariants:** untouched. No push, no merge or branch move, no hook change. The gate stays the configured command; orch adds nothing to the command string.
