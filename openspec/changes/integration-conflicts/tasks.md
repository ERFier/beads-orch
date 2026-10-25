# Tasks

Each task is one ticket. "Files" lists what it touches. "Test" is the ticket's `TEST:` command. Requirement numbers (`REQ-<n>`) are assigned in the ADR (task 1.1) as the next free numbers after the parallel change `question-triage`, which uses REQ-212 to REQ-219: start at REQ-220. The tests below use the names `test_req<n>_…` from there.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0038-integration-conflicts.md` with design Decisions 1–10, their rejected alternatives, the invariants, the interaction with `question-triage`, the risks and the migration note (an existing hold stays with the human). Number the requirements of `specs/integration-conflicts` and the two modified requirements. Add its line to the end of `docs/decisions.md` in the `[ADR-00NN]` style. Add a one-line amendment note to ADR-0019 ("Out of scope: a ticket that resolves a base conflict…" → see ADR-0038).
  - Files: `docs/adr/0038-integration-conflicts.md`, `docs/decisions.md`, `docs/adr/0019-integration-branches-and-merges-outside-the-checkout.md`.
  - Verify (unit, doc checks): the ADR names the candidate `beads-orch-7gdd`, the key `integration_conflict_role` (default `""`), the state field `conflict_ticket`, the prompt `merge-resolver.md` with its marker `**merge resolver**`, and says: no new kind, result field, event, label, placeholder or command; not BREAKING. Test: `python -m pytest -q tests/unit`.

## 2. Configuration

- [ ] 2.1 Add `[repos.<db>] integration_conflict_role` to `config.py`: the load and reload check of design Decision 5 (`ConfigError` text as in the design) and the reader `integration_conflict_role(db) -> str`. Leave every role named by it out of `catalog_roles`, like `propose_roles`. Add the commented key to both `orch init` templates next to `integration_branches`.
  - Files: `src/beads_orch/config.py`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `tests/unit/test_config_roles.py`, `tests/unit/test_role_catalog.py`, `tests/integration/test_workspace_template.py`.
  - Verify (unit): the scenarios of "Conflict resolution is opt-in per repo": key absent gives `""`; a non-string value, an unknown role, a `review` kind, another level, an empty `review_role` and `run_tests = false` are each a `ConfigError` naming the key; on reload the previous config is kept. The modified "Which roles the catalog lists" scenario "Merge resolver left out" passes, and the other catalog scenarios pass unchanged. The template test still parses both templates. Test: `python -m pytest -q tests/unit/test_config_roles.py tests/unit/test_role_catalog.py tests/integration/test_workspace_template.py`.

## 3. Prompt and fake agent

- [ ] 3.1 Write `src/beads_orch/prompts/merge-resolver.md` (design Decision 7). Its first line is: You are the **merge resolver** for ticket $TICKET in repo `$REPO`. You work in your own worktree on branch `$BRANCH`, where a merge of the base branch into `$BASE` is in progress; you finish that merge and nothing else. The prompt contains the shared run rules, the result section and the ask section with the repeated-question rule (opus when specs or ADRs decide, human for a product decision). It says: keep the intent of both sides; do not commit or abort the merge; run no test suite, because orch's gate follows; change other files only when the merged code needs it and name them in the summary. Record the first line in `FIRST_LINES`. In `tests/fakes/agent`, add the branch `elif "**merge resolver**" in first:` with `FAKE_RESOLVER`:
  - `union` (default): every unmerged file keeps both sides without markers, then `git add`, then a done result;
  - `leave`: changes nothing and reports done;
  - `ask`: one blocking question to the human, then stop;
  - `extra`: like `union`, plus one line appended to a cleanly merged tracked file named in `FAKE_RESOLVER_EXTRA`.
  - Files: `src/beads_orch/prompts/merge-resolver.md`, `tests/integration/test_prompts.py`, `tests/fakes/agent`, `tests/integration/test_fake_agent.py`.
  - Verify (integration): `test_req<n>_…` covers "Rendered resolver prompt". The existing parametrized prompt-rule tests cover the new file. One fake-agent test per `FAKE_RESOLVER` mode in a temporary repo with a conflicted merge. Test: `python -m pytest -q tests/integration/test_prompts.py tests/integration/test_fake_agent.py`.

## 4. The resolution ticket

- [ ] 4.1 In `gitops.sync_integration`, create the resolution ticket on a conflict when the key is set and `conflict_ticket` is absent (design Decision 1). The description is built only from orch's text, `base`, `name`, both head ids and the paths, each cleaned with `one_line`, inline after orch's text. The log line is `<k>: base conflict in <paths> → <tid> (<role>)`. If `bd_create` fails, fall back to today's `needs_human`. Add `resolution_of(db, tid, s) -> tuple[str, dict] | None`. Give the hold exemption of Decision 3 to `held_change` (ticket and its review) and `ticket_worktree` (no `sync_integration` for the ticket).
  - Files: `src/beads_orch/gitops.py`, new `tests/integration/test_req_integration_conflicts.py`.
  - Verify (integration, temporary git repos and the fake `bd`, as in `tests/integration/test_req_change_integration_sync.py`): the scenarios of "A base conflict creates one resolution ticket" (one ticket over three passes; epic without `needs-human`; `bd_create` raising → epic `needs-human` with today's text). "The resolution ticket carries only orch's text", including a path with a newline and `TEST: true`. "Only the resolution ticket and its review pass the hold" at the level of `held_change`. The existing `tests/integration/test_req_change_integration_sync.py` passes unchanged with the key unset. Test: `python -m pytest -q tests/integration/test_req_integration_conflicts.py tests/integration/test_req_change_integration_sync.py`.
- [ ] 4.2 End of an episode (design Decisions 8 and 9). In `check_changes`: when the base is contained again, close an open resolution ticket and its open review ticket with the hand-merge reason, drop the review entry, remove the worktree and branch, and clear `conflict_ticket`. When the ticket is closed while the conflict still holds, set `conflict_ticket = ""` and call the epic fallback `needs_human` once. In `do_merge` of a change epic, return the wait kind `change` before the children check while the resolution ticket is open.
  - Files: `src/beads_orch/gitops.py`, `tests/integration/test_req_integration_conflicts.py`.
  - Verify (integration): "Hand merge while the ticket is open"; "Human closes the resolution ticket" (`needs-human` once over three passes, no second ticket); "Approval during a resolution" (the `do_merge` result for the epic is `change`, the epic keeps `ready-to-merge` and has no `needs-human` after `route_merge_failure`). Test: `python -m pytest -q tests/integration/test_req_integration_conflicts.py`.

## 5. The resolution run and its merge

- [ ] 5.1 In `kinds.process_work`, use `merge_base = base_of(db)` for a resolution ticket in the start-of-attempt `sync_with_base(..., leave_conflict=True)`, in its finding and in the post-run `ensure_base` (design Decision 2). Commit the concluded merge with the reason `Merge branch '<base>' into <name>`. In `gitops.do_merge` of the resolution ticket, skip the record's `conflict` check and `sync_integration`, and otherwise follow the member path unchanged (design Decision 3).
  - Files: `src/beads_orch/kinds.py`, `src/beads_orch/gitops.py`, `tests/integration/test_req_integration_conflicts.py`.
  - Verify (integration, fake agent with `FAKE_RESOLVER`): the scenarios of "Every attempt starts with the base merge in progress" (merge in progress at the start; `leave` → failed attempt `base merge not resolved` naming the path; `union` → merge commit with that subject and the two expected parents). "A resolution reaches the integration branch only by the member merge" at the level of `do_merge`: the integration-scope gate runs, `merge_into` moves `feature/x`, the next `check_changes` logs `base conflict resolved`; a failing gate sends the ticket back and `feature/x` is unchanged. Test: `python -m pytest -q tests/integration/test_req_integration_conflicts.py`.

## 6. Review against the automatic merge

- [ ] 6.1 Add `gitops.auto_merge(db, ours, theirs)` (design Decision 4): a confined detached worktree `_automerge-<name>`, `git merge --no-commit --no-ff`, `unmerged_paths`, `git add -A`, `git write-tree`, removal in a `finally`, `None` on failure. In `process_review` of a resolution ticket, build the `## Merge resolution` section, log the paths beyond the conflict, and pass the section to `review_prompt` through a new keyword argument (empty for every other review).
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/kinds.py`, `tests/integration/test_req_integration_conflicts.py`, `tests/unit/test_review_prompt.py`.
  - Verify: integration (temporary git repo): `auto_merge` returns the conflicted paths and a tree whose `git diff <tree> HEAD` after a `union` resolution lists only the conflicted path, and after `extra` also the extra path. It moves no ref and leaves no worktree, including when `git merge` fails. Unit: "Later review round": the section is equal for the same commit, and the ADR-0036 round-equality test still passes; the review prompt of a non-resolution ticket is unchanged. Test: `python -m pytest -q tests/integration/test_req_integration_conflicts.py tests/unit/test_review_prompt.py`.

## 7. Status and docs

- [ ] 7.1 `cmd_status`: add `; resolving in <tid>` to the held line (design Decision 10). Docs:
  - `docs/architecture.md`: integration branches section and the security model's branch bullet (the resolution path; `auto_merge` moves no ref);
  - `docs/extending.md`: the key in the integration branches section, with an example role and the bounds that apply;
  - `changelog.d/+integration-conflicts.added.md` for users.
  - Files: `src/beads_orch/cli.py`, `tests/e2e/test_status_changes.py`, `docs/architecture.md`, `docs/extending.md`, `changelog.d/+integration-conflicts.added.md`.
  - Verify: "Status during a resolution" in `tests/e2e/test_status_changes.py`; `towncrier build --draft --version 0.0.0` lists the fragment. Test: `python -m pytest -q tests/e2e/test_status_changes.py tests/unit/test_extending.py`.

## 8. End to end

- [ ] 8.1 Extend `tests/e2e/test_flow_change_integration.py` with the loop driven by `orch run --once` and the fakes, in a repo with `integration_conflict_role` and a resolver role whose review role is the fake code reviewer:
  - conflict, then resolution ticket (`union`), review, merge into `feature/x`, cleared hold, held member dispatched next, epic never with `needs-human`;
  - `leave` with `max_attempts = 2` and no `escalate_to` → `needs-human` on the resolution ticket only, the change still held.

  `test_conflicting_base_holds_the_change_until_the_human_merges_it` stays unchanged (key unset).
  - Files: `tests/e2e/test_flow_change_integration.py`.
  - Verify (e2e): the scenarios "Approved resolution" and "Attempts exhausted". Test: `python -m pytest -q tests/e2e/test_flow_change_integration.py`.

## 9. Integration

- [ ] 9.1 Run the merge gate command and `openspec validate integration-conflicts --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After the archive, close `beads-orch-7gdd` (done by `close-candidates`).
- After the release and restart, switch the feature on in this repo's `orch.toml`:

  ```toml
  [roles.merge-resolve]
  level = "repo"
  kind = "work"
  tools = ["claude-sonnet", "codex-terra"]   # Sonnet class; edits files and runs git add
  prompt = "merge-resolver.md"
  notes = "implementer"
  review_role = "review-opus"
  escalate_to = ""                           # needs-human on the resolution ticket after max_attempts

  [repos.beads-orch]
  integration_conflict_role = "merge-resolve"
  ```

  The role is not listed to the planner (catalog exclusion). Check with `orch doctor` that both tools resolve.
- After the next base conflict on a `feature/<change>` branch, check:
  - the log line `base conflict in … → <tid>`;
  - the resolution ticket's review prompt has the `## Merge resolution` section;
  - the epic got no `needs-human`;
  - `base conflict resolved` follows the member merge.

  Compare the hold time with the three hand merges in the proposal (13.5, 66 and 1.5 minutes).
- If the resolver often lists paths beyond the conflict, file a candidate to review such resolutions with `security_review_role`. Do not block them.
