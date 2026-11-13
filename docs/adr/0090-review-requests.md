# ADR-0090: Review requests: orch pushes the waiting unit's branch, opens one pull or merge request, and reads back a listed approver's approval at the pushed tip

Status: Accepted · Date: 2026-11-01 · Candidate `beads-orch-4tn5` · Spec `openspec/changes/review-requests` · Narrows the no-push rule of AGENTS.md and [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (integration branches, no push), next to the widening of [ADR-0026](0026-change-pipeline.md) (release step); builds on [ADR-0024](0024-approval-policy-and-risk-score.md) and [ADR-0030](0030-short-commands-and-manual-pause.md) (approval record `{"by", "at", "tip"}`), [ADR-0035](0035-secrets.md) (secret references), [ADR-0086](0086-layered-config.md) (key catalog and trust classes) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency); ADR-0044 Decision 5 (functional rules go to OpenSpec specs)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Edited in place: 2026-11-01 (beads-orch-o5mg.24): approvals_at_head, GitLab per-tip approval baseline (D3, D5, D6).

## Context

Human approval of a merge into a base branch happens only in orch's own terminal today. `orch pending` shows the waiting units with their decision and review summary ([ADR-0024](0024-approval-policy-and-risk-score.md)), and `orch approve <id>` records `{"by", "at", "tip"}` under `s["approvals"]` ([ADR-0030](0030-short-commands-and-manual-pause.md)). The loop merges every unit with a valid approval at its next pass. Nothing leaves the machine: AGENTS.md says "The dispatcher never pushes", ADR-0019 and ADR-0026 repeat it, and the threat model's "Something gets published" row is rated low for that reason.

Observations (proposal "Why"):

- **Approval is local only.** A unit waiting at `ready-to-merge` can be approved only with `orch approve`. The review summary is shown only by `orch pending`. Nothing reaches the git host the team reviews in.
- **The user asked for pull and merge requests** (input on `beads-orch-xfl`, 2026-10-17, split into `beads-orch-4tn5` the same day):
  - orch, never an agent, pushes the integration or ticket branch and opens a pull request (GitHub) or merge request (GitLab) with the review summary as its description; approval can happen there and orch reads it back;
  - git providers are strategies like the agent strategies: one per host type (GitHub and GitLab first), selected per repo in `orch.toml`, with plugins able to register more;
  - AGENTS.md must-do 6 (agents ask before pushing) stays unchanged; the non-negotiable "The dispatcher never pushes" is narrowed by an ADR to review branches of a repo that enables it: never tags, never force, never a base branch.
- **Doctor gets a remote-access check** for those repos, through the registry of `doctor.register` (note of 2026-10-18, orch-doctor `544ef14`).
- **The building blocks exist:** secret references and the keyring (`secrets.py`, `beads-orch-1jk9`), the doctor check registry, the feature registry and the plugin registries in `hooks.py`.
- **It blocks `beads-orch-7aym`** (remote CI gate), which needs a reviewed rule for what orch may push.

**No saving is claimed.** The change adds network calls only for repos with the new table: per pass and waiting unit, at most one `git ls-remote` and one `git push` when the tip changed, and up to three provider requests.

Code facts this decision fits (develop `d7695a7`, re-checked on `640d338d`):

- `gitops.approval_branch(db, tid, i, s)` names the unit's branch: the integration branch of a change epic (`<feature prefix>/<change>`) or the ticket's branch (`st["branch"]`, else `branch_name(i)`, whose prefix can come from a `branch:` label). `gitops.approval_tip` reads its tip as a full object id.
- `gitops.merge_or_hold` adds `ready-to-merge` when a merge into the base branch waits. `loop._summarize_waiting` runs the `summary` role once per waiting unit and stores `approval_summary` (`pending`/`done`/`failed`/`skipped`). `approval.decision_text(entry)` and `approval.clean(text)` give the display text.
- `secrets.py` resolves references `{ secret, env }` from the environment, then the keyring, per use; `secrets.child_env_drop` removes their variables from every child process. `SECRET_KEYS` lists the two `[notify]` keys.
- `notify.py` sends ntfy requests with `urllib.request` (scheme checked, 10 s timeout); it is the only HTTP client in orch.
- `hooks.py` holds the registries `STRATEGIES`, `GATE_BACKENDS` and `CHANNELS` (the last two reserve their built-in names and log a plugin's replacement), `hooks.register_feature` the opt-in features; `doctor.register` holds the doctor checks.
- `confkeys.py` declares every `orch.toml` key with a trust class ([ADR-0086](0086-layered-config.md)): `repos.*.require_approval` and `repos.*.approval` are `policy`, `notify.ntfy_token` is `secret`.

**Planning findings (2026-11-01, develop `640d338d`):**

- The loop runs merges and the summary role as pool jobs in one pass (`loop.py` `offer("merge", ...)`, `offer("summary", ...)`). The sync runs in the pass before the merge jobs are offered, so an approval read back in one pass merges at the next pass, as REQ-465's scenario "Listed approver" says.
- `state.valid_approval` requires exactly the str keys `by`, `at`, `tip`; `cli.cmd_approve` cuts `by` to 64 characters. The record `by = "<provider>:<login>"` is written with the same `one_line(..., 64)` cut.
- Registering the feature makes `config-coverage` warn for every repo with approval and no table. `tests/unit/test_doctor_config_coverage.py::test_repo_shaped_config_is_ok` and `tests/e2e/test_doctor.py::test_healthy_workspace` get a `review_requests` table in their setup; they are not weakened.

This ADR takes the candidate `beads-orch-4tn5`.

Goals:
- a human can review and approve a waiting unit in the pull or merge request of the repo's git host;
- orch's pushes stay as narrow as one function can enforce: the unit's own branch, fast-forward only, no tag, and only commits of that unit beyond what the remote already has;
- a provider approval counts only for a listed person and the exact commit orch would merge;
- without the new table orch behaves exactly as today, with no network call.

Out of scope:
- merging, closing or deleting on the host, and pushing a base branch. The human pushes the base branch, and the host then marks the request merged;
- a send-back from "changes requested" on the host. It is shown and does not act;
- requests for ticket merges into an integration branch, which need no approval (ADR-0019);
- further providers (Gitea/Forgejo, Bitbucket, Azure DevOps), which are plugins or later candidates;
- the remote CI gate (`beads-orch-7aym`), which can reuse the provider registry.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/review-requests`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/review-requests). The ADDED requirements have the reserved ids REQ-460..REQ-468. Each has class `spec` in the threat model's Requirement index.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-460 | Review requests are enabled per repo | review-requests | ADDED |
| REQ-461 | Review providers are registered | review-requests | ADDED |
| REQ-462 | The provider token is a secret reference | review-requests | ADDED |
| REQ-463 | orch pushes only the review branch | review-requests | ADDED |
| REQ-464 | A waiting merge gets one pull or merge request | review-requests | ADDED |
| REQ-465 | An approval on the request counts only from a listed approver at the pushed tip | review-requests | ADDED |
| REQ-466 | Provider answers are untrusted data | review-requests | ADDED |
| REQ-467 | A failing push or provider never stops the loop or approves | review-requests | ADDED |
| REQ-468 | Doctor checks review-request access | workspace-doctor | ADDED |
| — | The built-in opt-in features are registered (adds `review-requests`) | workspace-doctor | MODIFIED |

The new risks are R-194, R-195 and R-196 (Decision 10). The security-architecture ticket indexes REQ-460..REQ-468, adds the risks to the risk register and updates the threat model's "Something gets published" row.

## Decision

### Decision 1: ADR-0090 narrows "the dispatcher never pushes" (REQ-463)

The rule in AGENTS.md, [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) and the threat model becomes, word for word:

> orch pushes nothing, except the branch of a unit that waits for human approval in a repo with `[repos.<db>.review_requests]`, through `gitops.push_review_branch`, fast-forward only, never a tag, never a base or release branch

It sits next to the release-step widening of [ADR-0026](0026-change-pipeline.md), which stays "never pushed". AGENTS.md must-do 6 for agents ("Ask before anything outward-facing: pushing, tags, publishing, ...") stays word for word, and the bundled prompts keep telling agents never to push. Without the table nothing changes.

Rejected: **an `orch push` command the human runs for each unit.** It keeps the non-negotiable intact but makes the human do by hand what the candidate asks orch to do, and gives no read-back of the approval.

### Decision 2: `[repos.<db>.review_requests]` in `orch.toml`, registered as a feature (REQ-460, REQ-462)

```toml
[repos.app.review_requests]
provider = "github"              # or "gitlab", or a plugin's name
project = "acme/app"             # GitHub owner/name; GitLab path or numeric id
# remote = "origin"              # the git remote orch pushes to
# api_url = "https://api.github.com"   # default per provider
token = { secret = "github-app" }      # a secret reference only
approvers = ["alice", "bob"]     # logins whose approval counts; empty = only orch approve
```

- `config._check_review_requests(repos)` runs at load and reload, after the plugins are loaded (the provider name must be registered). Errors name the key as `orch.toml: [repos.<db>.review_requests] <key> …`. An unknown key or a wrong type is an error.
- `provider`: a registered name (required). `project`: a non-empty printable string of at most 200 characters without whitespace (required). `remote`: matches `config.BRANCH_RE` and does not start with `-` (default `origin`). `api_url`: `https://…`, or `http://` with host `127.0.0.1` or `localhost` (the offline fakes), no user info, no query (default `Provider.default_api_url`). `approvers`: a list of at most 50 strings matching `[A-Za-z0-9][A-Za-z0-9._-]{0,99}` (default empty).
- `token` (required): a reference table only. `secrets.SECRET_KEYS` stays for `[notify]`; `secrets.references(data)` also yields every `repos.<db>.review_requests.token`, so `orch secret check/list`, the start log for unresolved references and `child_env_drop` cover it. A literal string fails: the candidate `beads-orch-1jk9` decided that orch reads secrets from the environment or a keyring, never from `orch.toml`, and a new key need not keep the `[notify]` exception.
- `confkeys.py` declares `repos.*.review_requests` with class `policy` (who may approve is a policy of the workspace) and `repos.*.review_requests.token` with class `secret`; see "Class assignments" below.
- `reviewreq.py` registers the feature `review-requests` (keys `repos.*.review_requests`, `docs = "docs/extending.md"`). It applies where a repo's `require_approval` is not `false`, and is configured where that repo has the table.

Rejected: **deriving `provider` and `project` from the remote URL.** It saves two lines but guesses a host type from untrusted-looking text, and a self-hosted GitLab under a custom domain would be guessed wrong.

### Decision 3: Providers are a registry; only HTTP lives in a provider (REQ-461)

`hooks.review_provider(name, *, builtin=False)` registers a class in `hooks.REVIEW_PROVIDERS`, with the rules of `gate_backend`: name `[a-z][a-z0-9-]{0,39}`, `github` and `gitlab` reserved, a second plugin registration replaces the first with a log line. The interface (`reviewreq.Provider`):

```python
class Provider:
    name: str
    default_api_url: str
    approvals_at_head: ClassVar[bool] = True  # amended by beads-orch-o5mg.24

    def find(self, ctx: Ctx, branch: str) -> Request | None: ...  # an open request from branch
    def open(self, ctx: Ctx, branch: str, base: str, title: str, body: str) -> Request: ...
    def update(self, ctx: Ctx, req: Request, title: str, body: str) -> Request: ...
    def approval(self, ctx: Ctx, req: Request) -> Approval: ...
    def access(self, ctx: Ctx) -> str | None: ...  # None, or a problem text
```

`Ctx` carries the repo, `project`, `api_url` and a `call(method, path, body)` that is the only way a provider reaches the network: `reviewreq.http_json` with the resolved token in the `Authorization` header, a 30 s timeout, a 1 MiB response cap, JSON only, and no redirects to another host. `Request` is `(number: int, url: str | None, head: str)`; `Approval` is `(head: str, approved_by: frozenset[str], changes_requested_by: frozenset[str])`. orch validates both (Decision 6).

*(amended by beads-orch-o5mg.24, 2026-11-01)* `approvals_at_head: ClassVar[bool] = True` says what `Approval.approved_by` means. True (the default of every provider, plugins included) means `approved_by` lists only logins that approved at `Approval.head`; the built-in GitHub provider meets it with the latest review per login whose `commit_id == head`. The built-in GitLab provider sets it to False, because GitLab's `approved_by` carries no commit. A plugin whose host has the same gap sets False and gets the same baseline rule (Decision 6). A provider plugin that keeps True must list in `approved_by` only logins that approved at `head` (REQ-465 (b)).

- **GitHub:** `GET /repos/{project}/pulls?head={owner}:{branch}&state=open`, `POST /repos/{project}/pulls`, `PATCH /repos/{project}/pulls/{n}`, `GET /repos/{project}/pulls/{n}` and `/reviews` (latest review per login; `APPROVED` counts only with `commit_id` equal to the head), `GET /repos/{project}` (`permissions.push`). `Authorization: Bearer <token>`.
- **GitLab:** `GET /projects/{id}/merge_requests?source_branch=…&state=opened`, `POST` and `PUT /projects/{id}/merge_requests[/{iid}]`, `GET …/{iid}` (`sha`) and `…/{iid}/approvals` (`approved_by[].user.username`), `GET /projects/{id}` (`permissions`, access level ≥ 30). The project path is URL-encoded. `Authorization: Bearer <token>`; the token never goes into a URL. *(amended by beads-orch-o5mg.24, 2026-11-01)* `approvals_at_head = False`: `approved_by` names no approved commit, so orch counts a GitLab approval only after the per-tip baseline of Decision 6.

The push is not part of the interface (Decision 4).

Rejected: **the candidate's wording that "each strategy pushes the review branch".** A provider that pushes would put the narrowed non-negotiable into every plugin. With the push in one orch function, its rules are tested once and a provider plugin cannot push another ref through orch. A plugin is trusted code (`[plugins]`), so this is about one enforced code path, not a sandbox.

### Decision 4: One push function with fixed rules (REQ-463)

`gitops.push_review_branch(db, unit_branch, tip) -> PushResult` is the only place that runs `git push`. In order:

1. **Branch rule.** `unit_branch` matches `BRANCH_RE`, is not the base branch, not the pipeline's `release_branch`, not any repo's base branch, and starts with `<p>/` for a value `p` of `[general] branch_prefixes` (defaults included). A ticket label `branch:` can choose a prefix, but only one of these.
2. **Published base.** `git ls-remote --heads <remote> refs/heads/<base>` (60 s timeout, `GIT_TERMINAL_PROMPT=0`) gives `R`. `R` must exist locally, and `git merge-base --is-ancestor $(git merge-base refs/heads/<base> <tip>) R` must hold. Otherwise nothing is pushed: `base not published` (the remote lacks local base commits the branch contains) or `remote base unknown` (fetch it first). This keeps the push to the unit's own commits.
3. **Push.** `git push --porcelain --no-follow-tags --no-verify <remote> <tip>:refs/heads/<unit_branch>` as an argument list with `GIT_TERMINAL_PROMPT=0`, 120 s timeout, in the repo's ref directory. No `+`, `--force`, `--force-with-lease`, `--tags`, `--mirror`, `--delete` or `--all`. `--no-verify` keeps the repo's own `pre-push` hook, which comes from the repo the agents wrote to, from running as the dispatcher.
4. **Outcome.** The porcelain line for the ref decides: `=` (up to date) and ` `/`*` (pushed) are success; `!` (rejected, a diverged remote branch) is `review branch diverged`; any other exit is `push failed`. A rejection is never retried with force; a later tip is tried at a later pass.

Credentials for the push are the operator's git configuration (credential helper or SSH key). orch adds none and never passes the provider token to git.

Rejected: **pushing whatever the branch contains and only noting unpublished base commits in the description.** That publishes local base history the human has not pushed, which is exactly the outward-facing step must-do 6 keeps with the human.

### Decision 5: One request per waiting unit, kept in step at each pass (REQ-464)

`loop._sync_review_requests(s)` runs in every pass after `_summarize_waiting` and before `_merge_pending_ready`, for each open `ready-to-merge` unit whose merge target is the base branch of a repo with `review_requests` (not held by the pipeline, not `needs-human` from a failure). Per unit:

1. Compute `tip = approval_tip(...)`, the decision entry and the summary state. The ticket state field `review_request` holds `{"provider", "branch", "number", "url", "pushed_tip", "body_sha", "error", "error_at", "baseline"}`. *(amended by beads-orch-o5mg.24, 2026-11-01)* The optional field `baseline = {"tip": <full object id>, "logins": [<sorted validated logins>]}` holds the GitLab approval baseline of Decision 6 (only for a provider with `approvals_at_head = False`). A stored `baseline` that is not this shape (`tip` does not match `OID_RE`, or `logins` is not a list of strings matching the `approvers` pattern) is treated as absent.
2. If `pushed_tip != tip`, push (Decision 4).
3. If there is no `number`, `find` an open request from the branch, else `open` one into `base_of(db)`. Store `number`, `url`, `pushed_tip`.
4. Build the title `<id>: <ticket title>` (cleaned, cut to 200) and the body: a fixed orch header; the summary (`approval.clean`, labelled "agent-written, not used for the decision") or the line that no summary is available; `approval.decision_text(entry)`; `tip <12 hex>`; and the footer "orch merges this locally after `orch approve` or an approval by a listed approver at this head; it does not merge on <provider>". Cut to 60 000 characters. If `sha256(body)` differs from `body_sha`, `update` and store it.
5. If `approvers` is set, read `approval` (Decision 6).

A unit that merged, was sent back or lost `ready-to-merge` gets no more calls; its request stays open on the host. orch never closes or deletes it: GitHub and GitLab mark it merged when the human pushes the base branch.

The record is per unit (the epic for a change), so a change gets one request for its integration branch. `orch status` and `orch pending` show `request <url>` (or `request #<n>` without a valid URL) and a stored `error` with its time.

Rejected: **opening the request when the unit first waits and never updating it.** The summary run ends after the hold, and a send-back moves the tip, so the description would be wrong in the common case.

### Decision 6: Provider data is untrusted; approval is bound to the tip and the list (REQ-465, REQ-466)

- `http_json` returns a dict or list parsed from at most 1 MiB; anything else is a failed request with a fixed reason (`provider request failed`, `provider answer not understood`). Log lines name the repo, unit, provider, HTTP method, path template (never a query value) and status, never a body or the token.
- `Request.number` is an `int` in 1..10^9; `head` and `Approval.head` are full object ids (`OID_RE`); logins match the `approvers` pattern; a URL is kept only when it is `https`, printable, at most 300 characters and on the host of `api_url` or that host without its `api.` prefix (GitHub's `api.github.com` → `github.com`). A dropped field is logged by name. Request numbers, logins and URLs never become a command argument or a ref name.
- An approval is recorded only when `Approval.head == tip == pushed_tip`, `approved_by ∩ approvers` is not empty and `changes_requested_by ∩ approvers` is empty. It is written as `s["approvals"][key] = {"by": "<provider>:<login>", "at": <now>, "tip": tip}` (the first listed login in sorted order, `by` cut with `one_line(..., 64)` as `cmd_approve` does), exactly the record `orch approve` writes, plus a log line and one `info` notification. The existing loop then merges it at the next pass under all existing rules (approved tip or orch's own base merge on it, merge gate, `merge_into`).
- An existing approval for the same tip is never overwritten. A provider's later "changes requested" does not revoke a recorded approval (as with `orch approve`); it is shown in `orch pending`.
- **Baseline for providers without a commit per approval (REQ-465 (b))** *(amended by beads-orch-o5mg.24, 2026-11-01)*. After the provider's approval answer is validated, and only for a provider with `approvals_at_head = False` (the built-in GitLab provider):
  1. If `Approval.head != pushed_tip`, orch stores nothing and records nothing.
  2. If no valid `baseline` exists or `baseline.tip != pushed_tip`, orch stores `baseline = {"tip": pushed_tip, "logins": sorted(approved_by)}` (all validated logins, not only listed ones, so a later change of `approvers` cannot count a stale approval) and records nothing at this pass.
  3. Otherwise orch sets `baseline.logins = baseline.logins ∩ approved_by` (an unapprove removes the login from the baseline) and applies the rule above with `approved_by - baseline.logins` in place of `approved_by`.

  A failed approval read stores and records nothing (Decision 7 unchanged). A new `pushed_tip` replaces the baseline by step 2. `orch approve` and the GitHub provider are unchanged. orch thus counts no GitLab approval until the baseline of the current `pushed_tip` is stored, and never counts a baseline login.

Rejected: **trusting the host's own "approved" flag** (GitHub's `reviewDecision`, GitLab's `approved`). It depends on branch protection settings orch cannot see, and anyone with write access could approve; a list in `orch.toml` is explicit and reviewable.

### Decision 7: Failures are logged, notified once and retried; they never approve (REQ-467)

Every step of Decision 5 runs inside `try`. An exception or a failed result stores `error` (a fixed reason) and `error_at`, logs one line, and sends one `needs_human`-class notification per unit and reason (deduplicated by the stored reason, cleared on success). The unit keeps `ready-to-merge`; the loop continues with the next unit; the next pass retries. An unresolved token is the reason `token unresolved` and makes no request. `orch approve` works throughout. A provider plugin that raises is contained the same way, which keeps "a plugin can never stop the loop".

Rejected: **setting `needs-human` on a failed sync.** The unit already waits for a human, and `needs-human` would also block the merge after an `orch approve` until removed.

### Decision 8: Doctor check `review-requests` (REQ-468)

`doctor.register(Check("review-requests", scope="repo", …))`: `skip` without the table. By default (local only): provider registered, `git remote get-url <remote>` succeeds, the token resolves (the message names the reference and where orch looked, as `orch secret check`, never a value), `approvers` non-empty (`warn` otherwise: only `orch approve` approves). With `--live`: `git ls-remote --heads <remote>` answers within 60 s, and `provider.access(ctx)` reports push access to `project`. No check pushes or opens a request.

The feature registration (Decision 2) modifies the workspace-doctor requirement "The built-in opt-in features are registered" to name `review-requests`.

Rejected: **a `git push --dry-run` probe.** It needs a ref to push and, over HTTPS, does not prove write permission; the provider's permission field does.

### Decision 9: Offline fakes

- A fake provider server `tests/fakes/review_host.py`: a `http.server.ThreadingHTTPServer` on `127.0.0.1` with an ephemeral port, started per test. It implements the GitHub and GitLab endpoints of Decision 3 over an in-memory store, lets a test add reviews/approvals and permissions, set a status or delay to fail, return an oversized or malformed body or a foreign URL, and logs every request's method, path and headers (for the token tests).
- The remote is a bare repository in `tmp_path` added as `origin`; a test can push a diverging commit to it directly.
- No test reaches a real host. The e2e flow is unchanged and has no `review_requests`.

### Decision 10: Risk ratings

| Risk | STRIDE | Likelihood | Impact | Score | Treatment |
|---|---|---|---|---|---|
| **R-194, a provider approval merges work the operator did not approve:** a listed approver's account is taken over, or the provider is spoofed. | S, E | unlikely (2): HTTPS to the configured host, the list in `orch.toml`, the approval bound to the exact tip | serious (3): one reviewed, gated unit merges into the local base (nothing is pushed beyond the review branch) | 6 | `Mitigate`: the approver list, tip binding, `policy` class for the table, the merge gate unchanged |
| **R-195, a push publishes or moves more than the review branch:** a bug or a crafted branch name pushes a base branch, a tag or unpushed history. | T, I | rare (1) with the rules of Decision 4 | serious (3) | 3 | `Mitigate`: one push function, fixed refspec, branch rule, published-base check, tests that inspect every ref of the bare remote |
| **R-196, the provider token leaks** through logs, state, an agent's or gate's environment, or an HTTP redirect. | I | unlikely (2) | serious (3): the token can write to the project | 6 | `Mitigate`: reference only, resolved per use, `child_env_drop`, no redirects to other hosts, header only, log tests |

**Accepted by design:** enabling the table publishes the unit's commits, its agent-written code and the agent-written summary to the git host. That is the purpose of the feature and an operator decision per repo.

## Class assignments

Per [ADR-0086](0086-layered-config.md) Decision 4, the new keys get these trust classes in `confkeys.py`:

- `repos.*.review_requests`: `policy` rather than `shared`; who may approve a merge, and where orch pushes, is a policy of the workspace, like `repos.*.require_approval` and `repos.*.approval`. A team or repo file therefore cannot set it.
- `repos.*.review_requests.token`: `secret`, like `notify.ntfy_token`.

## Invariants

- **No push:** narrowed by this ADR as in Decision 1; without the table nothing changes. Tags and base or release branches are never pushed; nothing is force-pushed or deleted remotely.
- **Branch moves only through `merge_into`:** untouched. A provider approval only writes the approval record; the local merge is the existing path.
- **Hooks never stop the loop:** untouched; provider plugins are contained like hooks (Decision 7). No new hook event.
- **Agent output is untrusted:** the summary reaches the host only cleaned and labelled; ticket text reaches it only as JSON data; nothing from the provider becomes an argument or a ref.
- **No runtime dependency:** the HTTP client is `urllib.request` from the standard library (ADR-0004, ADR-0035).

## Implementation guidance

The tasks of `openspec/changes/review-requests/tasks.md` cut the work. New module `reviewreq.py` (provider interface, `http_json`, the GitHub and GitLab providers, the sync of one unit, the feature); it imports `hooks`, `secrets`, `approval`, `gitops` and `util` and is imported by `loop`, `doctor` and `cli`. It needs a row in the module table of `docs/architecture.md` (docs ticket).

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, no-push statements | this ADR; AGENTS.md; `docs/architecture.md` | 1 | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Security docs | `docs/security/threat-model.md`, `dfd.md`, `risk-register.md` (R-194..R-196), `security-requirements.md` (REQ-460..REQ-468 index) | 10 | `tests/unit/test_req_index.py` |
| Configuration | `config._check_review_requests(repos) -> None`; `confkeys.py` keys; `secrets.references(data)` yields the tokens | 2 | `tests/unit` config tests (`test_req460_…`, `test_req462_…`) |
| Registry | `hooks.REVIEW_PROVIDERS: dict[str, type[Provider]]`, `hooks.review_provider(name, *, builtin=False)` | 3 | `tests/unit` registry tests (`test_req461_…`) |
| Push | `gitops.push_review_branch(db: str, unit_branch: str, tip: str) -> PushResult` | 4 | `tests/integration` against a bare remote (`test_req463_…`) |
| Providers, sync | `reviewreq.py`: `Ctx`, `Request`, `Approval`, `http_json`, GitHub, GitLab, body building; `loop._sync_review_requests(s)`; `cli` lines of `status` and `pending` | 5, 6, 7 | `tests/unit` (answer and URL validation, body, approval rule: `test_req464_…`..`test_req467_…`), `tests/integration` with `tests/fakes/review_host.py` |
| Doctor | `doctor.py` check `review-requests`; feature in `reviewreq.py`; `test_doctor_config_coverage.py::test_repo_shaped_config_is_ok` and `tests/e2e/test_doctor.py::test_healthy_workspace` get a `review_requests` table | 2, 8 | `tests/integration` doctor tests (`test_req468_…`), `tests/unit/test_feature_registry.py` |
| Docs | `docs/extending.md` (provider interface, configuration), templates `orch.toml` and `orch-workspace.toml`, an `added` fragment | all | `tests/unit/test_docs_site.py`, `tests/integration/test_workspace_template.py` |

Error paths: every invalid key fails the load with a `ConfigError` naming `[repos.<db>.review_requests] <key>`; on reload the previous configuration is kept. Every runtime failure (push refused or failed, `ls-remote` failed or timed out, token unresolved, provider exception, malformed or oversized answer) stores a fixed reason in `review_request.error`, logs one line, notifies once per unit and reason and never approves (Decision 7).

Tickets touching the push, the providers' parsing, the sync, the token handling and plugin registration are `security-sensitive`.

## Consequences

- **New:** the `orch.toml` table `[repos.<db>.review_requests]` with the keys `provider`, `project`, `remote`, `api_url`, `token` and `approvers`; the feature `review-requests`; the doctor check `review-requests`; the registry `hooks.REVIEW_PROVIDERS` with the decorator `hooks.review_provider`; the module `reviewreq.py`; the ticket state field `review_request`; *(amended by beads-orch-o5mg.24, 2026-11-01)* the provider class attribute `approvals_at_head` and the optional `review_request` field `baseline` (Decisions 3, 5, 6). No new CLI command or option, hook event, Beads label, result-file field, prompt placeholder or dependency.
- **Not BREAKING.** The table is optional, and without it orch makes no push and no network call. The narrowed non-negotiable is a widening that is off by default, so this ADR records it and the fragment is `added`.
- **Migration:** none. Existing workspaces behave as before. AGENTS.md, `docs/architecture.md` and the threat model name ADR-0090 where they say orch never pushes; ADR-0019 stays unchanged and is read together with this ADR.
- **The git host becomes a new trust boundary.** Only `reviewreq.py` and `push_review_branch` cross it, and the provider token is a secret.
- **Risks and trade-offs.**
  - R-194, R-195 and R-196 as rated in Decision 10.
  - Every pass makes up to three provider requests per waiting unit with `approvers` set (approval and reviews, plus an update when the body changed). With few waiting units this stays well under the hosts' rate limits; if not, a later change can add a poll interval. No saving is claimed.
  - The published-base rule means nothing is pushed until the human pushes the base branch. That is deliberate (Decision 4) and is explained in the notification.
  - *(amended by beads-orch-o5mg.24, 2026-11-01)* Fail-closed GitLab baseline (Decision 6, threat model "Assessment: GitLab approvals carry no commit (beads-orch-o5mg.23)"): an approval given between orch's push and the baseline read lands in the baseline and is not counted. The approver must unapprove and approve again, or the operator runs `orch approve`. Each pushed tip costs one extra pass before a GitLab approval can count.
  - The `container-engine` change also modifies "The built-in opt-in features are registered"; whichever merges second rebases its MODIFIED text on the other.
- **Open question (not in this change):** should orch delete the remote review branch after the local merge? A remote delete is a push, so not here; the hosts' "delete branch after merge" setting covers it once the base is pushed.
