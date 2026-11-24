# Design

Amends: ADR-0036 D1 (a structured `severity` is adopted; non-blocking findings go into `findings`, classified, instead of `notes`), ADR-0165 D6 (the planning ticket holds only the findings the policy blocks), ADR-0178 D3 (a finding may carry `covers`; the journal and `orch metrics` also count blocking findings; the decision is orch's, not the result's `status`).

## Context

- **Today's decision is the reviewer's.** `app/kinds/review.py::_process_review` accepts a result whose `status` is `approved` or `changes_requested` and follows it. On `changes_requested` every entry of `findings` (a string or `{file, issue, fix}`) becomes a line of `st_impl["findings"]`, which the implementer gets as `## Findings you must address` and the next reviewer as `## Findings of the previous review round` (ADR-0178). `_handle_change_review` does the same for the change security review: `changes_requested` below `general.max_review_rounds` files a planning ticket with all findings (ADR-0165 D6, REQ-709).
- **The prompts decide what blocks.** `reviewer.md` says blocking findings go into `findings` and nits into `notes`, and names a duplicated test, a test in too high a tier and a test you can make fail "a blocking finding". `security-review.md` and `change-security-review.md` rate findings Critical to Info inside the `issue` text (`[High] …`) and say `changes_requested` for Medium or above. ADR-0036 D1 rejected a structured `severity` field because the round drip of 2026-10-23 was about completeness, not encoding.
- **What orch already reads.** `core/reviewresult.py` reads the optional `checklist` and `late` (ADR-0178 D3) and counts findings and late findings for the journal; `orch metrics` shows them per tool.
- **Config.** Per-repo tables live under `[repos.<db>]` (`docs/reference/configuration.md`, "Per-repo tables"); the trust class `policy` (workspace only) is for keys whose value becomes an approval (ADR-0086).

## Decisions

### Decision 1: A versioned review schema, validated in `core/reviewresult.py` (REQ-773)

A review result opts into the schema with `"review_schema": 1`. Then `findings` is a list of at most 200 objects, each with:

- `id`: a string of 1 to 20 characters, unique in the result;
- `file`: a string, a repo-relative path optionally followed by `:<line>`;
- `category` and `severity`: one of the closed sets of Decision 3;
- `issue`: a non-empty string; `fix`: a string;
- optional `covers`: a list of at most 20 checklist item strings; optional `late`: a boolean.

Unknown fields, top-level and per finding, are ignored. Text fields are cut to 2,000 characters after parsing. `status` must still be `approved` or `changes_requested`. A violation (wrong type, unknown category or severity, missing field, duplicate id, more than 200 findings) makes the run a failed review run, as an invalid `status` is today: the history gets `Attempt with <role>: review result invalid: <reason>`, where the reason names the finding id or index and the field, never its text, and the attempt counts toward `max_attempts`. One pure function `parse(res) -> Review | Invalid` returns frozen `Finding` values; nothing is read from `issue` or `notes`.

*Rejected:* reading the severity from the `issue` text (`[High] …`). That is free text an LLM words differently each time, which is the problem the candidate names.

### Decision 2: A result without the schema is decided as before (REQ-774)

A result without `review_schema` (a custom prompt, an older tool, the fake agent's legacy branch) is decided by its `status`, exactly as today; the policy is not applied to it. Its findings become `unclassified` findings with severity `blocker` and action `block` when the status is `changes_requested`, and severity `info` and action `note` when it is `approved`; a `changes_requested` result without findings gets one such blocking finding `the reviewer requested changes without findings; see the review notes`. So every journal line and status line has the same shape, legacy results file no follow-ups, and no workspace with its own prompt changes behaviour on upgrade. A `review_schema` other than 1 is a schema violation (Decision 1).

*Rejected:* giving legacy findings a default category and severity that the policy then judges (for example `unclassified/major`). That would change the decision of every custom prompt on upgrade without anyone choosing it.

### Decision 3: Closed sets of categories and severities

Categories: `correctness`, `security`, `acceptance-criterion`, `test-failure`, `test-coverage`, `test-structure`, `design-fit`, `scope`, `docs`, `conventions`; `unclassified` is reserved for Decision 2 and invalid in a schema result. Severities, from worst: `blocker` (the change is wrong, unsafe or fails its gate or a criterion), `major` (a real defect or a gap the ticket asks to close), `minor` (an improvement that does not change behaviour or coverage, such as a duplicated test case or a test one tier too high), `info` (a remark). The sets and their one-line definitions live in `core/reviewresult.py` and are rendered into the prompts' text by the prompt author, not by placeholders; a test compares the prompt text with the sets. Adding a value is a change of this contract.

*Rejected:* open, configurable category names. The policy, metrics and prompts would drift apart, and an agent could invent a category that no rule blocks.

### Decision 4: The policy is a per-repo table of patterns with defaults and a floor (REQ-775)

`[repos.<db>.review_policy]`, trust class `policy` (workspace scope only, like `repos.*.approval`, because it decides what may merge):

| Key | Default | Meaning |
| --- | --- | --- |
| `block` | `["correctness:*", "acceptance-criterion:*", "test-failure:*", "*:blocker", "*:major"]` | patterns whose findings block |
| `follow_up` | `["*:minor"]` | patterns whose findings become follow-ups when they do not block |
| `follow_up_as` | `"bug"` | `"bug"` or `"candidate"`: what a follow-up becomes |
| `max_follow_ups` | `10` | 0 to 50: follow-ups filed per review; the rest become notes |

A pattern is `<category>:<severity>`, each side a value of Decision 3 or `*`. Evaluation, per finding: `blocker` always blocks (the floor, not configurable); else a `block` match blocks; else a `follow_up` match is a follow-up; else it is a note. Each key set in a repo replaces its default as a whole (leaves replace, ADR-0086). An unknown category or severity, a malformed pattern, an unknown `follow_up_as` or an out-of-range `max_follow_ups` fails the config load naming the repo and the key. One pure function `decide(findings, policy) -> Decision` returns per finding its action (`block`, `follow-up`, `note`) and the overall `changes_requested` or `approved`.

The default follows the candidate's example ("correctness/security/test-failure always block; test-structure minor never blocks") with one difference: `security` blocks from `major`, matching the security prompts' "Medium or above" that the security severity map (Decision 9) turns into `major`; a Low security rating stays a follow-up as today it is non-blocking. A workspace that wants every finding to block sets `block = ["*:*"]`.

*Rejected:* a matrix table `[repos.<db>.review_policy.<category>] <severity> = "<action>"`. Forty cells per repo, and a missing cell needs its own default anyway. *Rejected:* a fully configurable floor. A workspace could then let a `blocker` merge silently; the floor keeps "the reviewer says the change is wrong" binding.

### Decision 5: orch computes the decision for all three review kinds (REQ-776)

After parsing (Decisions 1–2) and deciding (Decision 4), orch acts on the computed decision in `_process_review` (code and per-ticket security review) and `_handle_change_review` (change security review); the reviewer's `status` is advisory. When they differ, orch logs `<rid>: reviewer said <status>, policy decided <decision>` and writes `verdict_overruled: true` on the review run's journal line. With `changes_requested`:

- `st_impl["findings"]` and `st_impl["review_findings"]` hold only the blocking findings, one line each: `- [<id> <category>/<severity>] <file>: <issue> → <fix>`; the implementer and the next reviewer (ADR-0178) see only those;
- the change security review's planning ticket (REQ-709) holds only the blocking findings in its escaped JSON block, with the same bounds.

New threats (`new_threats`) are filed as today, whatever the decision.

*Rejected:* letting the reviewer's `status` win when it is stricter than the policy. Then the LLM's wording would decide again, which is what the human ruled out.

### Decision 6: Non-blocking findings are filed when the round approves (REQ-777)

Every round reviews the whole diff (human decision 1), so a non-blocking finding of a `changes_requested` round comes back in the next round. orch therefore files follow-ups only from the round that approves:

- each `follow-up` finding, in result order and up to `max_follow_ups`, becomes one ticket through `ensure_ticket` with key `review-follow-up:<db>:<review ticket>:<finding id>` (a rerun of the same review files nothing twice), no parent, no `role:` label, label `review-follow-up`, priority 3, title `Review follow-up: <category>/<severity> <file>` (cut to 100 characters), and a description that holds the finding as one escaped JSON block (the REQ-709 pattern) and names the reviewed ticket; a `discovered-from` link to the reviewed ticket, as `orch backlog` makes it;
- `follow_up_as = "bug"` files type `bug`; `"candidate"` files type `task` with the label `openspec-candidate`, so the ranking sees it;
- `note` findings and follow-ups over the cap stay in the review ticket's round note (Decision 7) and are named in the log line `<rid>: <n> follow-ups filed, <m> kept as notes`.

A follow-up without a role is never dispatched by itself: a human, the bug triage or the ranking (in a single-intake repo the bug step, ADR-0187) decides about it. Filing errors are logged and never stop the loop or the approval. A round that ends in a limit stop files nothing: the human decides first (Decision 8).

*Rejected:* filing a follow-up in every round. The same minor finding, worded differently each round, would be filed again and again; keys over the wording do not deduplicate reliably. *Rejected:* children of the change epic. A follow-up is work the policy chose not to require; inside the change it would hold the change merge.

### Decision 7: Each round is recorded and shown (REQ-778, REQ-779)

- **Review ticket note.** Before closing the review ticket, orch appends one note: the decision, then one line per finding `<id> <category>/<severity> <action> <file>`, at most 50 lines with the omitted count. Finding text stays in the reviewer's result and the findings field; the note carries only orch's classification.
- **Ticket record.** The optional field `review_log` of the ticket record (inside the `orch` metadata key, so ADR-0179's key set is unchanged) keeps the last ten rounds: `{"round", "review", "tool", "decision", "counts": {"<category>/<severity>": n}, "blocking": [ids]}`. An older record loads without it.
- **Status.** `orch status` and `orch pending` show, for a ticket with a `review_log`, one line for its last round: `review round <n>: <total> findings, <b> blocking (<category>/<severity> ×<k>, …)`.
- **Journal and metrics.** A review run's agent line gains `findings_by` (`{"<category>/<severity>": n}`) and `blocking` (an int), beside `findings` and `late_findings`. The "review findings" table of `orch metrics` gets the columns `blocking` and `non-blocking`; an older line without `blocking` counts all its findings as blocking, which is what every finding did before this change.

*Rejected:* a new `orch review` command. The existing views are where a human looks.

### Decision 8: The limit stop names the blocking findings (REQ-780)

When the review rounds are used up (`review>needs-human:rounds used up`, and the change security review's hold), the reason gets `; blocking: <id> <category>/<severity> <file>, …` with at most 20 findings and the omitted count. ADR-0184 stores the reason whole in the note, the comment and a triage answer; only the log line and the notification title are cut. The human then decides on facts: release the ticket, take it over, or change the policy.

### Decision 9: The prompts classify and do not decide (REQ-781)

`reviewer.md`, `security-review.md` and `change-security-review.md` keep their first lines (the fake agent's role markers, five specs). They:

- ask for `"review_schema": 1` and show the finding shape with `category`, `severity` and `covers`;
- list the categories and severities with the definitions of Decision 3, and ask for the honest classification;
- report every finding in `findings`, blocking or not; `notes` stays for environment limits (ADR-0032) and remarks that are not findings;
- drop every "is a blocking finding" and "`changes_requested` for …" rule and say that orch decides from the classification by a policy, so `status` is the reviewer's opinion;
- keep the existing checks as classification hints: a test you can make fail is `test-failure`; a requirement id or scenario left without a test is `test-coverage`, at least `major`; a duplicated test or one tier too high is `test-structure`, usually `minor`;
- in the security prompts, map the ratings: Critical and High to `blocker`, Medium to `major`, Low to `minor`, Info to `info`; the rating word may stay in `issue`.

`tests/fakes/agent` writes schema results for the code reviewer and both security reviewers, keeps its `REVIEW: changes_requested` behaviour as `correctness/major` findings, adds `REVIEW: minor` (only a `test-structure/minor` finding with status `changes_requested`) and keeps one legacy branch (`REVIEW: legacy`, the string finding of today) for REQ-774.

### Decision 10: No round-dependent policy, no accept-at-limit command

*Rejected:* rules that change by round. Relaxing a category in later rounds trades quality for speed, which the human ruled out (decision 1); the policy already lets minor issues pass from round 1 on. *Rejected:* an `orch approve --with-follow-ups` at the limit. The listed blocking findings (Decision 8) are the facts; the human can release, take over or change the policy, and a blocking finding accepted by a human is a policy question, not a per-ticket shortcut. A later candidate can add it if the follow-up measurement shows limit stops that only need it.

### Decision 11: Measurement after release

After two weeks in use, the Workflow follow-up reports the share of tickets that needed more than two review rounds, the count of review limit stops, blocking versus non-blocking findings and late findings per tool (`orch metrics`, the journal, `review_log`), and the number of `review-follow-up` tickets filed and closed, compared with the Why. No requirement depends on these numbers.

## Invariants touched

- **No push, branch moves only through `merge_into`, hooks never stop the loop:** not touched. Follow-up filing, notes and the record write catch and log their errors, as `_handle_change_review`'s steps do.
- **Agent output is untrusted:** the schema is validated with closed value sets and bounds; finding text reaches a ticket only inside an escaped JSON block or as orch's own classification line; titles are cut and contain only orch's category, severity and the `file` value cleaned by `clean_text`; follow-ups get no role, no parent and only labels orch sets, so no agent text is dispatched without a ranking or a human. The policy is a `policy`-class key, so neither a team file nor a repo file (which an agent's branch could change) can weaken what blocks.
- **Backwards compatibility:** `orch.toml` keeps loading (new table, defaults); result files without `review_schema` are decided as before; the record and journal fields are optional. The default policy changes behaviour for the bundled prompts on purpose (`changed` fragment, ADR-0188).

## Risks

- **Reviewers under-rate.** A reviewer could call a real defect `minor`. Mitigations: `correctness`, `acceptance-criterion` and `test-failure` block at every severity by default; `blocker` always blocks; follow-ups keep the finding visible; the follow-up measurement compares blocking rates per tool.
- **Follow-up volume.** Minor findings now become tickets. Bounded by `max_follow_ups` per review and by filing only on approval; `max_follow_ups = 0` turns filing off.
- **Prompt length.** The category and severity definitions add about 600 characters to each review prompt; the prompt budget (ADR-0107) still applies.
