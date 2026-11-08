## MODIFIED Requirements

### Requirement: The release-after-merge flag
`orch release after <id>` SHALL set the issue metadata `release_after_merge` to `true` on an open ticket, and `--off` SHALL remove it. For an open `openspec-candidate` it SHALL print that a release starts after the change that takes it merges. It SHALL be refused inside an agent run, for a closed ticket, for a repo without a release pipeline, and when bd has no issue metadata, with a message naming the reason (REQ-514).

#### Scenario: Flag set
- **WHEN** the user runs `orch release after app-7` and `app-7` is open
- **THEN** `app-7` has metadata `release_after_merge` = `true`

#### Scenario: Closed ticket
- **WHEN** the user runs `orch release after app-8` and `app-8` is closed
- **THEN** the command exits non-zero with a message that `app-8` is closed and to use `orch release start`

#### Scenario: Flag removed
- **WHEN** the user runs `orch release after app-7 --off`
- **THEN** `app-7` has no metadata `release_after_merge`

#### Scenario: Flag on a candidate
- **WHEN** the user runs `orch release after app-3` and `app-3` is an open `openspec-candidate`
- **THEN** `app-3` has the flag, and the output is `app-3: a release starts after the change that takes it merges`
