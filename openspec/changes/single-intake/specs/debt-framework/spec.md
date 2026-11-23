## MODIFIED Requirements

### Requirement: A finding one fix reaches becomes a ticket
REQ-716: A finding of a `ticket` detector SHALL be filed with the detector label, `role:<role>` from the detector's role key, and the detector's type and priority, with no `openspec-candidate` label; in a single-intake repo it SHALL carry no `role:` label and enter the ranking as a bug. `flaky-debt` SHALL be the only `ticket` detector, with its texts and priority unchanged.

#### Scenario: Flaky test
- **WHEN** a flaky test of a repo without single intake reaches `flaky_debt_threshold`
- **THEN** orch files `Fix flaky test <test>` with labels `flaky-debt` and `role:<flaky_debt_role>`, priority 1 and type `bug`, as before this change

#### Scenario: Flaky test in a single-intake repo
- **WHEN** a flaky test of a single-intake repo reaches `flaky_debt_threshold`
- **THEN** orch files `Fix flaky test <test>` with the label `flaky-debt` only, priority 1 and type `bug`, and the dispatcher does not start it directly
