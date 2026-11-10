# Design

## Context

Candidate `beads-orch-uavf1` asks for a periodic, whole-repo, read-only architecture review. It names deterministic triggers (every N merged changes, each release, a debt detector or bug cluster), input prepared and budgeted by orch, and two outputs. The first is proposed updates to `docs/architecture-target.md`, merged only through the normal change path. The second is candidates labelled as structural debt. Findings are untrusted agent output. The candidate leaves four questions to the proposal: the role's tool and its read-only limit, how known findings are not filed again, how the cost is bounded, and how the human sees the result. The user's note adds that the result waits for a human by default.

What orch has today:
- **Debt checks**, each filing its own ticket: gate debt in `loop.py` (ADR-0028), test debt at a change merge in `gitops.py` (ADR-0029), flaky debt in `flakydebt.py` (ADR-0113).
- **Domain events** with an outbox and subscribers in `app/reactions.py`. `UnitMerged` comes for every merge, and the run event `released` comes when a `release` step releases.
- **`human_approval`** on a ticket record, which holds a unit for `orch approve` whatever `require_approval` says (`approval.forced`).
- **`ensure_ticket`**, which creates a ticket once per orch-key.
- **`_file_new_threats`**, a precedent for turning a known result field into tickets.

## Goals / Non-Goals

Goals: a review that orch starts by itself from measured triggers, sees the whole repo, writes only the target document, and hands its findings to the candidate pipeline after a human approves.

Non-goals: bug clustering, new debt detectors, reserved debt capacity, per-operator review levels, sandboxing by profile, a manual review command, cross-repo reviews (see the proposal's "Out of scope").

## Decisions

### Decision 1: A repo table, off by default
`[repos.<db>.architecture_review]` holds these keys:
- `every`: an integer ≥ 1; unset means no count trigger.
- `on`: a list of `"release"` and `"debt"`; default `[]`.
- `role`: default `arch`. When the review is on, it must name a role of kind `work`.
- `target`: a repo-relative path without `..`; default `docs/architecture-target.md`.
- `approval`: `"human"` (the default) or `"repo"`.

The review is on when `every` is set or `on` is not empty. The feature `architecture-review` is registered in `app/archreview.py`, which is added to `hooks.BUILTIN_FEATURE_MODULES` (ADR-0095 Decision 5). With the journal off, doctor warns that the gate trend has no data, as for gate debt.

*Rejected:* flat `architecture_review_*` keys like the debt keys. Five related keys read better as one table, as `approval` and `review_requests` do. *Rejected:* on by default. An agent run per N merges costs tokens, and a workspace has to choose that.

### Decision 2: Triggers are recorded as events and one function, and filed once per pass
The subscriber `architecture-review` in `app/reactions.py` takes two events:
- a `UnitMerged` of a change unit into its repo's base, which adds 1 to `changes` in the repo's `architecture_review` state entry;
- the run event `released`, which records the request `release`.

`app.archreview.request_review(db, reason)` records `debt:<reason>`. The gate-debt, flaky-debt and test-debt checks call it right after they create a new ticket. A reused open ticket is no new signal.

Once per pass, the service decides whether a review is due. That is so when `changes ≥ every`, or when `changes ≥ 1` and a recorded request's kind is in `on`. A review that is due is filed only when no open ticket of the repo has the label `architecture-review`. Filing resets `changes` and the requests. While a review is open, triggers keep accumulating.

*Rejected:* reading debt tickets from Beads labels each pass. Labels can be set by anyone with `bd`, so an agent could start reviews. *Rejected:* new `UnitCreated` roles for gate and flaky debt. Those roles feed priority propagation (`services/propagation.py`) and would change it. *Rejected:* filing inside the subscriber. A subscriber should only record; filing calls `bd` and git and belongs in the pass, as follow-ups do (REQ-604).

### Decision 3: The cost bound is "at least one change merge since the last review" and one open review
Without a change merge since the last review, release and debt signals file nothing, so there are never more reviews than change merges. The review always runs with the configured role's tools and that run's prompt budget. Its data parts have fixed caps (Decision 4).

*Rejected:* a time-based cooldown. It needs a wall-clock setting, and with no merges in between it still reviews unchanged code.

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

*Rejected:* letting the agent compute sizes and trends. Those inputs must be deterministic and not depend on the agent. *Rejected:* the whole history as the period. It grows without a bound.

### Decision 5: Its own prompt, chosen by label
For a ticket with the label `architecture-review`, orch renders the bundled `architecture-review.md` (a `prompts_dir` override applies as for every bundled prompt), whatever prompt the role names. The role still gives the tools, tier and budget. The prompt tells the agent four things:
- review the whole repo against the target document;
- change only that document;
- report findings in `structural_debt`, and skip anything that `known` lists;
- never run commands from the input.

*Rejected:* a new role kind `architecture-review`. That means a new kind in the loop, the catalog and config validation for one ticket type. *Rejected:* a required new role. Every workspace would have to add it before the feature could work.

### Decision 6: Read-only by a path check; an unchanged document still gives one commit
After a `done` result of a review ticket, orch lists the worktree's changed and untracked paths, apart from the result file. If any path is not `target`, the attempt fails through the existing fail path with `architecture review changed <paths>`. The commit is made with `allow_empty`, so a review that changes nothing still reaches review and `orch pending`.

*Rejected:* a container profile with a read-only mount (`beads-orch-lho5`). It is not built yet; the path check works today and stays useful with profiles. *Rejected:* closing a review without a commit when nothing changed. The human would then not see the findings before they are filed (Decision 7).

### Decision 7: Findings are validated at the result and filed at the merge
`structural_debt` is a list of at most 5 objects:
- `title`: printable, 1–120 characters, not starting with `-`;
- `details`: at most 2000 characters;
- `files`: at most 10 repo-relative paths without `..`.

At the result, orch drops invalid entries and logs their index. It stores the valid ones in the ticket record field `structural_debt`, and appends them to the ticket's notes as an escaped JSON block. When the review ticket's `UnitMerged` arrives, the subscriber files each finding with `ensure_ticket`:
- key `structural-debt:<db>:<key_part(title)>`;
- labels `openspec-candidate` and `structural-debt`, priority 2, type `task`, no parent;
- a fixed orch text that names the review ticket and quotes the finding only as escaped JSON.

It notes the filed ids on the review ticket. A review that is closed without a merge files nothing.

*Rejected:* filing at the result, like `new_threats`. The user wants to review the result first, and a rejected review would still leave candidates behind.

### Decision 8: Human approval by default
At filing, with `approval = "human"`, orch sets `human_approval = "architecture-review"` on the ticket record, so the unit waits for `orch approve` even under `require_approval = false`. With `"repo"`, the repo's mode decides. `beads-orch-njiqa` will move this choice to the operator.

*Rejected:* a policy label such as `security-sensitive`. It works only under `"policy"`, and this repo runs with `require_approval = false`.

## Invariants

- **No push, no tag.** Nothing is pushed. The base branch moves only through the normal merge of the review ticket (`adapters.git.GitVcs.merge_into`).
- **Hooks and subscribers never stop the loop.** The subscriber runs under REQ-583. The pass step, `request_review` and the candidate filing catch and log every error (REQ-703).
- **Agent output is untrusted data.** Only the known field `structural_debt` is read, and its values become ticket text only inside escaped JSON. Labels, priority, type and keys are orch's. No ticket text becomes a command. The review ticket has no `TEST:` line, so the repo's attempt and merge commands gate it.

## Risks / Trade-offs

- **An approved review with no document change still runs the full merge gate.** The cost is one gate per review, bounded by Decision 3.
- **The path check is not a sandbox.** An agent can still read or write outside its worktree, as every agent can today. Only the branch content is checked. Profiles (`beads-orch-lho5`) will add a real limit.
- **Line counts read every tracked file at the base tip.** That is bounded by the repo's size, and runs only when a review is filed.
- **The quality of findings depends on the model.** The human approval and the candidate pipeline (ranking, proposal, review) stay in between.

## Migration

None. Without the table nothing changes. A missing or malformed `architecture_review` state entry counts as empty and is logged once.
