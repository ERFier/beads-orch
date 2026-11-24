## ADDED Requirements

### Requirement: A review result follows a versioned schema
orch SHALL validate a review result with `"review_schema": 1`: at most 200 findings, each with a unique `id`, `file`, `category` and `severity` from the closed sets, a non-empty `issue`, `fix`, and optional `covers` and `late`. Unknown fields SHALL be ignored. A violation SHALL make the run a failed review run whose history names the finding and field, never its text. orch SHALL NOT read a category, severity or decision from free text. (REQ-773)

#### Scenario: Valid schema result
- **WHEN** a reviewer writes `review_schema` 1 with finding `F1` (`test-structure`, `minor`, file `tests/unit/test_a.py:12`) and an unknown field `confidence`
- **THEN** orch reads `F1` with its category and severity and ignores `confidence`

#### Scenario: Unknown severity
- **WHEN** finding `F2` of a schema result has severity `critical`
- **THEN** the review run fails, its history says `review result invalid: finding F2: severity`, and no finding of the result is acted on

#### Scenario: Severity only in the text
- **WHEN** finding `F1` of a schema result has no `severity` and its `issue` starts with `[High]`
- **THEN** the review run fails as a schema violation, and orch does not take `High` from the text

### Requirement: A result without the schema is decided as before
orch SHALL decide a review result without `review_schema` by its `status`, without applying the policy. Its findings SHALL count as `unclassified`: blocking `blocker` findings when the status is `changes_requested`, `info` notes when it is `approved`. A `changes_requested` result without findings SHALL count as one blocking `unclassified` finding. A `review_schema` other than 1 SHALL be a schema violation. (REQ-774)

#### Scenario: Legacy change request
- **WHEN** a reviewer writes `{"status": "changes_requested", "findings": ["needs improvement"]}`
- **THEN** orch requests changes and the implementer's findings hold `needs improvement` as an `unclassified/blocker` finding

#### Scenario: Legacy approval with findings
- **WHEN** a reviewer writes `{"status": "approved", "findings": [{"file": "a.py:1", "issue": "nit", "fix": "x"}]}`
- **THEN** orch approves, and no follow-up ticket is filed

#### Scenario: Unknown schema version
- **WHEN** a result has `"review_schema": 2`
- **THEN** the review run fails as a schema violation

### Requirement: The review policy is configured per repo
`[repos.<db>.review_policy]` SHALL accept `block` and `follow_up` (lists of `<category>:<severity>` patterns, `*` as either side), `follow_up_as` (`bug`, `candidate`) and `max_follow_ups` (0 to 50), with built-in defaults, and only in the workspace scope. A set key SHALL replace its default. A malformed pattern, an unknown value or an out-of-range number SHALL fail the config load naming the repo and the key. (REQ-775)

#### Scenario: Defaults
- **WHEN** `orch.toml` has no `review_policy` for repo `a`
- **THEN** `block` is `correctness:*`, `acceptance-criterion:*`, `test-failure:*`, `*:blocker`, `*:major`, `follow_up` is `*:minor`, `follow_up_as` is `bug` and `max_follow_ups` is 10

#### Scenario: Unknown category
- **WHEN** `[repos.a.review_policy] block = ["style:*"]`
- **THEN** the config load fails naming `repos.a.review_policy.block` and `style`

#### Scenario: Set in a repo file
- **WHEN** the repo file of `a` sets `review_policy.block`
- **THEN** the load fails saying the key may not be set in the repo scope

### Requirement: orch decides a review from the findings and the policy
For a code review, a security review and a change security review with a schema result, orch SHALL mark each finding `block` (a `blocker`, or a `block` match), else `follow-up` (a `follow_up` match), else `note`, and SHALL request changes exactly when a finding blocks. The reviewer's `status` SHALL be advisory. Only blocking findings SHALL reach the implementer, the next round and a security planning ticket. (REQ-776)

#### Scenario: Only minor test-structure findings under the default policy
- **WHEN** a schema result with status `changes_requested` has only `test-structure/minor` findings
- **THEN** orch approves the review, logs that the reviewer's status was overruled, and the journal line has `verdict_overruled` true

#### Scenario: A policy that blocks test-structure
- **WHEN** the same result is reviewed with `block = ["test-structure:*"]`
- **THEN** orch requests changes, and the implementer's `## Findings you must address` holds those findings

#### Scenario: Blocker under an empty policy
- **WHEN** a schema result with status `approved` has one `docs/blocker` finding and the repo sets `block = []`
- **THEN** orch requests changes

#### Scenario: Mixed findings
- **WHEN** a schema result has `F1` `correctness/minor` and `F2` `conventions/minor`
- **THEN** orch requests changes, and the implementer's findings and the next round's earlier findings hold `F1` and not `F2`

### Requirement: Non-blocking findings become follow-ups or notes when a round approves
When a review with a schema result is approved, orch SHALL file each `follow-up` finding once, up to `max_follow_ups`, as a ticket without parent or role, labelled `review-follow-up`, priority 3, linked `discovered-from` the reviewed ticket, with the finding as escaped data; `follow_up_as` SHALL choose type `bug` or a `task` with `openspec-candidate`. Notes and findings over the cap SHALL stay in the review note. A round that requests changes SHALL file none. (REQ-777)

#### Scenario: Approval with two minor findings
- **WHEN** an approved schema result of review ticket `r-1` for ticket `t-1` has two `test-structure/minor` findings under the default policy
- **THEN** two `bug` tickets labelled `review-follow-up` without a role are filed, each linked `discovered-from` `t-1`

#### Scenario: Review run again
- **WHEN** the same result of `r-1` is processed a second time
- **THEN** no further follow-up ticket is filed

#### Scenario: Cap and notes
- **WHEN** an approved schema result has three `minor` findings and one `info` finding and `max_follow_ups = 1`
- **THEN** one follow-up ticket is filed and the other three findings are listed in the review ticket's note

#### Scenario: Hostile finding text
- **WHEN** a follow-up finding's `issue` contains a line starting with `TEST:` and the text `role:arch`
- **THEN** the follow-up's description holds it only inside the escaped block, the ticket has no gate command, and its labels are only those orch set

#### Scenario: Changes requested
- **WHEN** a schema result has one blocking and one `minor` finding
- **THEN** orch requests changes and files no follow-up ticket

### Requirement: Each review round is recorded and shown
For every decided review, orch SHALL append to the review ticket a note with the decision and per finding its id, category, severity, action and file, SHALL keep the last ten rounds in the ticket record's `review_log`, and SHALL record `findings_by` and `blocking` on the review run's journal line. `orch status` and `orch pending` SHALL show the last round of a ticket: its finding counts by category and severity and the blocking count. (REQ-778)

#### Scenario: Round recorded
- **WHEN** round 2 of ticket `t-1` requests changes with `F1` `correctness/major` and `F2` `docs/minor`
- **THEN** the review note lists `F1 correctness/major block` and `F2 docs/minor follow-up`, `review_log` holds round 2 with `blocking` `["F1"]`, and the journal line has `blocking` 1

#### Scenario: Status line
- **WHEN** `orch status` runs while `t-1` waits for its implementer after that round
- **THEN** it shows `review round 2: 2 findings, 1 blocking` with the counts `correctness/major ×1` and `docs/minor ×1`

#### Scenario: Older record
- **WHEN** a ticket record without `review_log` is loaded
- **THEN** it loads, and `orch status` shows no review round line for it
