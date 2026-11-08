# Proposal

## Why

- **The planner picks the small role too rarely (user decision 2026-11-06, `beads-orch-6t7zx`).** Measured from the run journal, 2026-10-28 to 2026-11-06 (599 implementation tickets, 3,588 agent runs):
  - first role of an implementation ticket: `impl-simple` (claude-haiku, codex-luna) 29 %, `impl-complex` 64 %, `impl-codex` 7 %; the daily `impl-simple` share was 17–46 % with no trend;
  - the small models did about 13 % of implementation agent time (4.7 h of about 36 h);
  - escalation `impl-simple` → `impl-complex`: 28 of 174 tickets (16 %), mostly after too many failed attempts; 13 of them were replanned later;
  - `impl-complex` → replan: 56 of 382 tickets (15 %), mostly after too many review rounds.

  Small-model tickets fail no more often than Sonnet tickets. The planner is too cautious; the small models are not overloaded.
- **The aim got lost.** The early `planner.md` said "Aim for as much `impl-simple` as is reasonable." ADR-0027 replaced the literal role list by the role catalog `$ROLES`, and the sentence went with it. Today `planner.md` and `replanner.md` only say "Prefer the role with the smallest scope whose description fits the ticket; one extra ticket is cheaper than a ticket its role cannot finish."
- **The bar is high.** The bundled `impl-simple` description (`config.DEFAULT_DESCRIPTIONS`) asks for "1–3 files, about 150 changed lines at most, exact signatures, the relevant code pasted into the ticket, no decisions needed". The planner's ticket format makes "relevant code, 30–80 lines verbatim" mandatory for small-model roles. Pasting code costs the planner work, makes tickets longer and is a reason to pick the larger role instead.
- **Related:** the supervisor noted on 2026-11-08 that about 60 % of `impl-simple`'s failed attempts were formatting or lint that an autofix would fix (candidate `beads-orch-1agv2`). The Workflow follow-up measures this change's share in the same window as that one.

**No saving is claimed.** A higher `impl-simple` share is expected to move agent time to cheaper models, but that is the hypothesis the Workflow follow-up measures. The bundled prompts do not grow: the rewritten sentences are not longer in bytes than the ones they replace (low agent context goal).

Candidates: beads-orch-6t7zx

Coverage: beads-orch-6t7zx full

## What Changes

- **The planner aims for the small role again.** In `planner.md` and `replanner.md` the role sentence becomes: "Prefer the smallest-scope role that fits; split work so as much as is reasonable fits it: two self-contained tickets beat one big one." The sentence names no role, so it holds for every workspace's catalog (ADR-0027).
- **A practical `impl-simple` description.** The bundled default becomes "Small, fully specified changes: 1–3 files, about 150 changed lines at most, exact signatures, the files and functions to change named, no decisions needed." The `orch init` templates set the same text.
- **The ticket format asks for names, not pasted code.** The `Context:` line of the planner's ticket format becomes `<files and functions to change, by name; code only if a name is unclear>`. No role needs pasted code any more.
- **ADR-0158** records the aim, the new description and the rejected alternatives, and amends ADR-0027.
- **Docs.** `docs/guide/how/roles-and-tools.md` says how the planner chooses a role. A `changed` changelog fragment.

New: nothing. No `orch.toml` key, state field, CLI command or option, result-file field, journal field, hook or notification event, or dependency. This workspace's `orch.toml` sets no `description` for `impl-simple`, so it gets the new default without an edit.

Out of scope:
- **A role-share or escalation report in `orch metrics`.** The follow-up counts from `runs.jsonl` by hand; a report is a candidate of its own if the count is needed again.
- **Changing the size bar** (1–3 files, about 150 changed lines) or the escalation chain and `max_attempts`.
- **A fixed target share enforced by orch.** The 40–50 % target is a check of the follow-up, not a rule orch applies.
- **The autofix after every agent run** (`beads-orch-1agv2`).
- **Workspace descriptions.** A workspace that sets its own `description` keeps it.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `role-catalog`: MODIFIED "The planner prompts list the configured roles" (the aim sentence) and "Bundled default descriptions" (the `impl-simple` text and the ticket format's `Context` line).

## Impact

- **Code:** `src/beads_orch/prompts/planner.md`, `src/beads_orch/prompts/replanner.md` (one sentence each, the `Context` line), `src/beads_orch/config.py` (`DEFAULT_DESCRIPTIONS["impl-simple"]`), `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`.
- **Tests:** unit only: `tests/unit/test_prompts.py` (the role sentence and the `Context` line, both prompts not larger than before), `tests/unit/test_role_catalog.py` (the new default and the templates). The fake agent recognises the planner and replanner by their first lines, which stay unchanged.
- **Invariants:** no push, tag, branch move or merge is added; no hook is touched. Ticket text still never becomes code or arguments.
