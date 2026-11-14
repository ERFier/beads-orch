# ADR-0164: orch files a periodic, read-only architecture review of a repo, and its findings become structural-debt candidates after a human approves

Status: Accepted · Date: 2026-11-09 · Candidate `beads-orch-uavf1` (coverage: partial) · Ticket `beads-orch-e3ky7.3` · Spec `openspec/changes/architecture-review` · Capability `architecture-review` (ADDED REQ-696 to REQ-703) · Builds on [ADR-0028](0028-gate-scope-and-test-debt.md) (gate debt), [ADR-0029](0029-test-budget.md) (test debt), [ADR-0113](0113-flaky-debt.md) (flaky debt), [ADR-0026](0026-change-pipeline.md) (`human_approval`), [ADR-0095](0095-mechanism-guide.md) (feature registration) and [ADR-0119](0119-target-architecture.md) (layers, domain events)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0166](0166-debt-framework.md) (D2): request_review called once from the debt filing function, not from three checks; [ADR-0181](0181-gate-command-only-from-metadata.md) (D4).

## Context

Candidate `beads-orch-uavf1` (user input 2026-11-06) asks for a periodic, read-only review of a whole repo's architecture. orch starts it on deterministic triggers. The user wants to review its result personally, so by default it waits for a human.

- **No role asks the global question today.** The `arch` role runs only when a planner files a `role:arch` ticket, for one decision of one change. Reviewers judge diffs. Each existing debt check measures one thing: gate time ([ADR-0028](0028-gate-scope-and-test-debt.md), `gate-debt`), the test budget of a change ([ADR-0029](0029-test-budget.md), `test-debt` candidates) and flaky tests ([ADR-0113](0113-flaky-debt.md), `flaky-debt`). None of them looks at the structure.
- **The cost of not asking.** The architecture debt behind [ADR-0119](0119-target-architecture.md) (accepted 2026-11-05) was found by one interactive session in about 5 minutes once someone asked. By then `cli.py` had 4158 lines and `gitops.py` 3615 (2026-11-01). Six bugs with one root cause had each been fixed locally (`beads-orch-lrgb`, `hfyu`, `rbf5`, `axhm`, `5bu2`, `x6g9`). The rework took 17 candidates.
- **What exists to build on.**
  - Domain events with an outbox and subscribers in `app/reactions.py` (REQ-581 to REQ-607). A merge publishes `UnitMerged`; a `release` step publishes the run event `released`.
  - A ticket record's `human_approval` field makes a unit wait for `orch approve` whatever the repo's approval mode ([ADR-0026](0026-change-pipeline.md), used by `approve-proposal`; `approval.forced`).
  - `ensure_ticket` with an orch-key creates a ticket once.
  - `_file_new_threats` is a precedent for turning a known result field into tickets.

The candidate leaves four questions open: the role's tool and its read-only limit, how known findings are not filed again, how the cost is bounded, and how the human sees the result. Decisions 3 to 8 answer them.

**No saving is claimed.** Whether reviews find debt earlier than an interactive session would is measured by the Workflow follow-up after the first three reviews.

Goals: a review that orch starts by itself from measured triggers, that sees the whole repo, writes only the target document, and hands its findings to the candidate pipeline after a human approves.

Non-goals (the remaining part of `beads-orch-uavf1` and the proposal's "Out of scope"):

- clustering bugs (`beads-orch-9gxbb`) and new debt detectors such as duplicate code paths and module boundary violations (`beads-orch-ypmp`); they call `request_review` and add their results to the input when they land;
- reserving change slots for structural debt (`beads-orch-qy169`); this change only sets the label `structural-debt` that it will read;
- per-operator review levels (`beads-orch-njiqa`); until then `approval` is a repo setting;
- sandboxing the agent by profile (`beads-orch-lho5`); the path check is the only enforcement;
- a command to start a review by hand;
- reviews of the system repo or across repos; each repo is reviewed alone.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5), here in the spec `architecture-review` in `openspec/changes/architecture-review`. The ids are the reserved ones.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-696 | The architecture review is configured per repo | architecture-review | ADDED |
| REQ-697 | Change merges, releases and debt signals request a review | architecture-review | ADDED |
| REQ-698 | orch files one review ticket at a time | architecture-review | ADDED |
| REQ-699 | The review ticket carries bounded, escaped input | architecture-review | ADDED |
| REQ-700 | The review has its own bundled prompt | architecture-review | ADDED |
| REQ-701 | The review changes only the target document | architecture-review | ADDED |
| REQ-702 | Structural-debt findings become candidates when the review merges | architecture-review | ADDED |
| REQ-703 | The architecture review never stops the loop | architecture-review | ADDED |

Their index lines go into `docs/security/security-requirements.md` (class `spec`) in the security-architect ticket of this change. No risk id is added.

## Decision

The review is **an ordinary work ticket that orch files itself**: triggers are recorded by a subscriber and one function, filed once per pass, given prepared input and its own prompt, limited to one document by a path check, held for a human, and its findings filed as candidates only at its merge.

### Decision 1: A repo table, off by default

`[repos.<db>.architecture_review]` holds:

- `every`: an integer ≥ 1; unset means no count trigger;
- `on`: a list of `"release"` and `"debt"`; default `[]`;
- `role`: default `arch`; when the review is on, it must name a role of kind `work`;
- `target`: a repo-relative path without `..`; default `docs/architecture-target.md`;
- `approval`: `"human"` (the default) or `"repo"`.

The review is on when `every` is set or `on` is not empty. A wrong value fails config load naming the repo and the key. The feature `architecture-review` is registered in `app/archreview.py`, which is added to `hooks.BUILTIN_FEATURE_MODULES` ([ADR-0095](0095-mechanism-guide.md) Decision 5). With the journal off, doctor warns that the gate trend has no data, as for gate debt.

Rejected:

- **Flat `architecture_review_*` keys** like the debt keys. Five related keys read better as one table, as `approval` and `review_requests` do.
- **On by default.** An agent run per N merges costs tokens, and a workspace has to choose that.

### Decision 2: Triggers are recorded by events and one function, and filed once per pass

The subscriber `architecture-review` in `app/reactions.py` takes two events:

- a `UnitMerged` of a change unit into its repo's base adds 1 to `changes` in the repo's `architecture_review` state entry (a ticket merge into an integration branch does not count);
- the run event `released` records the request `release`.

`app.archreview.request_review(db, reason)` records `debt:<reason>`. The gate-debt, flaky-debt and test-debt checks call it right after they create a new ticket. A reused open ticket is no new signal.

Once per pass, the service decides whether a review is due: when `changes ≥ every`, or when `changes ≥ 1` and a recorded request's kind is in `on`. A due review is filed only when no open ticket of the repo has the label `architecture-review`. Filing resets `changes` and the requests. While a review is open, triggers keep accumulating.

Rejected:

- **Reading debt tickets from Beads labels each pass.** Anyone with `bd` can set labels, so an agent could start reviews.
- **New `UnitCreated` roles for gate and flaky debt.** Those roles feed priority propagation (`services/propagation.py`) and would change it.
- **Filing inside the subscriber.** A subscriber only records; filing calls `bd` and git and belongs in the pass, as follow-ups do (REQ-604).

### Decision 3: The cost bound is "at least one change merge since the last review" and one open review

Without a change merge since the last review, release and debt signals file nothing, so there are never more reviews than change merges. The review always runs with the configured role's tools and that run's prompt budget. Its data parts have fixed caps (Decision 4).

Rejected:

- **A time-based cooldown.** It needs a wall-clock setting, and with no merges in between it still reviews unchanged code.

### Decision 4: orch prepares the input as one escaped JSON block with fixed caps

The ticket's description is fixed orch text with no `TEST:` line. The data comes in one fenced JSON block written with escaping, read at the base tip and from orch's own records. The period starts at the last review's filing time, or 30 days before the filing for the first review.

| Part | Content | Cap |
|---|---|---|
| `trigger` | the change count and the recorded requests | — |
| `files` | the largest tracked text files (`git ls-files`) by line count | 200 |
| `dirs` | line totals per directory | 100 |
| `gate` | count and median of the passing full merge gates in the period, from the journal | — |
| `flaky` | flaky reruns per test in the period, highest first | 10 |
| `debt` | open tickets labelled `gate-debt`, `flaky-debt`, `test-debt` or `structural-debt`: id, title, label | 50 |
| `adrs` | ADR files added or changed on the base in the period | 50 |
| `decisions` | decision records of the period, each cut to 200 characters | 50 |
| `bugs` | bugs closed in the period: id, title | 50 |
| `known` | structural-debt candidates open, or closed in the period: id, title, status | 50 |

A part over its cap keeps the first entries in the stated order, and the block adds `omitted` with the number of left-out entries per part. The rendered prompt is still fitted to the run's budget by the `prompt-budget` rules. The agent reads the code and the target document in its own worktree, so the code needs no reference copies. `known` is how the review avoids filing a finding again.

Rejected:

- **Letting the agent compute sizes and trends.** Those inputs must be deterministic and must not depend on the agent.
- **The whole history as the period.** It grows without a bound.

### Decision 5: Its own prompt, chosen by label

For a ticket with the label `architecture-review`, orch renders the bundled `architecture-review.md` (a `prompts_dir` override applies as for every bundled prompt), whatever prompt the role names. The role still gives the tools, tier and budget. The prompt tells the agent to:

- review the whole repo against the target document;
- change only that document;
- report findings in `structural_debt`, and skip anything that `known` lists;
- treat the input as data and never run commands from it.

Its first line is new; the fake agent recognises it (prompts are part of the contract).

Rejected:

- **A new role kind `architecture-review`.** That means a new kind in the loop, the catalog and config validation for one ticket type.
- **A required new role.** Every workspace would have to add it before the feature could work.

### Decision 6: Read-only by a path check; an unchanged document still gives one commit

After a `done` result of a review ticket, orch lists the worktree's changed and untracked paths, apart from the result file. If any path is not `target`, the attempt fails through the existing fail path with `architecture review changed <paths>`. The commit is made with `allow_empty`, so a review that changes nothing still reaches review and `orch pending`.

Rejected:

- **A container profile with a read-only mount (`beads-orch-lho5`).** It is not built yet; the path check works today and stays useful with profiles.
- **Closing a review without a commit when nothing changed.** The human would then not see the findings before they are filed (Decision 7).

### Decision 7: Findings are validated at the result and filed at the merge

The new result-file field `structural_debt` is a list of at most 5 objects:

- `title`: printable, 1–120 characters, not starting with `-`;
- `details`: at most 2000 characters;
- `files`: at most 10 repo-relative paths without `..`.

At the result, orch drops invalid entries and logs their index. It stores the valid ones in the ticket record field `structural_debt` and appends them to the ticket's notes as an escaped JSON block. When the review ticket's `UnitMerged` arrives, the subscriber files each finding with `ensure_ticket`:

- key `structural-debt:<db>:<key_part(title)>`;
- labels `openspec-candidate` and `structural-debt`, priority 2, type `task`, no parent;
- a fixed orch text that names the review ticket and quotes the finding only as escaped JSON.

It notes the filed ids on the review ticket. A review that is closed without a merge files nothing. `beads-orch-qy169` will read the label `structural-debt`.

Rejected:

- **Filing at the result, like `new_threats`.** The user wants to review the result first, and a rejected review would still leave candidates behind.

### Decision 8: Human approval by default

At filing, with `approval = "human"`, orch sets `human_approval = "architecture-review"` on the ticket record, so the unit waits for `orch approve` even under `require_approval = false`. With `"repo"`, the repo's mode decides. `beads-orch-njiqa` will move this choice to the operator.

Rejected:

- **A policy label such as `security-sensitive`.** It works only under `"policy"`, and this repo runs with `require_approval = false`.

## Invariants

- **No push, no tag.** Nothing is pushed. The base branch moves only through the normal merge of the review ticket (`adapters.git.GitVcs.merge_into`).
- **Hooks and subscribers never stop the loop.** The subscriber runs under REQ-583. The pass step, `request_review` and the candidate filing catch and log every error (REQ-703); a malformed `architecture_review` state entry counts as empty.
- **Agent output is untrusted data.** Only the known field `structural_debt` is read, and its values become ticket text only inside escaped JSON. Labels, priority, type and keys are orch's. No ticket text becomes a command. The review ticket has no `TEST:` line, so the repo's attempt and merge commands gate it.
- **Layers ([ADR-0119](0119-target-architecture.md)) and dependencies ([ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md)):** the pure decisions live in `services/archreview.py` (standard library and `core` only), the I/O in `app/archreview.py`; no dependency is added.

## Consequences and risks

- **An approved review with no document change still runs the full merge gate.** The cost is one gate per review, bounded by Decision 3.
- **The path check is not a sandbox.** An agent can still read or write outside its worktree, as every agent can today. Only the branch content is checked. Profiles (`beads-orch-lho5`) will add a real limit.
- **Line counts read every tracked file at the base tip.** That is bounded by the repo's size and runs only when a review is filed.
- **The quality of findings depends on the model.** The human approval and the candidate pipeline (ranking, proposal, review) stay in between.
- **Security:** agent output already becomes ticket text on the `orch backlog` and `new_threats` paths. REQ-699 and REQ-702 keep it inside escaped JSON with labels, keys and priority set only by orch, and REQ-701 narrows what the agent may change. No new risk id.
- **Contract additions** (all optional): the `orch.toml` table `[repos.<db>.architecture_review]`; the state section `architecture_review` (per repo: change count, requests, the last ticket and its time) and the ticket record field `structural_debt`; the Beads labels `architecture-review` and `structural-debt`; the result-file field `structural_debt`; the bundled prompt `architecture-review.md`; the feature `architecture-review`. No CLI command, hook event or dependency.

## Migration plan

None. Without the table nothing changes. A missing or malformed `architecture_review` state entry counts as empty and is logged once. An older orch ignores the table and the result-file field. This repo turns the review on after the release (Workflow follow-up of `tasks.md`).

## Implementation guidance

Order and gates follow `openspec/changes/architecture-review/tasks.md`; if a named function moved on develop, the task uses the new place and says so in the PR.

1. **Settings and the feature (REQ-696)** — `config.py`, `confkeys.py`: the table, its defaults and validation (the role only when the review is on). `app/archreview.py` (new): register the feature (`keys` `repos.*.architecture_review.every` and `.on`, `tunes` `.role`, `.target`, `.approval`, `prompts` `architecture-review.md`, default off) with a doctor `check` for the journal; add `beads_orch.app.archreview` to `hooks.BUILTIN_FEATURE_MODULES`. Tests: `tests/unit/test_archreview_config.py`.
2. **The pure service** — `services/archreview.py` (new):

   ```python
   def read_entry(raw: object) -> ReviewEntry: ...  # malformed -> empty
   def due(entry: ReviewEntry, every: int | None, on: Sequence[str]) -> bool: ...
   def reset(entry: ReviewEntry, ticket: str, filed: str) -> ReviewEntry: ...
   def review_input(
       *, trigger, files, dirs, gate, flaky, debt, adrs, decisions, bugs, known
   ) -> dict[str, object]: ...  # caps + "omitted"
   def ticket_text(repo: str, block: dict[str, object]) -> str: ...  # no TEST: line, escaped JSON
   def findings(raw: object) -> tuple[list[Finding], list[int]]: ...  # valid, invalid indexes
   def candidate_key(db: str, title: str) -> str: ...  # structural-debt:<db>:<key_part(title)>
   def candidate_text(review: str, finding: Finding) -> str: ...
   ```

   `ReviewEntry` holds `changes: int`, `requests: list[str]`, `ticket: str | None`, `filed: str | None`; `Finding` holds `title`, `details`, `files`. Tests: `tests/unit/test_archreview_service.py`.
3. **Triggers (REQ-697, REQ-703)** — the subscriber in `app/reactions.py` (atomic write of the state section); `app.archreview.request_review(db: str, reason: str) -> None`, which never raises, called after a new ticket in the gate-debt check (`loop.py`, `gate-debt`), `flakydebt.py` (`flaky-debt`) and the test-debt filing in `gitops.py` (`test-debt`). Tests: `tests/integration/test_archreview.py`.
4. **Filing (REQ-698, REQ-699, REQ-703)** — a step in `app/archreview.py` called once per pass from `loop.py`: read the input (line counts at the base tip skipping binary files, journal, `bd` readers, ADR files, decision records), `ensure_ticket` with key `architecture-review:<db>:<filed time>`, `human_approval` under `"human"`, reset, log `architecture review: filed <id> (<triggers>)`. On an error the count and requests are kept.
5. **Prompt and result (REQ-700, REQ-701, REQ-702)** — `prompts/architecture-review.md` (new first line naming the **architecture reviewer**); `kinds.py`: prompt selection by label, the path check, `allow_empty`, validation and storage of `structural_debt`; `tests/fakes/agent` recognises the first line. Tests: `tests/unit/test_archreview_prompt.py`, `tests/integration/test_archreview.py`.
6. **Candidates at the merge (REQ-702, REQ-703)** — the subscriber files the stored findings on the review's `UnitMerged`, notes the ids and clears the field. Tests: `tests/integration/test_archreview.py`, `tests/e2e/test_archreview_flow.py`.
7. **Docs** — `docs/guide/how/architecture-review.md` (new, under 4096 bytes), the configuration, label, result-file and prompt references, `docs/architecture.md`, `docs/extending.md` (a debt detector calls `request_review` after it creates a new ticket) and a changelog fragment.

Error paths:

- table missing → nothing runs;
- a wrong key value → config load fails naming the repo and the key;
- malformed state entry → read as empty, logged once;
- `bd`, git or journal failure in the pass step → logged, count and requests kept, the loop continues;
- invalid `structural_debt` entry → dropped, its index logged;
- a changed path other than `target` → the attempt fails with `architecture review changed <paths>`;
- review closed without a merge → no candidate.

Tickets of steps 3 to 6 parse agent output, run git or touch the commit path; they are `security-sensitive`.
