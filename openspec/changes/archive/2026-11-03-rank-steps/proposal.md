# Proposal

## Why

- **The rank prompt already loses input to its trim.** The rank step puts every open candidate and bug row into one prompt and trims it to `candidates.RANK_PROMPT_MAX` (120 000 bytes, hotfix `beads-orch-9arn`). Measured on 2026-11-03 from the first user message of the 33 rank transcripts named in this workspace's run journal (`runs.jsonl`, 2026-10-31 to 2026-11-03). The four runs of 2026-11-03 (`beads-orch-bxkb`, `-0i59`, `-n15d`, `-pale`) look like this:

  | part | bytes (min–max) |
  |---|---|
  | whole prompt | 117 606 – 119 310 |
  | template (`ranker.md` rendered without input) | 7 123 – 7 155 |
  | `candidates` (32–33 rows) | 75 976 – 78 180 |
  | `closed_recently` | 13 442 – 14 136 |
  | `changes` | 6 156 – 6 174 |
  | one candidate row, median / max | 1 984 – 2 097 / 4 478 – 5 242 |

  In each of these runs, 10 to 12 candidates were moved to `omitted` (id and title only). All 50 to 51 bug rows were moved to `omitted_bugs`, so `bugs` was empty. The ranker saw no bug text at all, and saw a quarter of the candidates by title only. The runs wrote 64 975 to 84 822 cache tokens and cost 0.70 to 1.02 USD each (journal `usage`).
- **More candidates are waiting.** Accepting the splits of `beads-orch-15og`, `beads-orch-1lgy` and `beads-orch-2hbm` adds candidates and waits for this change (`beads-orch-jjce`).
- **prompt-budget leaves rank out.** The change `prompt-budget` (`beads-orch-sk7v`) brings the prompts of the kinds `work`, `plan`, `replan`, `review` and `answer` under a budget of 51 200 bytes for a 128 000-token tool. It excludes the rank prompt and names that as a follow-up candidate.
- **The goal is a small, bounded context.** The user decided on 2026-11-01, and repeated on 2026-11-03, that orch keeps an agent's start context small by budgets and cuts, never by allowing a bigger input.

What this change claims: every rank step prompt has at most 51 200 bytes by construction. Every open candidate gets a row in the final step up to 100 candidates, and every bug row is seen by the bug step up to its own budget. It claims no saving of tokens, cost or time. The bug step adds an agent run whenever its input changed. The journal fields this change adds measure the effect after the release (Workflow follow-up).

Candidates: beads-orch-jjce

This change takes the candidate `beads-orch-jjce`.

## What Changes

- **Two steps per ranking (REQ-541).** One ranking ticket runs a bug step and then a final step, both as runs of the `rank` role's tool. The bug step runs only when bug rows exist. The final step runs only when candidates exist. Triggers, the open-ticket check, autonomy levels and the human order stay as in ADR-0025.
- **A fixed budget per step (REQ-542).** Each step prompt (template plus input) has at most `RANK_STEP_MAX` = 51 200 bytes, the same as prompt-budget's default budget for a 128 000-token tool. Inside it, orch trims in a fixed order (design Decision 5). A template that alone leaves under 4 096 bytes for the input fails the ranking ticket before any agent starts, as today. `RANK_PROMPT_MAX` goes away.
- **Bugs are folded first (REQ-545).** The bug step gets the bug rows of REQ-499 and an index of the open candidates (id, db, title, priority). It returns `fold` (a bug is part of a candidate's work), `bug_batches`, `triage` and `overlaps`. The final step sees no bug row. orch fills a batch's `bugs` from the folds of its candidates.
- **An unchanged bug step is reused (REQ-546).** orch stores the validated bug-step result with the SHA-256 digest of its input in the state entry `candidates.bug_step`. When the next ranking's bug-step input has the same digest, orch reuses the stored result and starts no bug-step agent run.
- **Bounded per-candidate summaries (REQ-543).** The final step gets one summary per candidate, made by orch deterministically, with no agent run: id, db, title, priority, type, age in days, current batch, link ids, folded bug ids, `text_chars` and the start of the description as `goal`. Each summary has a byte cap of `floor(room / n)`, clamped to 200 to 600 bytes, where `room` is the step budget left after the template and the other input parts. The other parts get fixed caps, for example `closed_recently` at most 30 rows with reasons cut at 120 characters.
- **Full details on demand (REQ-544).** For each step, orch writes each candidate's detail (today's row with description and notes cut at 8 000 characters, plus the links) to `.orch-rank/c<n>.json` in the snapshot root. Each summary names its file, and the prompts tell the ranker to read a file only when the summary is not enough. orch removes the folder before and after each step.
- **Results and validation (modified).** The final result keeps `batches` and `housekeeping`. orch ignores `bugs`, `bug_batches`, `triage` and `overlaps` in the final result, with one log line, because they come from the bug step. Housekeeping proposals are still checked against the live tickets before they are applied (ADR-0025 Decision 7).
- **The journal names the step (REQ-547).** A rank run's journal line gets `step` (`bugs` or `final`) and `prompt_bytes`, the UTF-8 length of the prompt sent.
- **Prompts.** `ranker.md` loses its Bugs section and gains a Summaries section and the placeholder `$RANK_DETAILS`. The new bundled prompt `ranker-bugs.md` starts with `You are the **bug folder** of this workspace`. The fake agent learns the new first line and the `fold` field.
- **Docs.** ADR-0109 (amends ADR-0025 Decisions 3 and 4 and ADR-0097 Decisions 2, 4 and 9); `docs/architecture.md` (candidate ranking); `docs/extending.md` (the rank prompts and their placeholders); `docs/reference/prompts.md` (generated); the security docs (REQ-541 to REQ-547, R-207); a `changed` and an `added` fragment.

New: the bundled prompt `ranker-bugs.md`, the placeholder `$RANK_DETAILS`, the result field `fold` (read only from the bug step), the state field `candidates.bug_step`, and the journal fields `step` and `prompt_bytes` of rank run lines. No new `orch.toml` key, CLI command or option, hook event, Beads label or dependency.

Not breaking: `orch.toml` is unchanged. Stored rankings keep their shape, and `orch candidates` and `--json` show them as before. A workspace with its own `ranker.md` in `prompts_dir` keeps working: the final result fields it still sends for bugs are ignored and logged, and the bundled `ranker-bugs.md` handles bugs. `orch doctor` already reports a custom prompt that differs from the bundled one. Readers of the journal accept lines without the new fields.

Out of scope:
- Summaries made by an agent. Design Decision 3 rejects them for this change. The follow-up measurement decides whether a candidate for them is worth filing.
- Taking the rank budget from prompt-budget's `context_tokens` and `prompt_share_pct`. Those keys are not built yet. A follow-up candidate links the two once prompt-budget is released.
- More than 100 candidates in the final step (`CANDIDATES_MAX` stays), and more than 80 bug rows (`BUGS_MAX` stays).
- Stale housekeeping closes (`beads-orch-95qs`).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `candidate-ranking`:
  - new: a ranking runs as a bug step and a final step (REQ-541);
  - new: every rank step prompt stays within a fixed budget (REQ-542);
  - new: the final step sees bounded candidate summaries (REQ-543);
  - new: full candidate details are readable on demand (REQ-544);
  - modified: "A ranking run returns batches and housekeeping" and "Ranking results are validated".
- `bug-triage`:
  - new: the bug step folds bugs into candidates (REQ-545);
  - new: an unchanged bug-step input reuses the stored result (REQ-546);
  - modified: "Bug rows stay within the input budget" (REQ-500) and "The ranking result can batch and triage bugs" (REQ-501).
- `run-journal`: new requirement "A rank run line names its step and prompt size" (REQ-547).

## Impact

- **Code:**
  - `candidates.py`: `build_input` becomes `build_bug_input` and `build_final_input`; `summary(detail, folds, cap)`; `summary_cap(room, n)`; `trim_step(inp, limit)` with the fixed order; `write_details(root, details)`; `validate_bugs(res, inp)` for `fold`, `bug_batches`, `triage` and `overlaps`; `combine(bug_part, final_part)` before `store`; the `bug_step` state entry and its digest. `RANK_PROMPT_MAX`, `INPUT_MAX` and `trim_input` go away.
  - `kinds.py`: `process_rank` runs the two steps in one snapshot lease, one `run_agent` call per step, and passes `step` to the journal.
  - `agents.py`: `run_agent` and `_journal_run` take an optional `step` and record `prompt_bytes` for rank runs.
  - `journal.py`: the two optional fields.
  - `prompts/ranker.md`, `prompts/ranker-bugs.md` (new), `tests/fakes/agent`.
- **Tests:**
  - `tests/unit`: the summary fields and cap, the cap clamp, the trim order, the step budget and the template refusal, the detail file names, fold validation, the combine rules, the digest reuse, ignoring the bug fields of the final result, and the journal fields. All use a stubbed `bd` and a stubbed `run_agent`.
  - `tests/integration`: the fake agent answers the bug step with a `fold`.
  - `tests/e2e`: the existing ranking flow (`tests/e2e/test_candidate_ranking.py`) runs both steps with the fake agent and the fake `bd`, and a second ranking with unchanged bugs starts one agent run only.
- **Invariants:** no push, tag or branch move is added. No hook event is added, so "hooks never stop the loop" is untouched. orch writes the detail files only into the snapshot slot it leased, and names them by position, never by ticket id. Candidate and bug text stay untrusted data under the prompt's data heading and in the detail files. Only orch's validated fields are used.
