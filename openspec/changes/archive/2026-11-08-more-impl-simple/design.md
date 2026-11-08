# Design

## Context

ADR-0027 made the planner's role list a catalog (`$ROLES`) rendered from `orch.toml`, with bundled default descriptions for the seven known role names. It dropped the sentence "Aim for as much `impl-simple` as is reasonable." because that sentence named a role a workspace may not have. Since then the planner picks `impl-simple` first for 29 % of implementation tickets, while `impl-simple` tickets escalate no more often (16 %) than `impl-complex` tickets are replanned (15 %) (proposal, Why).

## Goals / Non-Goals

Goals:
- the planner and the replanner split work so that as much as is reasonable fits the smallest-scope role;
- the bundled `impl-simple` description asks for what a small model needs: exact signatures, the files and functions by name, no decisions;
- the bundled prompts do not grow.

Non-goals: a metrics report, a new key, a change of the size bar, the escalation chain or `max_attempts` (proposal, Out of scope).

## Decisions

### Decision 1: The aim sentence names no role

`planner.md` and `replanner.md` replace "Prefer the role with the smallest scope whose description fits the ticket; one extra ticket is cheaper than a ticket its role cannot finish." (140 bytes) by:

> Prefer the smallest-scope role that fits; split work so as much as is reasonable fits it: two self-contained tickets beat one big one.

(131 bytes). "That fits" refers to the descriptions in the catalog directly above it.

Rejected: restoring "Aim for as much `impl-simple` as is reasonable." It names a role that a workspace may not define, which ADR-0027 Decision 2 removed on purpose, and the test that no `role:impl-` text appears outside the catalog section would have to be loosened.

Rejected: a new `[roles.<r>] prefer` key or a planner weight per role. It adds configuration for what one sentence says, and the user decision asks for the prompt.

### Decision 2: The `impl-simple` default asks for names, not pasted code

`DEFAULT_DESCRIPTIONS["impl-simple"]` and the `description` of `[roles.impl-simple]` in both `orch init` templates become:

> Small, fully specified changes: 1–3 files, about 150 changed lines at most, exact signatures, the files and functions to change named, no decisions needed.

The size bar, exact signatures and "no decisions needed" stay. A workspace that sets its own `description` keeps it (role-catalog, "Configured text wins").

Rejected: dropping the size bar as well. The candidate keeps it; the measured escalation rate gives no reason to change it.

### Decision 3: The ticket format's `Context` line follows the description

The planner's mandatory format has `Context:` `<relevant code, 30–80 lines verbatim; mandatory for small-model roles>`. It becomes `<files and functions to change, by name; code only if a name is unclear>` (72 bytes, as before). The replanner refers to the planner's format by its field names and needs no change there.

Rejected: keeping the line. It would make the planner paste code for exactly the role this change wants it to pick more often, which contradicts Decision 2 and makes small-model tickets and their prompts longer.

### Decision 4: Prompt size does not grow

Each of `planner.md` and `replanner.md` is not larger in bytes after the change than before it (`planner.md` 6614, `replanner.md` 4510 on develop when this change was written; a task uses the sizes on develop when it starts). The task checks this once; no permanent test pins a byte count.

Rejected: a permanent unit test with fixed sizes. It would fail every later prompt change that is right to add a line, and the prompt budget (ADR-0107) already bounds the rendered start prompt.

### Decision 5: The share is measured, not enforced

The Workflow follow-up counts, over 14 days after the release, the first-role shares and the escalation rates from `runs.jsonl`, the same way as the Why. orch enforces no share.

Rejected: an `orch metrics` table per first role now. It is a new report with its own tests and is only needed if the count is repeated (proposal, Out of scope).

## Invariants

No push, tag, branch move or merge is added; `merge_into` and the hooks are untouched. The fake agent recognises the planner and replanner by their first lines, which stay unchanged. Ticket text still never becomes code or arguments.

## Risks / Trade-offs

- **More escalations.** Small models may fail more tickets when the planner sends them more. The follow-up compares the escalation rate with today's 16 % and reports if it rises clearly; the escalation chain keeps a failed ticket moving.
- **Workers read more code themselves.** Without pasted code, a small-model worker opens the named files. It runs in its worktree with the repo at hand, and its start prompt gets shorter.

## Migration

None. Workspaces without a `description` for `impl-simple` get the new default on upgrade; others keep theirs.
