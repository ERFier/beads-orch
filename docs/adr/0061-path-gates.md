# ADR-0061: Gate rules choose the gate command by changed paths

Status: Accepted · Date: 2026-10-29 · Candidate `beads-orch-b6fw` · Spec `openspec/changes/path-gates` · Builds on ADR-0011 (gate shell, `gate_setup`), ADR-0013 (reuse, `gate_rerun`), ADR-0028 Decisions 1, 2, 5 and 6 and its docs-only-gate amendment, ADR-0029 (test budget), ADR-0040 (attempt check) and ADR-0049

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Edited in place: 2026-10-29 (beads-orch-1ojq): measured saving of the docs rule recorded; 2026-11-09: note that the code moved to services/adapters/app gate modules (ADR-0163).

> **Note (2026-11-09):** These rules stand unchanged; their code now lives in `services/gate.py`, `adapters/gate.py` and `app/gate.py` ([ADR-0163](0163-gitops-gate-split.md)).

## Context

- **Docs-only merges into the base branch run the whole suite.** The proposal merge of `beads-orch-xygp` ran the full `test_command` for 472 s, though it changed only files below `openspec/changes/`. Every change pays this twice into `develop`: once for its proposal and once for its archive ticket. Both are standalone ticket merges of scope `full` (ADR-0028 Decision 1), so `integration_test_command` does not apply to them.
- **The existing narrowing is Python-only and integration-only.** docs-only-gate (ADR-0028, amendment "documentation paths select only their readers", v0.23.0) narrows only merges into an integration branch, and only through this repo's pytest option `--orch-affected` (`tests/affected.py`). Another project cannot use it without writing its own selector, and no repo can narrow a merge into its base branch.
- **orch already has the data.** For every merge gate, `gitops._changed_paths` computes the changed paths with `git diff --name-only -z <target>...HEAD` and hands them to the gate as a file (`ORCH_GATE_CHANGED`, ADR-0028 Decision 2). Only the gate command reads them; orch's command choice (`gitops._selected_cmd`) ignores them.
- **The saving is a hypothesis until measured.** The 472 s is one observation of today's full gate on a docs-only merge, not of a docs rule. The requirements claim no time saving; they describe which command runs.

This ADR takes the candidate `beads-orch-b6fw`.

Code facts the decisions rely on (`src/beads_orch/gitops.py`, `kinds.py`, `config.py`, `journal.py`, `doctor.py`; 2026-10-29):

- **Command choice.** `gitops._selected_cmd(i, db, merge, scope)`:
  - merge: `integration_test_command` for scope `integration` when it is non-empty, else `test_command`, else the `TEST:` line;
  - attempt: the `TEST:` line, else `attempt_test_command`, else `test_command`;
  - `test_cmd` and `run_gate` prefix `attempt_check_command` for attempts only (ADR-0040).
- **Callers of `run_gate`.** `do_merge` (ticket merge; scope `integration` or `full`, `changed_base=f"refs/heads/{target}"`, after `ensure_base`); `_merge_change` (change merge; scope `full`, `changed_base=f"refs/heads/{base}"`); the work kind in `kinds.py` (the attempt gate, after `commit_all` and `ensure_base(db, path, base=merge_base)`, without `changed_base`). `release_gate` does not call `run_gate`; it runs `test_cmd({}, db, merge=True)` through `_gate_once`.
- **Changed paths.** `_changed_paths(path, changed_base)` runs `git diff --name-only -z --no-renames --no-ext-diff <base>...HEAD --` as an argument list and returns `*\0` when git fails or `changed_base` is None. `gate_files` writes it into `ORCH_GATE_CHANGED`, for merge gates only.
- **Reuse and rerun.** `gate_fingerprint(setup, command, scope)` hashes the command text. `_execute_gate` runs `gate_rerun` once after a code failure.
- **Journal.** `append_gate(...)` writes the gate line. `debt_window` and `_budget_gate` count passed `merge` lines of scope `full`.
- **Config and doctor.** `_check_gate_keys` checks the gate keys at load; `reload_if_changed` keeps the old configuration on a `ConfigError`. `doctor._GATE_FIELDS` lists the commands the `gate` check probes, deduplicated by text.

Goals: a repo can say in `orch.toml` which gate command a merge or attempt runs when it changes only certain paths, for example docs; any path the rules do not cover keeps today's gate.

Non-goals: narrowing the release gate; a gate command written as named steps (backlog `beads-orch-43qf`); replaying CI files (`beads-orch-9dxo`); pluggable gate backends (`beads-orch-nqhi`); this repo's own rules and the measurement (the Workflow follow-up of `tasks.md`); changing `ORCH_GATE_SCOPE`, `ORCH_GATE_CHANGED` or `--orch-affected`; rules for `gate_rerun` or pipeline `command:` steps; progress estimates that tell rule gates apart.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The ADDED requirements have the reserved ids REQ-322 to REQ-325, class `spec` in the Requirement index of `docs/security/threat-model.md`. ADR-0061 was reserved the same way. The security rule is the lettered case **REQ-31 (f)** of the existing merge-gate selection requirement (no new id). The MODIFIED requirements "Attempt gate command" and "Merge gate runs the repo's full gate" have no index line of their own and keep their coverage by REQ-31. No new `R-` id: the risk folds into R-28.

| ID | Class | Requirement | Capability |
|---|---|---|---|
| REQ-322 | `spec` | Gate rules choose gate commands by changed paths | `acceptance-gate` |
| REQ-323 | `spec` | A changed path without a rule keeps the stage's command | `acceptance-gate` |
| REQ-324 | `spec` | gate_rules is validated and probed | `acceptance-gate` |
| REQ-325 | `spec` | Gate lines name the rules that chose their command | `run-journal` |

## Decision

### 1. Rules are an array of tables in `orch.toml` (REQ-324)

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
- `stages` (optional): a non-empty list without duplicates of `attempt`, `integration` and `base`; default all three.

Any other key in a rule is rejected, and so is a `gate_rules` value that is not a list of tables. Every `ConfigError` names the repo, the rule's position or name, and the key.

Stage names follow the gate target, not `ORCH_GATE_SCOPE`:

- `attempt`: the attempt gate;
- `integration`: a ticket merge into an integration branch (scope `integration`);
- `base`: a ticket merge or change merge into the base branch (scope `full`), but not the release.

The scope names are not used because a rule gate of stage `full` would not be full, and the release, which is always full, could not be told apart. `base` avoids calling a narrowed gate "full".

Rejected:

- **A table keyed by glob** (`[repos.x.gate_paths] "docs/**" = "cmd"`): no stage, no name for logs, no order; TOML key quoting of globs is error-prone.
- **Per-stage keys** (`integration_test_command_paths`, `base_test_command_paths`): three keys per idea, and cannot express "docs and lint together".
- **Rules in a file inside the repo** (for example `.orch/gates.toml`): a ticket branch could change its own gate. `orch.toml` is loaded by orch from the system repo's checkout and changes only through a reviewed merge (threat model G25).
- **The scope names `attempt`, `integration` and `full` as stages**: see above.

### 2. A segment-based glob, case-sensitive, from the standard library (REQ-324)

A glob is matched against git's repository-relative path with `/` separators:

- Both are split at `/`.
- A pattern segment `**` matches zero or more path segments.
- Every other pattern segment matches exactly one path segment with `fnmatch.fnmatchcase`, so `*`, `?` and `[...]` never cross a `/`.
- The match is anchored at both ends: `docs/*.md` matches `docs/a.md` but not `docs/x/a.md` or `a/docs/a.md`; `*.md` matches only Markdown files at the root; `docs/**` matches `docs`, `docs/a.md` and `docs/x/y.md`.

The matcher is a pure function in `gitops.py`, recursive over segments with memoisation, so its cost is bounded by path segments times pattern segments.

A glob is rejected at load when it is empty or starts with `/`; contains `\`, an empty segment (`a//b`, a trailing `/`), or a `.` or `..` segment; or has `**` inside a segment (`a**`).

Rejected:

- **`fnmatch` on the whole path**: `*` crosses `/`, so `docs/*.md` would also match `docs/x/y.md`. A broader match than meant narrows the gate, the unsafe direction.
- **`PurePosixPath.match`**: right-anchored in Python 3.11 (`*.md` matches `docs/a.md`) and without `**`; `full_match` exists only from 3.13.
- **Regular expressions**: harder to read in `orch.toml`, a user pattern risks catastrophic backtracking, and unlike GitHub Actions `paths:`, which the candidate names.
- **Negated patterns (`!docs/generated/**`)**: order-dependent semantics. A rule set without negation that does not cover a path falls back safely (Decision 4).

### 3. Changed paths come from git only, the same diff as `ORCH_GATE_CHANGED` (REQ-322, REQ-323, REQ-31 (f))

- The parsing of `_changed_paths` is factored into `changed_paths(path, changed_base) -> tuple[str, ...] | None`, shared by `ORCH_GATE_CHANGED` and the rule choice; None means git could not tell. Both see the same paths, and `ORCH_GATE_CHANGED` keeps its exact bytes.
- **Merge gates** use the `changed_base` their callers already pass (`refs/heads/<target>` in `do_merge`, `refs/heads/<base>` in `_merge_change`).
- **The attempt gate** gets `changed_base=f"refs/heads/{merge_base}"` from the work kind. It runs after `commit_all` and `ensure_base`, so `<merge_base>...HEAD` holds everything the ticket changed against its target.
- The attempt gate **still gets no `ORCH_GATE_CHANGED` file** (ADR-0028 Decision 2 table unchanged); `run_gate` uses `changed_base` for attempts only to choose rules.
- The diff is computed once per `run_gate` call, before the reuse check, and only when the repo has rules for that stage.

Ticket text never chooses a path, a rule or a stage. Paths are compared with globs and logged after `one_line`, capped at 200 characters. They never become part of a command or an argument.

Rejected:

- **Paths from the agent's result file or the ticket** (for example a "docs-only" label): untrusted data deciding a gate (G13).
- **`git status` of the worktree for the attempt gate**: orch commits the run before the gate, so the committed diff is complete; a second source could disagree with the merge gate's view.

### 4. All paths covered, or the stage's command (REQ-322, REQ-323, REQ-31 (f))

For a gate of stage `S`, let `R` be the rules whose `stages` hold `S`, in config order, and `P` the changed paths.

- **Rules apply** only when `R` is not empty, `P` is not None (git told), `P` is not empty, and every path in `P` matches at least one glob of at least one rule in `R`.
- **The chosen command**: the commands of the rules in `R` that match at least one path, in config order; an identical command text is kept once.
- **Otherwise** the stage's command runs exactly as today (`_selected_cmd`). When `R` is not empty the log says why, with one of three reasons:
  - `<ticket>: gate rules not used: <path> matches no rule` (the first uncovered path in diff order, after `one_line`);
  - `<ticket>: gate rules not used: no changed paths`;
  - `<ticket>: gate rules not used: changed paths unknown`.
- **Attempt stage.** A ticket's `TEST:` line wins: rules are consulted only when the ticket has none, and then replace `attempt_test_command`/`test_command`. `attempt_check_command` is still prefixed (ADR-0040), so with `attempt_check_command = "true"` the attempt command is `true && <rule command>`.
- **Merge stages.** Rules replace the scope's command, `test_command` and the `TEST:` fallback. A repo without `test_command` can thus get a gate from rules where it had none, which is more checking, not less.
- **The release gate never consults rules**: `release_gate` and `test_cmd` are unchanged, so the release always runs `test_command`.

Rejected:

- **Running the matching rules' commands plus the stage's command for uncovered paths** (GitHub Actions runs every workflow whose filter matches): the stage's command already covers everything, so adding rule commands only costs time.
- **Treating an empty diff as "nothing to test"**: rare, with unclear meaning (for example a merge that only moved the base); the safe default is the stage's command.
- **Letting rules override the `TEST:` line at the attempt gate**: the `TEST:` line is the planner's selection for this ticket; rules would make it run more or less than the ticket says.

### 5. One gate run with a composed command; no rerun (REQ-322, REQ-323, REQ-31 (f))

- **Composing.** With one chosen command, the gate command is that text, identical to a plain configured command. With several, each runs in its own guarded block and the blocks are joined in order: `{ <c1>\n} && { <c2>\n}`. A `||`, `;` or trailing comment in one command cannot regroup another (the reasoning of REQ-26 for `gate_setup`).
- **Where the text is used.** The composed text is the gate command everywhere: in the log, the journal, `$GATE_RESULT`, `Reproduce with:` and the reuse fingerprint. A rule gate and a full gate on the same tree never reuse each other's record, and an edited rule command runs again.
- **What stays the same.** It runs through `_execute_gate` like any gate: `gate_setup`, the report directory, `ORCH_GATE_CHANGED` for merge gates, the timeout, journal lines and flaky handling; one gate shell process `[*gate_shell, script]`.
- **No `gate_rerun`.** A gate whose command was chosen by rules runs no `gate_rerun`. `gate_rerun` is written for the stage's command (in this repo `pytest --lf`); after a failed docs build it would test something else, and its pass would let the failure through as "flaky".

Rejected:

- **One gate run per rule**: several journal lines, reports and timeouts per merge, and an unclear verdict when one rule is reused and another not.
- **Joining with plain `&&`**: `a || b && c` would regroup.
- **Rerunning the same rule command once**: needs a new rerun rule; rule gates are expected to be short and deterministic. A flaky rule gate can be handled later if it shows up in the journal.

### 6. The journal names the rules; debt and budget skip them (REQ-325)

- **Journal field.** A gate line whose command was chosen by rules gets the optional field `rules`: the rule names in config order, each cut like other names. Lines of the stage's command get no field, so without rules every line is byte-identical to today's. A reused rule gate's line carries the field too.
- **Readers.** `journal.debt_window` and `journal._budget_gate` skip lines with a `rules` field, so a 20 s docs gate never lowers the measured full-gate time (ADR-0028 Decision 6, ADR-0049) or a change's test budget (ADR-0029). `gate_scope` is unchanged: a `base` rule gate still has scope `full`. Readers treat a line without `rules` as a line of the stage's command.
- **Log lines.** Before `<ticket>: <stage> gate started`, orch logs `<ticket>: gate rules <name>, <name> chosen for <n> changed paths`; when rules exist for the stage but do not apply, the `gate rules not used: <reason>` line of Decision 4.

Rejected:

- **A new scope value (`paths`)**: `ORCH_GATE_SCOPE` and the journal scope tell selectors and metrics the merge target; a new value would break `--orch-affected` and every reader that maps scopes.
- **Counting rule gates in the debt window**: a run of docs merges would hide a slow suite.

### 7. Validation and doctor (REQ-324)

- **Validation.** `config._check_gate_rules(repos)` runs in `Config.load` next to `_check_gate_keys`. It raises a `ConfigError` (exit 2 at start; on reload logged as `config reload failed` and the old configuration kept, REQ-32 (f)) with messages like:
  - `orch.toml: [repos.<db>] gate_rules must be a list of tables, got <v!r>`;
  - `orch.toml: [repos.<db>] gate_rules[<n>] <key> ...`.

  Globs are checked as in Decision 2.
- **Doctor.** `orch doctor --gate` probes each rule's command after `gate_setup`, deduplicated by text with the other gate commands of `_GATE_FIELDS`. A rule command that is not found is reported like a missing `test_command` program, naming the rule (`gate_rules[docs]`).

Rejected:

- **Warning instead of failing on a bad glob**: a rule silently matching nothing only falls back, which is safe but confusing; a rule matching too much is unsafe. Failing at load shows both.

### Compatibility

This change adds one `orch.toml` key (`gate_rules`) and one optional journal field (`rules`); no `state.json` field, result-file field, hook event, kind, label, CLI command or option, environment variable, module of `beads_orch` or dependency. `tests/fakes/` unchanged; not BREAKING. Without `gate_rules`, `_selected_cmd`, the gate scripts, fingerprints, journal lines and the gate environment are unchanged, and older orch versions ignore the key and the field. One `added` changelog fragment (`changelog.d/+path-gates.added.md`, task 6.1).

## Invariants

- **No push, no tag, no new merge path.** Only the command a gate runs changes. Branch moves still go through `merge_into` after a passing gate.
- **A plugin hook can never stop the loop.** Untouched; no new event.
- **One gate shell process per gate**, `[*gate_shell, script]` as an argument list, no `shell=True` (REQ-32 (e)).
- **Ticket text, agent output and paths never become code.** Rules and commands come only from the loaded `orch.toml`, paths only from `git diff` (REQ-31 (f)). The `TEST:` line stays the one ticket-provided command.
- **The release gate always runs `test_command`**, so nothing reaches a release without the full suite.
- **Backwards compatible.** Without `gate_rules` every gate runs exactly as before.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **An operator rule that is too broad** (`paths = ["**"]`, `command = "true"`) merges code into the base branch without the suite. | Accepted: `orch.toml` is trusted operator configuration, and the release gate stays full. It folds into **R-28** (merge gate narrowed); no new `R-` id. STRIDE row G33 (named G28 in the design; G28 was taken). |
| **A path a rule's command does not really check** (for example a test that reads `README.md` while the docs rule runs only the docs build). | The rule author puts such readers into the rule's command; `tests/affected.py`'s reader table names them for this repo, and the Workflow follow-up does this for this repo. `docs/extending.md` states the hint (task 6.1). |
| **Saving not measured.** The 472 s shows the cost of today's full gate on a docs-only merge, not of a docs rule. | The Workflow follow-up measures it and records it here as an amendment. If there is no saving, the rule is removed; the default is unchanged. |
| **A flaky rule gate** fails without a rerun. | Accepted; rule gates are expected to be short and deterministic. The journal's `rules` field makes such failures visible for a later decision. |

Measured saving: see the amendment of 2026-10-29 below.

Security (the threat-model assessment is a separate ticket of the security architect, role `security-arch`): the security rule is REQ-31 (f) — rules and their commands come only from the loaded `orch.toml`, paths only from `git diff` against the target computed by orch, compared and logged after `one_line` and never part of a command or argument; any uncovered path, an empty change or a failed diff runs the stage's command; the release gate always runs `test_command`; a rule gate runs no `gate_rerun`. Its test cases are the hostile-path, release and rerun scenarios of the delta spec. STRIDE row G33 (named G28 in the design; G28 was taken), P5 `run_gate`, rule choice, **T**, folding into R-28; the security-arch ticket confirms the id. This ADR's ticket adds only the four Requirement index lines REQ-322..REQ-325.

## Implementation guidance

The tickets are the tasks of `openspec/changes/path-gates/tasks.md`; each names its files and its `TEST:` command.

| Task | Decisions | Files | Proving tests |
|---|---|---|---|
| 1.1 | all | this ADR, `docs/decisions.md`, `docs/security/threat-model.md` | `tests/unit/test_req_index.py` and the doc checks |
| 2.1 | 1, 2, 7 | `src/beads_orch/config.py`, `tests/unit/test_config_gate_rules.py` (new), `tests/integration/test_config_gate_scope_reload.py` | `test_req324_rejects`, `test_req324_accepts`, `test_req324_reload_keeps_rules` |
| 3.1 | 2, 4, 5 | `src/beads_orch/gitops.py`, `tests/unit/test_gate_rules.py` (new) | `test_req322_glob`, `test_req322_glob_linear`, `test_req322_choice`, `test_req322_compose_no_regroup` |
| 3.2 | 3, 4, 5 | `src/beads_orch/gitops.py`, `src/beads_orch/kinds.py`, `tests/integration/test_gate_rules.py` (new) | `test_req322_base_merge_docs_only`, `test_req322_two_rules`, `test_req322_integration_and_stage`, `test_req322_attempt`, `test_req322_hostile_path`, `test_req322_reuse_by_command`, `test_req323_uncovered_path`, `test_req323_diff_fails`, `test_req323_no_rerun`, `test_req323_release_full`, `test_req323_no_rules` |
| 4.1 | 6 | `src/beads_orch/journal.py`, `src/beads_orch/gitops.py`, `tests/unit/test_journal.py`, `tests/unit/test_test_budget.py`, `tests/integration/test_gate_rules.py` | `test_req325_field`, `test_req325_debt_window`, `test_req325_budget`, `test_req325_journaled` |
| 5.1 | 7 | `src/beads_orch/doctor.py`, `tests/integration/test_doctor_gate.py` | `test_req324_doctor_probes_rule` |
| 6.1 | all | `docs/extending.md`, `docs/architecture.md`, both `orch.toml` templates, `changelog.d/+path-gates.added.md` | existing template and doc tests, `tests/integration/test_extending.py` |
| 7.1 | all | fixes only | full gate, `openspec validate path-gates --strict` |

```python
# config.py
def glob_problem(pattern: str) -> str | None: ...       # None when the glob is valid (Decision 2)
def _check_gate_rules(repos: dict[str, dict[str, Any]]) -> None: ...  # raises ConfigError

# gitops.py
def glob_match(pattern: str, path: str) -> bool: ...    # segment-based, memoised
class RuleChoice(NamedTuple):
    names: tuple[str, ...]
    command: str   # "" when rules do not apply
    reason: str    # "" when no rule has the stage, else the "not used" reason
def choose_rules(rules: list[dict[str, Any]], stage: str,
                 paths: tuple[str, ...] | None) -> RuleChoice: ...
def compose(commands: list[str]) -> str: ...            # one as is; several "{ c1\n} && { c2\n}"
def changed_paths(path: Path, changed_base: str | None) -> tuple[str, ...] | None: ...

# journal.py
def append_gate(..., rules: tuple[str, ...] | None = None) -> None: ...
```

- Stage mapping in `run_gate`: attempt → `attempt`; scope `integration` → `integration`; scope `full` → `base`. `release_gate` and `test_cmd` are not touched.
- Error paths: an invalid rule is a `ConfigError` at load (exit 2) or a logged `config reload failed` keeping the old rules; a failing `git diff` yields None and the stage's command (reason `changed paths unknown`); a failing rule command fails the gate like any gate, without `gate_rerun`.
- Mark tasks 3.2 and 4.1 `security-sensitive` (they touch the gate) and 5.1 (it runs the doctor's subprocess probe).
- No new e2e test; `tests/fakes/` does not change; no existing test changes its expectations.

## Migration

None for workspaces. The key is optional; older orch versions ignore it. A workspace adds rules when it wants them.

For this repo (`tasks.md` "Workflow follow-up", an amendment of this ADR):

- The `close-candidates` step closes the candidate `beads-orch-b6fw`.
- After the release, a human adds rules to this repo's `orch.toml` in a reviewed ticket: a `docs` rule for `docs/**`, `openspec/**`, `changelog.d/**` and `*.md`, stages `integration` and `base`, whose command runs `ruff check .`, the unit tier, the doc readers of `tests/affected.py`'s reader table (today `tests/integration/test_extending.py`) and the strict docs build of ADR-0058; no rule for `src/**` or `tests/**`.
- A markdown linter for the docs rule needs a tool decision first (ADR-0004 dev-tool rules).
- Measure the gate duration (from `orch metrics` or `runs.jsonl`, lines with `rules`) of the next change's proposal and archive merges against the 472 s of `beads-orch-xygp`, and write the numbers into this ADR as an amendment. If there is no saving, remove the rule.
- The backlog ticket `beads-orch-43qf` (named gate steps) stays open.

## Amendment (2026-10-29, beads-orch-1ojq: measured saving)

The `docs` rule of the Workflow follow-up is in this repo's `orch.toml` since the release of path-gates (0.38.0). It differs from the suggested rule in one point: the unit tier runs with `-n "${ORCH_GATE_WORKERS:-auto}"` like the other gate commands, because its scope has no `serial` tests and one process would take several minutes. Its command is `ruff check .`, then pytest over `tests/unit` and `tests/integration/test_extending.py` (the only doc reader in `tests/affected.py`'s reader table), then the strict docs build of ADR-0058. `orch doctor --gate` passes.

Measured on the next change, workflow-followups, and the one after it (journal lines with `rules: ["docs"]`, all passed, first runs, workers auto, nice 0, a 6-core host):

| Gate | Stage | Duration |
|---|---|---|
| proposal merge `beads-orch-7761.1` | base (scope `full`) | 48.8 s |
| archive merge `beads-orch-7761.18` | integration | 48.2 s |
| decision document merge `beads-orch-c58l` | base (scope `full`) | 67.9 s |
| proposal merge `beads-orch-opdc.1` (prompt-show) | base (scope `full`) | 48.0 s |
| other docs-only merges (`7761.3`, `7761.4`, `7761.17`, `opdc.3`, `opdc.4`) | integration | 45.5 to 49.8 s |

Against the 472 s of `beads-orch-xygp`, a docs-only proposal or archive merge now gates in about 48 s, a saving of about 90 % (about 7 minutes per merge). For comparison, the full gates of the same day without a rule took 450 to 475 s (the change merge of workflow-followups, which touched `src/`, 452 s), so the reference still holds on this host. Every merge with a path under `src/` or `tests/` fell back to the stage's command, as Decision 4 requires. The rule stays.

Open point: the rule's command writes no JUnit report, so a rule gate logs `gate report: no JUnit files` and its journal line has no test counts; a failing docs gate cannot name its tests. Adding `--junitxml="$ORCH_GATE_REPORT/par.xml"` to the rule's pytest call in `orch.toml` closes it; that is operator configuration and needs no change here.
