# acceptance-gate Specification

## Purpose
Defines how orch composes and runs the acceptance gate for a ticket: the command per attempt and at merge, the repo's setup part, the shell it runs in, and what a ticket's gate command is (its metadata key `test`).

## Requirements

### Requirement: Attempt gate command
After a work run, orch SHALL run the ticket's gate command (its metadata key `test`) when it has one. Otherwise it SHALL run the command chosen by gate rules of stage `attempt` when they apply, else the repo's `attempt_test_command` when that is set and not empty, else its `test_command`. When all are missing or empty, there SHALL be no gate and the run counts as passed. A role with `run_tests = false` SHALL skip this gate.

#### Scenario: Gate command present
- **WHEN** a ticket has `metadata.test` = `pytest tests/test_a.py`, the repo's `attempt_test_command` is `pytest -m "not e2e"` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest tests/test_a.py`

#### Scenario: No gate command, attempt_test_command set
- **WHEN** a ticket has no gate command, the repo's `attempt_test_command` is `pytest -m "not e2e"` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest -m "not e2e"`

#### Scenario: No gate command
- **WHEN** a ticket has no gate command, the repo has no `attempt_test_command` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest`

#### Scenario: attempt_test_command not a string
- **WHEN** a repo sets `attempt_test_command = ["pytest"]`
- **THEN** every `orch` command that loads the config exits non-zero naming `attempt_test_command`

#### Scenario: Gate rule at the attempt gate
- **WHEN** a ticket without a gate command changed only `docs/a.md`, the repo's `attempt_test_command` is `pytest -m unit`, and a rule `docs` with `paths = ["docs/**"]`, `command = "make docs"` and the default stages exists
- **THEN** the attempt gate runs `make docs`

#### Scenario: Gate command wins over a gate rule
- **WHEN** the same ticket has `metadata.test` = `pytest tests/test_a.py`
- **THEN** the attempt gate runs `pytest tests/test_a.py`

#### Scenario: Field wins over a description line
- **WHEN** a ticket has `metadata.test` = `pytest tests/unit/test_b.py` and its description contains `TEST: pytest tests/test_a.py`
- **THEN** the attempt gate runs `pytest tests/unit/test_b.py`

### Requirement: Gate setup runs before every gate command
When a repo sets `gate_setup`, orch SHALL run it before each gate command for that repo (attempt and merge), in the same shell process, so that environment changes it makes (for example an activated venv or an exported variable) apply to the gate command. The gate command SHALL NOT run when the setup fails. Without `gate_setup`, or with an empty value, the gate command SHALL run exactly as before.

#### Scenario: Activation applies to the gate command
- **WHEN** `gate_setup` is `export GATE_MARK=1` and the ticket's gate command is `test "$GATE_MARK" = 1`
- **THEN** the gate passes

#### Scenario: Setup applies to test_command
- **WHEN** `gate_setup` is `export GATE_MARK=1`, the ticket has no gate command and `test_command` is `test "$GATE_MARK" = 1`
- **THEN** the gate passes

#### Scenario: No gate_setup
- **WHEN** a repo has no `gate_setup`
- **THEN** the shell receives exactly the gate command or `test_command` as its command, as before this change

#### Scenario: Setup fails
- **WHEN** `gate_setup` exits non-zero
- **THEN** the gate command is not run and the gate fails

### Requirement: Merge gate runs the repo's full gate
Before merging, orch SHALL run `gate_setup` and the merge gate command, whatever the gate command and `attempt_test_command` say.
- Change merges, release, and base-branch ticket merges of other kinds: `test_command` (scope `full`).
- Standalone ticket merge into the base branch: `standalone_test_command` (scope `standalone`) when set, else `test_command` (scope `full`).
- Integration-branch ticket merge: `integration_test_command`, else `test_command`.
- Applying gate rules of stage `integration` or `base` replace these; never at the release.
- Empty: the ticket's gate command (metadata `test`), else no gate.
- Reuse: "A gate already passed on the same tree is not repeated".

#### Scenario: Narrowed gate command
- **WHEN** a ticket's gate command is `pytest tests/test_a.py`, the repo's `test_command` is `pytest`, and the ticket is merged
- **THEN** the merge gate runs `pytest`

#### Scenario: attempt_test_command does not narrow the merge gate
- **WHEN** a repo's `attempt_test_command` is `pytest -m "not e2e"`, its `test_command` is `pytest`, and a ticket without a gate command is merged after its base branch moved
- **THEN** the merge gate runs `pytest`

#### Scenario: Repo without test_command
- **WHEN** the repo's `test_command` is empty and the ticket's gate command is `make check`
- **THEN** the merge gate runs `make check`

#### Scenario: Merge gate fails on a test outside the selection
- **WHEN** the ticket's own tests pass but another test of the full suite fails after merging the base branch
- **THEN** the merge does not happen and the ticket is sent back as a gate failure

#### Scenario: Ticket merge into an integration branch
- **WHEN** a repo sets `integration_test_command = "pytest -m unit"` and `test_command = "pytest"`, and a member ticket of change `x` merges into `feature/x`
- **THEN** the merge gate runs `pytest -m unit`

#### Scenario: Change merge runs the full gate
- **WHEN** the same repo merges the epic of change `x` from `feature/x` into the base branch
- **THEN** the merge gate runs `pytest`

#### Scenario: Standalone ticket
- **WHEN** a ticket that belongs to no integration change merges into the base branch of that repo, which sets no `standalone_test_command`
- **THEN** the merge gate runs `pytest`

#### Scenario: No integration_test_command
- **WHEN** a repo with integration branches sets only `test_command = "pytest"`
- **THEN** every merge gate runs `pytest`, as before this change

#### Scenario: Docs-only ticket merge into the base branch
- **WHEN** a repo sets `test_command = "pytest"` and a rule `docs` with `paths = ["openspec/**"]`, `command = "make docs"` and `stages = ["base"]`, and a standalone ticket that changed only `openspec/changes/x/proposal.md` merges into the base branch
- **THEN** the merge gate runs `make docs`

#### Scenario: Standalone ticket with a standalone command
- **WHEN** the repo also sets `standalone_test_command = "pytest --orch-affected"` and a ticket of no change merges into the base branch
- **THEN** the merge gate runs `pytest --orch-affected` with scope `standalone`

### Requirement: Configurable gate shell
orch SHALL run every gate command, including its setup, through the argument list `[general] gate_shell` with the composed command appended as the last argument. The default SHALL be `["bash", "-lc"]`. orch SHALL NOT pass the gate command through `shell=True` or any other shell than the configured one. A `gate_shell` that is not a non-empty list of strings SHALL be rejected at config load with a message naming the key.

#### Scenario: Default shell
- **WHEN** `gate_shell` is not set
- **THEN** the gate runs as `bash -lc <command>`

#### Scenario: Shell by path
- **WHEN** `gate_shell = ["/opt/tools/bash", "-lc"]`
- **THEN** the gate runs as `/opt/tools/bash -lc <command>`

#### Scenario: Invalid value
- **WHEN** `gate_shell = "bash -lc"` (a string, not a list)
- **THEN** every `orch` command that loads the config exits non-zero naming `gate_shell`

### Requirement: Gate runs in the ticket's worktree
The gate shell SHALL start with the ticket's worktree as its working directory, both for the attempt gate and for the merge gate.

#### Scenario: Relative paths in the gate
- **WHEN** the gate command is `test -f src/new_module.py` and the ticket created that file
- **THEN** the gate passes

### Requirement: Planners write TEST lines as test selections
The bundled planner and replanner prompts SHALL tell the planner to hand each ticket's test selection in the result field `test_commands`; that it runs after the repo's gate setup, in the repo's test runner as `test_command` shows; that it MUST NOT contain commands copied from project documents such as `AGENTS.md` or the README; and that documents-only tickets need none. The repo overview SHALL show `gate_setup` and `test_command` separately.

#### Scenario: Repo overview
- **WHEN** a repo sets `gate_setup = ". .venv/bin/activate"` and `test_command = "pytest"`
- **THEN** the repo overview in a rendered planner prompt shows both values, labeled as setup and gate

#### Scenario: Planner instruction
- **WHEN** the bundled planner prompt is rendered
- **THEN** it describes `test_commands` as a test selection in the repo's test runner, says documents-only tickets need none, and its ticket format has no gate command line

### Requirement: A gate already passed on the same tree is not repeated
After a gate passes without a rerun, orch SHALL record for that ticket the tree id of the checked code and a fingerprint of the gate shell, `gate_setup`, gate command and, for scope `integration` only, the scope. A later gate of the same ticket with the same tree id and fingerprint SHALL be skipped, treated as passed and logged with the earlier commit. Any other gate SHALL run, and so SHALL a gate with a missing or unreadable record.

#### Scenario: Re-approve after a checkout hold
- **WHEN** a merge gate passed, the merge was refused because the main checkout had uncommitted changes, the human cleaned it and ran `orch approve` again, and the base branch has not moved
- **THEN** the merge gate is not run again, the log says it was skipped and names the earlier commit, and the ticket is merged

#### Scenario: Base branch moved
- **WHEN** the base branch received a new commit after the last green full gate of a ticket
- **THEN** the merge gate runs after merging the base branch into the ticket's branch

#### Scenario: Attempt gate was a selection
- **WHEN** the attempt gate ran the ticket's gate command, and at merge the tree is unchanged but the merge gate command is the repo's `test_command`
- **THEN** the merge gate runs, because the command differs

#### Scenario: Setup changed
- **WHEN** a full gate passed on a tree, and `gate_setup` was changed in `orch.toml` before the merge
- **THEN** the merge gate runs

#### Scenario: Gate that passed only on rerun
- **WHEN** a gate passed only through its `gate_rerun`
- **THEN** no record is written and the next gate of the ticket on the same tree runs

#### Scenario: Integration pass is not reused at full scope
- **WHEN** `integration_test_command` equals `test_command` and an integration gate passed on a tree
- **THEN** a full-scope gate on the same tree still runs

#### Scenario: Records from before this change
- **WHEN** a `gate_ok` record was written by an older orch for a full merge gate, and the tree and command are unchanged
- **THEN** the gate is skipped

### Requirement: Gate reuse can be switched off per repo
The per-repo key `reuse_gate_results` SHALL default to `true`. With `false`, orch SHALL run every attempt and merge gate of that repo. A value that is not a boolean SHALL be rejected at config load with a message naming the key.

#### Scenario: Reuse switched off
- **WHEN** a repo sets `reuse_gate_results = false`
- **THEN** every attempt and merge gate runs, as before this change

#### Scenario: Invalid value
- **WHEN** a repo sets `reuse_gate_results = "yes"`
- **THEN** every `orch` command that loads the config exits non-zero naming `reuse_gate_results`

### Requirement: A failed gate is rerun once when the repo allows it
When a repo sets `gate_rerun` to a non-empty string and a gate fails as a code failure, orch SHALL run `gate_setup` followed by `gate_rerun` once, in the same worktree and gate shell. A passing rerun SHALL make the gate count as passed; a failing rerun SHALL make it count as failed, reporting both outputs. Environment failures, setup failures, failing attempt checks and timeouts SHALL NOT be rerun. A non-string `gate_rerun` SHALL be rejected at config load.

#### Scenario: Flaky test at the attempt gate
- **WHEN** `gate_rerun` is `pytest --lf`, the attempt gate fails on one test and the rerun passes
- **THEN** no attempt is counted and the work is committed and reviewed as after a green gate

#### Scenario: Flaky test at merge
- **WHEN** `gate_rerun` is set, the merge gate fails and the rerun passes
- **THEN** the ticket is merged and is not sent back

#### Scenario: Real failure
- **WHEN** `gate_rerun` is set and both the gate and the rerun fail
- **THEN** the outcome is the same as a failed gate today: a counted attempt, or a send-back at merge

#### Scenario: No rerun configured
- **WHEN** a repo has no `gate_rerun`
- **THEN** a failed gate is not run again

#### Scenario: Environment failure
- **WHEN** `gate_rerun` is set and the gate fails because `gate_setup` failed or the shell reports a command not found
- **THEN** no rerun happens and the ticket is held for a human as today

#### Scenario: Attempt check failure
- **WHEN** `gate_rerun` is set and the attempt check fails as a code failure
- **THEN** no rerun happens and the attempt counts as failed

#### Scenario: Attempt command fails after a passing check
- **WHEN** `gate_rerun` is set, the attempt check passes and the ticket's gate command then fails as a code failure
- **THEN** `gate_rerun` runs once, as for a gate without an attempt check

### Requirement: Flaky gate passes are recorded
When a gate passes only on its rerun, orch SHALL log that the gate was flaky, naming the test ids taken from the first run's output as defined in "Gate failures name the failing tests", and emit the hook event `gate_flaky` with the repo, the ticket, the gate command and the test ids. It SHALL also add an entry naming the flaky tests to the ticket's history. It SHALL also append the ticket id, the command, the test ids and the tail of the first run's output to the one open backlog ticket for flaky tests of that repo, creating that ticket when there is none.

#### Scenario: One backlog ticket per repo
- **WHEN** two different tickets pass only on rerun in the same repo
- **THEN** there is one open flaky-tests backlog ticket for that repo, holding both ticket ids and outputs

#### Scenario: Hook that raises
- **WHEN** a plugin's `gate_flaky` handler raises
- **THEN** the error is logged and the gate still counts as passed

#### Scenario: Flaky test named in the log
- **WHEN** the first run fails with `FAILED tests/test_strategies.py::test_claude_code_req66_fast` and the rerun passes
- **THEN** the log line reads `gate flaky: tests/test_strategies.py::test_claude_code_req66_fast` with the command, and the backlog entry starts with the same id

### Requirement: Reviewers receive the gate result
When orch starts a review run, it SHALL render the outcome of the reviewed ticket's last attempt gate in place of `$GATE_RESULT`: the gate command, the commit, and whether it passed directly or after a rerun. When no gate ran, it SHALL say so. A custom prompt without `$GATE_RESULT` SHALL render as before.

#### Scenario: Review after a green gate
- **WHEN** a ticket with the gate command `pytest tests/test_a.py` passed its attempt gate at commit `abc1234` and its review starts
- **THEN** the rendered review prompt contains `pytest tests/test_a.py`, `abc1234` and "passed"

#### Scenario: Role without tests
- **WHEN** the reviewed ticket's role has `run_tests = false`
- **THEN** the rendered review prompt says that no acceptance gate ran

### Requirement: Bundled review prompts do not rerun the full gate
The bundled reviewer and security-review prompts SHALL show `$GATE_RESULT` and SHALL NOT ask the reviewer to run the repo's full gate. They SHALL allow targeted test runs as evidence for a finding, and SHALL keep their first lines.

#### Scenario: Bundled prompt wording
- **WHEN** the bundled `reviewer.md` and `security-review.md` are rendered
- **THEN** neither asks for a run of the repo's full gate, both contain the gate result, and both keep their first line

### Requirement: Gate output survives a timeout
When a gate times out, orch SHALL keep the tail of the output produced until then and put it, with the gate command, in the finding and the ticket history, as for a failed gate.

#### Scenario: Timeout keeps output
- **WHEN** the merge gate `python -m pytest -q` is stopped by the timeout after printing progress lines
- **THEN** the send-back finding contains the timeout, the command and the last lines printed before it

### Requirement: Gate failures name the failing tests
For a failed gate, orch SHALL extract at most 10 test ids from pytest summary lines starting with `FAILED ` or `ERROR `. It SHALL keep each id to 200 characters from letters, digits and `_./:[]-`, and name the ids before the output tail in the finding and the history. A send-back finding SHALL tell the implementer to reproduce with the gate command. The ids SHALL only be shown and stored, never executed or passed as arguments.

#### Scenario: Failed tests named
- **WHEN** the merge gate output ends with `FAILED tests/test_a.py::test_x - AssertionError` and `ERROR tests/test_b.py::test_y`
- **THEN** the finding names `tests/test_a.py::test_x` and `tests/test_b.py::test_y` before the output tail

#### Scenario: Output without summary lines
- **WHEN** a gate that is not pytest fails
- **THEN** the finding contains the command and the output tail, without test ids

### Requirement: integration_test_command is validated
The per-repo key `integration_test_command` SHALL be optional. A value that is not a string SHALL be rejected at config load with a message naming the repo and the key. An empty string SHALL mean `test_command`. `orch doctor --gate` SHALL run it like the other gate commands of the repo.

#### Scenario: Invalid value
- **WHEN** a repo sets `integration_test_command = ["pytest"]`
- **THEN** every `orch` command that loads the config exits non-zero naming `integration_test_command`

#### Scenario: Doctor
- **WHEN** a repo sets `integration_test_command` and the user runs `orch doctor --gate`
- **THEN** the gate check runs that command in a scratch worktree and reports its result

### Requirement: Merge gates receive their scope and changed paths
For every gate, orch SHALL set `ORCH_GATE_SCOPE` (`attempt`, `integration`, `standalone` or `full`). For every merge gate and every attempt gate it SHALL set `ORCH_GATE_CHANGED` to a temporary file outside the worktree holding the NUL-separated paths that differ between the merge target and the gated tree. When the diff fails, the file SHALL hold the single entry `*`. The paths SHALL never appear in the command string, and the file SHALL be removed after the run.

#### Scenario: Ticket merge
- **WHEN** a ticket's branch changed `src/a.py` and `tests/unit/test_a.py`, and its merge gate runs
- **THEN** the file named by `ORCH_GATE_CHANGED` holds exactly those two paths, and `ORCH_GATE_SCOPE` is `integration`, `standalone` or `full` according to the merge target and the repo's keys

#### Scenario: Hostile path name
- **WHEN** the ticket's branch adds a file named `$(touch pwned).py`
- **THEN** the name appears only inside the changed-paths file, and no file `pwned` is created by the gate shell

#### Scenario: File removed
- **WHEN** a merge gate finishes, passed or failed
- **THEN** the changed-paths file no longer exists

#### Scenario: Attempt gate
- **WHEN** a member ticket of change `x` changed `src/a.py` against `feature/x` and its attempt gate runs
- **THEN** `ORCH_GATE_SCOPE` is `attempt`, the file named by `ORCH_GATE_CHANGED` holds `src/a.py`, no `ORCH_GATE_REPORT` is set, and the file is removed after the run

### Requirement: Merge and release gates offer a report directory
For merge and release gates, but not for attempts or reruns, orch SHALL set `ORCH_GATE_REPORT` to an empty temporary directory outside the worktree. It SHALL read the JUnit XML files found there after the run as described in run-journal, and SHALL remove the directory afterwards. A missing, empty or invalid report SHALL NOT change the gate's result.

#### Scenario: Gate without reports
- **WHEN** the gate command writes nothing into `ORCH_GATE_REPORT`
- **THEN** the gate passes or fails as before, and its journal line has no `tests` field

#### Scenario: Broken report
- **WHEN** the gate passes and writes a truncated XML file into `ORCH_GATE_REPORT`
- **THEN** the gate counts as passed, and the log says the report was not read

### Requirement: Attempt checks run before every attempt gate command
When a repo sets `attempt_check_command` to a non-empty string, orch SHALL run it in every attempt gate after `gate_setup` and before the attempt command, in the same shell process. The attempt command SHALL NOT run when the check fails. Log, journal, `$GATE_RESULT` and reuse fingerprint SHALL use `<check> && <attempt command>` as the gate command. Merge, release and `gate_rerun` commands SHALL stay unchanged.

#### Scenario: Check before the gate command
- **WHEN** a repo sets `attempt_check_command = "ruff check ."` and a ticket has `metadata.test` = `pytest tests/test_a.py`
- **THEN** the attempt gate runs `ruff check .` and then `pytest tests/test_a.py` in one gate shell process, and the journal's gate line names `ruff check . && pytest tests/test_a.py`

#### Scenario: Check before attempt_test_command
- **WHEN** a repo sets `attempt_check_command = "ruff check ."` and `attempt_test_command = "pytest -m unit"`, and a ticket has no gate command
- **THEN** the attempt gate command is `ruff check . && pytest -m unit`

#### Scenario: Setup applies to the check
- **WHEN** `gate_setup` is `export GATE_MARK=1` and `attempt_check_command` is `test "$GATE_MARK" = 1`
- **THEN** the check passes and the attempt command runs

#### Scenario: Failing check stops the attempt command
- **WHEN** `attempt_check_command` exits 1
- **THEN** the ticket's gate command is not run and the attempt gate fails

#### Scenario: Key missing or empty
- **WHEN** a repo has no `attempt_check_command`, or sets it to `""`
- **THEN** the shell receives exactly the script it received before this change, and the gate command text and fingerprint are unchanged

#### Scenario: Merge gate unchanged
- **WHEN** a repo sets `attempt_check_command` and `test_command = "pytest"`
- **THEN** the merge gate runs `pytest` without the check

#### Scenario: Changed check runs the gate again
- **WHEN** an attempt gate passed on a tree, and `attempt_check_command` is changed in `orch.toml` before the next attempt gate on the same tree
- **THEN** that attempt gate runs and is not reused

### Requirement: A failing attempt check is named
When the attempt check fails as a code failure, orch SHALL report `Attempt check failed (<check>). Reproduce with: <check>.` followed by the output tail, in the finding and the ticket history, and SHALL count a failed attempt gate. It SHALL NOT run `gate_rerun`. A check that fails as an environment failure SHALL be handled as an environment failure today, without counting an attempt.

#### Scenario: Lint failure named
- **WHEN** `attempt_check_command` is `ruff format --check .`, it exits 1 printing `Would reformat: src/a.py`, and the ticket has a gate command
- **THEN** the gate failure starts with `Attempt check failed (ruff format --check .)`, contains `Would reformat: src/a.py`, and does not contain the ticket's gate command as the failing command

#### Scenario: Missing checker is an environment failure
- **WHEN** `attempt_check_command` is `mypy` and the gate shell reports `mypy: command not found` (exit 127)
- **THEN** the failure is classified `env`, no attempt is counted, and the ticket is held as for other environment failures

### Requirement: attempt_check_command is validated and probed
The per-repo key `attempt_check_command` SHALL be optional. A value that is not a string SHALL be rejected at config load with a message naming the repo and the key. `orch doctor --gate` SHALL probe it like the other gate commands of the repo. Older orch versions ignore the key.

#### Scenario: Non-string value
- **WHEN** a repo sets `attempt_check_command = ["ruff", "check", "."]`
- **THEN** every `orch` command that loads the config exits non-zero naming the repo and `attempt_check_command`

#### Scenario: Doctor probes the check
- **WHEN** a repo sets `attempt_check_command = "sh -c true"` and `orch doctor --gate` runs
- **THEN** the gate line of that repo covers `attempt_check_command`

### Requirement: Gate rules choose gate commands by changed paths
A repo MAY set `[[repos.<db>.gate_rules]]`, each with `name`, `paths` (globs), `command` and optional `stages` (`attempt`, `integration`, `base`; default all). For a gate of stage S, orch SHALL take the changed paths from git against the gate's target. When every path matches a glob of a rule of S, the gate SHALL run, in one gate run, the commands of the matching rules of S in config order, each once, and log `<ticket>: gate rules <names> chosen for <n> changed paths`.

#### Scenario: Two rules cover the change
- **WHEN** a ticket merge changed `docs/a.md` and `src/b.py`, and the rules `docs` (`paths = ["docs/**"]`, `command = "make docs"`) and `code` (`paths = ["src/**"]`, `command = "pytest"`) apply to stage `base`
- **THEN** one gate runs `make docs` and then `pytest`, the run fails when either fails, and the log names `gate rules docs, code chosen for 2 changed paths`

#### Scenario: Glob stays within a segment
- **WHEN** a rule has `paths = ["docs/*.md"]` and a ticket changed only `docs/sub/a.md`
- **THEN** the rule does not cover the change and the stage's command runs

#### Scenario: Stage not listed
- **WHEN** a rule `docs` has `stages = ["integration"]` and a docs-only ticket merges into the base branch
- **THEN** the merge gate runs `test_command`

#### Scenario: Rule commands do not regroup
- **WHEN** two rules match and the first command is `false || true`
- **THEN** the second command still runs only after the first block succeeded, and both run in one gate shell process

#### Scenario: Hostile path name
- **WHEN** a docs rule covers `docs/**` and the ticket adds `docs/$(touch pwned).md`
- **THEN** the docs rule's command runs, the gate command text contains no part of the path, and no file `pwned` is created

#### Scenario: Different rules, different record
- **WHEN** a rule gate passed on a tree, and later a gate of the same stage runs `test_command` on the same tree
- **THEN** the later gate runs and is not reused

### Requirement: A changed path without a rule keeps the stage's command
The stage's command SHALL run as without rules when any changed path matches no rule of the stage, when the change has no paths, or when git cannot tell what changed; orch SHALL log `gate rules not used: <reason>` with the first uncovered path cleaned to one line. The release gate SHALL always run `test_command`. A gate chosen by rules SHALL NOT run `gate_rerun`. Without `gate_rules`, every gate SHALL run exactly as before.

#### Scenario: One uncovered path
- **WHEN** a docs rule covers `docs/**` and a ticket merge changed `docs/a.md` and `src/b.py`
- **THEN** the merge gate runs the stage's command and the log has `gate rules not used: src/b.py matches no rule`

#### Scenario: Diff fails
- **WHEN** the repo has rules and `git diff` against the target fails
- **THEN** the merge gate runs the stage's command, `ORCH_GATE_CHANGED` holds `*`, and the log has `gate rules not used: changed paths unknown`

#### Scenario: Release stays full
- **WHEN** a rule with `paths = ["**"]` and `stages = ["base"]` exists and the pipeline's release step runs its gate
- **THEN** the release gate runs `test_command`

#### Scenario: No rerun of a rule gate
- **WHEN** the repo sets `gate_rerun = "pytest --lf"` and a gate chosen by rules fails as a code failure
- **THEN** `pytest --lf` does not run and the gate fails

#### Scenario: No rules
- **WHEN** a repo has no `gate_rules`
- **THEN** every gate's command, script, fingerprint and journal line are the same as before this change

### Requirement: gate_rules is validated and probed
`gate_rules` SHALL be optional. Config load SHALL reject a value that is not a list of tables; a rule with a missing, empty or ill-typed `name`, `paths` or `command`; a name that is not `[a-z0-9][a-z0-9-]{0,31}` or repeats; an unknown stage or key; and a glob that is empty, starts with `/`, contains `\`, an empty, `.` or `..` segment, or `**` inside a segment. Messages SHALL name the repo and the key. `orch doctor --gate` SHALL probe each rule's command.

#### Scenario: Glob escapes the repo
- **WHEN** a rule has `paths = ["../x/**"]`
- **THEN** every `orch` command that loads the config exits non-zero naming the repo and `paths`

#### Scenario: Unknown stage
- **WHEN** a rule has `stages = ["release"]`
- **THEN** config load fails naming `stages`

#### Scenario: Invalid rule on reload
- **WHEN** `orch run` is running and `orch.toml` gains a rule without `command`
- **THEN** the loop logs `config reload failed` naming `command` and keeps the previous rules

#### Scenario: Doctor probes a rule
- **WHEN** a rule's command is `missing-tool docs` and `orch doctor --gate` runs
- **THEN** the gate check of that repo fails naming the rule and `missing-tool`

### Requirement: The docs explain gates in other languages
`docs/extending.md` SHALL have a section "Gates in other languages" that names the JUnit options of pytest, gotestsum, Vitest, jest-junit, cargo-nextest, Maven Surefire and Gradle, each written to run also where `ORCH_GATE_REPORT` is unset; says what needs the report; says failing-test ids come from pytest summary lines only; and shows affected-test selection from `ORCH_GATE_CHANGED` for Go, Vitest and Jest. (REQ-381)

#### Scenario: Runners named
- **WHEN** the section "Gates in other languages" is read
- **THEN** it names `gotestsum`, `vitest`, `jest-junit`, `cargo nextest`, `surefire` and `gradle`, and every recipe that names `ORCH_GATE_REPORT` uses it only when it is set

#### Scenario: Guarded recipe without the variable
- **WHEN** the section's pytest recipe runs through `bash -c` without `ORCH_GATE_REPORT` in a directory with one passing test
- **THEN** it passes and writes no XML file

#### Scenario: Linked from the README
- **WHEN** the README section "Gates" is read
- **THEN** it links to "Gates in other languages"
