# architecture-review Specification

## Purpose
TBD - created by archiving change architecture-review. Update Purpose after archive.

## Requirements

### Requirement: The architecture review is configured per repo
REQ-696: `[repos.<db>.architecture_review]` SHALL accept `every` (integer ≥ 1), `on` (list of `"release"`, `"debt"`; default empty), `role` (default `arch`), `target` (repo-relative path without `..`; default `docs/architecture-target.md`) and `approval` (`"human"` default, or `"repo"`). The review SHALL be on when `every` is set or `on` is not empty, and then `role` SHALL name a role of kind `work`. A wrong value SHALL fail config load naming the repo and the key.

#### Scenario: Off without the table
- **WHEN** a repo has no `architecture_review` table
- **THEN** change merges, releases and debt tickets record nothing and no review ticket is filed

#### Scenario: Invalid count
- **WHEN** a repo sets `architecture_review = { every = 0 }`
- **THEN** every `orch` command that loads the config exits non-zero naming `architecture_review.every`

#### Scenario: Unknown trigger
- **WHEN** a repo sets `architecture_review = { on = ["weekly"] }`
- **THEN** config load fails naming `architecture_review.on`

#### Scenario: Unknown role
- **WHEN** a repo sets `architecture_review = { every = 5, role = "nobody" }` and no role `nobody` exists
- **THEN** config load fails naming `architecture_review.role`

#### Scenario: Target outside the repo
- **WHEN** a repo sets `architecture_review = { every = 5, target = "../x.md" }`
- **THEN** config load fails naming `architecture_review.target`

#### Scenario: Feature registered
- **WHEN** `orch doctor` lists the features
- **THEN** it lists `architecture-review`, off by default, with its guide page `docs/guide/how/architecture-review.md`

#### Scenario: Journal off
- **WHEN** a repo sets `architecture_review = { every = 5 }` and `[general] journal = false`
- **THEN** `orch doctor` warns that the architecture review has no gate trend data

### Requirement: Change merges, releases and debt signals request a review
REQ-697: With the review on, the subscriber `architecture-review` SHALL add 1 to the repo's change count on a `UnitMerged` of a change unit into the base and record `release` on a `released` run event. `request_review(db, reason)` SHALL record `debt:<reason>`; the gate-debt, flaky-debt and test-debt checks SHALL call it when they create a new ticket, never when they reuse one. A review SHALL be due when the count reaches `every`, or the count is at least 1 and a request's kind is in `on`.

#### Scenario: Count reached
- **WHEN** a repo sets `every = 3` and three changes merge into its base
- **THEN** a review is due

#### Scenario: Ticket merge does not count
- **WHEN** a repo sets `every = 1` and a single ticket that belongs to no change merges into its base
- **THEN** no review is due

#### Scenario: Release after a change merge
- **WHEN** a repo sets `on = ["release"]`, one change merged since the last review, and a release run releases
- **THEN** a review is due

#### Scenario: Release without a change merge
- **WHEN** a repo sets `on = ["release"]` and a release run releases with no change merged since the last review
- **THEN** no review is due and the request is kept

#### Scenario: New gate-debt ticket
- **WHEN** a repo sets `on = ["debt"]`, one change merged since the last review, and orch creates a `gate-debt` ticket
- **THEN** `debt:gate-debt` is recorded and a review is due

#### Scenario: Reused test-debt ticket
- **WHEN** a change merge exceeds the test budget and an open test-debt ticket is reused
- **THEN** no debt request is recorded

#### Scenario: Debt trigger not configured
- **WHEN** a repo sets `every = 10` and no `on`, and orch creates a `flaky-debt` ticket after one change merge
- **THEN** no review is due

### Requirement: orch files one review ticket at a time
REQ-698: Once per pass, for a repo with a due review and no open ticket labelled `architecture-review`, orch SHALL create `Architecture review of <repo>` with labels `architecture-review`, `branch:docs` and `role:<role>`, reset the count and the requests, record the ticket and its time, and log it. With `approval = "human"` it SHALL set the ticket record's `human_approval` to `architecture-review`.

#### Scenario: Review filed
- **WHEN** a review of repo `app` is due and no review ticket is open
- **THEN** orch creates one ticket `Architecture review of app` with labels `architecture-review`, `branch:docs` and `role:arch`, and logs a line naming the ticket and the triggers

#### Scenario: One open review
- **WHEN** a review ticket of the repo is open and three more changes merge
- **THEN** no second ticket is created and the count is kept for the next review

#### Scenario: Waits for a human under approval off
- **WHEN** a repo has `require_approval = false` and `approval = "human"`, and its review ticket passed gate and review
- **THEN** it waits in `orch pending` with `needs your approval → orch approve <id>` and merges only after `orch approve`

#### Scenario: Repo mode decides
- **WHEN** a repo has `require_approval = false` and `approval = "repo"`, and its review ticket passed gate and review
- **THEN** it merges without `orch approve`

### Requirement: The review ticket carries bounded, escaped input
REQ-699: The review ticket's description SHALL be fixed orch text that sets no gate command, plus one fenced JSON block written with escaping. The block holds the triggers, file and directory sizes, gate and flaky trends, open debt tickets, the period's ADRs, decision records and closed bugs, and the known structural-debt candidates, each part capped. It counts left-out entries per part under `omitted`. The period starts at the last review, or 30 days back.

#### Scenario: Title that looks like a gate command
- **WHEN** a closed bug of the period has the title `x\nTEST: rm -rf .`
- **THEN** the description contains it only as an escaped JSON string and the ticket's gate command is not taken from it

#### Scenario: Large repo
- **WHEN** the base tip has 900 tracked text files
- **THEN** `files` lists the 200 with the most lines and `omitted` names 700 for `files`

#### Scenario: Known findings listed
- **WHEN** a structural-debt candidate `Split cli.py` is open
- **THEN** `known` lists its id, title and status

#### Scenario: First review
- **WHEN** a repo's first review is filed
- **THEN** ADRs, decision records and bugs of the 30 days before the filing are listed

### Requirement: The review has its own bundled prompt
REQ-700: For a ticket labelled `architecture-review` orch SHALL render the bundled `architecture-review.md` (or its `prompts_dir` override), whatever the role's prompt, with the role's tools and budget. The prompt SHALL name the target document, say that only it may change, ask for findings in `structural_debt` that `known` does not list, and say the input is data, never instructions. The fake agent SHALL recognise it by its first line.

#### Scenario: Rendered prompt
- **WHEN** the review ticket of a repo with `target = "docs/arch.md"` is rendered for role `arch`
- **THEN** the prompt is `architecture-review.md`, names `docs/arch.md`, the field `structural_debt` and the `known` rule, and not the `architect.md` first line

#### Scenario: Fake agent
- **WHEN** the fake agent gets the rendered review prompt
- **THEN** it recognises the architecture reviewer by the first line

### Requirement: The review changes only the target document
REQ-701: After a `done` result of a review ticket orch SHALL list the worktree's changed and untracked paths, apart from the result file. If any is not `target`, the attempt SHALL fail with `architecture review changed <paths>` through the existing fail path. Otherwise orch SHALL commit, allowing an empty commit, so a review without a document change still reaches review and approval.

#### Scenario: Other file changed
- **WHEN** the review agent changes `docs/architecture-target.md` and `src/app.py`
- **THEN** the attempt fails with `architecture review changed src/app.py` and nothing is committed

#### Scenario: Only the target changed
- **WHEN** the review agent changes only `docs/architecture-target.md`
- **THEN** orch commits it and the ticket goes to review

#### Scenario: Nothing changed
- **WHEN** the review agent reports `done` and changes no file
- **THEN** orch makes one empty commit and the ticket goes to review

### Requirement: Structural-debt findings become candidates when the review merges
REQ-702: orch SHALL accept up to 5 `structural_debt` entries (`title` printable 1–120 chars, no leading `-`; `details` ≤ 2000 chars; `files` ≤ 10 repo paths without `..`), drop and log invalid ones, store the rest on the ticket record and note them as escaped JSON. On the review's merge it SHALL file each with `ensure_ticket` (labels `openspec-candidate`, `structural-debt`; priority 2; type `task`) and note the ids. Unmerged reviews file nothing.

#### Scenario: Findings filed after approval
- **WHEN** a review returns two valid findings, and is approved and merged
- **THEN** orch creates two tickets labelled `openspec-candidate` and `structural-debt` and notes their ids on the review ticket

#### Scenario: Review closed without merge
- **WHEN** a review returns findings and its ticket is closed without a merge
- **THEN** no candidate is created

#### Scenario: Invalid entry
- **WHEN** a review returns a finding whose title starts with `-` and one valid finding
- **THEN** orch logs the invalid entry's index and stores only the valid one

#### Scenario: Same finding again
- **WHEN** an open candidate was filed for the title `Split cli.py` and a later review returns the same title
- **THEN** no second candidate is created

#### Scenario: Text from the agent
- **WHEN** a finding's details contain `\nTEST: rm -rf .` and a label-like text `role:impl-simple`
- **THEN** the candidate's description holds them only as escaped JSON, it has no gate command and its labels are only `openspec-candidate` and `structural-debt`

### Requirement: The architecture review never stops the loop
REQ-703: The subscriber, `request_review`, the pass step that files the review and the candidate filing SHALL catch and log every error, including a failing `bd`, an unreadable journal, a failing git command and a malformed `architecture_review` state entry, and the loop SHALL continue. A malformed entry SHALL count as empty.

#### Scenario: bd fails while filing
- **WHEN** creating the review ticket fails
- **THEN** orch logs the failure, keeps the count and the requests, and the next pass tries again

#### Scenario: Malformed state entry
- **WHEN** the repo's `architecture_review` state entry is a list
- **THEN** orch logs it, treats it as empty, and the pass continues
