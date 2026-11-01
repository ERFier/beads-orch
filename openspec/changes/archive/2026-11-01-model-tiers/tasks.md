# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command. Keep these reserved ids: ADDED requirements REQ-454 to REQ-459, ADR number ADR-0088 and risk R-186. The MODIFIED requirements keep their names and existing scenarios:
- tool-selection: "orch picks the first available tool" and "The tool that ran is named";
- cross-family-review: "A cross-family review runs on another family" and "Fallback when no other family is available";
- role-catalog: "The planner prompts list the configured roles" and "Doctor warns about role configurations".

Where the tests go:
- **Unit:** config validation, `meets`, the derived list, the choice with a stubbed `util.program_path`, the review order, the start line, `$ROLES`, the doctor checks with a stubbed `doctor.resolve_program`, and the feature registration. All in-process.
- **Integration:** the preflight of `orch run` with a derived tool whose program is missing, using the fake `bd` and the fake agent on `PATH`.
- **e2e:** none. The existing flows (`tests/e2e/test_cross_family_flow.py`, `test_flow_tool_lists*.py`, `test_req_tool_selection.py`) must pass unchanged without `tier` keys.

No test may call a real model. No existing test is weakened or removed.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0088-model-tiers.md` and the security docs.
  - Content:
    - design Decisions 1–7 with their rejected alternatives, the invariants, R-186 and the migration;
    - the observations of the proposal's Why (the 2026-10-20 `orch.toml` comments, fifteen hand-made role lists, the `impl-codex` → `review-opus` pairing, the unused `qwen` tool);
    - that no saving is claimed;
    - the candidate `beads-orch-vvzo`, REQ-454 to REQ-459, the six modified requirements, and the out-of-scope `beads-orch-oxjl`.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0088` and the areas `config` and `routing`. Do not edit `docs/decisions.md` (ADR-0074).
  - Security docs:
    - `docs/security/threat-model.md`:
      - the trust row of the loaded `orch.toml` (D7) gains `[tools.<t>] tier`, `capabilities` and `[roles.<r>] tier`, `needs`;
      - the RO7 row names the tier floor and the derived list as further inputs, still only from configuration, `PATH` and orch's state.
    - `docs/security/security-requirements.md`:
      - index lines in class `spec` for REQ-454 to REQ-459, as `model-tiers: <requirement name>`;
      - an amendment paragraph for REQ-164: (c) the returned tool is a member of `role_tools(rc, C)`, which for a role with `tier` includes the derived tools; (i) `tier` and `capabilities` may decide the derived list and the review order (REQ-457), and nothing else.
    - `docs/security/risk-register.md`: R-186, "a tool's `tier` or `capabilities` misstate its model or its `cmd`", rated like R-124. Treatment: `Accepted (human, ADR-0088)`, with the mitigations of design "Risks".
  - Files: `docs/adr/0088-model-tiers.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Configuration

- [ ] 2.1 Validate the tool keys `tier` and `capabilities` (REQ-454, design Decisions 1 and 2).
  - `config.py`:
    - `TIERS = ("small", "standard", "frontier")`;
    - `_check_tool_keys` checks `tier` (one of `TIERS`) and `capabilities` (a list of at most 16 distinct tokens matching `^[a-z][a-z0-9-]{0,31}$`);
    - each error is a `ConfigError` naming `[tools.<name>]` and the key.
  - `config.tool_tier(tool, cfg=None) -> str | None`, next to `tool_model`.
  - Files: `src/beads_orch/config.py`, `tests/unit/test_config_tiers.py` (new).
  - Verify (unit): the scenarios "Unknown tier" and "Malformed capability" as `test_req454_…`, plus a duplicate token, 17 tokens and a non-list value; "Tool without tier" as a unit test of `role_tools`.
  - Gate: `python -m pytest -q tests/unit/test_config_tiers.py tests/unit/test_strategies.py`

- [ ] 2.2 Validate the role keys and derive the tool list (REQ-455, REQ-456 list order, design Decision 3).
  - `config.py`:
    - `meets(tool, rc, cfg) -> bool`;
    - `listed_tools(rc)`, the body of today's `role_tools`;
    - `role_tools(rc, cfg=None)` returns `listed_tools(rc)` for a role without `tier`. Otherwise it returns the listed tools followed by the other meeting tools in `[tools]` order, sorted stably by tier for kind `review`. `cfg` defaults to `C`.
    - `derived_tools(rc, cfg)`;
    - `_check_role_need(roles, tools)`, called after `_check_role_tools` in `Config` loading, with the errors of Decision 3 naming `[roles.<name>]` and, where it applies, the key or the tool.
  - Every existing caller of `role_tools` keeps working unchanged: with no `tier`, the result is the same list.
  - Files: `src/beads_orch/config.py`, `tests/unit/test_config_tiers.py`, `tests/integration/test_config_roles_reload.py`.
  - Verify (unit): every scenario of REQ-455 except the reload as `test_req455_…`; the list order of "Tier only", "Listed tool preferred" and "Role without tier", plus the review sort, as `test_req456_…`. (integration): "Reload with an invalid tier" as `test_req455_reload_with_an_invalid_tier`, with the existing reload helper.
  - Gate: `python -m pytest -q tests/unit/test_config_tiers.py tests/unit/test_config_roles.py tests/integration/test_config_roles_reload.py`

## 3. Tool choice

- [ ] 3.1 Skip missing derived programs and name the tier (REQ-456 choice, modified "orch picks the first available tool" and "The tool that ran is named", design Decision 4).
  - `kinds.usable_tools(rc)`: `role_tools(rc, C)` without the derived tools whose non-empty `cmd[0]` has no `util.program_path`. Nothing is cached.
  - `pick_tool` uses `usable_tools(rc)`, and so does the provider-paused skip in `loop.py` that today calls `role_tools(rc)`.
  - `agents._starting` appends `tier <t>` when the tool has a tier.
  - Files: `src/beads_orch/kinds.py`, `src/beads_orch/loop.py`, `src/beads_orch/agents.py`, `tests/unit/test_tool_selection.py`.
  - Verify (unit, `util.program_path` stubbed):
    - "Tier only", "Listed tool preferred", "Local model used when installed" (no reload between the two choices) and "No higher tier for work roles" as `test_req456_…`;
    - the new scenarios "Derived tool after a switch" and "Tier in the start line";
    - the existing scenarios of both modified requirements still pass.
  - Gate: `python -m pytest -q tests/unit/test_tool_selection.py tests/e2e/test_req_tool_selection.py`

- [ ] 3.2 Order reviews by tier floor, then family (REQ-457, modified "A cross-family review runs on another family" and "Fallback when no other family is available", design Decision 5).
  - `kinds.py`:
    - `review_floor(s, db, rc, impl_tid) -> str | None`, which reads only `_session_tool` through the `s["reviews"]` map, as `review_avoid_family` does;
    - `review_avoid_family` also returns the family for a role with `tier` and `cross_family = true`;
    - `choose_tool(..., floor=None)` implements the four groups of Decision 5, and with `floor=None` keeps today's behaviour exactly;
    - `_select_tool` writes the log line with the three `<reason>` forms;
    - `process_review` and the security review path pass the floor only for a role with `tier`.
  - Files: `src/beads_orch/kinds.py`, `tests/unit/test_review_tool.py`.
  - Verify (unit):
    - every scenario of REQ-457 as `test_req457_…`;
    - a forged `session.tool` (`7`, `"gone"`, an untiered tool) gives the role's tier as the floor, without an exception or a new state entry;
    - a review role without `tier` gives exactly today's choice for the existing parametrised cases;
    - the new scenario "Role with tier" of the modified requirement.
  - Gate: `python -m pytest -q tests/unit/test_review_tool.py tests/e2e/test_cross_family_flow.py`

## 4. Doctor, catalog and feature

- [ ] 4.1 Check tier roles in `programs` and `role-catalog`, and register the feature (REQ-458, REQ-459, modified "Doctor warns about role configurations", design Decisions 6 and 7).
  - `doctor.py`:
    - `_programs` checks the listed tools as today. For a role with `tier`, a derived tool whose program is missing gives `warn`, and a role with no resolving tool gives `fail` naming the role.
    - `make_context` adds a derived tool only when its program resolves.
    - `_role_catalog` adds the cross-family tier warning of Decision 6.
  - `kinds.py` registers the feature `model-tiers` (Decision 7), with `since` set to the next minor version.
  - Files: `src/beads_orch/doctor.py`, `src/beads_orch/kinds.py`, `tests/unit/test_doctor_roles.py`, `tests/unit/test_doctor_config_coverage.py`, `tests/unit/test_feature_registry.py`, `tests/integration/test_doctor_preflight.py`.
  - Verify:
    - (unit) "Missing local model" for the doctor line as `test_req458_…`;
    - (unit) both scenarios of REQ-459 as `test_req459_…`;
    - (unit) the new scenario "Cross-family tier not reachable", while the existing role-catalog scenarios still pass;
    - (integration) "Nothing resolves", and that `orch run --once` starts in "Missing local model", as `test_req458_…` with a temporary `PATH`.
  - Gate: `python -m pytest -q tests/unit/test_doctor_roles.py tests/unit/test_doctor_config_coverage.py tests/unit/test_feature_registry.py tests/integration/test_doctor_preflight.py`

- [ ] 4.2 Show tiers in `$ROLES` (modified "The planner prompts list the configured roles", design Decision 7).
  - `agents.role_catalog` lists the tools of `role_tools(rc, C)` that `_tool_available` accepts, with family, model and tier. For a role with `tier`, the parenthesis starts with `tier <t>[, needs …]; tools: …`. Lines of roles without `tier` and with untiered tools stay byte-identical.
  - Files: `src/beads_orch/agents.py`, `tests/unit/test_role_catalog.py`.
  - Verify (unit): the new scenario "Tier shown"; the existing scenarios and the exact-format tests still pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_role_catalog.py`

## 5. Docs and changelog

- [ ] 5.1 Update the docs, templates and changelog.
  - `docs/extending.md`: a section "Model tiers" covering:
    - the tiers, `capabilities` and `needs`, and that a capability must describe the tool's `cmd`, which orch does not check (R-186);
    - the derived list and its order, and listed tools as the preference;
    - the review floor and the four groups;
    - doctor's warnings, and how to move a role from `tools` to `tier`.
  - `docs/architecture.md`: the tool-choice paragraph names `usable_tools`, the derived list and the review floor.
  - `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: commented `tier` keys on the tool examples and a commented `tier`/`needs` example on a role. The generated configuration reference picks them up.
  - If `src/beads_orch/confkeys.py` exists on develop when this task runs (change `layered-config`), declare the four keys there with the trust class of the other keys of their table.
  - Fragment `changelog.d/+model-tiers.added.md`: "Tools can declare a `tier` (`small`, `standard`, `frontier`) and `capabilities`. Roles can request a `tier` and `needs` instead of listing tools, and orch picks a matching tool that is installed and not paused. Reviews of such roles run at the implementer's tier or higher, on another family first with `cross_family`."
  - Files: the docs, the templates and the fragment above.
  - Verify (unit): the docs-site, docs-reference and workspace-template checks pass. After the repo's gate setup, `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/integration/test_workspace_template.py`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate model-tiers --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–4, and that a configuration without any `tier` key gives the same choices as before (the existing e2e flows pass unchanged).
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate model-tiers --strict`

## Workflow follow-up

- After the release that ships this change and a restart of `orch run` on it, add `tier` to this workspace's tools in `orch.toml`:
  - `claude-haiku`, `codex-luna` and `qwen`: `small`;
  - `claude-sonnet` and `codex-terra`: `standard`;
  - `claude-opus`, `claude-opus-readonly` and `codex`: `frontier`;
  - `claude-opus-readonly`: also `capabilities = ["read-only"]`.

  Then check that `orch doctor` shows `config-coverage` warning about `model-tiers` and nothing else new.
- Then move the roles:
  - `impl-simple`: `tier = "small"` instead of its `tools`;
  - `impl-complex` and `merge-resolve`: `tier = "standard"`;
  - `review`: `tier = "standard"`, keeping `cross_family = true`;
  - `impl-codex` and `impl-complex`: `review_role = "review"`, so that the floor replaces the hand-made `review-opus` pairing.

  Check that `orch doctor` shows no `fail`, and that `role-catalog` shows no cross-family tier warning. If it does, add the missing tool tier or keep `review-opus`. Check that the rendered planner prompt (`orch prompts show planner.md`) lists the tiers.
- Over the next 14 days, count from the log the review runs by implementer tier and review tier, and the `no review tool … available` lines. Record the numbers in the follow-up ticket. If more than one review in ten ran below its floor, file a candidate to add a tool at the missing tier.
- Once Ollama and an opencode ollama provider exist, check that `qwen` turns from the doctor `warn` into small-tier runs without an `orch.toml` edit.
