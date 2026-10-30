## ADDED Requirements

### Requirement: A change to a gate definition needs a human
In repos with `require_approval = "policy"`, the policy SHALL add the rule `gate-definition:<glob>` for each gate definition glob that a changed path matches. The globs SHALL be the `definition` defaults of the backends the repo uses in any stage plus their `definition` options, `shell` included. The rule string SHALL come from configuration only, and a match SHALL count for the factor `contract-files`. (REQ-397)

#### Scenario: Definition changed
- **WHEN** a repo with `require_approval = "policy"` uses `fake-local` with `definition = ["ci/gate.toml"]` and a ticket changes `ci/gate.toml`
- **THEN** the decision needs a human and its rules list `gate-definition:ci/gate.toml`

#### Scenario: Shell definition
- **WHEN** `[repos.app.gate_backend_options.shell] definition = ["Makefile"]` and a ticket changes `Makefile`
- **THEN** the rules list `gate-definition:Makefile`

#### Scenario: Unused backend
- **WHEN** `gate_backend_options.fake-local.definition = ["ci/gate.toml"]` but no stage uses `fake-local`
- **THEN** a change to `ci/gate.toml` adds no `gate-definition` rule

### Requirement: Doctor warns about gate definitions without approval
The doctor check `gate-backends` SHALL warn when a repo with `require_approval = false` has gate definition globs, naming the repo and the globs, with a hint to use `require_approval = "policy"` or `true`. (REQ-398)

#### Scenario: Auto-merge with a definition
- **WHEN** a repo sets `require_approval = false` and `gate_backend_options.shell.definition = ["Makefile"]`
- **THEN** the `gate-backends` line is `warn` and names `Makefile`

#### Scenario: Policy repo
- **WHEN** the same repo sets `require_approval = "policy"`
- **THEN** no `gate-backends` line warns about definitions
