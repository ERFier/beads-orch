# Proposal

## Why

- **Approval is local only.** A unit that waits at `ready-to-merge` can be approved only with `orch approve` in orch's own terminal (ADR-0024, ADR-0030). The review summary is shown only by `orch pending`. Nothing reaches the git host the team reviews in.
- **The user asked for pull and merge requests** (input on `beads-orch-xfl`, 2026-10-17, split into `beads-orch-4tn5` the same day). orch, never an agent, pushes the integration or ticket branch and opens a pull request (GitHub) or merge request (GitLab) with the review summary as its description. Approval can happen there, and orch reads it back.
- **Providers are strategies.** Per the same input, there is one provider per host type (GitHub and GitLab first), selected per repo in `orch.toml`, and plugins can register more.
- **The no-push rule must be narrowed by an ADR.** AGENTS.md says "The dispatcher never pushes"; ADR-0019, ADR-0026 and the threat model's "Something gets published" row (`docs/security/threat-model.md`) rely on it. The user's decision keeps must-do 6 for agents unchanged and narrows orch's rule to review branches of a repo that enables it: never tags, never force, never a base branch.
- **The building blocks exist.** Secret references and the keyring (`secrets.py`, `beads-orch-1jk9`), the doctor check registry (`doctor.register`, orch-doctor `544ef14`, note of 2026-10-18), the feature registry and the plugin registries in `hooks.py`.
- **It blocks `beads-orch-7aym`** (remote-ci-gate), which needs a reviewed rule for what orch may push.
- **No saving is claimed.** The change adds network calls only for repos with the new table. Per pass and waiting unit, that is at most one `git ls-remote` and one `git push` when the tip changed, and up to three provider requests.

Candidates: beads-orch-4tn5

This change takes the candidate `beads-orch-4tn5`.

## What Changes

- **ADR-0090** narrows the non-negotiable. orch pushes only the branch of a unit that waits for human approval, and only in a repo with `[repos.<db>.review_requests]`. It pushes fast-forward only, never a tag, never a base or release branch, and only through one function. AGENTS.md, ADR-0019's statement, `docs/architecture.md` and the threat model are updated to name ADR-0090. Must-do 6 and the prompts' "never push" for agents stay.
- **Configuration.** A new optional table `[repos.<db>.review_requests]` with these keys:
  - `provider`, `project`, `remote` (default `origin`);
  - `api_url` (default per provider; `https`, or `http` to the loopback for tests);
  - `token`, which must be a secret reference;
  - `approvers`, the logins whose approval counts; empty means only `orch approve` approves.

  The table is the feature `review-requests`. Its keys go into the config catalog: the table is class `policy`, `token` is class `secret`.
- **Provider registry.** `hooks.review_provider(name)` registers provider classes. `github` and `gitlab` are built in and their names are reserved. A provider only talks HTTP to its host, through orch's `reviewreq.http_json`, which uses urllib (standard library) with bounded responses. A provider never pushes.
- **One push function.** `gitops.push_review_branch` runs `git push --porcelain --no-follow-tags --no-verify <remote> <tip>:refs/heads/<branch>`. The branch must be the unit's own branch under a configured branch prefix. orch first checks with `git ls-remote` that the remote's base branch already contains the unit's merge base, so only the unit's own commits are published. A rejected push is reported, never forced.
- **Requests kept in step.** At each pass, for every unit waiting to merge into the base branch, orch pushes when the tip changed. It then opens one request into the base branch, or updates it when the tip, decision or summary changed. The description holds the cleaned review summary, the decision text, the tip, and the note that orch merges locally. `orch status` and `orch pending` show the request URL and the last error.
- **Approval read-back.** With `approvers` set, an approval by a listed login at the exact tip, with no listed login requesting changes, is recorded as the approval `orch approve` writes, with `by = "<provider>:<login>"`. The existing loop then merges locally under all existing rules. orch never merges, closes or deletes anything on the host.
- **Untrusted remote data and failures.** orch reads only known fields with bounds, and keeps a URL only when it points to the configured host. A failure is logged, notified once per unit and reason, and retried at a later pass. It never stops the loop and never approves.
- **Doctor.** A new repo check, `review-requests`, checks locally the provider, the remote, the token and the approvers. With `--live` it also checks that the remote is reachable and that the token has push permission.
- **Tests.** All offline: a fake GitHub/GitLab HTTP server on `127.0.0.1` and a bare git remote in a temporary directory.
- **Docs.**
  - ADR-0090.
  - AGENTS.md (the non-negotiable line only) and `docs/architecture.md` (module map, security model).
  - `docs/extending.md`: the provider interface and the configuration.
  - The configuration templates.
  - `docs/security/threat-model.md`, `dfd.md`, `risk-register.md` (R-194 to R-196) and `security-requirements.md`.
  - An `added` fragment.

New: the `orch.toml` table `[repos.<db>.review_requests]` with the keys `provider`, `project`, `remote`, `api_url`, `token` and `approvers`. Also new: the feature `review-requests`, the doctor check `review-requests`, the registry `hooks.REVIEW_PROVIDERS` with the decorator `hooks.review_provider`, the module `reviewreq.py`, and the ticket state field `review_request`. No new CLI command or option, hook event, Beads label, result-file field or dependency.

Not breaking: the table is optional, and without it orch makes no push and no network call. The narrowed non-negotiable is a widening that is off by default, so the ADR records it and the fragment is `added`.

Out of scope:
- Merging, closing or deleting on the host, and pushing a base branch. The human pushes the base branch, and the host then marks the request merged.
- A send-back from "changes requested" on the host. It is shown and does not act.
- Requests for ticket merges into an integration branch, which need no approval (ADR-0019).
- Further providers (Gitea/Forgejo, Bitbucket, Azure DevOps), which are plugins or later candidates.
- The remote CI gate (`beads-orch-7aym`).

## Capabilities

### New Capabilities

- `review-requests`:
  - Review requests are enabled per repo (REQ-460).
  - Review providers are registered (REQ-461).
  - The provider token is a secret reference (REQ-462).
  - orch pushes only the review branch (REQ-463).
  - A waiting merge gets one pull or merge request (REQ-464).
  - An approval on the request counts only from a listed approver at the pushed tip (REQ-465).
  - Provider answers are untrusted data (REQ-466).
  - A failing push or provider never stops the loop or approves (REQ-467).

### Modified Capabilities

- `workspace-doctor`:
  - Doctor checks review-request access (REQ-468, added).
  - "The built-in opt-in features are registered" names `review-requests` (modified).

## Impact

- **Code:**
  - `reviewreq.py` (new): the provider interface, `http_json`, the GitHub and GitLab providers, the sync of one unit, and the feature.
  - `hooks.py`: `REVIEW_PROVIDERS` and `review_provider`.
  - `gitops.py`: `push_review_branch`.
  - `config.py`: `_check_review_requests`.
  - `secrets.py`: `references` yields the per-repo tokens.
  - `confkeys.py`: the new keys.
  - `loop.py`: `_sync_review_requests` in each pass.
  - `cli.py`: the request lines of `orch status` and `orch pending`.
  - `doctor.py`: the check.
  - The templates `orch.toml` and `orch-workspace.toml`, as commented examples.
- **Tests:** offline, in `tests/unit` (config, registry, URL and answer validation, body building, the approval rule) and `tests/integration` (push rules against a bare remote, the sync with the fake host, doctor). No e2e test.
- **Invariants:**
  - "The dispatcher never pushes" is narrowed by ADR-0090 and is unchanged without the table.
  - Merges still go only through `merge_into`, after the approval rules.
  - Hooks and provider plugins never stop the loop.
  - The git host becomes a new trust boundary. Only `reviewreq.py` and `push_review_branch` cross it, and the provider token is a secret.
