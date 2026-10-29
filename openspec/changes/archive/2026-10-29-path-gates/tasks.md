# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-322..REQ-325 and the ADR the reserved number ADR-0061; keep them. The security rule is the lettered case REQ-31 (f), not a new id.

There is no new e2e test. Choosing a command is a pure function (unit). Running a chosen command needs a real gate shell and git, which an integration test in a temporary repo shows. `tests/fakes/` does not change. No existing test changes its expectations, and none is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0061-path-gates.md`.
  - Content:
    - design Decisions 1–7, their rejected alternatives, the invariants and the risks;
    - the observation of the proposal's Why (the 472 s proposal merge of `beads-orch-xygp`; docs-only-gate is integration-only and works through `--orch-affected` only);
    - builds on ADR-0011 (gate shell, `gate_setup`), ADR-0013 (reuse, `gate_rerun`), ADR-0028 Decisions 1, 2, 5 and 6 and its docs-only-gate amendment, ADR-0029 (test budget), ADR-0040 (attempt check) and ADR-0049;
    - names the candidate `beads-orch-b6fw` and the requirements REQ-322..REQ-325;
    - says the change is not BREAKING and adds one `orch.toml` key (`gate_rules`) and one optional journal field (`rules`), and no state field, result-file field, hook event, kind, label, CLI command or option, environment variable, module or dependency.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - In `docs/security/threat-model.md`:
    - add case (f) to REQ-31. Rules and their commands come only from the loaded `orch.toml`, and paths only from `git diff` against the target computed by orch. Paths are compared and logged after `one_line`, and never reach a command or an argument. Any uncovered path, an empty change or a failed diff runs the stage's command. The release gate always runs `test_command`. A rule gate runs no `gate_rerun`. Test cases: the hostile-path, release and rerun scenarios of the delta spec;
    - add STRIDE row G28 (P5 `run_gate`, rule choice, **T**) that folds into R-28 (no new `R-` id);
    - add the index lines REQ-322..REQ-325 with class `spec`, and a mapping paragraph in the style of REQ-302..REQ-311 (status **planned**).
  - Files: `docs/adr/0061-path-gates.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Configuration

- [ ] 2.1 Validate `gate_rules` (design Decisions 1, 2 and 7).
  - `config.py`: `_check_gate_rules(repos)`, called in `Config.load` next to `_check_gate_keys`. It runs the shape checks of Decision 1 and the glob checks of Decision 2, with messages naming `[repos.<db>] gate_rules[<n>] <key>`. The glob check is a pure function `glob_problem(pattern) -> str | None` in `config.py`, which the matcher of 3.1 relies on.
  - Files: `src/beads_orch/config.py`, `tests/unit/test_config_gate_rules.py` (new), `tests/integration/test_config_gate_scope_reload.py`.
  - Verify:
    - `test_req324_rejects`, parametrized (unit). Each case fails `Config.load` with a `ConfigError` naming the repo and the key:
      - not a list;
      - a list holding a string;
      - each of `name`, `paths` and `command` missing, empty or of the wrong type;
      - name `Docs`, a name of 33 characters, a repeated name;
      - `stages = []`, `stages = ["release"]`, `stages = ["base", "base"]`;
      - an unknown key `when`;
      - the globs `""`, `"/docs/**"`, `"docs\\a"`, `"docs//a"`, `"docs/"`, `"./docs"`, `"../x/**"` and `"a**"`.
    - `test_req324_accepts` (unit): a valid rule without `stages` loads, and its stages are all three. `"**"`, `"*.md"` and `"docs/[ab]*.md"` load.
    - `test_req324_reload_keeps_rules` (integration, in the existing reload test file): a rule without `command` written during `orch run` → `config reload failed` naming `command`, and the old rules stay.
  - TEST: `python -m pytest -q tests/unit/test_config_gate_rules.py tests/integration/test_config_gate_scope_reload.py`

## 3. Choosing the command

- [ ] 3.1 The matcher and the choice as pure functions (design Decisions 2, 4 and 5).
  - `gitops.py`:
    - `glob_match(pattern, path) -> bool`: segment-based, `**` across segments, `fnmatch.fnmatchcase` per segment, memoised recursion.
    - `RuleChoice(NamedTuple)` with `names: tuple[str, ...]`, `command: str` and `reason: str`.
    - `choose_rules(rules, stage, paths) -> RuleChoice`. `paths` is `tuple[str, ...] | None`. It returns the composed command and the names, or `command == ""` with the reason `<path> matches no rule`, `no changed paths` or `changed paths unknown`. With no rule of the stage it returns `command == ""` and `reason == ""`.
    - `compose(commands) -> str`: one command as is, several as `{ c1\n} && { c2\n}`.
  - Files: `src/beads_orch/gitops.py`, `tests/unit/test_gate_rules.py` (new).
  - Verify (unit):
    - `test_req322_glob`, parametrized:
      - `docs/**` matches `docs`, `docs/a.md` and `docs/x/y.md`;
      - `docs/*.md` matches `docs/a.md` but not `docs/x/a.md` or `a/docs/a.md`;
      - `*.md` matches `README.md` but not `docs/a.md`;
      - `**/conf.py` matches `conf.py` and `a/b/conf.py`;
      - `?` and `[ab]` stay within one segment;
      - the match is case-sensitive.
    - `test_req322_glob_linear`: for 20 versus 40 path segments against `**/**/**/x`, the number of segment comparisons, counted through a stand-in, grows at most quadratically. No wall-clock assertion.
    - `test_req322_choice`, parametrized:
      - two rules covering two paths → both names in config order, commands composed;
      - two rules with the same command → one block;
      - a rule of another stage only → `command == ""`, `reason == ""`;
      - one uncovered path → the reason names it;
      - `()` → `no changed paths`;
      - `None` → `changed paths unknown`;
      - a path holding a newline → the reason holds it as one line.
    - `test_req322_compose_no_regroup`: run `[*C.gate_shell, compose(["false || true", "exit 3"])]` through `subprocess` → exit 3. The same with `["exit 4", "touch marker"]` → exit 4 and no marker.
  - TEST: `python -m pytest -q tests/unit/test_gate_rules.py`

- [ ] 3.2 Use the choice in the gates (design Decisions 3, 4 and 5).
  - `gitops.py`:
    - Factor `changed_paths(path, changed_base) -> tuple[str, ...] | None` out of `_changed_paths`. `ORCH_GATE_CHANGED` keeps its exact bytes.
    - `run_gate` maps its stage: `attempt`; `integration` for scope `integration`; `base` for scope `full`.
    - When the repo has rules of that stage, and for attempts only when the ticket has no `TEST:` line, `run_gate` computes the paths once before the reuse check and calls `choose_rules`.
    - On a choice, it uses the composed command (with `attempt_check_command` for attempts) as `selected`/`cmd` everywhere, including the fingerprint. It logs `<ticket>: gate rules <names> chosen for <n> changed paths` and passes `rerun=False` to `_execute_gate`.
    - Otherwise, when the reason is not empty, it logs `<ticket>: gate rules not used: <reason>`.
    - `test_cmd` (used by the release gate) is unchanged.
  - `kinds.py`: the attempt gate passes `changed_base=f"refs/heads/{merge_base}"`. `run_gate` uses `changed_base` for attempts only to choose rules, and still writes no `ORCH_GATE_CHANGED` for them.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/kinds.py`, `tests/integration/test_gate_rules.py` (new).
  - Verify (integration, temporary git repos with the existing `workspace` fixture and fake agent, gate shell `bash -lc`):
    - `test_req322_base_merge_docs_only`: scenario "Docs-only ticket merge into the base branch". `test_command` writes marker `full`, the rule command marker `docs` → only `docs` exists, and the log has the chosen line.
    - `test_req322_two_rules`: scenario "Two rules cover the change", including one failing command failing the gate.
    - `test_req322_integration_and_stage`: scenario "Stage not listed", plus a rule of stage `integration` used for a member merge into `feature/x`.
    - `test_req322_attempt`: scenarios "Gate rule at the attempt gate" and "TEST line wins over a gate rule". With `attempt_check_command = "true"` the journalled attempt command is `true && make docs`.
    - `test_req322_hostile_path`: scenario "Hostile path name". The journal command equals the rule command.
    - `test_req322_reuse_by_command`: scenario "Different rules, different record".
    - `test_req323_uncovered_path`, `test_req323_diff_fails` (the target ref removed before the gate), `test_req323_no_rerun` (rerun marker absent), `test_req323_release_full` (`release_gate` with a `**` rule runs `test_command`).
    - `test_req323_no_rules`: with no `gate_rules`, the script passed to `_gate_once` and the fingerprint of an attempt, a ticket merge and a change merge are equal to those computed by `_selected_cmd` and `gate_fingerprint` as today, and no `gate rules` line is logged.
  - TEST: `python -m pytest -q tests/integration/test_gate_rules.py tests/integration/test_gate_scope.py tests/integration/test_gate_files.py`

## 4. Journal

- [ ] 4.1 The `rules` field and its readers (design Decision 6).
  - `journal.append_gate(..., rules: tuple[str, ...] | None = None)` writes `rules` (each name cut like other names) only when given. `debt_window` and `_budget_gate` skip lines with a `rules` key. `gitops.run_gate` passes the chosen names for the first run, and for a reused rule gate's line.
  - Files: `src/beads_orch/journal.py`, `src/beads_orch/gitops.py`, `tests/unit/test_journal.py`, `tests/unit/test_test_budget.py`, `tests/integration/test_gate_rules.py`.
  - Verify:
    - `test_req325_field` (unit): `append_gate` with and without `rules`. Without it, the line is byte-identical to today's line for the same arguments.
    - `test_req325_debt_window` (unit): scenario "Debt window skips rule gates".
    - `test_req325_budget` (unit): scenario "Budget skips rule gates".
    - `test_req325_journaled` (integration, in `tests/integration/test_gate_rules.py`): scenarios "Rule gate journaled" and "Full gate journaled".
  - TEST: `python -m pytest -q tests/unit/test_journal.py tests/unit/test_test_budget.py tests/integration/test_gate_rules.py`

## 5. Doctor

- [ ] 5.1 Probe rule commands (design Decision 7).
  - `doctor.py`: the `gate` check also probes each rule's `command`, deduplicated with `_GATE_FIELDS`. A missing program is reported with the rule name (`gate_rules[docs]`).
  - Files: `src/beads_orch/doctor.py`, `tests/integration/test_doctor_gate.py`.
  - Verify (integration): `test_req324_doctor_probes_rule`, scenario "Doctor probes a rule". A rule whose command equals `test_command` is probed once.
  - TEST: `python -m pytest -q tests/integration/test_doctor_gate.py`

## 6. Docs

- [ ] 6.1 Update the user docs, the templates and add the fragment.
  - `docs/extending.md`: a section "Gate rules (`[[repos.<db>.gate_rules]]`, ADR-0061)" after "Gate scopes, changed paths and reports". It covers:
    - keys, stages, glob syntax with examples, and the all-covered rule with its fallbacks;
    - the release, the `TEST:` line, `attempt_check_command` and `gate_rerun`;
    - the log lines and the journal field `rules`;
    - a docs rule example;
    - the hint that tests reading docs belong in the docs rule's command;
    - "Migration: none".
  - `docs/architecture.md`: the gate row names the rule choice.
  - `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: a commented `[[repos.<db>.gate_rules]]` example.
  - `changelog.d/+path-gates.added.md`: one `added` fragment ("Gate rules in `orch.toml` choose the gate command by the paths a merge or attempt changes; any uncovered path keeps the full gate, and the release always runs `test_command`."). It makes no claim of saved time.
  - Files: `docs/extending.md`, `docs/architecture.md`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `changelog.d/+path-gates.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under added. The existing template and doc tests pass (unit, plus `tests/integration/test_extending.py`).
  - TEST: `python -m pytest -q tests/unit tests/integration/test_extending.py`

## 7. Integration

- [ ] 7.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate path-gates --strict`. Check that every scenario of the delta specs has a test named in tasks 2–5, and that the docs build passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate path-gates --strict`

## Workflow follow-up

- Close candidate `beads-orch-b6fw` with the change (pipeline step `close-candidates`).
- After the release, the human adds rules to this repo's `orch.toml` (a reviewed ticket, not part of this change). Suggested:
  - a `docs` rule for `docs/**`, `openspec/**`, `changelog.d/**` and `*.md`, stages `integration` and `base`. Its command runs `ruff check .`, the unit tier, the doc readers that `tests/affected.py`'s reader table lists (today `tests/integration/test_extending.py`) and the strict docs build of ADR-0058;
  - no rule for `src/**` or `tests/**`, so those keep today's commands.
- A markdown linter for the docs rule needs a tool decision first (ADR-0004 dev-tool rules). It is not part of this change.
- Measure after the rules are set: the gate duration (from `orch metrics` or `runs.jsonl`, lines with `rules`) of the next change's proposal and archive merges against the 472 s of `beads-orch-xygp`. Write the numbers into ADR-0061 as an amendment. If there is no saving, remove the rule; the default behaviour is unchanged.
- The backlog ticket `beads-orch-43qf` for named gate steps (candidate point 4) stays open for a later batch.
