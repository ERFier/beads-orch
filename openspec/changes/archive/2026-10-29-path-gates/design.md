# Design

## Context

The decisions rely on these code facts (`src/beads_orch/gitops.py`, `kinds.py`, `config.py`, `journal.py`, `doctor.py`; ADR-0011, ADR-0013, ADR-0028, ADR-0040):

- **Command choice.** `gitops._selected_cmd(i, db, merge, scope)` chooses the command.
  - Merge: `integration_test_command` for scope `integration` when it is non-empty, else `test_command`, else the `TEST:` line.
  - Attempt: the `TEST:` line, else `attempt_test_command`, else `test_command`.
  - `test_cmd` and `run_gate` prefix `attempt_check_command` for attempts only.
- **Callers of `run_gate`.**
  - `do_merge` (ticket merge): scope `integration` or `full`, `changed_base=f"refs/heads/{target}"`, after `ensure_base`.
  - `_merge_change` (change merge): scope `full`, `changed_base=f"refs/heads/{base}"`.
  - The work kind (`kinds.py`): the attempt gate. It runs after `commit_all` and `ensure_base(db, path, base=merge_base)`, without `changed_base`.
  - `release_gate` does not call `run_gate`. It runs `test_cmd({}, db, merge=True)` through `_gate_once`.
- **Changed paths.** `_changed_paths(path, changed_base)` runs `git diff --name-only -z --no-renames --no-ext-diff <base>...HEAD --` as an argument list. It returns `*\0` when git fails or `changed_base` is None. `gate_files` writes the result into `ORCH_GATE_CHANGED`, for merge gates only.
- **Reuse and rerun.** `gate_fingerprint(setup, command, scope)` hashes the command text. `_execute_gate` runs `gate_rerun` once after a code failure.
- **Journal.** `append_gate(...)` writes the gate line. `debt_window` and `_budget_gate` count passed `merge` lines of scope `full`.
- **Config.** `_check_gate_keys` checks gate keys at load. `reload_if_changed` keeps the old configuration on a `ConfigError`.
- **Doctor.** `doctor._GATE_FIELDS` lists the commands the `gate` check probes, deduplicated by text.

Goals:
- A repo can say in `orch.toml` which gate command a merge or attempt runs when it changes only certain paths, for example docs.
- Any path the rules do not cover keeps today's gate.

Non-goals:
- Narrowing the release gate.
- Named steps in a gate command.
- This repo's rules (workflow follow-up).
- CI replay.
- Pluggable backends.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs.
- The ADDED requirements get the reserved ids REQ-322..REQ-325 (reserved with `orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index.
- The security rule is the lettered case REQ-31 (f) of the existing merge-gate selection requirement, as the candidate asks ("no new id").
- The ADR number ADR-0061 is reserved.

| ID | Requirement | Capability |
|---|---|---|
| REQ-322 | Gate rules choose gate commands by changed paths | acceptance-gate |
| REQ-323 | A changed path without a rule keeps the stage's command | acceptance-gate |
| REQ-324 | gate_rules is validated and probed | acceptance-gate |
| REQ-325 | Gate lines name the rules that chose their command | run-journal |

The MODIFIED requirements "Attempt gate command" and "Merge gate runs the repo's full gate" have no index line of their own (they are covered by REQ-31). They keep that coverage.

## Decisions

### Decision 1: Rules are an array of tables in `orch.toml`

```toml
[[repos.app.gate_rules]]
name    = "docs"
paths   = ["docs/**", "openspec/**", "changelog.d/**", "*.md"]
command = "python -m sphinx -W -b html -c docs . \"$ORCH_GATE_REPORT/site\""
stages  = ["integration", "base"]   # optional; default all three
```

Keys of one rule:
- `name` (required): matches `[a-z0-9][a-z0-9-]{0,31}` and is unique within the repo.
- `paths` (required): a non-empty list of globs (Decision 2).
- `command` (required): a non-empty string.
- `stages` (optional): a non-empty list without duplicates of `attempt`, `integration` and `base`. The default is all three.

Any other key in a rule is rejected. So is a `gate_rules` value that is not a list of tables. Every `ConfigError` names the repo, the rule's position or name, and the key.

Stage names follow the gate target, not `ORCH_GATE_SCOPE`:
- `attempt`: the attempt gate.
- `integration`: a ticket merge into an integration branch (scope `integration`).
- `base`: a ticket merge or change merge into the base branch (scope `full`, but not the release).

`base` avoids calling a narrowed gate "full".

Rejected:
- **A table keyed by glob** (`[repos.x.gate_paths] "docs/**" = "cmd"`). It has no stage, no name for logs, and no order. TOML key quoting of globs is error-prone.
- **Per-stage keys** (`integration_test_command_paths`, `base_test_command_paths`). That adds three keys per idea and cannot express "docs and lint together".
- **Rules in a file inside the repo** (for example `.orch/gates.toml`). A ticket branch could change its own gate. `orch.toml` is loaded by orch from the system repo's checkout and changes only through a reviewed merge (threat model G25).
- **Using the scope names `attempt`, `integration` and `full` as stages.** A rule gate of stage `full` would not be full. The release, which is always full, could not be told apart.

### Decision 2: A segment-based glob, case-sensitive, from the standard library

A glob is matched against git's repository-relative path with `/` separators:
- Both are split at `/`.
- A pattern segment `**` matches zero or more path segments.
- Every other pattern segment matches exactly one path segment with `fnmatch.fnmatchcase`. So `*`, `?` and `[...]` never cross a `/`.
- The match is anchored at both ends: `docs/*.md` matches `docs/a.md` but not `docs/x/a.md` or `a/docs/a.md`.
- `*.md` matches only Markdown files at the root.

The matcher is a pure function in `gitops.py`, recursive over segments with memoisation, so its cost is linear in segments times pattern segments.

A glob is rejected at load when:
- it is empty or starts with `/`;
- it contains `\`, an empty segment (`a//b`, a trailing `/`), or a `.` or `..` segment;
- `**` appears inside a segment (`a**`).

Rejected:
- **`fnmatch` on the whole path.** `*` crosses `/`, so `docs/*.md` would also match `docs/x/y.md`. A broader match than the user meant narrows the gate, which is the unsafe direction.
- **`PurePosixPath.match`.** In Python 3.11 it is right-anchored (`*.md` matches `docs/a.md`) and has no `**`. `full_match` exists only from 3.13.
- **Regular expressions.** They are harder to read in `orch.toml`, a user pattern risks catastrophic backtracking, and they are unlike GitHub Actions `paths:`, which the candidate names.
- **Negated patterns (`!docs/generated/**`).** Order-dependent semantics. A rule set without negation that does not cover a path falls back safely (Decision 4).

### Decision 3: Changed paths come from git only, the same diff as `ORCH_GATE_CHANGED`

- The parsing of `_changed_paths` is shared by `ORCH_GATE_CHANGED` and the rule choice: `changed_paths(path, changed_base) -> tuple[str, ...] | None`, where None means git could not tell. So both see the same paths.
- **Merge gates** use the `changed_base` their callers already pass (`refs/heads/<target>` and `refs/heads/<base>`).
- **The attempt gate** gets `changed_base=f"refs/heads/{merge_base}"` from the work kind. It runs after `commit_all` and `ensure_base`, so `<merge_base>...HEAD` holds everything the ticket changed against its target.
- The attempt gate still gets no `ORCH_GATE_CHANGED` file (ADR-0028 Decision 2 table unchanged).
- The diff is computed once per `run_gate` call: before the reuse check, and only when the repo has rules for that stage.

Ticket text never chooses a path, a rule or a stage. Paths are compared with globs and logged after `one_line`, capped at 200 characters. They never become part of a command or an argument.

Rejected:
- **Paths from the agent's result file or the ticket** (for example a "docs-only" label). That is untrusted data deciding a gate (G13).
- **`git status` of the worktree for the attempt gate.** orch commits the run before the gate, so the committed diff is complete. A second source could disagree with the merge gate's view.

### Decision 4: All paths covered, or the stage's command

For a gate of stage `S`, let `R` be the rules whose `stages` hold `S`, in config order. Let `P` be the changed paths.

- **Rules apply** only when `R` is not empty, `P` is not None (git told), `P` is not empty, and every path in `P` matches at least one glob of at least one rule in `R`.
- **The chosen command.** Take the commands of the rules in `R` that match at least one path, in config order. An identical command text is kept once.
- **Otherwise** the stage's command runs exactly as today (`_selected_cmd`). The log says why when `R` is not empty:
  - `gate rules not used: <path> matches no rule` (the first uncovered path in diff order);
  - `gate rules not used: no changed paths`;
  - `gate rules not used: changed paths unknown`.
- **Attempt stage.** A ticket's `TEST:` line wins: rules are consulted only when the ticket has none, and then replace `attempt_test_command`/`test_command`. `attempt_check_command` is still prefixed (ADR-0040).
- **Merge stages.** Rules replace the scope's command, `test_command` and the `TEST:` fallback. A repo without `test_command` can thus get a gate from rules where it had none, which is more checking, not less.
- **The release gate** never consults rules: `release_gate` is unchanged.

Rejected:
- **Running the matching rules' commands plus the stage's command for uncovered paths** (GitHub Actions runs every workflow whose filter matches). The stage's command already covers everything, so adding rule commands to it only costs time.
- **Treating an empty diff as "nothing to test".** A ticket merge with no changed paths is rare and its meaning unclear (for example a merge that only moved the base). The safe default is the stage's command.
- **Letting rules override the `TEST:` line at the attempt gate.** The `TEST:` line is the planner's selection for this ticket. Rules would make it run more or less than the ticket says.

### Decision 5: One gate run with a composed command; no rerun

- **Composing.** With one chosen command, the gate command is that text, so it is identical to a plain configured command. With several, each runs in its own guarded block and the blocks are joined in order: `{ <c1>\n} && { <c2>\n}`. A `||`, `;` or trailing comment in one command cannot regroup another (the reasoning of REQ-26 for `gate_setup`).
- **Where the text is used.** That text is the gate command everywhere: in the log, the journal, `$GATE_RESULT`, `Reproduce with:` and the reuse fingerprint. So a rule gate and a full gate on the same tree never reuse each other's record, and an edited rule command runs again.
- **What stays the same.** It runs through `_execute_gate` like any gate: `gate_setup`, the report directory and `ORCH_GATE_CHANGED` for merge gates, the timeout, journal lines and flaky handling.
- **No rerun.** A gate whose command was chosen by rules runs no `gate_rerun`. `gate_rerun` is written for the stage's command (in this repo `pytest --lf`). After a failed docs build it would test something else, and its pass would let the failure through as "flaky".

Rejected:
- **One gate run per rule.** That means several journal lines, reports and timeouts per merge, and an unclear verdict when one rule is reused and another not.
- **Joining with plain `&&`.** `a || b && c` would regroup.
- **Rerunning the same rule command once.** That needs a new rerun rule. Rule gates are expected to be short and deterministic. A flaky rule gate can be handled later if it shows up in the journal.

### Decision 6: The journal names the rules; debt and budget skip them

- **Journal field.** A gate line whose command was chosen by rules gets the optional field `rules`: the rule names in config order, each cut like other names. Lines of the stage's command get no field. So without rules every line is byte-identical to today's.
- **Readers.** `journal.debt_window` and `journal._budget_gate` skip lines with a `rules` field, so a 20 s docs gate never lowers the measured full-gate time (ADR-0028 Decision 6, ADR-0049) or a change's test budget (ADR-0029). `gate_scope` is unchanged: a `base` rule gate still has scope `full`.
- **Log line.** Before `<ticket>: <stage> gate started`, orch logs `<ticket>: gate rules <name>, <name> chosen for <n> changed paths`.

Rejected:
- **A new scope value (`paths`).** `ORCH_GATE_SCOPE` and the journal scope tell selectors and metrics the merge target. A new value would break `--orch-affected` and every reader that maps scopes.
- **Counting rule gates in the debt window.** A run of docs merges would hide a slow suite.

### Decision 7: Validation and doctor

- **Validation.** `config._check_gate_rules(repos)` runs in `Config.load` next to `_check_gate_keys`. It raises a `ConfigError` (exit 2 at start; on reload logged and the old configuration kept, REQ-32 (f)) with messages like:
  - `orch.toml: [repos.<db>] gate_rules must be a list of tables, got <v!r>`;
  - `orch.toml: [repos.<db>] gate_rules[<n>] <key> ...`.

  Globs are checked as in Decision 2.
- **Doctor.** `orch doctor --gate` probes each rule's command after `gate_setup`, deduplicated with the other gate commands. A rule command that is not found is reported like a missing `test_command` program, naming the rule.

Rejected:
- **Warning instead of failing on a bad glob.** A rule silently matching nothing would only fall back, which is safe but confusing. A rule matching too much is unsafe. Failing at load shows both.

## Invariants

- **No push, no tag, no new merge path.** Only the command a gate runs changes. Branch moves still go through `merge_into` after a passing gate.
- **Hooks never stop the loop:** not touched; no new event.
- **One gate shell process per gate**, `[*gate_shell, script]` as an argument list, no `shell=True` (REQ-32 (e)).
- **Ticket text, agent output and paths never become code.** Rules and commands come only from the loaded `orch.toml`, and paths only from `git diff` (REQ-31 (f)). The `TEST:` line stays the one ticket-provided command.
- **The release gate always runs `test_command`**, so nothing reaches a release without the full suite.
- **Backwards compatible.** Without `gate_rules`, `_selected_cmd`, fingerprints, journal lines and the gate environment are unchanged.

## Risks and trade-offs

- **An operator rule that is too broad** (`paths = ["**"]`, `command = "true"`) merges code into the base branch without the suite. This is accepted: `orch.toml` is trusted operator configuration, and the release gate stays full. It folds into R-28 (merge gate narrowed); no new `R-` id. The STRIDE row is G28 (Decision 3 and REQ-31 (f)).
- **A path a rule's command does not really check** (for example a test that reads `README.md` while the docs rule runs only the docs build). The rule author has to put such readers into the rule's command. `tests/affected.py`'s reader table names them for this repo. The workflow follow-up does this for this repo.
- **Saving not measured.** The 472 s observation shows the cost of today's full gate on a docs-only merge, not the cost of a docs rule. The workflow follow-up measures it.

## Migration

None. The key is optional; older orch versions ignore it. A workspace adds rules when it wants them.
