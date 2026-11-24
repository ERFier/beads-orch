# Proposal

## Why

- **Reviews loop for many rounds and end in limit stops.** Since the console log starts (2026-10-28): 1,311 tickets went to review, 475 (36 %) got at least one change request, 216 needed two or three rounds, 4 needed five or six (`beads-orch-cx32s`, `-fa3z0`, `-f4b5`), and 13 ended in a review limit stop (`needs-human`).
- **Every finding blocks, and the LLM's wording decides which.** Since 2026-11-12 (`orch metrics`, table "review findings"): codex-terra 289 runs / 288 findings / 56 late (19 %), claude-opus 84 / 154 / 0, codex 57 / 29 / 2. orch turns every entry of `findings` into a `changes_requested` round; the bundled `reviewer.md` itself calls a duplicated test or a test in too high a tier "a blocking finding", and docs points block too. Example: rounds 6 and 7 of `beads-orch-cx32s` were blocked only by test-structure findings after the code was complete.
- **The human decided (2026-11-23, candidate `beads-orch-xbyn6`):** (1) every review round reviews the whole diff against the whole ticket, as today, and quality is not traded for speed; (2) findings get severity levels, and a configurable acceptance policy is applied deterministically by orch, not by an LLM: the reviewer classifies, orch decides; (3) the reviewer writes a structured review against a published, versioned JSON schema that orch parses and acts on.
- No saving in time, process starts or test count is claimed. Fewer review rounds and limit stops are a hypothesis; the Workflow follow-up measures them over two weeks after the release and compares them with the numbers above.

Candidates: beads-orch-xbyn6

Coverage: beads-orch-xbyn6 full

## What Changes

- **Versioned review result schema (new capability `review-policy`, REQ-773, REQ-774).** A review result with `"review_schema": 1` holds findings with `id`, `file` (`path` or `path:line`), `category` (one of `correctness`, `security`, `acceptance-criterion`, `test-failure`, `test-coverage`, `test-structure`, `design-fit`, `scope`, `docs`, `conventions`), `severity` (`blocker`, `major`, `minor`, `info`), `issue`, `fix`, the checklist items it `covers` and the existing `late` flag. The checklist keeps one entry per acceptance criterion, spec scenario or requirement id and changed file. orch validates it in `core/reviewresult.py` as untrusted data: unknown fields are ignored, a schema violation is a failed review run with the reason in the history, and nothing is parsed from free text. A result without `review_schema` (custom prompts, older tools) is decided by its `status` as today; its findings count as `unclassified`.
- **Acceptance policy in `orch.toml` (REQ-775).** New per-repo table `[repos.<db>.review_policy]` (trust class `policy`, workspace only) with built-in defaults: `block` and `follow_up` (lists of `category:severity` patterns, `*` as wildcard), `follow_up_as` (`"bug"` or `"candidate"`) and `max_follow_ups` (0 to 50). A finding matched by `block` blocks; else one matched by `follow_up` becomes a follow-up; else it is a note. A `blocker` always blocks, whatever the policy. Defaults: `correctness`, `acceptance-criterion` and `test-failure` findings block at every severity, every `blocker` and `major` blocks, `minor` becomes a follow-up, `info` a note.
- **orch decides (REQ-776).** For a code review, a security review and a change security review, orch computes `changes_requested` (at least one blocking finding) or `approved` (none) from the findings and the policy; the reviewer's `status` is advisory and an overruled one is logged and journaled. The implementer's `## Findings you must address`, the next round's earlier-findings section and the change security review's planning ticket hold only the blocking findings.
- **Non-blocking findings are kept (REQ-777).** When a round approves, orch files each follow-up finding once as a ticket without a role (type `bug`, or an `openspec-candidate` task when `follow_up_as = "candidate"`), label `review-follow-up`, priority 3, linked `discovered-from` the reviewed ticket, at most `max_follow_ups` per review; noted findings and the ones over the cap stay in the review ticket's note. A `changes_requested` round files nothing: the next round reports the whole diff again.
- **Visibility (REQ-778, REQ-779).** Every round, orch appends to the review ticket a note with each finding's category, severity and action, and keeps the last ten rounds in the ticket record field `review_log`. `orch status` and `orch pending` show the last round of a ticket: findings by category and severity and the blocking ones. The journal's review lines gain `findings_by` and `blocking`; `orch metrics` "review findings" gains the columns `blocking` and `non-blocking` per tool, beside `late`.
- **Limit stops on facts (REQ-780).** At the review-round limit, the `needs-human` reason lists the remaining blocking findings by id, category, severity and file.
- **Prompts (REQ-781, MODIFIED "Every review is complete").** `reviewer.md`, `security-review.md` and `change-security-review.md` ask for the schema, define the categories and severities, map the security ratings (Critical and High to `blocker`, Medium to `major`, Low to `minor`, Info to `info`) and no longer say which findings "are blocking"; that is policy. Their first lines stay, so the fake agent still recognises them; the fake agent writes schema results and keeps one legacy branch.
- **Docs.** ADR-0188 (amends ADR-0036 D1, ADR-0165 D6, ADR-0178 D3); guide page `docs/guide/how/review-policy.md` (new) and feature `review-policy`; `docs/guide/how/review.md`, `docs/reference/configuration.md`, `docs/agents/reviewer.md`, `docs/agents/security-reviewer.md`; changelog fragments.

New:
- `orch.toml`: `[repos.<db>.review_policy]` with `block`, `follow_up`, `follow_up_as`, `max_follow_ups`;
- result-file field `review_schema` and finding fields `category`, `severity`, `covers` (all optional; results without them keep working);
- ticket record field `review_log` (optional; older records load without it); journal fields `findings_by`, `blocking`, `verdict_overruled` on review lines (older lines count as before);
- label `review-follow-up`; feature `review-policy`;
- requirement ids REQ-773 to REQ-781.

No CLI command, hook event, metadata key or dependency is added. `general.max_review_rounds` is unchanged.

Out of scope:
- A policy that changes by round (for example "test-structure stops blocking from round 3"): it would trade quality for speed in later rounds, against the human's decision 1 (design Decision 10).
- A human "accept at the limit with follow-ups" command: at the limit the human decides on the listed facts with the existing tools (design Decision 10).
- Routing reviewers by their late rate: `orch metrics` reports it; a routing rule is a later candidate.
- Reviewing less than the whole diff, or changing how rounds are counted.

## Capabilities

### New Capabilities

- `review-policy`: REQ-773 (schema), REQ-774 (results without the schema), REQ-775 (the policy keys), REQ-776 (orch decides), REQ-777 (follow-ups and notes), REQ-778 (rounds are visible).

### Modified Capabilities

- `run-metrics`: ADDED REQ-779 (blocking and non-blocking findings per tool).
- `escalation`: ADDED REQ-780 (the limit stop lists the blocking findings).
- `agent-prompt-rules`: ADDED REQ-781 (prompts ask for the classification); MODIFIED "Every review is complete" (non-blocking findings go into `findings`, classified; the result format gains the schema).
- `change-security-review`: MODIFIED "Findings become planned tickets inside the change" (REQ-709: the planning ticket holds the blocking findings).

## Impact

- **Runtime code:** `core/reviewresult.py` (schema, validation, policy function), `app/kinds/review.py` (decision, findings text, follow-ups, notes, `review_log`, limit reason, change security review), `app/agents.py` (journal fields), `platform/config.py` and `platform/confkeys.py` (policy keys), `platform/journal.py`, `app/cli/metrics.py`, `app/cli/approve.py` and the `orch status` renderer, `core/units.py` (`review_log`), `services/readmodel.py` if the status view reads the record there.
- **Prompts:** `reviewer.md`, `security-review.md`, `change-security-review.md`; first lines unchanged. `tests/fakes/agent`.
- **Invariants:** no push, branch moves only through `merge_into`, hooks never stop the loop: untouched. Agent output stays untrusted: the schema is validated, finding text reaches tickets only as data, follow-up tickets get no role, so nothing an agent writes is dispatched without a ranking or a human.
- **Workspaces:** on upgrade, reviews with the bundled prompts approve when only `minor` or `info` findings remain and file them as follow-ups; a workspace that wants today's behaviour sets `block = ["*:*"]`. A workspace with its own review prompt keeps today's behaviour until it adds the schema. Described in a `changed` fragment and ADR-0188.
