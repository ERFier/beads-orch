# Spec Delta

## MODIFIED Requirements

### Requirement: One registry of debt detectors files every debt ticket
REQ-712: orch SHALL keep one registry of debt detectors, each with a name that is its label, a trigger (`pass` or `change-merge`), an output (`candidate` or `ticket`) and a cap. The registered detectors SHALL be `gate-debt`, `test-debt`, `flaky-debt`, `size-debt`, `boundary-debt` and `path-debt`. A detector SHALL return findings and file nothing; only `app/debt.py` SHALL create debt tickets, which an AST test in the gate SHALL check.

#### Scenario: Registered detectors
- **WHEN** orch starts
- **THEN** the registry lists `gate-debt`, `flaky-debt`, `size-debt`, `boundary-debt` and `path-debt` with trigger `pass` and `test-debt` with trigger `change-merge`

#### Scenario: Second filing path
- **WHEN** a module other than `app/debt.py` passes the label `flaky-debt`, `size-debt`, `boundary-debt` or `path-debt` to `ensure_ticket`
- **THEN** the AST test fails naming that module
