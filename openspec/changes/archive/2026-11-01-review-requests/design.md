# Design

## Context

Human approval of a merge into a base branch happens only in orch's own terminal today: `orch pending` shows the waiting units with their decision and review summary (ADR-0024), and `orch approve <id>` records `{"by", "at", "tip"}` under `s["approvals"]` (ADR-0030). The loop then merges every unit with a valid approval at its next pass (`loop._merge_pending_ready`). Nothing leaves the machine: AGENTS.md says "The dispatcher never pushes", ADR-0019 and ADR-0026 repeat it for integration branches and releases, and the threat model's "Something gets published" row rates the risk low for that reason.

The user decided on 2026-10-17 (notes on `beads-orch-xfl`, split into `beads-orch-4tn5`):
- orch, never an agent, pushes the integration or ticket branch and opens a pull request (GitHub) or merge request (GitLab) with the review summary as its description; approval can happen there and orch reads it back;
- git providers are strategies like the agent strategies: one per host type (GitHub and GitLab first), selected per repo in `orch.toml`, with plugins able to register more;
- AGENTS.md must-do 6 (agents ask before pushing) stays unchanged; the non-negotiable "The dispatcher never pushes" is narrowed by an ADR to review branches of a repo that enables it: never tags, never force, never a base branch;
- doctor gets a remote-access check for those repos (the registry of `doctor.register`, note of 2026-10-18).

Code facts this design fits (develop at `d7695a7`):
- `gitops.approval_branch(db, tid, i, s)` names the unit's branch: the integration branch of a change epic (`<feature prefix>/<change>`) or the ticket's branch (`st["branch"]`, else `branch_name(i)`, whose prefix can come from a `branch:` label). `gitops.approval_tip` reads its tip as a full object id.
- `gitops.merge_or_hold` adds `ready-to-merge` when a merge into the base branch waits; `loop._summarize_waiting` runs the `summary` role once per waiting unit and stores `approval_summary` (`status` `pending`/`done`/`failed`/`skipped`); `approval.decision_text(entry)` and `approval.clean(text)` give the display text.
- `secrets.py` resolves references `{ secret, env }` from the environment, then the keyring, per use, and `secrets.child_env_drop` removes their variables from every child process. `SECRET_KEYS` lists the two `[notify]` keys today.
- `notify.py` sends ntfy requests with `urllib.request` (scheme checked, 10 s timeout); that is the only HTTP client in orch.
- Registries in `hooks.py`: `STRATEGIES`, `GATE_BACKENDS` and `CHANNELS`; the last two reserve their built-in names and log a plugin's replacement. `hooks.register_feature` holds the opt-in features, `doctor.register` the doctor checks.
- `confkeys.py` declares every `orch.toml` key with a trust class (ADR-0086): `repos.*.require_approval` and `repos.*.approval` are class `policy`, `notify.ntfy_token` is class `secret`.

## Goals / Non-Goals

Goals:
- A human can review and approve a waiting unit in the pull or merge request of the repo's git host.
- orch's pushes stay as narrow as one function can enforce: the unit's own branch, fast-forward only, no tag, and only commits of that unit beyond what the remote already has.
- A provider approval counts only for a listed person and the exact commit orch would merge.
- Without the new table, orch behaves exactly as today, with no network call.

Non-goals:
- Merging on the provider, pushing a base branch, or deleting remote branches.
- Reacting to "changes requested" on the provider with a send-back (it is shown, nothing more).
- Requests for ticket merges into an integration branch (they need no approval, ADR-0019).
- Gitea/Forgejo, Bitbucket and Azure DevOps (plugins can add them; later candidates).
- A remote CI gate (`beads-orch-7aym`, which this candidate blocks; it can reuse the provider registry).

## Decisions

### Decision 1: ADR-0090 narrows "the dispatcher never pushes"

The new ADR-0090 narrows the non-negotiable in AGENTS.md, ADR-0019 and the threat model to: orch pushes nothing, except the branch of a unit that waits for human approval, in a repo with `[repos.<db>.review_requests]`, through `gitops.push_review_branch`, fast-forward only, never a tag, never a base or release branch. Must-do 6 for agents stays word for word. The bundled prompts keep telling agents never to push.

Rejected: an `orch push` command the human runs for each unit. It keeps the non-negotiable intact but makes the human do by hand what the candidate asks orch to do, and gives no read-back of the approval.

### Decision 2: `[repos.<db>.review_requests]` in `orch.toml`, registered as a feature

```toml
[repos.app.review_requests]
provider = "github"              # or "gitlab", or a plugin's name
project = "acme/app"             # GitHub owner/name; GitLab path or numeric id
# remote = "origin"              # the git remote orch pushes to
# api_url = "https://api.github.com"   # default per provider
token = { secret = "github-app" }      # a secret reference only
approvers = ["alice", "bob"]     # logins whose approval counts; empty = only orch approve
```

- `config._check_review_requests(repos)` runs at load and reload, after the plugins are loaded (the provider name must be registered). Errors name the key as `orch.toml: [repos.<db>.review_requests] <key> …`.
- `provider`: a registered name. `project`: a non-empty printable string of at most 200 characters without whitespace. `remote`: matches `config.BRANCH_RE` and does not start with `-`. `api_url`: `https://…`, or `http://` with host `127.0.0.1` or `localhost` (the offline fakes), no user info, no query. `approvers`: a list of at most 50 strings matching `[A-Za-z0-9][A-Za-z0-9._-]{0,99}`.
- `token`: a reference table only. `secrets.SECRET_KEYS` stays for `[notify]`; `secrets.references(data)` also yields every `repos.<db>.review_requests.token`, so `orch secret check/list`, the start log for unresolved references and `child_env_drop` cover it. A literal string fails: the candidate `beads-orch-1jk9` decided that orch reads secrets from the environment or a keyring, never from `orch.toml`, and a new key need not keep the `[notify]` exception.
- `confkeys.py`: `repos.*.review_requests` class `policy` (who may approve is a policy of the workspace) and `repos.*.review_requests.token` class `secret`, both listed in ADR-0090's class assignments.
- The feature `review-requests` (keys `repos.*.review_requests`, `docs = "docs/extending.md"`) is registered in `reviewreq.py`; it applies where a repo's `require_approval` is not `false`.

Rejected: deriving `provider` and `project` from the remote URL. It saves two lines but guesses a host type from untrusted-looking text, and a self-hosted GitLab under a custom domain would be guessed wrong.

### Decision 3: Providers are a registry; only HTTP lives in a provider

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
- **GitLab:** `GET /projects/{id}/merge_requests?source_branch=…&state=opened`, `POST` and `PUT /projects/{id}/merge_requests[/{iid}]`, `GET …/{iid}` (`sha`) and `…/{iid}/approvals` (`approved_by[].user.username`), `GET /projects/{id}` (`permissions`, access level ≥ 30). The project path is URL-encoded. `Authorization: Bearer <token>`, which GitLab accepts for access tokens as GitHub does; the token never goes into a URL. *(amended by beads-orch-o5mg.24, 2026-11-01)* `approvals_at_head = False`: `approved_by` names no approved commit, so orch counts a GitLab approval only after the per-tip baseline of Decision 6.

The push is not part of the interface (Decision 4).

Rejected: the candidate's wording that "each strategy pushes the review branch". A provider that pushes would put the narrowed non-negotiable into every plugin; with the push in one orch function, its rules are tested once and a provider plugin cannot push another ref through orch. A plugin is trusted code (`[plugins]`), so this is about one enforced code path, not a sandbox.

### Decision 4: One push function with fixed rules

`gitops.push_review_branch(db, unit_branch, tip) -> PushResult` is the only place that runs `git push`. In order:

1. **Branch rule.** `unit_branch` matches `BRANCH_RE`, is not the base branch, not the pipeline's `release_branch`, not any repo's base branch, and starts with `<p>/` for a value `p` of `[general] branch_prefixes` (defaults included). A ticket label `branch:` can choose a prefix, but only one of these.
2. **Published base.** `git ls-remote --heads <remote> refs/heads/<base>` (60 s timeout, `GIT_TERMINAL_PROMPT=0`) gives `R`. `R` must exist locally and `git merge-base --is-ancestor $(git merge-base refs/heads/<base> <tip>) R` must hold. Otherwise nothing is pushed: `base not published` (the remote lacks local base commits the branch contains) or `remote base unknown` (fetch it first). This keeps the push to the unit's own commits.
3. **Push.** `git push --porcelain --no-follow-tags --no-verify <remote> <tip>:refs/heads/<unit_branch>` as an argument list with `GIT_TERMINAL_PROMPT=0`, 120 s timeout, in the repo's ref directory. No `+`, `--force`, `--force-with-lease`, `--tags`, `--mirror`, `--delete` or `--all`. `--no-verify` keeps the repo's own `pre-push` hook, which comes from the repo the agents wrote to, from running as the dispatcher.
4. **Outcome.** The porcelain line for the ref decides: `=` (up to date) and ` `/`*` (pushed) are success; `!` (rejected, a diverged remote branch) is `review branch diverged`; any other exit is `push failed`. A rejection is never retried with force; a later tip is tried at a later pass.

Credentials for the push are the operator's git configuration (credential helper or SSH key); orch adds none and never passes the provider token to git.

Rejected: pushing whatever the branch contains and only noting unpublished base commits in the description. That publishes local base history the human has not pushed, which is exactly the outward-facing step must-do 6 keeps with the human.

### Decision 5: One request per waiting unit, kept in step at each pass

`loop._sync_review_requests(s)` runs in every pass after `_summarize_waiting` and before `_merge_pending_ready`, for each open `ready-to-merge` unit whose merge target is the base branch of a repo with `review_requests` (not held by the pipeline, not `needs-human` from a failure). Per unit:

1. Compute `tip = approval_tip(...)`, the decision entry and the summary state. The ticket state field `review_request` holds `{"provider", "branch", "number", "url", "pushed_tip", "body_sha", "error", "error_at", "baseline"}`. *(amended by beads-orch-o5mg.24, 2026-11-01)* The optional field `baseline = {"tip": <full object id>, "logins": [<sorted validated logins>]}` holds the GitLab approval baseline of Decision 6 (only for a provider with `approvals_at_head = False`). A stored `baseline` that is not this shape (`tip` does not match `OID_RE`, or `logins` is not a list of strings matching the `approvers` pattern) is treated as absent.
2. If `pushed_tip != tip`, push (Decision 4).
3. If no `number`, `find` an open request from the branch, else `open` one into `base_of(db)`. Store `number`, `url`, `pushed_tip`.
4. Build the title `<id>: <ticket title>` (cleaned, cut to 200) and the body: a fixed orch header, the summary (`approval.clean`, labelled "agent-written, not used for the decision") or the line that no summary is available, `approval.decision_text(entry)`, `tip <12 hex>`, and the footer "orch merges this locally after `orch approve` or an approval by a listed approver at this head; it does not merge on <provider>". Cut to 60 000 characters. If `sha256(body)` differs from `body_sha`, `update` and store it.
5. If `approvers` is set, read `approval` (Decision 6).

A unit that merged, was sent back or lost `ready-to-merge` gets no more calls; its request stays open on the host. orch never closes or deletes it: GitHub and GitLab mark it merged when the human pushes the base branch.

The record is per unit (the epic for a change), so a change gets one request for its integration branch. `orch status` and `orch pending` show `request <url>` (or `request #<n>` without a valid URL) and a stored `error` with its time.

Rejected: opening the request when the unit first waits and never updating it. The summary run ends after the hold, and a send-back moves the tip, so the description would be wrong in the common case.

### Decision 6: Provider data is untrusted; approval is bound to the tip and the list

- `http_json` returns a dict or list parsed from at most 1 MiB; anything else is a failed request with a fixed reason (`provider request failed`, `provider answer not understood`). Log lines name the repo, unit, provider, HTTP method, path template (never a query value) and status, never a body or the token.
- `Request.number` is an `int` in 1..10^9; `head` and `Approval.head` are full object ids (`OID_RE`); logins match the `approvers` pattern; a URL is kept only when it is `https`, printable, at most 300 characters and on the host of `api_url` or that host without its `api.` prefix (GitHub's `api.github.com` → `github.com`). A dropped field is logged by name.
- An approval is recorded only when `Approval.head == tip == pushed_tip`, `approved_by ∩ approvers` is not empty and `changes_requested_by ∩ approvers` is empty. It is written as `s["approvals"][key] = {"by": "<provider>:<login>", "at": <now>, "tip": tip}` (the first listed login in sorted order), exactly the record `orch approve` writes, plus a log line and one `info` notification. The existing loop then merges it under all existing rules (approved tip or orch's own base merge on it, merge gate, `merge_into`).
- An existing approval for the same tip is never overwritten. A provider's later "changes requested" does not revoke a recorded approval (as with `orch approve`); it is shown in `orch pending`.
- **Baseline for providers without a commit per approval (REQ-465 (b))** *(amended by beads-orch-o5mg.24, 2026-11-01)*. After the provider's approval answer is validated, and only for a provider with `approvals_at_head = False` (the built-in GitLab provider):
  1. If `Approval.head != pushed_tip`, orch stores nothing and records nothing.
  2. If no valid `baseline` exists or `baseline.tip != pushed_tip`, orch stores `baseline = {"tip": pushed_tip, "logins": sorted(approved_by)}` (all validated logins, not only listed ones, so a later change of `approvers` cannot count a stale approval) and records nothing at this pass.
  3. Otherwise orch sets `baseline.logins = baseline.logins ∩ approved_by` (an unapprove removes the login from the baseline) and applies the rule above with `approved_by - baseline.logins` in place of `approved_by`.

  A failed approval read stores and records nothing (Decision 7 unchanged). A new `pushed_tip` replaces the baseline by step 2. `orch approve` and the GitHub provider are unchanged. orch thus counts no GitLab approval until the baseline of the current `pushed_tip` is stored, and never counts a baseline login.

Rejected: trusting the host's own "approved" flag (GitHub's `reviewDecision`, GitLab's `approved`). It depends on branch protection settings orch cannot see, and anyone with write access could approve; a list in `orch.toml` is explicit and reviewable.

### Decision 7: Failures are logged, notified once and retried; they never approve

Every step of Decision 5 runs inside `try`; an exception or a failed result stores `error` (a fixed reason) and `error_at`, logs one line, and sends one `needs_human`-class notification per unit and reason (deduplicated by the stored reason, cleared on success). The unit keeps `ready-to-merge`; the loop continues with the next unit; the next pass retries. An unresolved token is the reason `token unresolved` and makes no request. `orch approve` works throughout. A provider plugin that raises is contained the same way, which keeps "a plugin can never stop the loop".

Rejected: setting `needs-human` on a failed sync. The unit already waits for a human, and `needs-human` would also block the merge after an `orch approve` until removed.

### Decision 8: Doctor check `review-requests`

`doctor.register(Check("review-requests", scope="repo", …))`: `skip` without the table. By default (local only): provider registered, `git remote get-url <remote>` succeeds, the token resolves (the message names the reference and where orch looked, as `orch secret check`), `approvers` non-empty (`warn` otherwise: only `orch approve` approves). With `--live`: `git ls-remote --heads <remote>` answers within 60 s, and `provider.access(ctx)` reports push access to `project`. No check pushes or opens a request.

Rejected: a `git push --dry-run` probe. It needs a ref to push and, over HTTPS, does not prove write permission; the provider's permission field does.

### Decision 9: Offline fakes

- A fake provider server `tests/fakes/review_host.py`: a `http.server.ThreadingHTTPServer` on `127.0.0.1` with an ephemeral port, started per test. It implements the GitHub and GitLab endpoints of Decision 3 over an in-memory store, lets a test add reviews/approvals and permissions, set a status or delay to fail, return an oversized or malformed body or a foreign URL, and logs every request's method, path and headers (for the token tests).
- The remote is a bare repository in `tmp_path` added as `origin`; a test can push a diverging commit to it directly.
- No test reaches a real host. The e2e flow is unchanged and has no `review_requests`.

### Decision 10: Risk ratings

- **R-194, a provider approval merges work the operator did not approve** (S, E): a listed approver's account is taken over, or the provider is spoofed. Likelihood unlikely (2): HTTPS to the configured host, the list in `orch.toml`, the approval bound to the exact tip. Impact serious (3): one reviewed, gated unit merges into the local base (nothing is pushed beyond the review branch). Score 6, `Mitigate`: the approver list, tip binding, `policy` class for the table, the merge gate unchanged.
- **R-195, a push publishes or moves more than the review branch** (T, I): a bug or a crafted branch name pushes a base branch, a tag or unpushed history. Likelihood rare (1) with the rules of Decision 4. Impact serious (3). Score 3, `Mitigate`: one push function, fixed refspec, branch rule, published-base check, tests that inspect every ref of the bare remote.
- **R-196, the provider token leaks** (I): through logs, state, an agent's or gate's environment, or an HTTP redirect. Likelihood unlikely (2). Impact serious (3): the token can write to the project. Score 6, `Mitigate`: reference only, resolved per use, `child_env_drop`, no redirects to other hosts, header only, log tests.

Accepted by design and stated in ADR-0090: enabling the table publishes the unit's commits, agent-written code and the agent-written summary to the git host; that is the purpose of the feature and an operator decision per repo.

## Invariants

- **No push:** narrowed by ADR-0090 as in Decision 1; without the table nothing changes. Tags and base/release branches are never pushed; nothing is force-pushed or deleted remotely.
- **Branch moves only through `merge_into`:** untouched. A provider approval only writes the approval record; the local merge is the existing path.
- **Hooks never stop the loop:** untouched; provider plugins are contained like hooks (Decision 7). No new hook event.
- **Agent output is untrusted:** the summary reaches the host only cleaned and labelled; ticket text reaches it only as JSON data; nothing from the provider becomes an argument or ref.

## Risks / Trade-offs

- Every pass makes up to three provider requests per waiting unit with `approvers` set (approval and reviews, plus an update when the body changed). With few waiting units this stays well under the hosts' rate limits; if not, a later change can add a poll interval. No saving is claimed.
- The published-base rule means nothing is pushed until the human pushes the base branch. That is deliberate (Decision 4) and is explained in the notification.
- *(amended by beads-orch-o5mg.24, 2026-11-01)* Fail-closed GitLab baseline (Decision 6, threat model "Assessment: GitLab approvals carry no commit (beads-orch-o5mg.23)"): an approval given between orch's push and the baseline read lands in the baseline and is not counted. The approver must unapprove and approve again, or the operator runs `orch approve`. Each pushed tip costs one extra pass before a GitLab approval can count.
- The `container-engine` change also modifies "The built-in opt-in features are registered"; whichever merges second rebases its MODIFIED text on the other.

## Migration

None. The table is optional; existing workspaces behave as before. AGENTS.md, ADR-0019, `docs/architecture.md` and the threat model name ADR-0090 where they say orch never pushes.

## Open Questions

- Should orch delete the remote review branch after the local merge? Not in this change (a remote delete is a push); the hosts' "delete branch after merge" setting covers it once the base is pushed.
