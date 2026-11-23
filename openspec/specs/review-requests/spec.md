# review-requests Specification

## Purpose
TBD - created by archiving change review-requests. Update Purpose after archive.

## Requirements

### Requirement: Review requests are enabled per repo
The optional table `[repos.<db>.review_requests]` SHALL enable review requests for that repo with the keys `provider` (required), `project` (required), `remote` (default `origin`), `api_url` (default from the provider), `token` (required) and `approvers` (default empty). An unknown key, a wrong type, an `api_url` that is not `https://` (or `http://` to `127.0.0.1` or `localhost`) or an unregistered provider SHALL stop the configuration from loading with a message naming the key. (REQ-460)

#### Scenario: No table
- **WHEN** a repo has no `review_requests` table
- **THEN** orch runs no `git push`, no `git ls-remote` and no provider request for it, as today

#### Scenario: Unknown provider
- **WHEN** `[repos.app.review_requests] provider = "gitea"` and no module registered `gitea`
- **THEN** `orch run` exits 2 with an error naming `[repos.app.review_requests] provider` and the registered providers, before any `bd` write

#### Scenario: Plain http to a remote host
- **WHEN** `api_url = "http://git.example.com/api/v4"`
- **THEN** loading fails with a message naming `[repos.app.review_requests] api_url`

### Requirement: Review providers are registered
orch SHALL keep a registry of review providers filled by `hooks.review_provider(name)`. A name SHALL match `[a-z][a-z0-9-]{0,39}`; `github` and `gitlab` SHALL be reserved for the built-in providers; a second plugin registration of a name SHALL replace the first and log it. A provider SHALL only talk to its host's API; it SHALL NOT push. (REQ-461)

#### Scenario: Built-in providers
- **WHEN** orch starts without plugins
- **THEN** `hooks.REVIEW_PROVIDERS` holds `github` and `gitlab`

#### Scenario: Reserved name
- **WHEN** a plugin calls `hooks.review_provider("github")`
- **THEN** a `ValueError` names `github` as built in

#### Scenario: Plugin provider
- **WHEN** a plugin file listed in `[plugins] files` registers `forgejo` and a repo sets `provider = "forgejo"`
- **THEN** the configuration loads and orch uses that provider for the repo

### Requirement: The provider token is a secret reference
`token` SHALL be a secret reference `{ secret = "<name>" }` with optional `env`; a literal string SHALL fail at load naming the key. orch SHALL resolve it at each use as other references, send it only in the `Authorization` header of its requests to `api_url`, keep it out of logs, state, tickets, prompts, notifications and hook arguments, and run every child process without its variable. (REQ-462)

#### Scenario: Literal token
- **WHEN** `token = "ghp_abc"`
- **THEN** loading fails with a message naming `[repos.app.review_requests] token`

#### Scenario: Token stays out of the log
- **WHEN** the token resolves to `s3cr3t` and the provider answers HTTP 500
- **THEN** the log line names the repo, the provider and the status 500 and does not contain `s3cr3t`

#### Scenario: Gate command reads the environment
- **WHEN** `token = { secret = "gh", env = "GH_TOKEN" }`, orch runs with `GH_TOKEN` set and a ticket's gate command is `env`
- **THEN** the gate output does not contain `GH_TOKEN`

### Requirement: orch pushes only the review branch
orch SHALL push only from one function, as `git push --porcelain --no-follow-tags <remote> <tip>:refs/heads/<branch>` without `+`, force or tags, where `<branch>` is the waiting unit's own branch. It SHALL refuse a branch equal to a base or release branch or outside the configured branch prefixes, and a merge base not contained in the remote's base branch. A rejected push SHALL never be retried with force. (REQ-463)

#### Scenario: Ticket branch pushed
- **WHEN** ticket `t` with branch `feature/t-fix` waits for approval in a repo with `review_requests` and the remote's `develop` contains its merge base
- **THEN** the remote has `refs/heads/feature/t-fix` at `t`'s tip, and no other remote ref and no tag changed

#### Scenario: Unpublished base commits
- **WHEN** the local `develop` has commits the remote's `develop` lacks and `t`'s branch contains them
- **THEN** orch pushes nothing, logs `review request: base not published`, and notifies once that `develop` must be pushed first

#### Scenario: Diverged remote branch
- **WHEN** someone pushed a commit to the remote `feature/t-fix` that `t`'s tip does not contain
- **THEN** the push is rejected, the remote branch stays unchanged, and orch logs and notifies `review branch diverged`

#### Scenario: Base branch refused
- **WHEN** the unit's branch name equals the repo's base branch
- **THEN** no `git push` runs and the log names the refused branch

### Requirement: A waiting merge gets one pull or merge request
For each unit waiting at `ready-to-merge` for a merge into the base branch, orch SHALL push the branch and open one request into the base branch, or update the open one, whenever the tip, the decision or the summary changed. Its description SHALL hold the cleaned review summary (or that none is available), the decision text, the tip and that orch merges locally. `orch status` and `orch pending` SHALL show the request's URL. (REQ-464)

#### Scenario: Request opened
- **WHEN** change epic `e` with integration branch `feature/x` waits for approval in a repo with `provider = "github"`
- **THEN** the fake GitHub has one open pull request from `feature/x` into `develop` whose body names the tip and the decision, and `orch pending` shows its URL

#### Scenario: Summary arrives later
- **WHEN** the request of `e` was opened before the summary run finished and the summary is then stored
- **THEN** orch updates the same request's description with the summary and opens no second request

#### Scenario: Nothing changed
- **WHEN** a pass of `orch run` finds the request of `e` with the recorded tip, decision and summary
- **THEN** orch makes no push and no update request

### Requirement: An approval on the request counts only from a listed approver at the pushed tip
When `approvers` is not empty, orch SHALL read the request's approval state at each pass and record an approval as `orch approve` does, with `by` = `<provider>:<login>`, only when a listed login approved, the request's head equals the unit's current tip and no listed login's latest review requests changes. `orch approve` SHALL keep working. orch SHALL merge locally and never through the provider. (REQ-465)

#### Scenario: Listed approver
- **WHEN** `approvers = ["alice"]` and `alice` approves the pull request of `t` at `t`'s tip
- **THEN** the state holds the approval of `t` by `github:alice` with that tip, and the next pass merges `t` into the local base branch

#### Scenario: Unlisted approver
- **WHEN** `approvers = ["alice"]` and only `mallory` approves
- **THEN** no approval is recorded and `t` keeps waiting

#### Scenario: Approval of an older head
- **WHEN** `alice` approved at commit `a`, and `t`'s tip is now `b`
- **THEN** no approval is recorded

#### Scenario: No approvers configured
- **WHEN** `approvers` is empty
- **THEN** orch opens and updates the request but reads no approval state

### Requirement: Provider answers are untrusted data
orch SHALL read only the fields each provider documents (number, URL, head commit, state, reviewer login and review state), cap a response at 1 MiB, require a URL to be `https` on the configured host and at most 300 printable characters, and treat an unparsable or out-of-bounds answer as a failed request. Request numbers, logins and URLs SHALL never become a command argument or a ref name. (REQ-466)

#### Scenario: URL on another host
- **WHEN** the fake GitHub answers the new pull request with `html_url = "https://evil.example/x"`
- **THEN** orch records no URL, logs the dropped field by name and shows no URL in `orch pending`

#### Scenario: Oversized answer
- **WHEN** the provider answers with 2 MiB of JSON
- **THEN** the request counts as failed and nothing from it is recorded

### Requirement: A failing push or provider never stops the loop or approves
A failed push, `git ls-remote`, unresolved token or provider request SHALL be logged with the repo, the unit and a fixed reason, notified once per unit and reason, and retried at a later pass. The unit SHALL keep waiting for a human, and the loop SHALL continue. (REQ-467)

#### Scenario: Provider unreachable
- **WHEN** the provider's API does not answer
- **THEN** `t` keeps `ready-to-merge`, the log names `t` and `provider request failed`, one notification is sent, and the next unit is handled in the same pass

#### Scenario: Approve without the provider
- **WHEN** the provider is unreachable and the user runs `orch approve t`
- **THEN** the next pass merges `t` as without review requests
