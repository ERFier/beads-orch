# Proposal

## Why

- **Docs-only merges into the base branch run the whole suite.** The proposal merge of `beads-orch-xygp` ran the full `test_command` for 472 s, though it changed only files below `openspec/changes/`. Every change pays this twice into `develop`: once for its proposal and once for its archive ticket. Both are standalone ticket merges, scope `full` (ADR-0028 Decision 1), so `integration_test_command` does not apply to them.
- **The existing narrowing is Python-only and integration-only.** docs-only-gate (ADR-0028, amendment "documentation paths select only their readers", v0.23.0) narrows only merges into an integration branch. It works only through this repo's pytest option `--orch-affected` (`tests/affected.py`). Another project cannot use it without writing its own selector, and no repo can narrow a merge into its base branch.
- **orch already has the data.** For every merge gate, `gitops._changed_paths` computes the changed paths with `git diff --name-only -z <target>...HEAD` and hands them to the gate as a file (`ORCH_GATE_CHANGED`, ADR-0028 Decision 2). Only the gate command reads them; orch's command choice (`gitops._selected_cmd`) ignores them.
- **The saving is a hypothesis until measured.** The 472 s is one observation. This change claims no time saving in its requirements. They describe which command runs. A repo without rules keeps its current gates exactly. The workflow follow-up measures the proposal and archive merges of the next change against 472 s.

This change takes the candidate `beads-orch-b6fw`.

Candidates: beads-orch-b6fw

## What Changes

- **Gate rules per repo** (optional, `orch.toml`): `[[repos.<db>.gate_rules]]` with
  - `name`: a short name for logs and the journal;
  - `paths`: a list of globs (`*`, `?` and `[...]` within one path segment, `**` for any number of segments);
  - `command`: the gate command of the rule;
  - `stages`: optional, any of `attempt`, `integration`, `base`; all three by default.
- **Choosing by changed paths.** For a gate of stage `attempt`, `integration` or `base`, orch takes the changed paths from git (the same diff as `ORCH_GATE_CHANGED`). When every changed path matches at least one rule of the stage, the gate runs the commands of the matching rules, in config order, in one gate run. Otherwise the stage's command runs as today.
- **Safe defaults.** The stage's command still runs when:
  - any changed path matches no rule;
  - the change has no paths;
  - git cannot tell what changed;
  - the repo has no rules.

  The release gate always runs `test_command`. A ticket's `TEST:` line still wins at the attempt gate. A gate chosen by rules runs no `gate_rerun`. `attempt_check_command` still runs before every attempt gate.
- **Visible choice.** The log line `<ticket>: gate rules <names> chosen for <n> changed paths`, or `<ticket>: gate rules not used: <path> matches no rule`. A new optional journal field `rules` on gate lines. A gate chosen by rules is left out of the gate-debt window and the test budget.
- **Validation.** Config load and reload validate `gate_rules`. `orch doctor --gate` probes each rule's command like the other gate commands.
- **Docs:** ADR-0061 and its line in `docs/decisions.md`; the case REQ-31 (f) and a STRIDE row in `docs/security/threat-model.md`; the gate sections of `docs/extending.md`; the gate row of `docs/architecture.md`; the commented example in both `orch.toml` templates; one `added` fragment.

New `orch.toml` key: `[[repos.<db>.gate_rules]]` (keys `name`, `paths`, `command`, `stages`). New optional journal field: `rules` on gate lines. No new `state.json` field, result-file field, hook event, kind, label, CLI command or option, environment variable, module of `beads_orch` or dependency. Not BREAKING: without `gate_rules` every gate, the journal and the reuse fingerprints are unchanged, and older orch versions ignore the key and the field.

Out of scope:
- A gate command written as a list of named steps (point 4 of the candidate, marked optional there). It is recorded as the backlog ticket `beads-orch-43qf`.
- This repo's own rules, a markdown linter and the measurement. These belong to the workflow follow-up. The docs build already runs in this repo's `test_command` (ADR-0058).
- Replaying CI files (`beads-orch-9dxo`) and pluggable gate backends (`beads-orch-nqhi`).
- Rules for the release gate, `gate_rerun` or pipeline `command:` steps; changing `ORCH_GATE_SCOPE`, `ORCH_GATE_CHANGED` or `--orch-affected`.
- Progress estimates (`progress.estimate`) that tell rule gates apart from full gates.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `acceptance-gate`: gate rules choose gate commands by changed paths (REQ-322), and an uncovered path keeps the stage's command (REQ-323). `gate_rules` is validated and probed (REQ-324). "Attempt gate command" and "Merge gate runs the repo's full gate" name the rules.
- `run-journal`: gate lines name the rules that chose their command, and those lines stay out of the debt window and the budget (REQ-325).

## Impact

- **Code:**
  - `config.py`: shape check of `gate_rules`.
  - `gitops.py`:
    - a pure glob matcher;
    - `gate_rules_for(db, stage, paths)`;
    - the changed-path list shared with `_changed_paths`;
    - `run_gate` gains `stage` handling for the attempt gate's base, the composed command and no rerun for rule gates;
    - `_journal_gate` gets `rules`.
  - `kinds.py`: the attempt gate passes `changed_base`.
  - `journal.py`: `append_gate(rules=...)`; `debt_window` and `_budget_gate` skip lines with `rules`.
  - `doctor.py`: the gate probe covers rule commands.
  - Both `orch.toml` templates.
- **Tests:** offline, in `tests/unit` (matcher, selection, config, journal readers) and `tests/integration` (gates in temporary git repos with the fake agent, doctor). No new e2e test, `tests/fakes/` unchanged, and no existing test changes its expectations.
- **Docs:** ADR-0061, `docs/decisions.md`, `docs/security/threat-model.md`, `docs/extending.md`, `docs/architecture.md`, `changelog.d/+path-gates.added.md`.
- **Invariants:** no push, no tag, and no new merge path. Branches move only through `merge_into`. Hooks never stopping the loop is untouched. Exactly one gate shell process per gate; no `shell=True`. Rules come only from the loaded `orch.toml`, never from ticket text or worktree files. Paths come only from git and never reach a command string or an argument.
