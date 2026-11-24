## ADDED Requirements

### Requirement: orch metrics separates blocking and non-blocking review findings
The table "review findings" of `orch metrics` SHALL show per tool, beside runs, findings and late findings, the blocking and the non-blocking findings, summed from the review lines' `blocking` field in the `--since` window. A line without `blocking` SHALL count all its findings as blocking. `--csv <dir>` SHALL write both columns. (REQ-779)

#### Scenario: Mixed review lines
- **WHEN** the journal holds two review lines of `codex` with 3 findings and `blocking` 1, and 2 findings and `blocking` 0
- **THEN** the row of `codex` shows 2 runs, 5 findings, 1 blocking and 4 non-blocking

#### Scenario: Older review line
- **WHEN** the journal holds a review line of `claude-opus` with 4 findings and no `blocking`
- **THEN** the row of `claude-opus` shows 4 blocking and 0 non-blocking
