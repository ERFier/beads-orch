## MODIFIED Requirements

### Requirement: Attempt gate command
After a work run, orch SHALL run the ticket's `TEST:` line as the gate command when the description has one. Otherwise it SHALL run the command chosen by gate rules of stage `attempt` when they apply, else the repo's `attempt_test_command` when that is set and not empty, else its `test_command`. When all are missing or empty, there SHALL be no gate and the run counts as passed. A role with `run_tests = false` SHALL skip this gate.

#### Scenario: TEST line present
- **WHEN** a ticket's description contains `TEST: pytest tests/test_a.py`, the repo's `attempt_test_command` is `pytest -m "not e2e"` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest tests/test_a.py`

#### Scenario: No TEST line, attempt_test_command set
- **WHEN** a ticket has no `TEST:` line, the repo's `attempt_test_command` is `pytest -m "not e2e"` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest -m "not e2e"`

#### Scenario: No TEST line
- **WHEN** a ticket has no `TEST:` line, the repo has no `attempt_test_command` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest`

#### Scenario: attempt_test_command not a string
- **WHEN** a repo sets `attempt_test_command = ["pytest"]`
- **THEN** every `orch` command that loads the config exits non-zero naming `attempt_test_command`

#### Scenario: Gate rule at the attempt gate
- **WHEN** a ticket without a `TEST:` line changed only `docs/a.md`, the repo's `attempt_test_command` is `pytest -m unit`, and a rule `docs` with `paths = ["docs/**"]`, `command = "make docs"` and the default stages exists
- **THEN** the attempt gate runs `make docs`

#### Scenario: TEST line wins over a gate rule
- **WHEN** the same ticket's description contains `TEST: pytest tests/test_a.py`
- **THEN** the attempt gate runs `pytest tests/test_a.py`

### Requirement: Merge gate runs the repo's full gate
Before merging, orch SHALL run `gate_setup` and the merge gate command, whatever the `TEST:` line and `attempt_test_command` say.
- Base-branch ticket merges, change merges, release: `test_command` (scope `full`).
- Integration-branch ticket merge: `integration_test_command`, else `test_command`.
- Applying gate rules of stage `integration` or `base` replace these; never at the release.
- Empty: the `TEST:` line, else no gate.
- Reuse: "A gate already passed on the same tree is not repeated".

#### Scenario: Narrowed TEST line
- **WHEN** a ticket's `TEST:` line is `pytest tests/test_a.py`, the repo's `test_command` is `pytest`, and the ticket is merged
- **THEN** the merge gate runs `pytest`

#### Scenario: attempt_test_command does not narrow the merge gate
- **WHEN** a repo's `attempt_test_command` is `pytest -m "not e2e"`, its `test_command` is `pytest`, and a ticket without a `TEST:` line is merged after its base branch moved
- **THEN** the merge gate runs `pytest`

#### Scenario: Repo without test_command
- **WHEN** the repo's `test_command` is empty and the ticket's `TEST:` line is `make check`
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
- **WHEN** a ticket that belongs to no integration change merges into the base branch of that repo
- **THEN** the merge gate runs `pytest`

#### Scenario: No integration_test_command
- **WHEN** a repo with integration branches sets only `test_command = "pytest"`
- **THEN** every merge gate runs `pytest`, as before this change

#### Scenario: Docs-only ticket merge into the base branch
- **WHEN** a repo sets `test_command = "pytest"` and a rule `docs` with `paths = ["openspec/**"]`, `command = "make docs"` and `stages = ["base"]`, and a standalone ticket that changed only `openspec/changes/x/proposal.md` merges into the base branch
- **THEN** the merge gate runs `make docs`

## ADDED Requirements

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
