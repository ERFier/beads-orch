## ADDED Requirements

### Requirement: Change grouping makes at most one bd call per repo
`orch metrics` SHALL group journal lines by change with at most one `bd` call per repo per invocation, also with `--since` or `--tests`: one `bd list --all --limit 0 --json`, made only when an undotted, checked id of that repo needs its parent. A ticket SHALL map to its checked `parent` from the list, else to itself; a failed list maps the repo's tickets to themselves, without retry. orch SHALL NOT run `bd show` for grouping, pass a journal id to `bd`, or keep the map beyond the invocation.

#### Scenario: Many undotted tickets, one call
- **WHEN** the journal has lines for the undotted tickets `p-1`, `p-2` and `p-3` of repo `r`, and `bd list --all` in `r` gives `p-1` and `p-2` the parent `p-9`
- **THEN** `orch metrics` makes exactly one `bd` call in `r`, a `list --all --limit 0` call, and no `show` call
- **AND** the change table has one row `p-9` with the runs of `p-1` and `p-2`, and one row `p-3`

#### Scenario: Window and test tables
- **WHEN** the user runs `orch metrics --since <date>` or `orch metrics --tests` on the same journal
- **THEN** each invocation makes at most one `bd` call per repo, and the change names match those of `orch metrics`

#### Scenario: Only dotted ids
- **WHEN** every journal line of repo `r` names a dotted id such as `x.1`
- **THEN** `orch metrics` makes no `bd` call in `r` and groups the lines under `x`

#### Scenario: List fails
- **WHEN** `bd list --all` fails in repo `r` and the journal names the undotted tickets `p-1` and `p-2`
- **THEN** `orch metrics` makes one `bd` call in `r`, exits 0, and shows the rows `p-1` and `p-2`

#### Scenario: Unusable ids and parents
- **WHEN** a journal line names an id starting with `-` or a repo that is not configured, or the list gives a ticket the parent `--help`
- **THEN** no journal id appears in a `bd` argument, the ticket maps to itself, and `--help` appears nowhere in the output
