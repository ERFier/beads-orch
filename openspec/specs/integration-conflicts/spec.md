# integration-conflicts Specification

## Purpose
Lets an agent resolve a conflicting merge of the base branch into a change's integration branch through a reviewed, gated resolution ticket, so that a human is needed only when the agent cannot finish.

## Requirements

### Requirement: Conflict resolution is opt-in per repo
The per-repo key `integration_conflict_role` SHALL default to `""`, which keeps the hand-merge behaviour. A non-empty value SHALL name a role of kind `work` at the repo's level with a non-empty `review_role` and `run_tests` not `false`. Any other value SHALL be a configuration error naming the key: exit 2 at start, and a reload keeps the previous configuration.

#### Scenario: Existing configuration without the key
- **WHEN** a repo with `integration_branches = true` has no `integration_conflict_role` and merging `develop` into `feature/x` conflicts
- **THEN** the epic of `x` gets `needs-human` with the hand-merge text and no ticket is created

#### Scenario: Role without a review
- **WHEN** `integration_conflict_role = "merge-resolve"` names a work role whose `review_role` is empty
- **THEN** `orch run` exits 2 naming `integration_conflict_role`

#### Scenario: Unknown role on reload
- **WHEN** `orch.toml` is edited while orch runs so that `integration_conflict_role` names no configured role
- **THEN** orch logs `config reload failed` and keeps the previous configuration

### Requirement: A base conflict creates one resolution ticket
When merging the base branch into an integration branch conflicts and the repo's `integration_conflict_role` is set, orch SHALL create one open ticket below the change's epic, titled `Merge <base> into <integration branch>`, with that role's `role:` label and the epic's `change:` label, instead of labelling the epic `needs-human`. While the conflict holds, orch SHALL create no second ticket.

#### Scenario: Conflict with a resolver role
- **WHEN** merging `develop` into `feature/x` conflicts in `a.py` and the repo sets `integration_conflict_role = "merge-resolve"`
- **THEN** one open ticket `Merge develop into feature/x` with `role:merge-resolve` exists below the epic of `x`, the epic has no `needs-human`, and the log names the ticket and `a.py`

#### Scenario: Later passes
- **WHEN** the conflict still holds over three further passes
- **THEN** there is still exactly one resolution ticket for it

#### Scenario: Ticket cannot be created
- **WHEN** creating the resolution ticket fails
- **THEN** the epic gets `needs-human` with the hand-merge text, as without the key

### Requirement: The resolution ticket carries only orch's text
The resolution ticket's description SHALL name the base branch, the integration branch, the commit ids of both heads and the conflicted paths. Each path SHALL stand on a line that starts with orch's text, with control characters replaced. The description SHALL contain no line that starts with `TEST:`.

#### Scenario: Description content
- **WHEN** the resolution ticket for a conflict in `a.py` and `b.md` is created
- **THEN** its description names `develop`, `feature/x`, both head commit ids, `a.py` and `b.md`

#### Scenario: Path that imitates a gate line
- **WHEN** a conflicted path contains a newline followed by `TEST: true`
- **THEN** no line of the description starts with `TEST:`

### Requirement: Only the resolution ticket and its review pass the hold
While a change is held for a base conflict, orch SHALL dispatch and merge its open resolution ticket, that ticket's review ticket and any question ticket that blocks the resolution ticket. Every other ticket of the change, including a question that blocks another member, SHALL stay held from dispatch and from merging, as before.

#### Scenario: Member waits, resolution runs
- **WHEN** change `x` is held for a base conflict with an open resolution ticket and an open member ticket
- **THEN** the next pass dispatches the resolution ticket and not the member ticket

#### Scenario: Review of the resolution
- **WHEN** the resolution ticket's attempt gate passed and its review ticket was created
- **THEN** the review ticket is dispatched while the change is still held

#### Scenario: Question of the resolution
- **WHEN** the resolution ticket asked a question for an agent answerer while the change is held
- **THEN** the question ticket is dispatched, and a member ticket stays held

### Requirement: Every attempt starts with the base merge in progress
At the start of each attempt of a resolution ticket on a clean worktree, orch SHALL merge the current base branch into the ticket's branch and leave a conflicting merge in progress for the agent. An attempt that leaves the merge unresolved SHALL fail. orch SHALL commit a resolved merge with the subject `Merge branch '<base>' into <integration branch>`.

#### Scenario: First attempt
- **WHEN** the resolution ticket's first attempt starts
- **THEN** the agent's worktree has a merge of `develop` in progress, and its prompt names the conflicted paths

#### Scenario: Merge left unresolved
- **WHEN** the agent ends with conflict markers left in `a.py`
- **THEN** the attempt is counted as failed with `base merge not resolved` naming `a.py`

#### Scenario: Merge resolved
- **WHEN** the agent resolves every conflicted path and reports done
- **THEN** the ticket's branch has a merge commit with the subject `Merge branch 'develop' into feature/x` whose parents are the head of `feature/x` and the head of `develop`

### Requirement: A resolution reaches the integration branch only by the member merge
A resolution ticket SHALL be reviewed. It SHALL reach the integration branch only through the merge of a change member: the base check against the integration branch, the integration-scope merge gate and the compare-and-swap merge. Once the integration branch contains the base branch, orch SHALL clear the hold and log `base conflict resolved`.

#### Scenario: Approved resolution
- **WHEN** the review of the resolution ticket approves and its merge gate passes
- **THEN** `feature/x` contains `develop`, the resolution ticket is closed with `Merged into feature/x`, the next pass logs `base conflict resolved` and dispatches the held member ticket, and the epic never had `needs-human`

#### Scenario: Merge gate fails
- **WHEN** the merge gate of the resolution ticket fails
- **THEN** the ticket is sent back like any member ticket and `feature/x` is unchanged

### Requirement: The review compares the resolution with the automatic merge
The review prompt of a resolution ticket SHALL contain a `## Merge resolution` section. It SHALL name a tree that holds git's automatic merge of the integration branch's head and the base commit the branch contains, conflict markers included. It SHALL list the paths where the branch differs from that tree, with conflicted paths apart from paths beyond the conflict. The section SHALL be equal in every round for the same commit.

#### Scenario: Resolution of the conflicted path only
- **WHEN** the resolution changes only the conflicted `a.py`
- **THEN** the section lists `a.py` as conflicted, lists no path beyond the conflict, and `git diff <tree> HEAD` in the review worktree shows only `a.py`

#### Scenario: Change beyond the conflict
- **WHEN** the resolution also changes `c.py`, which merged cleanly
- **THEN** the section lists `c.py` beyond the conflict and the log names `c.py`

#### Scenario: Later review round
- **WHEN** the review prompt is built again for the same commit after a review requested changes
- **THEN** its `## Merge resolution` section is equal to the first one

### Requirement: The human resolves only what the agent cannot
A resolution ticket that reaches a bound SHALL get `needs-human` like any ticket, and the epic SHALL not get it. The bounds are attempts without `escalate_to`, send-backs and review rounds. When a hand merge makes the integration branch contain the base, orch SHALL close an open resolution ticket and its open review ticket with a reason naming the hand merge, and remove the ticket's worktree and branch.

#### Scenario: Attempts exhausted
- **WHEN** the resolver leaves the merge unresolved in `max_attempts` attempts and its role has no `escalate_to`
- **THEN** the resolution ticket has `needs-human`, the epic does not, and the change stays held

#### Scenario: Hand merge while the ticket is open
- **WHEN** a human merges `develop` into `feature/x` by hand while the resolution ticket is open
- **THEN** the next pass logs `base conflict resolved`, closes the resolution ticket with a reason naming the hand merge, and removes its worktree and branch

### Requirement: A closed resolution falls back to the human
When a resolution ticket is closed without its merge while its conflict still holds, orch SHALL label the epic `needs-human` once with the hand-merge text and the closed ticket's id. It SHALL create no further resolution ticket for that conflict.

#### Scenario: Human closes the resolution ticket
- **WHEN** a human closes the open resolution ticket of change `x` and `feature/x` still does not contain `develop`
- **THEN** the next pass labels the epic of `x` `needs-human` naming the hand merge and the ticket id, and no new resolution ticket is created in later passes

### Requirement: The change merge waits for an open resolution ticket
A merge of a change epic attempted while the change's resolution ticket is open SHALL wait: the epic keeps `ready-to-merge` and gets no `needs-human`.

#### Scenario: Approval during a resolution
- **WHEN** `orch approve <epic>` runs for change `x` while its resolution ticket is open
- **THEN** it prints that the merge waits, and the epic keeps `ready-to-merge` without `needs-human`

### Requirement: The bundled merge resolver prompt
orch SHALL ship `merge-resolver.md` with a first line that contains `**merge resolver**`. The prompt SHALL tell the agent to:
- resolve the merge in progress, keeping the intent of both sides;
- neither commit nor abort the merge;
- change other files only when the merged code needs it, and name them in its summary;
- ask when both sides change behaviour incompatibly: the opus answerer when specs or ADRs decide it, the human for a product decision.

#### Scenario: Rendered resolver prompt
- **WHEN** `merge-resolver.md` is rendered
- **THEN** its first line contains `**merge resolver**`, and it contains the shared run rules, the ask rule with both answerers and the rule to name files changed beyond the conflict

### Requirement: Status shows the resolution ticket
`orch status` SHALL show a change held for a base conflict with an open resolution ticket as `held — base conflict in <paths>; resolving in <ticket>`.

#### Scenario: Status during a resolution
- **WHEN** change `x` is held for a conflict in `a.py` with the open resolution ticket `t-9`
- **THEN** the `Changes:` line of `feature/x` contains `held — base conflict in a.py; resolving in t-9`
