# Proposal

## Why

- **Tiers live only in comments.** This repo's `orch.toml` (as of 2026-10-20, unchanged on 2026-10-31) defines eight tools with a fixed model each: `claude-opus`, `claude-opus-readonly`, `claude-sonnet`, `claude-haiku`, `qwen`, `codex`, `codex-terra` and `codex-luna`. Which tool belongs to which model class is written only in comments: "Model tiers (2026-10-20): codex = gpt-6.1-sol (Opus class), codex-terra = Sonnet class, codex-luna = Haiku class".
- **Every role pairs tools by hand.** Fifteen roles name their tools one by one:
  - `impl-simple`: `codex-luna`, `claude-haiku` ("small class");
  - `impl-complex` and `merge-resolve`: `claude-sonnet`, `codex-terra` ("Sonnet class");
  - `review`: `codex-terra`, `claude-sonnet`;
  - `review-opus`: `codex`, `claude-opus`.

  Adding a model, or moving one to another class, means editing every role that should use it.
- **Review tiers are paired by hand.** `impl-codex` sets `review_role = "review-opus"` with the comment "codex runs the Opus-class sol: review at least at that tier". `cross_family = true` (ADR-0027) picks another family, but no rule keeps a review at the implementer's tier or higher. `impl-complex` sends every ticket to `review-opus`, even when the ticket ran on a Sonnet-class tool.
- **A local model cannot be "used when available".** `[tools.qwen]` has been defined since before 2026-10-20 with the comment "not used until Ollama and an opencode ollama provider exist". Listing it in a role today makes the preflight stop `orch run` while `opencode` is missing (tool-selection: "Preflight checks every listed tool").
- **The user asked for it.** On 2026-10-20 the user asked that roles state what they need and orch pick a matching model, instead of the fixed role → tool → model chain that role-routing (ADR-0027) kept (`beads-orch-vvzo`).
- **No saving is claimed.** The change adds one `PATH` lookup per derived tool and choice. It starts no process. Without `tier` keys, orch behaves as before.

Candidates: beads-orch-vvzo

This change takes the candidate `beads-orch-vvzo`.

## What Changes

- **Tools declare a tier and capabilities (REQ-454).**
  - `[tools.<t>] tier` is one of `small`, `standard` and `frontier`, in that order.
  - `[tools.<t>] capabilities` is a list of short tokens such as `read-only`, `local` or `cost-low`.
  - Both keys are optional. A tool without `tier` is used only where a role lists it by name.
- **Roles request a tier and capabilities (REQ-455).**
  - `[roles.<r>] tier` names the tier the role needs.
  - `[roles.<r>] needs` lists the capabilities a tool must have, and is allowed only together with `tier`.
  - A work role (and every kind other than `review`) takes tools of exactly that tier. A review role takes that tier or higher.
  - `tool`/`tools` keep working. Together with `tier` they become the preference order, and each listed tool must meet the need.
  - A need that no configured tool meets is a configuration error.
- **orch derives the tool list (REQ-456).** A role with `tier` gets its listed tools first, then every other tool that meets its need, in `[tools]` order. At each choice, orch skips a derived tool whose program does not resolve, so a local model is used once it is installed. Paused providers, a ticket staying with its tool, and switches work as today (tool-selection).
- **Reviews at the implementer's tier or higher (REQ-457).** A review role with `tier` takes the tier of the reviewed ticket's last tool as a floor. The order is:
  1. the review ticket's own last tool, while it is available;
  2. with `cross_family = true`: another family at the floor or higher, then the same family at the floor or higher;
  3. without `cross_family`: any tool at the floor or higher;
  4. otherwise a tool below the floor.

  Within a group the lower tier comes first, so a review never spends a frontier model when a matching standard one is free. A choice below the floor, or in the implementer's family, is logged. The review is never held.
- **Preflight and doctor (REQ-458).**
  - The `programs` check, and with it the preflight of `orch run`, fails for a role with `tier` only when none of its tools resolves. A missing derived program shows `warn`.
  - `role-catalog` warns when a `cross_family` review role cannot reach another family at the tier of a tool that a work role sending reviews to it uses.
- **Visibility.** `$ROLES` shows a role's tier and needs and each tool's tier. The start log line names the tool's tier.
- **Feature `model-tiers` (REQ-459).** It is registered with the keys `tools.*.tier` and `roles.*.tier`. `config-coverage` reports it when tools have tiers but no role uses them.
- **Docs.**
  - ADR-0088.
  - `docs/extending.md` (tiers, needs, review pairing).
  - `docs/architecture.md` (tool choice).
  - The configuration templates and the generated reference.
  - `docs/security/threat-model.md`, `docs/security/security-requirements.md` (REQ-454 to REQ-459, amended REQ-164) and `docs/security/risk-register.md` (R-186).
  - An `added` fragment.

New: the `orch.toml` keys `[tools.<t>] tier` and `capabilities`, `[roles.<r>] tier` and `needs`; the feature `model-tiers`; the log line `<rid>: no <role> tool <reason> available, using <tool>`. No new state field, journal field, hook event, Beads label, CLI command or option, result-file field, module or dependency.

Not breaking: all four keys are optional. A configuration without `tier` gives the same tool choice, catalog, doctor output and preflight as before.

Out of scope:
- A model template (`cmd` with `{model}`, one tool entry per agent CLI). It changes tool identity for sessions, trailers, `max_parallel` and pauses. It is filed as `beads-orch-oxjl`.
- orch enforcing a capability. `read-only` is the operator's statement about the tool's `cmd`; orch does not check it. Egress and code access per role belong to `agent-profiles` (`beads-orch-lho5`).
- Running a work role on a higher tier when its own tier is paused. `escalate_to` stays the way up.
- Cost accounting per tier, and routing outside ticket dispatch (`beads-orch-46na`).
- Changing this repo's `orch.toml` to tiers. That uses the new keys and is a Workflow follow-up.

## Capabilities

### New Capabilities

- `model-tiers`:
  - Tools declare a tier and capabilities (REQ-454).
  - Roles request a tier and capabilities (REQ-455).
  - orch derives a role's tools from its need (REQ-456).
  - Reviews run at the implementer's tier or higher (REQ-457).
  - Preflight and doctor check tier roles (REQ-458).
  - The tier selection is registered as a feature (REQ-459).

### Modified Capabilities

- `tool-selection`: "orch picks the first available tool" (a role with `tier` uses its derived list) and "The tool that ran is named" (the tier in the start line).
- `cross-family-review`: "A cross-family review runs on another family" and "Fallback when no other family is available" apply to roles without `tier`; a role with `tier` follows REQ-457.
- `role-catalog`: "The planner prompts list the configured roles" (tiers and needs) and "Doctor warns about role configurations" (cross-family reachability per tier).

## Impact

- **Code:**
  - `config.py`: `TIERS`, validation of the four keys, `meets(tool, rc, cfg)`, `listed_tools(rc)`, and `role_tools(rc, cfg=None)` returning the derived list.
  - `kinds.py`: the program test for derived tools in `choose_tool`/`pick_tool`, the review floor and order, the log line, and the feature registration.
  - `loop.py`: the provider-paused skip uses the same availability.
  - `agents.py`: the tier in `$ROLES` and in the start line.
  - `doctor.py`: `programs` and `role-catalog`.
  - The templates `orch.toml` and `orch-workspace.toml`, with commented examples.
- **Tests:**
  - `tests/unit` covers config, choice, review order, catalog, doctor and the feature.
  - `tests/integration` covers the preflight with a missing derived program.
  - No e2e test: every behaviour shows in-process. The existing e2e flows must pass unchanged.
- **Invariants:** no push, tag or branch move is added; merges still go only through `merge_into`; hooks never stopping the loop is untouched. Only the loaded `orch.toml`, the paused set, `PATH` and orch's own state choose a tool. Ticket, note and result text never do (REQ-164, amended).
