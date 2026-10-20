# Proposal

## Why

- **The planner does not know the workspace's roles.** Observed 2026-10-07 (`beads-orch-0ys`): the bundled `planner.md` lists the implementation roles from a fixed text (`impl-simple` "a small local model, 1–3 files, about 150 changed lines", `impl-complex`, `impl-codex`, "aim for as much `impl-simple` as is reasonable"). Which tool runs a role lives only in `orch.toml`; in this repo `impl-simple` and `impl-complex` both run `claude-sonnet`, so the prompt describes a small local model that does not exist here, offers `impl-codex` whether codex works or not, and a workspace that adds or removes a role must also override the prompt.
- **Escalation can be a plain retry.** Noted 2026-10-08: `impl-simple` and `impl-complex` run the same tool with the same `worker.md`, so "escalated impl-simple → impl-complex" only reran the ticket; `beads-orch-xgb.2.1` passed on its third run because of a flaky test, not because of the role. Nothing warns about such a chain.
- **Reviews stay within one vendor.** User request 2026-10-07 (`beads-orch-afi`): a model should not be reviewed by its own conventions. Every implementation role has one fixed `review_role` (`impl-simple`/`impl-codex` → `review` on `claude-sonnet`, `impl-complex` → `review-opus` on `claude-opus`), so in this workspace Claude reviews Claude. Since 0.8.0 (ADR-0015/0016, `beads-orch-w0w`, `beads-orch-32o`) tools carry `provider`, `family` and `model` and a role can list several tools, but no rule uses the family.

Candidates: beads-orch-0ys, beads-orch-afi

This change takes the candidates `beads-orch-0ys` (role-catalog) and `beads-orch-afi` (cross-model-review). Out of scope: the system planner's roles (`system-planner.md`, delegate work packages), automatic choice of tools by cost or quota beyond the existing paused-provider rule, and moving `arch`/`security-arch` to codex, which is configuration with the existing `tools` lists.

## What Changes

- **Role catalog in the planner prompts.** Roles get an optional `description`; orch renders the plannable roles of the repo's level (kind `work` or `plan`) with their description and tools (family, model) into the bundled `planner.md` and `replanner.md` through the new placeholder `$ROLES`, replacing the fixed role list. Roles without a `description` fall back to a bundled default text for the role names orch ships today; a role with neither, with `plannable = false`, used as a pipeline `propose_role`, or none of whose tool programs resolve is left out.
- **Doctor checks for roles.** `orch doctor` warns about an `escalate_to` target with the same tools, prompt and notes as its source (an escalation that is only a retry), a plannable role without any description, and a cross-family review role whose tools are all of one family.
- **Cross-family reviews.** A review role may set `cross_family = true`: orch then runs its review tickets with the first available tool of the role whose family differs from the family of the tool that made the reviewed ticket's last implementation run, falling back to the normal choice with a log line when none is available.
- **The reviewer is recorded.** After a review run orch appends `Reviewed with <tool> (family …, model …)` to the review ticket's notes, keeps the approving review's tool in the implementation ticket's state, and adds a `Reviewed-by:` trailer with that tool's `coauthor` to the ticket's merge commit.
- **Templates** carry today's role texts as `description` keys.

New `orch.toml` keys: `[roles.<r>] description` (string), `[roles.<r>] plannable` (bool, default true), `[roles.<r>] cross_family` (bool, default false, only on kind `review`). New prompt placeholder: `$ROLES`. New state field: ticket entry `review_tool`. No new CLI command; `orch doctor` gains the checks `role-catalog` and `role-escalation`. Result-file fields are unchanged. Not BREAKING: without the new keys the rendered planner prompt lists the same roles with the same texts, minus the claim about a local model.

## Capabilities

### New Capabilities

- `role-catalog`: role descriptions in `orch.toml`, the `$ROLES` placeholder in the planner and replanner prompts, which roles it lists, and the doctor checks for roles.
- `cross-family-review`: the review role key `cross_family`, the tool choice for review tickets by model family, and the record of the reviewing tool in notes, state and merge commit.

### Modified Capabilities

- `agent-strategies`: a tool's `family` is no longer purely informational; cross-family review uses it.
- `tool-selection`: the first-available rule gets the cross-family exception for review roles.

## Impact

- **Code:** `config.py` (new role keys and their validation), `agents.py` (`$ROLES` rendering and the bundled default descriptions), `kinds.py` (review tool choice, review note, `review_tool`), `gitops.merge_into` (optional trailers on the merge commit message), `doctor.py` (two checks).
- **Prompts:** `planner.md` and `replanner.md` (first lines unchanged, so the fake agent still recognises them).
- **Config:** `orch init` templates, `docs/extending.md` (keys and placeholder).
- **Security:** descriptions are operator configuration like prompts, rendered as text and never run; ticket and agent text cannot change the catalog or the review tool. The merge trailer comes from the tool's configured `coauthor` only.
- **Invariants:** branches still move only through `merge_into`; only its commit message gains trailers. No push, no new hook event.
- **Docs:** `docs/architecture.md`, README role section, ADR-0027, changelog fragments.
