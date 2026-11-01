# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command. Keep these reserved ids: ADDED requirements REQ-460 to REQ-468, ADR number ADR-0090 and risks R-194 to R-196. The MODIFIED requirement "The built-in opt-in features are registered" (workspace-doctor) keeps its name and existing scenarios.

Where the tests go:
- **Unit:** configuration checks, the provider registry, the secret reference, URL and answer validation, the body and title, the approval rule, the push argument list and branch rule (with `util.git` stubbed), and the feature. In-process, no network.
- **Integration:** the push against a bare remote in `tmp_path`, the providers and the sync against the fake host server on `127.0.0.1`, the status and pending lines, and doctor.
- **e2e:** none. The existing end-to-end flow must keep passing without `review_requests`.

No test may reach a real git host or the internet. No existing test is weakened or removed.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0090-review-requests.md`, narrow the no-push rule where it is stated, and update the security docs.
  - ADR content:
    - design Decisions 1–10 with their rejected alternatives, the invariants, the risks and the migration;
    - the observations of the proposal's Why (user input of 2026-10-17 on `beads-orch-xfl` and `beads-orch-4tn5`, the note of 2026-10-18);
    - the narrowed rule word for word: "orch pushes nothing, except the branch of a unit that waits for human approval in a repo with `[repos.<db>.review_requests]`, through `gitops.push_review_branch`, fast-forward only, never a tag, never a base or release branch";
    - that must-do 6 for agents is unchanged, and that no saving is claimed;
    - the class assignments `repos.*.review_requests` → `policy` and `repos.*.review_requests.token` → `secret` (ADR-0086);
    - the candidate `beads-orch-4tn5`, REQ-460 to REQ-468, the modified requirement, and the open question on remote branch deletion.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0090` and the areas `gitops` and `security`. Do not edit `docs/decisions.md` (ADR-0074).
  - The no-push statements:
    - `AGENTS.md`: in the non-negotiable "The dispatcher never pushes …", add the review-branch exception with ADR-0090 after the ADR-0026 widening. In the project paragraph, change "It never pushes." to "It never pushes, except review branches where a repo enables pull or merge requests (ADR-0090)." Leave must-do 6 unchanged.
    - `docs/architecture.md`: every sentence that says orch never pushes names the ADR-0090 exception.
  - Security docs:
    - `docs/security/threat-model.md`: a trust row for the git host (provider API and remote) as a new boundary crossed only by `reviewreq.py` and `push_review_branch`. Amend the "Something gets published" row and the gate-backends paragraph (g), marking them "(amended by ADR-0090)".
    - `docs/security/dfd.md`: a section with the processes `reviewreq.py` and `push_review_branch`, the git host as an external element, and the flows ls-remote, push, open/update, approval read, and doctor `--live`.
    - `docs/security/risk-register.md`: R-194, R-195 and R-196 rated as in design Decision 10, all `Mitigate`, with the accepted publication of the unit's commits and summary named in R-195's notes.
    - `docs/security/security-requirements.md`: index lines in class `spec`:
      - REQ-460 to REQ-467, as `review-requests: <requirement name>`;
      - REQ-468, as `workspace-doctor: Doctor checks review-request access`;
      - a mapping paragraph (status **planned**) naming the tests of tasks 2–7.
  - Files: `docs/adr/0090-review-requests.md`, `AGENTS.md`, `docs/architecture.md`, `docs/security/threat-model.md`, `docs/security/dfd.md`, `docs/security/risk-register.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Configuration and registry

- [ ] 2.1 Add the provider registry and the `review_requests` configuration (REQ-460, REQ-461, REQ-462, design Decisions 2 and 3).
  - `hooks.py`:
    - `REVIEW_PROVIDERS`, `BUILTIN_REVIEW_PROVIDERS = frozenset({"github", "gitlab"})`;
    - `review_provider(name, *, builtin=False)` with the rules of `gate_backend`.
  - `reviewreq.py` (new):
    - `Provider`, `Ctx`, `Request` and `Approval` as in Decision 3;
    - `settings(db)`;
    - the feature `review-requests` (`keys=("repos.*.review_requests",)`, `since` the next minor version, `docs="docs/extending.md"`, `applies` = some repo's `require_approval` is not `False`, `configured` = some repo has the table).
  - `config.py`: `_check_review_requests(repos)` with the rules and messages of Decision 2, run at load and reload after plugins are loaded. `secrets.references` yields `(("repos.<db>.review_requests", "token"), ref)` for each repo, so `orch secret check/list`, the start log and `child_env_drop` cover the tokens. A literal `token` fails.
  - `confkeys.py`: `repos.*.review_requests` class `policy` and `repos.*.review_requests.token` class `secret` with `secret=True`.
  - Files: `src/beads_orch/hooks.py`, `src/beads_orch/reviewreq.py`, `src/beads_orch/config.py`, `src/beads_orch/secrets.py`, `src/beads_orch/confkeys.py`, `tests/unit/test_reviewreq_config.py`, `tests/unit/test_feature_registry.py`, `tests/unit/test_secrets.py`.
  - Verify (unit):
    - REQ-460's scenarios as `test_req460_…`;
    - REQ-461's as `test_req461_…`, the plugin case with a provider class registered in-process;
    - REQ-462's "Literal token" as `test_req462_…`, plus the `child_env_drop` case for an `env` reference.
    - The layered-catalog tests keep passing.
  - Gate: `python -m pytest -q tests/unit/test_reviewreq_config.py tests/unit/test_feature_registry.py tests/unit/test_secrets.py tests/unit/test_req_layered_catalog.py`

## 3. The fake host

- [ ] 3.1 Add the fake GitHub/GitLab server (design Decision 9).
  - `tests/fakes/review_host.py`:
    - `ReviewHost(kind)` runs a `ThreadingHTTPServer` on `127.0.0.1:0` in a thread, and works as a context manager.
    - It implements the endpoints of Decision 3 over an in-memory store.
    - Helpers: `add_review(number, login, state, commit)`, `approve(iid, login)`, `set_permission(push: bool)`, `fail(status | "timeout")`, `oversize()`, `malformed()` and `foreign_url()`.
    - `requests` records each request's method, path, query and headers.
  - Files: `tests/fakes/review_host.py`, `tests/integration/test_fake_review_host.py`.
  - Verify (integration):
    - a pull request round trip (open, find, update, reviews) and a merge request round trip (open, find, update, approvals);
    - the permission switch;
    - each failure mode;
    - the request log.
  - Gate: `python -m pytest -q tests/integration/test_fake_review_host.py`

## 4. Providers and HTTP

- [ ] 4.1 Add `http_json` and the GitHub and GitLab providers (REQ-462, REQ-466, design Decisions 3 and 6).
  - `reviewreq.py`:
    - `http_json(ctx, method, path, body=None)`: urllib, `Authorization: Bearer <token>` resolved per call, 30 s timeout, 1 MiB cap, no redirect to another host, JSON only.
    - Fixed failure reasons, and log lines without bodies, query values or the token.
    - `validate_request` and `validate_approval` with the bounds of Decision 6, including the URL host rule. A dropped field is logged by name.
    - Register `github` and `gitlab` with `builtin=True`.
  - Files: `src/beads_orch/reviewreq.py`, `tests/unit/test_reviewreq_validate.py`, `tests/integration/test_reviewreq_providers.py`.
  - Verify:
    - (unit) the validation rules, with one case per bound;
    - (integration) both providers against the fake host: find, open, update, approval and access.
    - REQ-466's scenarios as `test_req466_…`.
    - REQ-462's "Token stays out of the log" as `test_req462_…`: the fake host's request log shows the header, and the captured log has no token.
  - Gate: `python -m pytest -q tests/unit/test_reviewreq_validate.py tests/integration/test_reviewreq_providers.py`

## 5. The push

- [ ] 5.1 Add `gitops.push_review_branch` (REQ-463, design Decision 4).
  - `gitops.py`:
    - the branch rule, the published-base check with `git ls-remote` and `git merge-base --is-ancestor`, the fixed push argument list with `GIT_TERMINAL_PROMPT=0`, and the porcelain outcome;
    - return `PushResult(ok: bool, reason: str | None)`.
    - No other module runs `git push`. A unit test greps `src/beads_orch` for `"push"` as a git argument outside this function.
  - Files: `src/beads_orch/gitops.py`, `tests/unit/test_review_push_rules.py`, `tests/integration/test_review_push.py`.
  - Verify:
    - (unit) the branch rule for a base, release, unprefixed, `-`-leading and label-prefixed branch; the exact argument list.
    - (integration) every scenario of REQ-463 as `test_req463_…`, with a temporary repo and a bare remote. After each case, the test compares `git for-each-ref` of the remote, tags included, before and after.
  - Gate: `python -m pytest -q tests/unit/test_review_push_rules.py tests/integration/test_review_push.py`

## 6. The sync in the loop

- [ ] 6.1 Keep one request per waiting unit in step (REQ-464, REQ-467, design Decisions 5 and 7).
  - `reviewreq.sync_unit(db, i, s)`: steps 1–4 of Decision 5, with the state field `review_request`, the title and body rules, `body_sha`, and error handling with one notification per unit and reason.
  - `loop._sync_review_requests(s)` runs after `_summarize_waiting` and before `_merge_pending_ready`, only for repos with the table and units that merge into the base branch. It saves state once per pass when something changed.
  - `cli.py`: `orch status` and `orch pending` show `request <url>` or `request #<n>`, and a stored error with its time, cleaned.
  - Files: `src/beads_orch/reviewreq.py`, `src/beads_orch/loop.py`, `src/beads_orch/cli.py`, `tests/unit/test_reviewreq_body.py`, `tests/integration/test_review_requests_sync.py`.
  - Verify:
    - (unit) the body and title (cleaning, labels, the 60 000-character cut, `body_sha`).
    - (integration) every scenario of REQ-464 and REQ-467 as `test_req464_…` and `test_req467_…`, with the fake bd, the fake host and a bare remote.
    - No request runs for a repo without the table: the fake host's log is empty.
  - Gate: `python -m pytest -q tests/unit/test_reviewreq_body.py tests/integration/test_review_requests_sync.py tests/integration/test_req_approval_show.py`

- [ ] 6.2 Read the approval back (REQ-465, design Decision 6).
  - `reviewreq.read_approval(db, i, s)`: with `approvers` set, it records the approval as `orch approve` does, with `by = "<provider>:<login>"`, under the rules of Decision 6. It logs one line and sends one `info` notification, and never overwrites an approval for the same tip.
  - `orch pending` shows a listed approver's later "changes requested".
  - Files: `src/beads_orch/reviewreq.py`, `src/beads_orch/cli.py`, `tests/unit/test_reviewreq_approval.py`, `tests/integration/test_review_requests_approval.py`.
  - Verify:
    - (unit) the approval rule for each combination of head, approver list and changes requested.
    - (integration) every scenario of REQ-465 as `test_req465_…`. "Listed approver" goes through the next pass to a merge into the local base with the existing merge gate. The bare remote's base branch is unchanged after that merge.
  - Gate: `python -m pytest -q tests/unit/test_reviewreq_approval.py tests/integration/test_review_requests_approval.py tests/integration/test_approve_records.py`

## 7. Doctor

- [ ] 7.1 Add the doctor check `review-requests` (REQ-468 and modified "The built-in opt-in features are registered").
  - `doctor.py` registers a repo check `review-requests` as in design Decision 8:
    - local checks by default;
    - `git ls-remote` and `provider.access` only with `--live`, with a 60 s timeout each;
    - no push.
  - Files: `src/beads_orch/doctor.py`, `tests/integration/test_doctor_checks.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify:
    - (integration) the scenarios of REQ-468 as `test_req468_…`, with the fake host and a bare remote.
    - (unit) the new scenarios "Review requests not configured" and "Review requests without human approval" of the modified feature requirement; the existing scenarios still pass.
  - Gate: `python -m pytest -q tests/integration/test_doctor_checks.py tests/unit/test_doctor_config_coverage.py tests/unit/test_doctor_registry.py`

## 8. Docs and changelog

- [ ] 8.1 Update the docs.
  - `docs/architecture.md`:
    - the module map lists `reviewreq.py`;
    - the security model names the git host as a trust boundary and the provider token as a secret.
  - `docs/extending.md`: a section "Review providers" covering:
    - the configuration, with an example for GitHub and for GitLab;
    - the `Provider` interface and the `Ctx.call` rule, and that a provider never pushes;
    - the push rules and the published-base check;
    - the approval rule and the approvers list;
    - how to register a plugin provider.
  - `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: a commented `[repos.<db>.review_requests]` example. The generated configuration reference picks it up.
  - `changelog.d/+review-requests.added.md`: "orch can push a waiting unit's branch and open a pull request (GitHub) or merge request (GitLab) with the review summary, configured per repo in `[repos.<db>.review_requests]`; an approval there by a listed approver at the same commit counts like `orch approve`, and `orch doctor` checks the access (ADR-0090)."
  - Files: the docs, the templates and the fragment above.
  - Verify:
    - (unit) the docs-site, docs-gates, docs-reference and workspace-template checks pass;
    - after the repo's gate setup, `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_gates.py tests/unit/test_docs_reference.py tests/integration/test_workspace_template.py`

## 9. Integration

- [ ] 9.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate review-requests --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–7. Also check that no test reaches a host other than `127.0.0.1`: every provider test uses the fake host, and every push uses a bare remote in `tmp_path`.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate review-requests --strict`

## Workflow follow-up

- Ask the human first whether this workspace should use review requests at all. Before any push to the real remote, ask for the provider, project, remote, a token stored with `orch secret set`, and the approver logins (must-do 6: outward-facing).
- After the release that ships this change, a restart of `orch run` on it, and the human's go-ahead, add to this workspace's `orch.toml` the values the human gave:

  ```toml
  [repos.beads-orch.review_requests]
  provider = "github"
  project = "<owner>/<name>"
  token = { secret = "<name>" }
  approvers = ["<login>"]
  ```

  Then check that `orch doctor --live` reports the `review-requests` line `ok`, and that `config-coverage` no longer warns about `review-requests`.
- At the first unit that waits for approval afterwards, check that:
  - exactly one pull request was opened from its branch into the base branch, with the summary and the tip;
  - `git ls-remote` shows no changed base branch and no tag;
  - an approval by a listed login is recorded and merged locally at the next pass.

  Record each mismatch with the fake host in the follow-up ticket and file a fix.
- Count, over 14 days from the log, the provider requests per pass and the failures by reason, and record the numbers in the follow-up ticket. If requests per hour approach the host's rate limit, file a candidate for a poll interval.
