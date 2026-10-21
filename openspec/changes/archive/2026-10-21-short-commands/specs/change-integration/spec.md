## MODIFIED Requirements

### Requirement: A finished change is merged once
When every ticket of a change, including its archive ticket, is merged into the integration branch and nothing below the epic is open, orch SHALL make the epic the merge unit:
- the epic gets `ready-to-merge` for the integration branch into the base branch;
- orch runs the full merge gate on the integration branch after the base check;
- orch follows the repo's `require_approval` setting: with `true`, `orch run` merges it after `orch approve <epic>`; with `false`, it merges automatically; with `"policy"`, the approval rules and the risk score of the whole change decide, as for a ticket merge.

#### Scenario: One approval per change
- **WHEN** all tickets of change `x` are merged into `feature/x` in a repo with `require_approval = true`
- **THEN** only the epic of `x` waits for `orch approve`, and after the approval the next pass of `orch run` merges the whole change into `develop` in one merge commit

#### Scenario: Change merge gate fails
- **WHEN** the merge gate of the change merge fails
- **THEN** the change is not merged, and the epic keeps `ready-to-merge` and gets `needs-human` with the gate's finding, which names the failing tests

#### Scenario: Change decided by the policy
- **WHEN** change `x` in a repo with `require_approval = "policy"` has no matching rule and a score below the threshold
- **THEN** it merges into the base branch without waiting, and the log names its score
