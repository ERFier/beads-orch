# merge-approval Specification

## Purpose
Defines how orch decides whether a merge into a repo's base branch needs a human: approval rules, a risk score with a threshold, the review summary for the human, and how the decision is shown.

## Requirements

### Requirement: Approval mode per repo
`[repos.<db>] require_approval` SHALL accept `true` (every merge into the base branch waits for `orch approve`), `false` (no merge waits) and `"policy"` (the rules and the risk score decide). Any other value SHALL stop the configuration from loading with a message naming the key.

#### Scenario: Existing config
- **WHEN** an `orch.toml` sets `require_approval = true` or `false` and has no `approval` table
- **THEN** merges behave exactly as before

#### Scenario: Invalid mode
- **WHEN** `require_approval = "sometimes"`
- **THEN** `orch run` exits 2 with an error naming `require_approval`, before any `bd` write

### Requirement: Policy settings
With `"policy"`, the optional table `[repos.<db>.approval]` SHALL configure `threshold` (non-negative integer, default 40), `labels` (default `["security-sensitive"]`), `paths` (glob patterns, default none) and `max_diff_lines` (positive integer, default 400). Invalid values SHALL stop the configuration from loading with a message naming the key.

#### Scenario: Defaults
- **WHEN** `require_approval = "policy"` and no `approval` table exists
- **THEN** the threshold is 40, the labels are `security-sensitive`, no path pattern is set and the diff limit is 400 lines

### Requirement: Rules always need a human
With `"policy"`, a merge into the base branch SHALL need a human when any of these holds: the ticket (or for a change merge, any ticket of the change) carries a configured label; the diff touches a path matching a configured pattern; the diff changes more than `max_diff_lines` lines; the diff touches the repo's ADR directory, security directory, schemas directory or `orch.toml`.

#### Scenario: Security-sensitive ticket
- **WHEN** a ticket labeled `security-sensitive` is approved by its review in a repo with `"policy"`
- **THEN** it gets `ready-to-merge` and waits for `orch approve`, whatever its score

#### Scenario: Small docs change
- **WHEN** a ticket changes 12 lines in `README.md`, has no configured label, and its score is below the threshold
- **THEN** it merges without waiting and the log names its score

### Requirement: Risk score
orch SHALL compute a risk score for every merge into the base branch from fixed, documented weights over: configured labels, configured paths, diff size, ADR/security/schema/config files, dependency manifests, review rounds, send-backs, flaky gates, and code changed without test changes. A merge SHALL need a human when its score is at or above `threshold`, in addition to the rules.

#### Scenario: Rework raises the score
- **WHEN** a ticket needed three review rounds and one send-back and its score reaches the threshold
- **THEN** it waits for `orch approve` even though no rule matches

### Requirement: The score uses only orch's own data
The score and the rules SHALL use only labels, git diff statistics and orch state, never agent output.

#### Scenario: Score is deterministic
- **WHEN** the score of the same ticket is computed twice without changes in between
- **THEN** both results are equal

### Requirement: The decision is shown
For every merge decided by the policy, orch SHALL log the score and whether it merges automatically or waits. `orch status` and the ready-to-merge notification SHALL show the score, the threshold, the matched rules and the three largest score contributors.

#### Scenario: Waiting ticket
- **WHEN** ticket `t` waits because of the rule on `docs/adr/` and a score of 55 with threshold 40
- **THEN** `orch status` shows `t`, `score 55/40`, the matched rule and the top contributors

### Requirement: A review summary for the human
When a merge needs a human, orch SHALL run the `summary` role once for that merge and store its text with the ticket: what changed and why, and the biggest risk points, at most 4000 characters (longer text is cut with a note). `orch pending` SHALL show it and the notification SHALL include its first lines. The summary SHALL NOT influence the decision.

#### Scenario: Summary for a waiting change
- **WHEN** change `x` waits for approval
- **THEN** `orch pending` shows the summary of `x` with its risk points

### Requirement: A failed summary does not unblock
When the summary run fails or no `summary` role is configured, the merge SHALL still wait for the human, and `orch pending` SHALL say that no summary is available.

#### Scenario: Summary run fails
- **WHEN** the summary agent run ends without a valid result
- **THEN** the change still waits for `orch approve` and `orch pending` says that no summary is available

### Requirement: orch approve records the approval
`orch approve <id>…` SHALL, for each `ready-to-merge` ticket or change epic, record who approved, when, and the tip of the branch to be merged, remove `needs-human` from a held merge, print that `orch run` merges it at its next pass, and exit. It SHALL NOT run a gate or a merge. An id without `ready-to-merge` or with an unreadable tip SHALL be skipped with a message.

#### Scenario: Approve records and exits
- **WHEN** the user runs `orch approve T` for a ticket with `ready-to-merge` in a repo with `require_approval = true`
- **THEN** the state holds the approval of T with user, time and tip, T is not merged yet, and no gate ran

#### Scenario: Not ready
- **WHEN** the user runs `orch approve U` for a ticket without `ready-to-merge`
- **THEN** the command prints that U is not ready to merge and records nothing

### Requirement: The loop merges approved tickets
At each pass, `orch run` SHALL merge every open `ready-to-merge` ticket or change epic with a valid approval, whatever the approval mode, policy decision or pipeline hold, accepting only the approved tip or orch's own base merge on it. It SHALL drop the approval after a merge, hold or send-back, keep it for a merge that waits, and drop it with a log line and a notification when the branch moved after the approval.

#### Scenario: Approved ticket merged by the loop
- **WHEN** T has an approval and `orch run` makes its next pass
- **THEN** orch runs the merge gate, merges T into the base branch, logs who approved it, and removes the approval

#### Scenario: Commit after the approval
- **WHEN** T's branch gets a new commit by an agent after `orch approve T`
- **THEN** T is not merged, the approval is removed, and T waits for a new `orch approve`

#### Scenario: Proposal held by the pipeline
- **WHEN** the proposal ticket of the `approve-proposal` step is approved with `orch approve`
- **THEN** the next pass of `orch run` merges it and the pipeline continues with `plan`

### Requirement: Files orch loads always need a human
With `"policy"`, a merge into the base branch SHALL need a human when its diff touches a configured `[plugins] files` entry or a file below `[workspace] prompts_dir`, whatever `paths` says. Both SHALL be resolved from the directory of `orch.toml` and count only in the repo that contains them. The matched rule SHALL be shown as `loaded-file:<path>` with the configured path, and SHALL add the contract-file points to the score.

#### Scenario: Plugin file changed
- **WHEN** `[plugins] files = ["plugins/notify_team.py"]`, the repo uses `"policy"` with no `paths`, and a ticket changes 3 lines in `plugins/notify_team.py`
- **THEN** it waits for `orch approve` and `orch status` shows the rule `loaded-file:plugins/notify_team.py`

#### Scenario: Prompt override changed
- **WHEN** `prompts_dir = "prompts"` and a ticket changes `prompts/worker.md`
- **THEN** it waits for `orch approve` with the rule `loaded-file:prompts`

#### Scenario: Plugin file outside the repo
- **WHEN** a plugin file lies outside repo `app` and a ticket of `app` changes a file of the same name inside `app`
- **THEN** no `loaded-file` rule matches for that ticket

### Requirement: The approved tip is shown
`orch approve` SHALL print the first 12 hex characters of the tip it binds in its `approved` and `already approved` lines. The approval line of `orch status` and `orch pending` SHALL name the stored tip the same way. `orch pending` SHALL show, for every `ready-to-merge` row, the tip that `orch approve` would bind now, or that it cannot be read. Both commands SHALL stay read-only apart from the approval itself.

#### Scenario: Approve prints the tip
- **WHEN** the user runs `orch approve T` and T's branch tip is `3f9c2a71b0d4e5…`
- **THEN** the command prints `T: approved at 3f9c2a71b0d4; orch run merges it at its next pass.`

#### Scenario: Pending shows the tip before approval
- **WHEN** T carries `ready-to-merge`, has no approval, and its branch tip is `3f9c2a71b0d4e5…`
- **THEN** `orch pending` lists T with the line `tip 3f9c2a71b0d4`

#### Scenario: Branch moved after the approval
- **WHEN** T was approved at `3f9c2a71b0d4…` and a commit `8e1d07c4aa92…` then lands on T's branch
- **THEN** `orch pending` shows the approval with `tip 3f9c2a71b0d4` and the current `tip 8e1d07c4aa92`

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
