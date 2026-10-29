# Proposal

## Why

- **The planner made follow-up tickets inside the change's epic, twice.** `openspec/config.yaml` makes every `tasks.md` end with a "Workflow follow-up" section of plain bullets: candidates to close, `orch.toml` changes for this repo, checks after the release. On 2026-10-28 (docs-site) and 2026-10-29 (path-gates) the planner turned bullets of it into `human-task` tickets inside the change's epic, marked `Spec tasks: none (workflow follow-up of tasks.md)`:
  - `beads-orch-16b7.21`: append the strict docs build to `test_command`;
  - `beads-orch-n32x.17`: add gate rules "after the release that ships path-gates", then measure the next change's merges and amend ADR-0061.
- **Such a ticket deadlocks the pipeline.** A change finishes only when nothing below its epic is open (`spec-planning`, "A change is finished only when nothing below its epic is open"). A ticket that says "after the release" therefore blocks the change merge and the release it waits for. Both times the pipeline stood still until the supervisor did the work by hand. It put the `orch.toml` edit onto the integration branch so that it lands with the change merge, and it split the post-release part into the standalone human task `beads-orch-1ojq`.
- **The human was asked to activate something not yet released.** `beads-orch-n32x.17` asked for a `gate_rules` key that the installed orch did not know.
- **Nothing in orch acts on the Workflow follow-up after a release.** Today only the supervisor's handover rule does, by hand: "after each release+restart apply the Workflow follow-ups from `openspec/changes/archive/<change>/tasks.md`". Post-release checks (measurements, ADR amendments, `orch.toml` changes) depend on a person remembering them.
- **No saving is claimed.** The change removes a deadlock; it claims no time saving.

This change takes the candidate `beads-orch-5szx`.

Candidates: beads-orch-5szx

## What Changes

- **No ticket for the Workflow follow-up in a plan.** The planner input (`openspec-input.md`) says that the "Workflow follow-up" section of `tasks.md` gets no ticket. orch checks it too: a ticket created by a plan whose `Spec tasks:` line is `none (...)` with a reason naming the workflow follow-up sends the plan back with a finding naming the ticket.
- **A new built-in pipeline step `follow-up`.** It runs after the release (configured after `release`, typically after `restart-self`). It reads the section `## Workflow follow-up` from the archived `tasks.md` of the change at the change merge commit. When the run released a version, it creates one standalone `human-task` ticket "Workflow follow-up of `<change>` (v`<version>`)" that quotes the section as untrusted text.
  - The ticket has no parent and no `change:` label. It is linked `related` to the change ticket when one is recorded.
  - The step does not wait for the ticket. It is done when the ticket exists.
  - Nothing released, a run without a change, a Spec Kit repo, no archived `tasks.md` or no section: no ticket, and the step is done with a log line saying why.
  - Config load refuses `follow-up` without a `release` step before it.
- **Proposer rule.** `proposer.md` and `openspec/config.yaml` say:
  - an `orch.toml` change that the change needs before its merge, and that the installed orch already understands, is a numbered task of `tasks.md` (so it lands with the change merge);
  - the Workflow follow-up keeps only what comes after the release (for example a key this change adds, checks, measurements).
- **Docs:** ADR-0062 and its line in `docs/decisions.md`; the pipeline section of `docs/extending.md`; `docs/specs.md` (planning and archive); a STRIDE row in `docs/security/threat-model.md`; the commented `steps` example in both `orch.toml` templates; one `added` fragment.

New step name: `follow-up` (a value of the existing key `[repos.<db>.pipeline] steps`). No new `orch.toml` key, `state.json` field, result-file field, journal field, hook event, label, CLI command or option, module of `beads_orch` or dependency. Not BREAKING: a pipeline without `follow-up` in `steps` runs as before, and a plan without such tickets passes as before.

Out of scope:
- Acting on the follow-up's content (closing candidates stays the `close-candidates` step; orch never edits `orch.toml`).
- A Spec Kit counterpart of the section. A Spec Kit repo gets no follow-up ticket.
- Excluding `human-task` tickets from the "change finished" check (rejected in the candidate: the change merge would run before an `orch.toml` change it may need).
- `orch doctor` reporting `orch.toml` options the installed version supports (`beads-orch-pgi3`).
- The open post-release task `beads-orch-1ojq` of path-gates. It stays a human task.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `change-pipeline`: the `follow-up` step creates the Workflow follow-up ticket after the release (REQ-326) and needs a `release` step before it (REQ-327).
- `spec-planning`: the Workflow follow-up gets no ticket in a plan (REQ-328), and the proposer puts a needed `orch.toml` change into a numbered task (REQ-329).

## Impact

- **Code:**
  - `pipeline.py`: the step kind `follow-up` (`_follow_up`, registered as built-in), a pure section reader `follow_up_section(text) -> str | None` and a pure ticket text builder.
  - `hooks.py`: `follow-up` joins `BUILTIN_STEP_KINDS`.
  - `config.py`: `_check_pipeline_table` refuses `follow-up` without `release` before it.
  - `specs.py`: `coverage` reports a `bad` entry for a `Spec tasks: none (...)` line whose reason names the workflow follow-up.
  - Prompts: `openspec-input.md` (planner rule), `proposer.md` (proposer rule).
  - Both `orch.toml` templates: the commented `steps` example.
- **Tests:** offline, in `tests/unit` (section reader, ticket text, config check, coverage, prompt text) and `tests/integration` (the step in a temporary git repo with the fake `bd`). No new e2e test. `tests/fakes/` unchanged. No existing test changes its expectations.
- **Docs:** ADR-0062, `docs/decisions.md`, `docs/extending.md`, `docs/specs.md`, `docs/security/threat-model.md`, `openspec/config.yaml`, `changelog.d/+workflow-followups.added.md`.
- **Invariants:** no push, no tag, no merge, no branch move, no command run by the new step. Hooks never stopping the loop is untouched. The section text is untrusted: it never becomes a command, an argument other than the ticket description, a label or a `TEST:`/`Spec tasks:` line.
