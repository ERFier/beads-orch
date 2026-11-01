# ADR-0088: Model tiers: tools declare a tier and capabilities, roles request them, and reviews keep the implementer's tier

Status: Accepted · Date: 2026-11-01 · Candidate `beads-orch-vvzo` · Spec `openspec/changes/model-tiers` · Builds on [ADR-0016](0016-tool-lists-and-codex.md) (tool lists), [ADR-0027](0027-role-catalog-and-cross-family-review.md) (role catalog and cross-family review), [ADR-0086](0086-layered-config.md) (key catalog and trust classes) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency); ADR-0044 Decision 5 (functional rules go to OpenSpec specs)

## Context

Since [ADR-0015](0015-agent-strategies-and-failure-classes.md) and [ADR-0016](0016-tool-lists-and-codex.md) a tool carries `provider`, `family` and `model`, and a role lists one or more tools (`tool`/`tools`, `config.role_tools(rc)`). Since [ADR-0027](0027-role-catalog-and-cross-family-review.md) a review role with `cross_family = true` prefers a tool of another family than the reviewed ticket's last tool. Nothing in the configuration says which model class a tool is.

Observations from this repo's `orch.toml` (as of 2026-10-20, unchanged on 2026-10-31):

- **Tiers live only in comments.** It defines eight tools with a fixed model each: `claude-opus`, `claude-opus-readonly`, `claude-sonnet`, `claude-haiku`, `qwen`, `codex`, `codex-terra` and `codex-luna`. Which tool belongs to which model class is written only in a comment: "Model tiers (2026-10-20): codex = gpt-6.1-sol (Opus class), codex-terra = Sonnet class, codex-luna = Haiku class".
- **Every role pairs tools by hand.** Fifteen roles name their tools one by one, for example `impl-simple`: `codex-luna`, `claude-haiku` ("small class"); `impl-complex` and `merge-resolve`: `claude-sonnet`, `codex-terra` ("Sonnet class"); `review`: `codex-terra`, `claude-sonnet`; `review-opus`: `codex`, `claude-opus`. Adding a model, or moving one to another class, means editing every role that should use it.
- **Review tiers are paired by hand.** `impl-codex` sets `review_role = "review-opus"` with the comment "codex runs the Opus-class sol: review at least at that tier". `cross_family = true` picks another family, but no rule keeps a review at the implementer's tier or higher. `impl-complex` sends every ticket to `review-opus`, even when the ticket ran on a Sonnet-class tool.
- **A local model cannot be "used when available".** `[tools.qwen]` has been defined since before 2026-10-20 with the comment "not used until Ollama and an opencode ollama provider exist". Listing it in a role today makes the preflight stop `orch run` while `opencode` is missing (tool-selection: "Preflight checks every listed tool").
- **The user asked for it.** On 2026-10-20 the user asked that roles state what they need and orch pick a matching model, instead of the fixed role → tool → model chain that ADR-0027 kept.

**No saving is claimed.** The change adds one `PATH` lookup (`util.program_path`) per derived tool and choice. It starts no process. Without `tier` keys, orch behaves as before.

Code facts this decision fits (develop, 2026-11-01):

- `config.role_tools(rc)` returns `tools`, else `[tool]`, else `[]`. Its callers are `doctor.make_context`, `doctor._programs`, `doctor._role_escalation`, `doctor._role_catalog`, the provider-paused skip in `loop.py`, `kinds.pick_tool` and `agents.role_catalog` (`$ROLES`).
- `config._check_role_tools(roles, tools)` rejects `tool` and `tools` together, an empty or duplicate list, and undefined names. `config._check_tool_keys(tools)` checks `agent`, `provider`, `family`, `model`, `coauthor` and `max_parallel`.
- `kinds.choose_tool(tools, paused, last, *, avoid_family)` keeps the ticket's own last tool when it is listed and free; otherwise it returns the first free tool of another family (with `avoid_family`), else the first free tool. `_select_tool` logs switches and the cross-family fallback.
- `agents._tool_available(tool)` treats a tool as available when it has no `cmd` or `util.program_path(cmd[0])` resolves.
- `strategies.effective_family(tool, cfg)` never raises.
- Features register through `hooks.register_feature(Feature(...))` in the module that implements them.
- **Planning finding (2026-11-01):** `confkeys.py` exists on develop (layered-config, [ADR-0086](0086-layered-config.md)), and `layers.check_layer` rejects undeclared keys in strict scopes. The four new keys are therefore declared in `confkeys.KEYS` together with their validation, each with `since = "0.47.0"`: `tools.*.tier` and `tools.*.capabilities` with class `exec`, `roles.*.tier` and `roles.*.needs` with class `policy` — the trust class of the other keys of their table (ADR-0086 "Class assignments").

This ADR takes the candidate `beads-orch-vvzo`.

Goals:
- a tool's model class is configuration, not a comment;
- a role can state the class and capabilities it needs, and orch fills the tool list;
- a review runs at the implementer's class or higher, preferring another family, without hand-made pairings;
- a tool whose program is missing (a local model) is skipped instead of stopping orch;
- without the new keys nothing changes.

Out of scope:
- a model template (`cmd` with `{model}`, one tool entry per agent CLI). It changes tool identity for sessions, trailers, `max_parallel` and pauses (`beads-orch-oxjl`);
- orch enforcing a capability. `read-only` is the operator's statement about the tool's `cmd`; egress and code access per role belong to `agent-profiles` (`beads-orch-lho5`);
- running a work role on a higher tier when its own tier is paused; `escalate_to` stays the way up;
- cost accounting per tier, and routing outside ticket dispatch (`beads-orch-46na`);
- changing this repo's `orch.toml` to tiers (a Workflow follow-up in the change's `tasks.md`).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/model-tiers`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/model-tiers). The ADDED requirements have the reserved ids REQ-454..REQ-459. Each has class `spec` in the threat model's Requirement index.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-454 | Tools declare a tier and capabilities | model-tiers | ADDED |
| REQ-455 | Roles request a tier and capabilities | model-tiers | ADDED |
| REQ-456 | orch derives a role's tools from its need | model-tiers | ADDED |
| REQ-457 | Reviews run at the implementer's tier or higher | model-tiers | ADDED |
| REQ-458 | Preflight and doctor check tier roles | model-tiers | ADDED |
| REQ-459 | The tier selection is registered as a feature | model-tiers | ADDED |
| — | orch picks the first available tool | tool-selection | MODIFIED |
| — | The tool that ran is named | tool-selection | MODIFIED |
| — | A cross-family review runs on another family | cross-family-review | MODIFIED |
| — | Fallback when no other family is available | cross-family-review | MODIFIED |
| — | The planner prompts list the configured roles | role-catalog | MODIFIED |
| — | Doctor warns about role configurations | role-catalog | MODIFIED |

The security requirement REQ-164 (review tool choice) is amended: (c) the returned tool is a member of `role_tools(rc, C)`, which for a role with `tier` includes the derived tools; (i) `tier` and `capabilities` may decide the derived list and the review order (REQ-457), and nothing else. The new risk is R-186 (Decision 8). The security-architecture ticket indexes REQ-454..REQ-459, writes the REQ-164 amendment and adds R-186 to the risk register.

ADR-0016 (tool lists) and ADR-0027 Decision 5 (cross-family review) stay in force unchanged for every role without `tier`.

## Decision

### Decision 1: Three named tiers (REQ-454, REQ-455)

`TIERS = ("small", "standard", "frontier")` in `config.py`. The order is the tuple's order. `[tools.<t>] tier` and `[roles.<r>] tier` take one of these strings; both keys are optional.

Rejected:
- **Integers.** A number means nothing across workspaces, and a gap (1, 3) raises questions no rule answers.
- **A tier list defined per workspace.** It adds a key and a validation for a choice no candidate asks for. Three classes match every vendor line-up in this repo (Haiku/Sonnet/Opus, luna/terra/sol), and a local model is `small`.

### Decision 2: Capabilities are free tokens, matched as a subset (REQ-454, REQ-455)

`[tools.<t>] capabilities` and `[roles.<r>] needs` are lists of distinct tokens matching `^[a-z][a-z0-9-]{0,31}$`, with at most 16 entries. A tool meets a role's `needs` when its `capabilities` contain every entry. orch gives no token a meaning and checks nothing about the tool's `cmd`.

`needs` without `tier` is a configuration error: a role that lists its tools by name already chose them, and a `needs` that filters nothing would mislead.

Rejected:
- **A fixed vocabulary** (`read-only`, `local`, `cost-*`). Every new token would need a release, and orch would still not verify it.
- **Deriving `read-only` from the `cmd`** (`--disallowedTools`). It is strategy-specific parsing of command lines, and enforcement belongs to `agent-profiles` (`beads-orch-lho5`).

### Decision 3: The role's need and its tool list (REQ-455, REQ-456)

A tool **meets** a role's need when:
- it has a `tier`;
- the tier equals the role's `tier`, or, for kind `review`, is the role's tier or higher;
- its `capabilities` contain every entry of `needs`.

For a role with `tier`, `config.role_tools(rc, cfg=None)` returns:
1. the listed tools (`tool` or `tools`), in their order;
2. then every other tool of `cfg.tools` that meets the need, in `[tools]` order;
3. for kind `review`, the result is then sorted stably by tier, lowest first. The listed tools keep their order within a tier.

`config.listed_tools(rc)` returns only the listed tools (the body of today's `role_tools`). For a role without `tier`, both return the same list as today.

Load-time checks in `config._check_role_need(roles, tools)`, called after `_check_role_tools`, each a `ConfigError` naming `[roles.<name>]`:
- an invalid `tier` value;
- an invalid `needs` value;
- `needs` without `tier`;
- a listed tool that does not meet the need (naming the tool);
- a need that no configured tool meets.

A work role (and every kind other than `review`) takes exactly its tier. When all its tools are paused, the ticket waits as today; `escalate_to` remains the way to a larger model.

Rejected:
- **"Tier or higher" for every role.** A paused small provider would silently spend frontier quota on small tickets.
- **`tier` and `tools` mutually exclusive, with a separate `prefer` key.** The candidate allows "instead of (or in addition to)". Reusing `tools` as the preference order needs no new key and keeps `tools` meaning "these first".
- **Listed tools that may break the need.** They would make `tier` a comment again.

### Decision 4: Availability of a derived tool (REQ-456)

At each choice, a derived tool (step 2 of Decision 3) is skipped when its `cmd` is non-empty and `util.program_path(cmd[0])` is `None`. A listed tool is never skipped for its program, so a run of a missing listed tool fails as today.

The test lives in a new `kinds.usable_tools(rc) -> list[str]`: `role_tools(rc, C)` without the skipped derived tools. `pick_tool` and the provider-paused skip in `loop.py` use it. Nothing is cached, so an installed program counts at the next choice, the same rule as `$ROLES` (ADR-0027 Decision 2). `config.derived_tools(rc, cfg) -> list[str]` (`role_tools` minus `listed_tools`) is the shared helper for `kinds`, `doctor` and `agents`.

Paused providers, a ticket staying with its tool, and switches work as today (tool-selection).

Rejected:
- **Resolving programs once at load or reload.** An installed `opencode` would count only after an `orch.toml` edit.
- **Skipping a listed tool as well.** Today a missing listed program stops the preflight, and an operator who lists a tool expects it to run.

### Decision 5: Review order by tier floor, then family (REQ-457)

For a review ticket of a role with `tier`:
- The **floor** is the tier of the reviewed ticket's last session tool (`_session_tool(s, db, impl_tid)`, read from the orch-written `s["reviews"]` map, as `review_avoid_family` does). It is used when that tool is a key of `C.tools` with a `tier` that is the role's tier or higher. Otherwise the floor is the role's tier.
- **Avoid family** is the implementer's `effective_family` when the role sets `cross_family = true` and the implementer's tool is known, else none.

`choose_tool` gains a keyword `floor: str | None = None`. It takes the first free usable tool from the first non-empty group:
1. the review ticket's own last tool;
2. tier ≥ floor and family ≠ the avoided one (only with an avoided family);
3. tier ≥ floor;
4. any tool of the list.

Within a group the list order holds, which is already lowest tier first (Decision 3), so a review never spends a frontier model when a matching standard one is free. With `floor=None` the function keeps today's behaviour exactly.

When the chosen tool is below the floor, or in the avoided family, `_select_tool` logs `<rid>: no <role> tool <reason> available, using <tool>`, where `<reason>` is `outside family <f> at tier <floor> or higher`, `at tier <floor> or higher`, or `outside family <f>`. The review is never held; with no free tool at all the ticket is set open as today.

A review role without `tier` keeps ADR-0027 Decision 5 unchanged.

Rejected:
- **Highest tier first.** Every review would spend the scarcest quota.
- **Family before tier** (another family below the floor before the same family at the floor). The candidate says "fall back to the same family", which keeps the tier and drops the family.
- **Holding a review until a matching tier is free.** ADR-0027 never holds a review for lack of a family, and a tier is the same kind of preference.
- **A new state field for the implementer's tier.** The tier comes from the current configuration of the recorded tool. A tool removed or untiered since the run gives the role's tier as the floor.

### Decision 6: Preflight and doctor (REQ-458)

`doctor._programs` checks the listed tools as today: a missing program fails. For a role with `tier` it also checks the derived tools:
- a missing program is `warn` (`tool:<t>, role:<r> (derived, skipped while missing)`);
- when no tool of the role resolves, it is `fail` naming the role.

The preflight of `orch run` uses the same check (workspace-doctor, "Preflight uses the registered checks"), so `orch run` stops only for a role that could never run. `make_context` includes derived tools only when their program resolves, so the tool-scope checks (version, login) do not fail for a missing local model.

`role-catalog` adds one warning. For each review role with `cross_family = true` and `tier`, it looks at each work role that names it as `review_role`, and at the `security_review_role` for every work role. For each `(family, tier)` pair among that work role's tools, it warns when no tool of the review role has another family at that tier or higher. The warning names both roles, the family and the tier. It never fails, like the existing warnings.

Rejected:
- **A config error for an unreachable cross-family tier.** The fallback is designed behaviour, and `cross_family` stays a preference (REQ-168 (d)).

### Decision 7: Feature and texts (REQ-459)

`kinds.py` registers `Feature("model-tiers", since="0.47.0", keys=("tools.*.tier", "roles.*.tier"), docs="docs/extending.md", ...)`:
- `applies`: any tool sets `tier`;
- `configured`: any role sets `tier`.

`config-coverage` therefore reports the feature when tools have tiers but no role uses them.

`$ROLES` (`agents.role_catalog`) is unchanged for roles without `tier`. For a role with `tier`, the parenthesis starts with `tier <t>` and, when set, `needs <a> <b>`, followed by `; tools: …`. Each tool's parts are its family, model and tier, when known. Only usable tools are shown, as today.

The start log line (`agents._starting`) appends `tier <t>` when the tool has one.

Rejected:
- **A new doctor check for tiers.** `programs` and `role-catalog` already own these questions.

### Decision 8: Security model, invariants and R-186

- No push, tag, branch move or merge is added. `merge_into` and the approval rules are untouched.
- `hooks.emit` is not touched. No hook event is added.
- The tool choice still returns only a member of `role_tools(rc)`, now including derived tools. Its inputs are the loaded configuration, the paused set, `PATH`, and the review map and session tools in orch's state. No ticket, label, note, memory or result text is an input (REQ-164 (c) and (i), amended above).
- No subprocess is added: the availability test is a `PATH` lookup, not a run.
- The four keys get the trust class of their table (ADR-0086): `tools.*.tier` and `tools.*.capabilities` are `exec`, `roles.*.tier` and `roles.*.needs` are `policy`. A team or repo file therefore cannot set them.
- Capabilities are statements in trusted configuration, like `cmd`. **R-186: a tool's `tier` or `capabilities` misstate its model or its `cmd`.** A tool marked `read-only` or `small` that is not read-only or not small is derived for roles that rely on it. Mitigations: only trusted scopes set the keys; the start line and the review note name the tool, and the start line names the tier; `$ROLES` shows the derived tools; `docs/extending.md` says a capability must describe the tool's `cmd`, which orch does not check; the review in this repo covers every `orch.toml` change (R-121). Rated like R-124 (a misleading `family`); treatment `Accepted (human, ADR-0088)`.

## Implementation guidance

The tasks of `openspec/changes/model-tiers/tasks.md` cut the work. The change adds no module and no dependency (ADR-0004, ADR-0035).

| Task | Module and files | Decision | Proving tests |
|---|---|---|---|
| 1.1 | this ADR; `docs/security/threat-model.md`, `security-requirements.md`, `risk-register.md` | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| 2.1 | `config.py`: `TIERS`, `_check_tool_keys` for `tier` and `capabilities`, `tool_tier(tool, cfg=None) -> str \| None`; `confkeys.py`: `tools.*.tier`, `tools.*.capabilities` (`exec`, `since="0.47.0"`) | 1, 2 | `tests/unit/test_config_tiers.py` (`test_req454_…`) |
| 2.2 | `config.py`: `meets(tool, rc, cfg) -> bool`, `listed_tools(rc) -> list[str]`, `role_tools(rc, cfg=None) -> list[str]`, `derived_tools(rc, cfg) -> list[str]`, `_check_role_need(roles, tools)`; `confkeys.py`: `roles.*.tier`, `roles.*.needs` (`policy`, `since="0.47.0"`) | 3 | `tests/unit/test_config_tiers.py` (`test_req455_…`, `test_req456_…`), `tests/integration/test_config_roles_reload.py` |
| 3.1 | `kinds.usable_tools(rc) -> list[str]`, `pick_tool`; `loop.py` provider-paused skip; `agents._starting` | 4, 7 | `tests/unit/test_tool_selection.py`, `tests/e2e/test_req_tool_selection.py` |
| 3.2 | `kinds.review_floor(s, db, rc, impl_tid) -> str \| None`, `review_avoid_family`, `choose_tool(..., floor=None)`, `_select_tool` log line, `process_review` and the security review path | 5 | `tests/unit/test_review_tool.py` (`test_req457_…`), `tests/e2e/test_cross_family_flow.py` |
| 4.1 | `doctor._programs`, `make_context`, `_role_catalog`; feature registration in `kinds.py` | 6, 7 | `tests/unit/test_doctor_roles.py`, `tests/unit/test_doctor_config_coverage.py`, `tests/unit/test_feature_registry.py`, `tests/integration/test_doctor_preflight.py` (`test_req458_…`, `test_req459_…`) |
| 4.2 | `agents.role_catalog` (`$ROLES`) | 7 | `tests/unit/test_role_catalog.py` |
| 5.1 | `docs/extending.md` ("Model tiers"), `docs/architecture.md` (tool choice), templates `orch.toml` and `orch-workspace.toml`, fragment `changelog.d/+model-tiers.added.md` | all | `tests/unit/test_docs_site.py`, `tests/unit/test_docs_reference.py`, `tests/integration/test_workspace_template.py` |

Error paths: every invalid `tier`, `capabilities` or `needs` value, `needs` without `tier`, a listed tool that does not meet the need, and a need no tool meets fail the load with a `ConfigError` naming `[tools.<name>]` or `[roles.<name>]` and the key or tool; on reload the previous configuration is kept, as for every reload error. A forged or stale `session.tool` (not a string, not a configured tool, or untiered) gives the role's tier as the floor, without an exception or a new state entry. A role with `tier` whose tools all miss their programs fails `programs` and stops the preflight.

There is no e2e test for the new behaviour; every behaviour shows in-process. The existing e2e flows (`tests/e2e/test_cross_family_flow.py`, `test_flow_tool_lists*.py`, `test_req_tool_selection.py`) must pass unchanged without `tier` keys. No bundled prompt changes its first line or headings, so the fake agent needs no change. Tickets 3.1, 3.2 and 4.1 (tool choice from configuration and state, preflight) are `security-sensitive`.

## Consequences

- **New:** the `orch.toml` keys `[tools.<t>] tier` and `capabilities`, `[roles.<r>] tier` and `needs`; the feature `model-tiers`; the log line `<rid>: no <role> tool <reason> available, using <tool>`. No new state field, journal field, hook event, Beads label, CLI command or option, result-file field, prompt placeholder, module or dependency.
- **Not BREAKING.** All four keys are optional. A configuration without `tier` gives the same tool choice, catalog, doctor output and preflight as before.
- **Migration:** none needed. A workspace adds `tier` to its tools and then replaces role tool lists by `tier` (and `needs`) at its own pace. `orch doctor` shows `config-coverage` for `model-tiers` when tools have tiers and no role uses them.
- **Rollback:** an older orch does not know the four keys; a workspace that rolls back removes them and restores its role tool lists.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | **R-186: a misdeclared capability or tier.** | Decision 8: trusted scopes only, tool and tier named in the start line and review note, derived tools shown in `$ROLES`, the docs sentence, review of every `orch.toml` change. |
  | **More tools per role.** A derived list can contain tools the operator did not think of for that role. | `$ROLES` and the `role-escalation` check show the effective lists, and a listed `tools` puts the operator's choice first. |
  | **Floor from the current configuration.** Retiering a tool between a run and its review changes the floor. | Accepted: the configuration is the operator's current statement. |

- **Follow-ups (out of scope):** `beads-orch-oxjl` (model templates), `beads-orch-lho5` (agent profiles, capability enforcement), `beads-orch-46na` (cost accounting and routing outside dispatch), and the Workflow follow-up that moves this repo's `orch.toml` to tiers.
