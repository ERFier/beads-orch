# Design

## Context

- Roles live in `[roles.<name>]` with `level`, `kind`, `tool` or `tools`, `prompt`, `notes`, `review_role`, `escalate_to` and kind-specific keys. Unknown keys are not rejected today.
- `agents.render` fills a role prompt with `string.Template.safe_substitute`; placeholders are documented in `docs/extending.md`. `planner.md` (lines 19–30) and `replanner.md` (lines 14 and 18) name the roles `arch`, `security-arch`, `impl-simple`, `impl-complex`, `impl-codex`, `test` and `plan` literally.
- Tool choice: `kinds.choose_tool(tools, paused, last)` keeps the ticket's last session tool while its provider is not paused, else takes the first tool whose provider is not paused (ADR-0016). The ticket entry's `session.tool` is the tool of the ticket's last run, and its work commit carries that tool's `coauthor` trailer.
- `strategies.family_of(tool)` returns the `family` key or the strategy default (`claude`, `gpt`), else None; `provider_of(tool)` always returns a value (the tool's name at worst).
- A finished work run creates one review ticket `role:<review_role>` (or the security review role for `security-sensitive`) and maps it to the implementation ticket in `state["reviews"]`.
- `gitops.merge_into` writes the merge commit `Merge branch '<b>' into <target>` with `git commit-tree` and moves the target by compare-and-swap.
- `orch doctor` runs registered checks with scopes `host`, `repo`, `tool` (ADR-0023).

## Goals / Non-Goals

**Goals:**
- The planner sees the roles the workspace actually has, with what each is for and which tool runs it, without a prompt override.
- A review can be routed to a different model family than the implementation it reviews, and the reviewer is traceable.
- A useless escalation chain is visible in `orch doctor`.

**Non-Goals:**
- Roles of the system planner (`system-planner.md`, `delegate`).
- Choosing tools by cost, quota history or run statistics.
- A different reviewer prompt per family, or more than one review per ticket.
- Changing which role a ticket gets on escalation; the doctor only warns.

## Decisions

### 1. `description` per role and a bundled default

`[roles.<r>] description` is an optional string of 1–500 characters without control characters (newlines included); anything else is a configuration error naming the role and the key (exit 2 at start, a reload keeps the previous configuration). orch ships default descriptions for the seven role names the prompts name today, with today's texts, except that `impl-simple` describes the size of the work instead of "a small local model". The defaults live next to `render` in `agents.py` as a constant, not in a new module or prompt file, so a workspace changes a text through `orch.toml` only.

*Alternative:* a bundled `roles.md` prompt fragment with one section per role. Rejected: a second prompt file whose sections must match role names, overridable only as a whole.

### 2. `$ROLES`: which roles the catalog lists

`$ROLES` renders one Markdown line per listed role, in the order of `[roles]`: `` - `role:<name>` – <description> (tools: <t1> (<family>, <model>), <t2> …) ``, omitting an unknown family or model. A role is listed when all hold: kind `work` or `plan`; `level` equals the level of the repo the prompt is rendered for; `plannable` is not false; it is not any repo's pipeline `propose_role`; it has a `description` or a bundled default; and the program of at least one of its tools resolves (`util.resolve`). Kinds `review`, `answer`, `replan`, `rank` and agentless kinds are never listed: the planner cannot create such tickets usefully. If no role is listed, `$ROLES` renders `- (no plannable roles configured)`.

`plannable` (bool, default true) lets a workspace keep a role for escalation or by hand without offering it to the planner. The program check repeats what preflight already enforces at start; it matters after a reload that adds a role.

*Alternative:* leave out roles whose provider is paused. Rejected: a pause is transient and would make the plan depend on the hour it ran.

### 3. Prompt changes

`planner.md`'s `## Roles` list becomes `$ROLES` plus two fixed sentences: exactly one `role:` label per ticket from the list, and prefer the role with the smallest scope whose description fits. The decision-first rules keep naming `role:arch`, `role:security-arch` and `role:plan`, because orch's routing (ticket-routing) depends on those names. `replanner.md` gets a `## Roles` section with `$ROLES`, and its example commands use `role:<role>` instead of `role:impl-simple`/`role:impl-complex`. First lines stay unchanged, so the fake agent's role recognition is untouched.

*Alternative:* a separate catalog prompt appended after the role prompt, like role notes. Rejected: the role list belongs in the middle of the planner's rules.

### 4. Doctor checks `role-catalog` and `role-escalation`

Both have scope `host`, never `fail`, and write nothing.
- `role-escalation` warns for each role whose `escalate_to` names a role with the same tool list, the same `prompt` and the same `notes`: "escalation from <a> to <b> is only a retry".
- `role-catalog` warns for a plannable role (Decision 2 without the program test) that has neither `description` nor a bundled default, and for a review role with `cross_family = true` whose tools all have one family.

*Alternative:* reject such configurations at load. Rejected: they work, they are only wasteful; this repo has one today.

### 5. `cross_family` on review roles

`[roles.<r>] cross_family` (bool, default false) is allowed only on kind `review`; elsewhere it is a configuration error naming the role and the key. The family of a tool is `family_of(tool)`, else `provider_of(tool)`, so a `generic` tool without `family` still has one. For a review ticket of a `cross_family` role, orch takes the implementer family from the `session.tool` of the implementation ticket that `state["reviews"]` maps it to, then chooses:
1. the review ticket's own last session tool, when its provider is not paused (continuations resume as before, ADR-0016);
2. else the first tool of the role whose provider is not paused and whose family differs from the implementer family;
3. else the normal first-available choice, logging `<rid>: no <role> tool outside family <f> available, using <tool>`.

Without a known implementer tool (state lost, a review created by hand) step 2 is skipped. Applies equally to the security review role.

*Alternative:* a list of review roles per implementation role (`review_roles = [...]`), the label chosen at review creation. Rejected: it multiplies roles that differ only in their tool, and freezes the choice before the review is dispatched, when availability may have changed.

### 6. Recording the reviewer

When a review run finishes with a result, orch appends `Reviewed with <tool> (family <f>, model <m>)` (unknown parts omitted) to the review ticket's notes with `bd update --append-notes`. When the result approves, orch sets the implementation ticket entry's `review_tool` to that tool. When orch merges the ticket's branch, `merge_into` gets an optional list of trailers and adds `Reviewed-by: <coauthor>` when `review_tool` is set and still a configured tool with a `coauthor`. The trailer text comes from `orch.toml` only. Older state without `review_tool` merges without the trailer.

*Alternative:* put the reviewer into the implementation commit. Rejected: that commit exists before the review.

### Invariants

- **Branches move only through `merge_into`:** unchanged; only the message of its merge commit can carry trailers.
- **No push, no tag:** untouched.
- **Hooks never stop the loop:** no new event; the existing `ticket_done` and merge events are unchanged.
- **Untrusted text:** ticket text, candidate text and agent output never select a role, a tool or a trailer; descriptions are operator configuration and only rendered as prompt text.

## Risks / Trade-offs

- A long catalog lengthens the planner prompt → descriptions are capped at 500 characters and only plannable roles are listed.
- Cross-family reviews can be weaker if the other family's best model is weaker → opt-in per review role; the tool order still states the preference within a family.
- A workspace that overrode `planner.md` keeps its own list; `$ROLES` is only filled where the prompt uses it.

## Migration Plan

No migration: without the new keys roles render with the bundled defaults and reviews pick tools as before. Rollback is removing the keys.

## Open Questions

None.
