# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-773 to REQ-781; the MODIFIED requirements keep their names and ids ("Every review is complete" in `agent-prompt-rules`, REQ-709 in `change-security-review`);
- ADR number ADR-0188; no new risk id.

Where the tests go:
- **Unit:** the schema parser, the legacy mapping, the policy function and its defaults, the config validation and trust class, the findings text, the follow-up keys, titles and descriptions, the limit reason, the record field, the status line, the metrics rows, the prompt texts (pure functions, prepared state, no process).
- **Integration:** the review path with the fake `bd` (decision, notes, follow-up tickets, `review_log`, journal line, change security review planning ticket), `orch status`/`orch pending`/`orch metrics` as commands, the fake agent's review modes.
- **E2E:** only the loop flow no lower tier shows: a ticket whose review reports only minor findings is approved, merged and leaves one follow-up ticket. Extend `tests/e2e/test_review_earlier_findings.py`; no new e2e module.

No test may call a real model or a real `bd`. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data. No existing test is weakened or removed; tests that assert today's review decision keep passing through the legacy path (REQ-774) or are moved to the schema with the same assertion.

Task 2.1 comes first among the code tasks; 2.2 depends on it. Tasks 3.1 and 5.1 depend on 2.1 and 2.2. Tasks 3.2, 3.3, 3.4 and 4.1 depend on 3.1. Task 4.2 depends on 3.1. Task 6.1 depends on 3.2 and 5.1. Task 7.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0188-review-severity-policy.md` and the requirement index.
  - The ADR records design Decisions 1–11 with their rejected alternatives, the invariants (agent output untrusted: closed value sets, escaped finding text, follow-ups without role; the policy key is trust class `policy`; no push, `merge_into` and hooks untouched), the risks, the facts of the proposal's Why and the human decisions of 2026-11-23 (candidate `beads-orch-xbyn6`), REQ-773 to REQ-781 and the MODIFIED requirements, the migration (custom review prompts keep today's behaviour until they add the schema; `block = ["*:*"]` restores "every finding blocks" for the bundled prompts), and that no saving is claimed.
  - Header: "Amends: ADR-0036 D1; ADR-0165 D6; ADR-0178 D3". Add a dated amendment note to each amended ADR naming ADR-0188 and the decision; regenerate `docs/adr/index.md` with `python scripts/adr_index.py`.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0188` and the areas `review`, `config`.
  - `docs/security/requirements/README.md`: index rows for REQ-773 to REQ-781 (class `spec`, capability: requirement name) in id order after the last row present.
  - Files: `docs/adr/0188-review-severity-policy.md`, `docs/adr/0036-review-quality.md`, `docs/adr/0165-change-security-review.md`, `docs/adr/0178-review-sees-earlier-findings.md`, `docs/adr/index.md`, `docs/security/requirements/README.md`.
  - Verify (unit): the requirement-index, ADR-index and docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_adr_index.py tests/unit/test_docs_site.py`

## 2. Schema and policy

- [ ] 2.1 The review schema and the legacy mapping (REQ-773, REQ-774).
  - `src/beads_orch/core/reviewresult.py`: the closed sets `CATEGORIES`, `SEVERITIES` with their one-line definitions (design Decision 3); frozen `Finding` (`id`, `file`, `category`, `severity`, `issue`, `fix`, `covers`, `late`); `parse(res) -> Review | Invalid` per design Decisions 1 and 2 (bounds: 200 findings, ids of 1 to 20 characters, 20 `covers`, text cut to 2,000 characters; the invalid reason names the finding id or index and the field, never its text). `finding_counts` and `checklist` keep their behaviour.
  - Tests: unit `test_req773_…` and `test_req774_…` for every scenario, in `tests/unit/test_review_result.py`.
  - Files: `src/beads_orch/core/reviewresult.py`, `tests/unit/test_review_result.py`.
  - Verify (unit): every scenario of REQ-773 and REQ-774; the existing checklist and count tests unchanged.
  - Gate: `python -m pytest -q tests/unit/test_review_result.py`

- [ ] 2.2 The policy keys, the policy function and the feature (REQ-775).
  - `src/beads_orch/core/reviewresult.py`: `Policy` (frozen) and `decide(findings, policy) -> Decision` per design Decision 4 (the `blocker` floor, then `block`, then `follow_up`, else note; per finding its action, overall `approved` or `changes_requested`); `DEFAULT_POLICY`.
  - `src/beads_orch/platform/confkeys.py` and `src/beads_orch/platform/config.py`: `repos.*.review_policy.block`, `.follow_up`, `.follow_up_as`, `.max_follow_ups`, trust class `policy`, defaults of design Decision 4, validation with an error naming the repo, the key and the bad value; one accessor returning the repo's `Policy`.
  - Register the feature `review-policy` beside `review` in `src/beads_orch/app/kinds/common.py` (`default_on=True`, docs `docs/guide/how/review-policy.md`, tunes the four keys, prompts `reviewer.md`, `security-review.md`, `change-security-review.md`).
  - `docs/guide/how/review-policy.md` (new, mechanism-guide form): what the reviewer classifies, what orch decides, the defaults, follow-ups and notes, what `orch status`, `orch pending` and `orch metrics` show, how to restore "every finding blocks"; links ADR-0188 and the `review-policy` spec. `docs/reference/configuration.md`: the table `[repos.<db>.review_policy]` under "Per-repo tables". `docs/guide/how/review.md`: one paragraph and a link to the new page; its "What you see" names the round line.
  - Tests: unit `test_req775_…` (defaults, a set key replaces its default, every invalid case, the repo-scope refusal) in `tests/unit/test_config_review_policy.py` (new); unit tests of `decide` in `tests/unit/test_review_result.py`, among them the candidate's done-when cases: only `test-structure/minor` findings under the default policy give `approved` with every finding `follow-up`, and with `block = ["test-structure:*"]` give `changes_requested`.
  - Files: `src/beads_orch/core/reviewresult.py`, `src/beads_orch/platform/confkeys.py`, `src/beads_orch/platform/config.py`, `src/beads_orch/app/kinds/common.py`, `docs/guide/how/review-policy.md`, `docs/guide/how/review.md`, `docs/reference/configuration.md`, `tests/unit/test_config_review_policy.py`, `tests/unit/test_review_result.py`.
  - Verify (unit): every scenario of REQ-775; the mechanism-guide, config-coverage and docs-site checks pass with the new feature, keys and page (no exemption added).
  - Gate: `python -m pytest -q tests/unit/test_config_review_policy.py tests/unit/test_review_result.py tests/unit/test_mechanism_guide.py tests/unit/test_confkeys_defaults.py tests/unit/test_docs_site.py`

## 3. The review path

- [ ] 3.1 orch decides code and security reviews (REQ-776; the journal and note parts of REQ-778).
  - `src/beads_orch/app/kinds/review.py::_process_review`: parse (a schema violation is the failed run of design Decision 1, history `Attempt with <role>: review result invalid: <reason>`), decide with the repo's policy, act on the computed decision; the overrule log line and `verdict_overruled`; `st_impl["findings"]`/`["review_findings"]` from the blocking findings only, one line each `- [<id> <category>/<severity>] <file>: <issue> → <fix>`; the round note on the review ticket (design Decision 7, at most 50 lines) before closing it; new threats filed as today.
  - `src/beads_orch/app/agents.py` and `src/beads_orch/platform/journal.py`: `findings_by`, `blocking` and `verdict_overruled` on review lines (bounded: at most 44 keys in `findings_by`).
  - Tests: unit `test_req776_…` for the findings text and the overrule decision; integration `test_req776_…` and `test_req778_…` (note, journal line) with the fake `bd` in `tests/integration/test_review_record.py`; the existing review-flow tests keep passing through REQ-774.
  - Files: `src/beads_orch/app/kinds/review.py`, `src/beads_orch/app/agents.py`, `src/beads_orch/platform/journal.py`, `tests/unit/test_review_prompt.py` or `tests/unit/test_review_result.py`, `tests/integration/test_review_record.py`, `tests/unit/test_journal.py`.
  - Verify (unit, integration): the scenarios of REQ-776 except the change security review, the note and journal parts of REQ-778's "Round recorded".
  - Gate: `python -m pytest -q tests/unit/test_review_result.py tests/unit/test_review_prompt.py tests/unit/test_journal.py tests/integration/test_review_record.py tests/unit/test_review_earlier_findings_security.py`

- [ ] 3.2 Follow-ups and notes on approval (REQ-777).
  - `src/beads_orch/app/kinds/review.py` (a helper beside `_file_new_threats`): on an approved schema result, per design Decision 6, `ensure_ticket` with key `review-follow-up:<db>:<review ticket>:<finding id>`, no parent, no role, label `review-follow-up`, priority 3, title `Review follow-up: <category>/<severity> <file>` (cleaned, cut to 100 characters), description with the finding as one escaped JSON block (reuse the REQ-709 escaped-block helper of `services/changesecurity.py`), the `discovered-from` link as `orch backlog` makes it, type by `follow_up_as`; cap `max_follow_ups`; the log line; every step catches and logs its error and never stops the approval.
  - `docs/reference/labels.md`: the row for `review-follow-up`; `tests/unit/test_docs_labels.py` known sites only if its scan needs the new call site.
  - Tests: unit `test_req777_…` for key, title, description and the hostile-text case; integration `test_req777_…` with the fake `bd` (two follow-ups, rerun files none, cap and notes, `candidate` type, changes requested files none) in `tests/integration/test_review_record.py`.
  - Files: `src/beads_orch/app/kinds/review.py`, `docs/reference/labels.md`, `tests/unit/test_review_result.py`, `tests/integration/test_review_record.py`, `tests/unit/test_docs_labels.py` (only if needed).
  - Verify (unit, integration): every scenario of REQ-777; the labels page check passes.
  - Gate: `python -m pytest -q tests/unit/test_review_result.py tests/integration/test_review_record.py tests/unit/test_docs_labels.py`

- [ ] 3.3 The change security review decides by the policy (REQ-776, MODIFIED REQ-709).
  - `src/beads_orch/app/kinds/review.py::_handle_change_review` and `_run_change_review`: parse and decide as in 3.1; a schema violation counts as a failed attempt as an invalid status does today; the planning ticket's JSON block holds only the blocking findings; on approval the follow-ups of 3.2 with the review ticket as the `discovered-from` target; the round note.
  - Tests: integration `test_req709_…` (the new scenario, the kept ones unchanged) and `test_req776_…` for the change review in `tests/integration/test_change_security_review.py`.
  - Files: `src/beads_orch/app/kinds/review.py`, `src/beads_orch/services/changesecurity.py` (only if the block helper needs a parameter), `tests/integration/test_change_security_review.py`.
  - Verify (integration): every scenario of MODIFIED REQ-709; the existing change security review tests unchanged.
  - Gate: `python -m pytest -q tests/integration/test_change_security_review.py tests/unit/test_change_security_review.py tests/integration/test_change_security_review_security.py`

- [ ] 3.4 The limit stop lists the blocking findings (REQ-780).
  - `src/beads_orch/core/reviewresult.py`: `blocking_suffix(findings) -> str` (`; blocking: <id> <category>/<severity> <file>, …`, at most 20, `and <n> more`, no finding text, `file` cleaned and cut to 200 characters); `src/beads_orch/app/kinds/review.py`: append it to the reason of `review>needs-human:rounds used up` (and its triage question) and to the change security review's hold.
  - Tests: unit `test_req780_…` for both scenarios; integration in `tests/integration/test_req_needs_human_triage_flow.py` only if the stop reason there is asserted literally (extend, do not copy).
  - Files: `src/beads_orch/core/reviewresult.py`, `src/beads_orch/app/kinds/review.py`, `tests/unit/test_review_result.py`, `tests/integration/test_req_needs_human_triage_flow.py` (only if needed).
  - Verify (unit): every scenario of REQ-780; the existing escalation scenarios unchanged.
  - Gate: `python -m pytest -q tests/unit/test_review_result.py tests/integration/test_req_needs_human_triage_flow.py tests/unit/test_flowengine.py`

## 4. Visibility

- [ ] 4.1 `review_log` and the status line (REQ-778).
  - `src/beads_orch/core/units.py`: optional ticket record field `review_log` (at most ten rounds, tolerant loading of older records); `src/beads_orch/app/kinds/review.py`: append the round in 3.1's decision path; `orch status` and `orch pending` (`src/beads_orch/app/cli/approve.py` and the status renderer): the line `review round <n>: <total> findings, <b> blocking (<category>/<severity> ×<k>, …)`.
  - Tests: unit `test_req778_…` (record round trip, older record, status line text); integration for `orch status` in `tests/integration/test_req_status_text.py`.
  - Files: `src/beads_orch/core/units.py`, `src/beads_orch/store/tickets.py` (only if the record codec lists fields), `src/beads_orch/app/kinds/review.py`, `src/beads_orch/app/cli/approve.py`, the module that renders `orch status`, `tests/unit/test_status_listing.py`, `tests/integration/test_req_status_text.py`, `tests/integration/test_req_shared_record.py`.
  - Verify (unit, integration): every scenario of REQ-778.
  - Gate: `python -m pytest -q tests/unit/test_status_listing.py tests/integration/test_req_status_text.py tests/integration/test_req_shared_record.py`

- [ ] 4.2 `orch metrics` blocking and non-blocking columns (REQ-779).
  - `src/beads_orch/core/reviewresult.py::review_rows` and `src/beads_orch/app/cli/metrics.py`: the columns `blocking` and `non-blocking`, an older line counting all its findings as blocking; the CSV columns.
  - Tests: unit `test_req779_…` for both scenarios in `tests/unit/test_review_result.py`; the CSV columns in the existing metrics integration test.
  - Files: `src/beads_orch/core/reviewresult.py`, `src/beads_orch/app/cli/metrics.py`, `tests/unit/test_review_result.py`, `tests/integration/test_req_metrics.py`.
  - Verify (unit, integration): every scenario of REQ-779; the existing metrics scenarios unchanged.
  - Gate: `python -m pytest -q tests/unit/test_review_result.py tests/integration/test_req_metrics.py`

## 5. Prompts

- [ ] 5.1 The review prompts classify, the fake agent writes the schema (REQ-781, MODIFIED "Every review is complete").
  - `src/beads_orch/prompts/reviewer.md`, `security-review.md`, `change-security-review.md` per design Decision 9; first lines unchanged; no "is a blocking finding" or "`changes_requested` for …" rule left.
  - `tests/fakes/agent`: schema results for the code reviewer and both security reviewers; `REVIEW: changes_requested` as `correctness/major`; new `REVIEW: minor`; `REVIEW: legacy` keeps today's string finding.
  - `docs/agents/reviewer.md`, `docs/agents/security-reviewer.md`: one bullet each on classifying instead of deciding.
  - Tests: unit `test_req781_…` and the MODIFIED scenarios in `tests/unit/test_req_prompt_rules.py` (the sets of `core/reviewresult.py` compared with each prompt's text); integration for the fake agent's modes in `tests/integration/test_fake_agent.py`; `tests/integration/test_prompts.py` first lines unchanged.
  - Files: the three bundled prompts, `tests/fakes/agent`, `docs/agents/reviewer.md`, `docs/agents/security-reviewer.md`, `tests/unit/test_req_prompt_rules.py`, `tests/integration/test_fake_agent.py`.
  - Verify (unit, integration): every scenario of REQ-781 and the MODIFIED requirement; the prompt budget check passes.
  - Gate: `python -m pytest -q tests/unit/test_req_prompt_rules.py tests/unit/test_prompts.py tests/integration/test_prompts.py tests/integration/test_fake_agent.py tests/unit/test_prompt_budget.py`

## 6. End to end and changelog

- [ ] 6.1 A review with only minor findings approves and files a follow-up (e2e), and the changelog.
  - Extend `tests/e2e/test_review_earlier_findings.py`: a ticket with `REVIEW: minor` is approved in round 1, merged, and leaves exactly one `review-follow-up` bug without a role linked `discovered-from` it; the existing `REVIEW: changes_requested` flow still takes two rounds.
  - Changelog: one `added` fragment (schema, policy table, follow-ups, status and metrics columns) and one `changed` fragment (bundled review prompts classify; orch decides; minor and info findings no longer block by default; `block = ["*:*"]` restores the old behaviour; custom prompts unchanged until they add the schema).
  - Files: `tests/e2e/test_review_earlier_findings.py`, `changelog.d/+<ticket>.added.md`, `changelog.d/+<ticket>.changed.md`.
  - Verify (e2e): the flow above with the fakes.
  - Gate: `python -m pytest -q tests/e2e/test_review_earlier_findings.py`

## 7. Integration

- [ ] 7.1 Run the merge gate and validate the change.
  - Run `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate review-severity-policy --strict`; fix only what the change's own tasks broke.
  - Verify (all tiers): the full suite and the validation pass.
  - Gate: `ruff check . && ruff format --check . && mypy && pytest && openspec validate review-severity-policy --strict`

## 8. Workflow follow-up

- [ ] 8.1 Two weeks after the release that ships this change, report and compare with the proposal's Why (since 2026-10-28: 1,311 reviewed tickets, 475 with a change request, 216 with two or three rounds, 4 with five or six, 13 review limit stops; since 2026-11-12 late findings: codex-terra 56 of 288, claude-opus 0 of 154, codex 2 of 29):
  - the share of reviewed tickets that needed more than two review rounds, and the count of review limit stops;
  - blocking versus non-blocking findings and late findings per tool (`orch metrics`), and how often `verdict_overruled` was set;
  - the number of `review-follow-up` tickets filed and how many were closed or dropped;
  - any review that approved with a finding a human later judged blocking.
  - If limit stops stay, file a candidate (for example the accept-at-limit command of design Decision 10 or reviewer routing by late rate) instead of raising `max_review_rounds`. No `orch.toml` change is needed for this repo: the built-in defaults apply.
