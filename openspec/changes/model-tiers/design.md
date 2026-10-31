# Design

## Context

Since ADR-0015/0016 a tool carries `provider`, `family` and `model`, and a role lists one or more tools (`tool`/`tools`, `config.role_tools(rc)`). Since ADR-0027 a review role with `cross_family = true` prefers a tool of another family than the reviewed ticket's last tool (`kinds.review_avoid_family`, `choose_tool(..., avoid_family=)`). Nothing in the configuration says which model class a tool is. This repo's `orch.toml` keeps that in comments, and fifteen roles repeat the pairing by hand (proposal, "Why").

Code facts this design fits (develop at 105f6e3):
- `config.role_tools(rc)` returns `tools`, else `[tool]`, else `[]`. Its callers are:
  - `doctor.make_context` (the tool-scope checks) and `doctor._programs` (preflight);
  - `doctor._role_escalation` and `_role_catalog`;
  - `loop.py` (the provider-paused skip);
  - `kinds.pick_tool`;
  - `agents.role_catalog` (`$ROLES`).
- `config._check_role_tools(roles, tools)` rejects `tool` and `tools` together, an empty or duplicate list, and undefined names. `config._check_tool_keys(tools)` checks `agent`, `provider`, `family`, `model`, `coauthor` and `max_parallel`.
- `kinds.choose_tool(tools, paused, last, *, avoid_family)` keeps the ticket's own last tool when it is listed and free. Otherwise it returns the first free tool of another family (with `avoid_family`), else the first free tool. `_select_tool` logs switches and the cross-family fallback.
- `agents._tool_available(tool)` (for `$ROLES`) treats a tool as available when it has no `cmd`, or `util.program_path(cmd[0])` resolves.
- `strategies.effective_family(tool, cfg)` never raises.
- Features register through `hooks.register_feature(Feature(...))` in the module that implements them.

Security contracts touched: REQ-164 (only orch's configuration and its own state choose a review tool; the returned tool is a member of `role_tools(rc)`), REQ-89 as amended (family decides only the review order and texts), REQ-168 (d) (alternatives to a read-only review tool must be read-only).

## Goals / Non-Goals

Goals:
- A tool's model class is configuration, not a comment.
- A role can state the class and capabilities it needs; orch fills the tool list.
- A review runs at the implementer's class or higher, preferring another family, without hand-made pairings.
- A tool whose program is missing (a local model) is skipped instead of stopping orch.
- Without the new keys nothing changes.

Non-goals:
- Model templates (`beads-orch-oxjl`).
- Enforcing capabilities (`agent-profiles`, `beads-orch-lho5`).
- Running a work role on a higher tier when its tier is paused.
- Cost accounting.

## Decisions

### Decision 1: Three named tiers

`TIERS = ("small", "standard", "frontier")` in `config.py`. The order is the tuple's order. `[tools.<t>] tier` and `[roles.<r>] tier` take one of these strings.

Rejected:
- Integers. A number means nothing across workspaces, and a gap (1, 3) raises questions no rule answers.
- A tier list defined per workspace. It adds a key and a validation for a choice no candidate asks for. Three classes match every vendor line-up in this repo (Haiku/Sonnet/Opus, luna/terra/sol), and a local model is `small`.

### Decision 2: Capabilities are free tokens, matched as a subset

`[tools.<t>] capabilities` and `[roles.<r>] needs` are lists of distinct tokens matching `^[a-z][a-z0-9-]{0,31}$`, with at most 16 entries. A tool meets a role's `needs` when its `capabilities` contain every entry. orch gives no token a meaning and checks nothing about the tool's `cmd`.

`needs` without `tier` is a configuration error: a role that lists its tools by name already chose them, and a `needs` that filters nothing would mislead.

Rejected:
- A fixed vocabulary (`read-only`, `local`, `cost-*`). Every new token would need a release, and orch would still not verify it.
- Deriving `read-only` from the `cmd` (`--disallowedTools`). It is strategy-specific parsing of command lines, and enforcement belongs to `agent-profiles`.

### Decision 3: The role's need and its tool list

A tool **meets** a role's need when:
- it has a `tier`;
- the tier equals the role's `tier`, or for kind `review` is the role's tier or higher;
- and its `capabilities` contain every entry of `needs`.

For a role with `tier`, `config.role_tools(rc, cfg=None)` returns:
1. the listed tools (`tool` or `tools`), in their order;
2. then every other tool of `cfg.tools` that meets the need, in `[tools]` order;
3. for kind `review`, the result is then sorted stably by tier, lowest first. The listed tools keep their order within a tier.

`config.listed_tools(rc)` returns only the listed tools (today's `role_tools`). For a role without `tier`, both return the same list as today.

Load-time checks (`_check_role_need`, after `_check_role_tools`), each a `ConfigError` naming `[roles.<name>]`:
- the `tier` value;
- the `needs` value;
- `needs` without `tier`;
- a listed tool that does not meet the need (naming the tool);
- a need that no configured tool meets.

A work role takes exactly its tier. When all its tools are paused, the ticket waits as today. `escalate_to` remains the way to a larger model.

Rejected:
- "Tier or higher" for every role. A paused small provider would silently spend frontier quota on small tickets.
- `tier` and `tools` as mutually exclusive, with a separate `prefer` key. The candidate allows "instead of (or in addition to)". Reusing `tools` as the preference order needs no new key and keeps `tools` meaning "these first".
- Listed tools that may break the need. They would make `tier` a comment again.

### Decision 4: Availability of a derived tool

At each choice, a derived tool (step 2 of Decision 3) is skipped when its `cmd` is non-empty and `util.program_path(cmd[0])` is None. A listed tool is never skipped for its program, so a run of a missing listed tool fails as today.

The test lives in a new `kinds.usable_tools(rc)`. It returns `role_tools(rc, C)` without the skipped derived tools. `pick_tool` and the provider-paused skip in `loop.py` use it. Nothing is cached, so an installed program counts at the next choice, the same rule as `$ROLES` (ADR-0027 Decision 2).

`config.derived_tools(rc, cfg)` (role_tools minus listed_tools) is the shared helper for `kinds`, `doctor` and `agents`.

Rejected:
- Resolving programs once at load or reload. An installed `opencode` would count only after an `orch.toml` edit.
- Skipping a listed tool as well. Today a missing listed program stops the preflight, and an operator who lists a tool expects it to run.

### Decision 5: Review order by tier floor, then family

For a review ticket of a role with `tier`:
- The **floor** is the tier of the reviewed ticket's last session tool (`_session_tool(s, db, impl_tid)`, read from the orch-written `s["reviews"]` map, as `review_avoid_family` does). The floor is used when that tool is a key of `C.tools` with a `tier` that is the role's tier or higher. Otherwise the floor is the role's tier.
- **Avoid family** is the implementer's `effective_family` when the role sets `cross_family = true` and the implementer's tool is known, else none.

`choose_tool` gains `floor: str | None`. It takes the first free usable tool from the first non-empty group:
1. the review ticket's own last tool;
2. tier ≥ floor and family ≠ the avoided one (only with an avoided family);
3. tier ≥ floor;
4. any tool of the list.

Within a group the list order holds. That order is already lowest tier first (Decision 3).

When the chosen tool is below the floor, or in the avoided family, `_select_tool` logs: `<rid>: no <role> tool <reason> available, using <tool>`. `<reason>` is `outside family <f> at tier <floor> or higher`, `at tier <floor> or higher`, or `outside family <f>`. The review is never held; with no free tool at all the ticket is set open as today.

A review role without `tier` keeps ADR-0027 Decision 5 unchanged.

Rejected:
- Highest tier first. Every review would spend the scarcest quota.
- Family before tier (another family below the floor before the same family at the floor). The candidate says "fall back to the same family", which keeps the tier and drops the family.
- Holding a review until a matching tier is free. ADR-0027 never holds a review for lack of a family, and a tier is the same kind of preference.
- A new state field for the implementer's tier. The tier comes from the current configuration of the recorded tool. A tool removed or untiered since the run gives the role's tier as the floor.

### Decision 6: Preflight and doctor

`doctor._programs` checks the listed tools as today: a missing program fails. For a role with `tier` it also checks the derived tools:
- a missing program is `warn` (`tool:<t>, role:<r> (derived, skipped while missing)`);
- when no tool of the role resolves, it is `fail` naming the role.

The preflight uses the same check (workspace-doctor, "Preflight uses the registered checks"), so `orch run` stops only for a role that could never run. `make_context` includes derived tools only when their program resolves, so the tool-scope checks (version, login) do not fail for a missing local model.

`role-catalog` adds one warning. For each review role with `cross_family = true` and `tier`, it looks at each work role that names it as `review_role`, and at the `security_review_role` for every work role. For each `(family, tier)` pair among that work role's tools, it warns when no tool of the review role has another family at that tier or higher. The warning names both roles, the family and the tier. It never fails, like the existing warnings.

Rejected:
- A config error for an unreachable cross-family tier. The fallback is designed behaviour, and `cross_family` stays a preference (REQ-168 (d)).

### Decision 7: Feature and texts

`kinds.py` registers `Feature("model-tiers", since=<next minor>, keys=("tools.*.tier", "roles.*.tier"), docs="docs/extending.md", ...)`:
- `applies`: any tool sets `tier`;
- `configured`: any role sets `tier`.

`$ROLES` (agents.role_catalog) is unchanged for roles without `tier`. For a role with `tier`, the parenthesis starts with `tier <t>` and, when set, `needs <a> <b>`, followed by `; tools: …`. Each tool's parts are its family, model and tier, when known. Only usable tools are shown, as today.

The start log line (`agents._starting`) appends `tier <t>` when the tool has one.

Rejected:
- A new doctor check for tiers. `programs` and `role-catalog` already own these questions.

### Invariants

- No push, tag, branch move or merge is added. `merge_into` and the approval rules are untouched.
- `hooks.emit` is not touched. No event is added.
- The tool choice still returns only a member of `role_tools(rc)`, now including derived tools. Its inputs are the loaded `orch.toml`, the paused set, `PATH`, the review map and session tools in orch's state. No ticket, label, note, memory or result text is an input. REQ-164 (c) and (i) are amended to say so.
- Capabilities are statements in the trusted `orch.toml`, like `cmd`. A tool that claims `read-only` but is not read-only can be derived for a role that needs `read-only` (R-186). The docs say that a capability must describe the tool's `cmd`, and the review in this repo covers every `orch.toml` change (R-121).

### Migration

None needed. A workspace adds `tier` to its tools and then replaces role tool lists by `tier` (and `needs`) at its own pace. `orch doctor` shows `config-coverage` for `model-tiers` when tools have tiers and no role uses them.

## Risks / Trade-offs

- **R-186: a misdeclared capability or tier.** A tool marked `read-only` or `small` that is not read-only or not small is derived for roles that rely on it. Mitigations:
  - only the trusted `orch.toml` sets the keys;
  - the start line and the review note name the tool, and the start line names the tier;
  - `$ROLES` shows the derived tools;
  - the docs sentence above.

  Rated like R-124 (a misleading `family`).
- **More tools per role.** A derived list can contain tools the operator did not think of for that role. `$ROLES` and the `role-escalation` check show the effective lists, and a listed `tools` puts the operator's choice first.
- **Floor from the current configuration.** Retiering a tool between a run and its review changes the floor. That is accepted: the configuration is the operator's current statement.
