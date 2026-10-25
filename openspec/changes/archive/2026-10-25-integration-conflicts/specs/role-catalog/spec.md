## MODIFIED Requirements

### Requirement: Which roles the catalog lists
`$ROLES` SHALL list a role only when its kind is `work` or `plan`, its level equals the rendered repo's level, `plannable` is true, it is no repo's pipeline `propose_role` and no repo's `integration_conflict_role`, it has a `description` or a bundled default, and the program of at least one of its tools resolves. Without any listed role it SHALL render `- (no plannable roles configured)`.

#### Scenario: Review and replan roles left out
- **WHEN** the configuration defines roles `review` (kind `review`) and `replan` (kind `replan`)
- **THEN** the rendered planner prompt contains neither `role:review` nor `role:replan`

#### Scenario: Role hidden from the planner
- **WHEN** role `impl-complex` sets `plannable = false`
- **THEN** the rendered planner prompt does not contain `role:impl-complex`, and escalation to `impl-complex` still works

#### Scenario: Proposer left out
- **WHEN** a repo's pipeline uses `propose_role = "propose"` and role `propose` has kind `work`
- **THEN** the rendered planner prompt does not contain `role:propose`

#### Scenario: Merge resolver left out
- **WHEN** a repo sets `integration_conflict_role = "merge-resolve"` and role `merge-resolve` has kind `work` and a `description`
- **THEN** the rendered planner prompt does not contain `role:merge-resolve`

#### Scenario: Tool program missing after a reload
- **WHEN** a reload adds role `impl-codex` whose only tool's program does not resolve on `PATH`
- **THEN** the next rendered planner prompt does not contain `role:impl-codex`

#### Scenario: Unknown role without description
- **WHEN** a work role `impl-x` sets no `description` and has no bundled default
- **THEN** the rendered planner prompt does not contain `role:impl-x`
