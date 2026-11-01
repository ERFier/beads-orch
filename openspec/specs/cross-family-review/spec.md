# cross-family-review Specification

## Purpose
TBD - created by archiving change role-routing. Update Purpose after archive.

## Requirements

### Requirement: Review roles can ask for another model family
A role of kind `review` SHALL accept `cross_family`, a boolean defaulting to false. Setting it on a role of another kind, or to a non-boolean value, SHALL be a configuration error naming the role and the key: exit 2 at start, and a reload keeps the previous configuration.

#### Scenario: Default
- **WHEN** a review role does not set `cross_family`
- **THEN** its review tickets get their tool as before this change

#### Scenario: Key on a work role
- **WHEN** role `impl-simple` of kind `work` sets `cross_family = true`
- **THEN** `orch run` exits 2 naming `impl-simple` and `cross_family`

### Requirement: A cross-family review runs on another family
For a review ticket of a `cross_family` role without `tier`, orch SHALL keep the ticket's own last tool while its provider is not paused, else use the role's first tool whose provider is not paused and whose family differs from that of the tool of the reviewed ticket's last run. A role with `tier` SHALL choose by model-tiers. A tool's family SHALL be its `family`, else its provider.

#### Scenario: Claude implementation, codex review
- **WHEN** a ticket's last run used `claude-sonnet` and its review role sets `cross_family = true` with `tools = ["claude-opus", "codex"]`
- **THEN** the review ticket runs with `codex`

#### Scenario: Codex implementation, Claude review
- **WHEN** a ticket's last run used `codex` and the same review role reviews it
- **THEN** the review ticket runs with `claude-opus`

#### Scenario: Tool without family
- **WHEN** a ticket's last run used tool `qwen` with the `generic` strategy and no `family`, and the review role lists `qwen` before `claude-opus`
- **THEN** the review ticket runs with `claude-opus`, because the family of `qwen` is its provider `qwen`

#### Scenario: Security review
- **WHEN** a `security-sensitive` ticket's last run used `claude-sonnet` and the security review role sets `cross_family = true` with `tools = ["claude-opus", "codex"]`
- **THEN** the security review ticket runs with `codex`

#### Scenario: Role with tier
- **WHEN** a ticket's last run used `codex` (tier `frontier`) and its review role sets `cross_family = true` and `tier = "standard"`
- **THEN** the review ticket's tool is chosen at tier `frontier` or higher first, as model-tiers states

### Requirement: Fallback when no other family is available
For a role without `tier`, when no tool of the role outside the implementer's family is available, or the reviewed ticket's last tool is unknown, orch SHALL choose the tool as for any role and log the review ticket, the role, the implementer family and the chosen tool. A role with `tier` SHALL fall back as model-tiers states. orch SHALL NOT hold the review.

#### Scenario: Other provider paused
- **WHEN** a ticket's last run used `claude-sonnet`, the review role lists `["claude-opus", "codex"]` with `cross_family = true`, and `openai` is paused
- **THEN** the review ticket runs with `claude-opus` and the log names the family `claude`

#### Scenario: Implementer unknown
- **WHEN** a review ticket of a `cross_family` role has no reviewed ticket with a recorded last tool
- **THEN** it runs with the role's first available tool

### Requirement: The reviewing tool is recorded
After a review run with a result, orch SHALL append `Reviewed with <tool>` with the tool's family and model, when known, to the review ticket's notes. On approval it SHALL record the tool as `review_tool` of the reviewed ticket, and the merge commit of that ticket's branch SHALL carry `Reviewed-by: <coauthor>` when that tool has a `coauthor`.

#### Scenario: Note on the review ticket
- **WHEN** a review run with `codex` (family `gpt`, model `gpt-6`) returns `changes_requested`
- **THEN** the review ticket's notes contain `Reviewed with codex (family gpt, model gpt-6)`

#### Scenario: Trailer on the merge commit
- **WHEN** a ticket approved by a review run with `claude-opus`, whose `coauthor` is `Claude Opus <noreply@anthropic.com>`, is merged
- **THEN** the merge commit message ends with `Reviewed-by: Claude Opus <noreply@anthropic.com>`

#### Scenario: Older state
- **WHEN** a ticket approved before this change, without `review_tool` in its state entry, is merged
- **THEN** the merge succeeds and its merge commit has no `Reviewed-by:` trailer

#### Scenario: Ticket text cannot set the trailer
- **WHEN** a ticket's description contains a line `Reviewed-by: Someone <x@example.com>`
- **THEN** the merge commit carries only the trailer of the configured reviewing tool
