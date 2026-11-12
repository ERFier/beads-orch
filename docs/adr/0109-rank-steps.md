# ADR-0109: The candidate ranking runs as a bug step and a final step within a fixed prompt budget

Status: Accepted · Date: 2026-11-03 · Candidate `beads-orch-jjce` · Spec `openspec/changes/rank-steps` · Amends [ADR-0025](0025-candidate-ranking.md) Decision 3 (the input is split into a bug step and a final step; the final step sees per-candidate summaries; `RANK_PROMPT_MAX` and `INPUT_MAX` go away) and Decision 4 (the run makes up to two agent runs; the final result's bug fields are ignored) · Amends [ADR-0097](0097-bug-batches.md) Decision 2 (bug rows are budgeted in the bug step only), Decision 4 (`bug_batches`, `triage` and `overlaps` come from the bug step, plus the new `fold`) and Decision 9 (a change batch's `bugs` come from folds) · Builds on [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency), [ADR-0017](0017-result-path-in-the-prompt.md) (`$RESULT_PATH`) and [ADR-0022](0022-run-journal-and-usage.md) (run journal)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0120](0120-rank-shortlist.md) (D1, D2, D3, D5): third shortlist step; final summaries cover the shortlist only; shortlist budget rule; [ADR-0128](0128-rank-final-title-priority.md) (D5): final step trims context and previous before shortening summary titles.

## Context

The candidate ranking of [ADR-0025](0025-candidate-ranking.md) puts every open candidate and, since [ADR-0097](0097-bug-batches.md), every bug row into one prompt. `kinds.process_rank` trims that prompt to `candidates.RANK_PROMPT_MAX` (120 000 bytes, hotfix `beads-orch-9arn`) with `candidates.trim_input`, which moves bug rows out first (ADR-0097 Decision 2), then candidates.

Observations (proposal "Why"). They were measured on 2026-11-03 from the first user message of the 33 rank transcripts named in this workspace's run journal (`runs.jsonl`, 2026-10-31 to 2026-11-03). The four runs of 2026-11-03 (`beads-orch-bxkb`, `-0i59`, `-n15d`, `-pale`):

| part | bytes (min–max) |
|---|---|
| whole prompt | 117 606 – 119 310 |
| template (`ranker.md` rendered without input) | 7 123 – 7 155 |
| `candidates` (32–33 rows) | 75 976 – 78 180 |
| `closed_recently` | 13 442 – 14 136 |
| `changes` | 6 156 – 6 174 |
| one candidate row, median / max | 1 984 – 2 097 / 4 478 – 5 242 |

- **Every prompt hit the trim.** Each was about 118 000 bytes. In each run, 10 to 12 candidates went to `omitted` (id and title only). All 50 to 51 bug rows went to `omitted_bugs`, so `bugs` was empty: the ranker saw no bug text at all, and a quarter of the candidates by title only. The runs wrote 64 975 to 84 822 cache tokens and cost 0.70 to 1.02 USD each (journal `usage`).
- **More candidates are waiting.** Accepting the splits of `beads-orch-15og`, `beads-orch-1lgy` and `beads-orch-2hbm` adds candidates; they wait for this change (`beads-orch-jjce`).
- **prompt-budget leaves rank out.** The change `prompt-budget` (`beads-orch-sk7v`) budgets the prompts of `work`, `plan`, `replan`, `review` and `answer` at 51 200 bytes for a 128 000-token tool, and names rank as a follow-up.
- **The user's goal is a small start context.** The user decided on 2026-11-01, and repeated on 2026-11-03, that orch keeps an agent's start context small by budgets and cuts, never by allowing a bigger input.

**No saving is claimed.** This ADR claims no saving of tokens, cost or time. The bug step adds an agent run to every ranking whose bug input changed. What it claims: every rank step prompt has at most 51 200 bytes by construction; every open candidate, up to 100, gets a row in the final step; and the bug step sees every bug row up to its own budget. The journal fields of Decision 9 measure the effect after the release (Workflow follow-up of `openspec/changes/rank-steps/tasks.md`).

Code facts this decision fits (develop `20d2c3e9`):

- `kinds.process_rank` picks the tool, claims the ranking ticket, calls `candidates.build_input`, leases one snapshot slot (`gitops.snapshot_lease(all_dbs())`), renders `ranker.md` with `$RANK_INPUT`, trims with `trim_input`, calls `run_agent` once, then `candidates.validate`, `candidates.store` and, at autonomy 2 and 3, `candidates.apply`.
- `candidates.build_input` makes one `bd list --all` per repo and one `bd show` per candidate (`_detail`, up to `CANDIDATES_MAX` = 100), with description and notes cut at `TEXT_MAX` = 1 200 characters and up to 10 links. Bug rows come from the list rows only (`_bug_row`, REQ-499), up to `BUGS_MAX` = 80. `closed_recently` holds up to 50 rows with reasons cut at 300.
- `candidates.apply` re-reads every named id with `bd show` and skips a proposal whose candidate is no longer open (`_live`), so housekeeping stays safe for candidates the ranker saw only as summaries.
- `agents.result_path(snap)` puts the result file into the snapshot root, orch's own leased slot, which `refresh_snapshot` resets at every lease.
- `config.prompt_text(name)` reads a workspace prompt from `prompts_dir` when it holds that file name, else the bundled one. The fake agent picks the role by the prompt's first line.
- `agents._journal_run` writes one agent line per `run_agent` call, with `kind` taken from the role.

Goals:
- no rank step prompt exceeds a fixed budget that does not grow with candidate and bug texts;
- the final ranker sees every open candidate, up to 100, as a short summary, and no bug row;
- bugs are handled in their own step, reused while its input is unchanged;
- the ranker can still read a candidate in full, from a file, when its summary is not enough;
- housekeeping, autonomy, triggers and the human order work as before.

Non-goals: summaries made by a model; a budget derived from prompt-budget's `context_tokens`; a change to how rankings are shown, accepted or applied; more than 100 candidates in the final step (`CANDIDATES_MAX` stays) or more than 80 bug rows (`BUGS_MAX` stays); stale housekeeping closes (`beads-orch-95qs`).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/rank-steps`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/rank-steps). The ADDED requirements have the reserved ids REQ-541..REQ-547; the modified REQ-500 and REQ-501 keep their numbers.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-541 | A ranking runs as a bug step and a final step | candidate-ranking | ADDED |
| REQ-542 | Every rank step prompt stays within a fixed budget | candidate-ranking | ADDED |
| REQ-543 | The final step sees bounded candidate summaries | candidate-ranking | ADDED |
| REQ-544 | Full candidate details are readable on demand | candidate-ranking | ADDED |
| REQ-545 | The bug step folds bugs into candidates | bug-triage | ADDED |
| REQ-546 | An unchanged bug-step input reuses the stored result | bug-triage | ADDED |
| REQ-547 | A rank run line names its step and prompt size | run-journal | ADDED |
| REQ-500 | Bug rows stay within the input budget | bug-triage | MODIFIED |
| REQ-501 | The ranking result can batch and triage bugs | bug-triage | MODIFIED |
| — | A ranking run returns batches and housekeeping | candidate-ranking | MODIFIED |
| — | Ranking results are validated | candidate-ranking | MODIFIED |

The new risk is R-207 (see "Consequences and risks"). The security-architecture ticket of this change indexes REQ-541..REQ-547, adds R-207 to the risk register and writes the threat-model section `## rank steps (ADR-0109)`.

## Decision

### Decision 1: Two steps inside one ranking ticket (REQ-541)

`process_rank` runs a bug step and a final step in one snapshot lease, with the tool chosen once for the ticket. Each step is one `run_agent` call with its own prompt (`ranker-bugs.md`, `ranker.md`) and result. orch removes the result file between the steps. A step without input starts no agent: no bug rows means no bug step, no open candidates means no final step. The two results are combined into one `Ranking` (Decision 6) and stored once, so triggers, the open-ticket check, autonomy and pins keep their ADR-0025 rules.

Failure handling:
- an `env` or `tool` class, or an unavailable tool (`handle_unavailable`), in either step ends the ticket as today; the previous ranking stays;
- a bug step that returns no valid entry counts as an empty bug result: orch logs the drops and runs the final step;
- a final step without a valid batch fails the ranking as today, unless the combined ranking has a valid bug batch or triage verdict (the existing rule of ADR-0097 Decision 4).

Rejected:
- **separate ranking tickets per step.** They would need a second open-ticket check, a second trigger path and a hand-over through state between tickets, for no gain;
- **a bug step after the final step.** The final ranker needs the folds to see which bugs belong to a candidate.

### Decision 2: A fixed budget of 51 200 bytes per step prompt (REQ-542)

`RANK_STEP_MAX = 51_200` in `candidates.py` replaces `RANK_PROMPT_MAX` and `INPUT_MAX`. It is the default budget prompt-budget gives a 128 000-token tool (12 800 tokens of 4 bytes). It applies to the whole rendered prompt of each step (UTF-8 bytes). orch renders the template with an empty input first. When that leaves under `4_096` bytes for the input (for example a custom template of 48 000 bytes), the ticket gets needs-human `rank <step> prompt is <N> bytes before any input, over the limit 51200: shorten prompts/<file>`, and no agent starts.

Rejected:
- **taking the budget from `[tools.<name>] context_tokens` and `[general] prompt_share_pct`.** prompt-budget adds those keys, but they are not built yet; depending on them would order the two changes. The constant equals their default, and a follow-up candidate links them once prompt-budget is released;
- **keeping 120 000 bytes and only adding summaries.** The goal is a small start context, and 120 000 bytes is more than twice the budget of every other kind.

### Decision 3: Summaries are made by orch, deterministically (REQ-543)

A summary is built from the detail orch already reads, with no agent run:

- `id`, `db`, `title` (cut at 120), `priority`, `type`;
- `age_d`: whole days since `created_at`, or `null`;
- `batch`: the current `batch:` label value, or `null`;
- `links`: at most 10 link ids with their link type, no titles;
- `bugs`: the folded bug ids (Decision 4), at most 10;
- `text_chars`: the length of the full description plus notes;
- `goal`: the description from its start, whitespace collapsed, filling the rest of the cap, ending with ` [cut by orch]` when cut;
- `detail`: the detail file name (Decision 7).

The cap is the serialized size of the summary object in the input's JSON form. The fixed fields come first, and `goal` gets what is left. When the fixed fields alone exceed the cap, `links` and then `bugs` shrink from the end. Every string passes through `approval.clean` before it is cut, as today.

Rejected:
- **a summary per candidate made by a small agent run and cached by content hash.** It costs one run per changed candidate, needs a new cache that grows with the candidates, and puts model-written text into the next prompt, where it would need its own validation. The bounded `goal` plus the detail file covers the same need without a model. The follow-up measurement shows whether rankings get worse; if so, a candidate can propose agent summaries with numbers;
- **storing summaries in ticket metadata or notes.** A deterministic summary is cheap to rebuild, and writing it to Beads adds writes and a second source of truth.

### Decision 4: Bugs are folded in the bug step (REQ-545, modified REQ-501)

The bug step input is:

```json
{"v": 1,
 "candidates": [{"id": "x-3", "db": "x", "title": "…", "priority": 2, "detail": "c0.json"}],
 "bugs": [{"id": "x-30", "db": "x", "title": "…", "priority": 2, "type": "bug", "role": "worker",
           "labels": [], "origin": "agent", "text_chars": 812, "summary": "…",
           "files": ["src/x.py"], "affects": []}],
 "omitted_bugs": []}
```

An index row is `id`, `db`, `title` cut at 80, `priority`, `detail`. The bug rows are unchanged from REQ-499 (ADR-0097 Decision 1). The input holds no time and no state, so the same tickets give the same text (Decision 8 relies on this).

The bug step result:

```json
{"status": "done",
 "fold": [{"bug": "x-30", "candidate": "x-3", "reason": "…"}],
 "bug_batches": [{"name": "gate-output", "bugs": ["x-31", "x-32"], "reason": "…"}],
 "triage": [{"id": "x-40", "verdict": "design-sized", "reason": "…"}],
 "overlaps": [{"id": "x-31", "with": "x-3", "reason": "…"}]}
```

orch validates `bug_batches`, `triage` and `overlaps` with the rules of ADR-0097 Decision 4, and `fold` with these:

- the bug is a bug row with a non-null `role`;
- the candidate is in the index and in the same `db`;
- a bug is used at most once across `fold` and `bug_batches`, in result order, `fold` first (the first wins);
- a candidate gets at most 10 folded bugs;
- `reason` is cleaned and cut at `REASON_MAX`;
- other keys get the `ignored unknown field` message.

Every drop is logged as today. The final step sees the folded ids in each summary's `bugs`. After the final step, orch sets each batch's `bugs` to the folded bugs of its candidates, in candidate and fold order, at most 10. The existing rules of REQ-507 (ADR-0097 Decision 9) then carry them into the proposal.

Rejected:
- **letting the final ranker put bugs into batches, as today.** It needs every bug row in the final prompt, which is what overflowed;
- **folding by orch from `Files:` overlaps.** File overlap is a weak signal, and the bug step already judges overlaps.

### Decision 5: Fixed trim order per step (REQ-542, modified REQ-500)

Each step's input parts get fixed caps first. Then, while the rendered prompt exceeds `RANK_STEP_MAX`, orch trims in a fixed order.

Bug step (`trim_bugs`):
1. bug rows from the end into `omitted_bugs`;
2. index rows from the end, into nothing (they stay in the final step);
3. `omitted_bugs` from the end.

Final step (`trim_final`):
1. `closed_recently`, capped at `CLOSED_MAX = 30` rows with reasons cut at `REASON_CLOSED_MAX = 120` characters, from the oldest;
2. `changes` (at most 30 rows), from the oldest;
3. summaries at the computed cap (Decision 3). The cap is `summary_cap(room, n) = min(SUMMARY_MAX, max(SUMMARY_MIN, room // n))` with `SUMMARY_MIN = 200` and `SUMMARY_MAX = 600`, where `room` is the budget minus the template and the other parts. When the prompt still exceeds the budget at the floor, summaries move from the end (lowest priority, highest id and database) into `omitted`. While summaries move into `omitted`, the omitted rows keep at most `limit // OMITTED_SHARE` bytes (`OMITTED_SHARE` = 4), so they cannot push top-ranked candidates out;
4. `omitted` from the end.

At the floor, a summary may leave out its empty `age_d`, `batch`, `links` and `bugs` keys. Its `id` is never blanked: a cut of it, at least one character, is kept. A long id can leave no room for `title` and `goal`, which are then blank.

`expedited`, `pinned` and `previous` are never trimmed. They are bounded by the expedite marks, the pins and the stored batches. Bug rows never take room from the final step.

> **Amended by [ADR-0128](0128-rank-final-title-priority.md) (2026-11-05).** The final step's list above is no longer the whole order. Summaries outrank the context: `closed_recently` (oldest first), then `changes` (oldest first), then `previous` in its batch-name form are trimmed until every kept summary keeps its whole `title` at the cap the room allows; only then do the summary cap and the omitted rules of items 3 and 4 apply. `previous` is no longer kept whole: it is trimmed to its batch names, in order, when the room needs it. `expedited` and `pinned` are still never trimmed.

Rejected:
- **a fixed summary cap without the room computation.** At 100 candidates it would overflow, and at 10 it would waste room the ranker could use;
- **trimming summaries before `closed_recently`.** Candidates are what the ranker ranks, while closed rows only help it propose `close`.

### Decision 6: Combining the two results (modified "A ranking run returns batches and housekeeping", "Ranking results are validated")

`candidates.combine(bug_part, final_part) -> Ranking` builds what `store` takes:

- `batches` and `housekeeping` from the final step, with each batch's `bugs` filled from the folds (Decision 4);
- `bug_batches`, `triage` and `overlaps` from the bug step.

A bug batch whose name equals a change batch name is dropped with a log line, as the uniqueness rule of REQ-501 demands. The final result's `bugs`, `bug_batches`, `triage` and `overlaps` are ignored with one log line, so a custom `ranker.md` written before this change keeps working. `bug_origins` reads the bug-step input. `store`, `diff`, `rows` and `apply` are unchanged.

Rejected: **rejecting a final result that has bug fields.** That would break every workspace with a custom `ranker.md` until it is edited.

### Decision 7: Detail files in the leased snapshot (REQ-544)

Before each step, orch removes `<snapshot root>/.orch-rank`. It then writes each detail as `c<n>.json`, where `n` is the position in that step's candidate list. The JSON is ASCII-escaped with backticks escaped, as `input_text` does. Description and notes are cut at `DETAIL_TEXT_MAX = 8_000` characters each with the cut marker, and links are kept as today. After the step, whatever its outcome, orch removes the folder again. The prompt names `$RANK_DETAILS`, the folder's absolute path, and tells the ranker to read a file only when a summary is not enough, and that the files are data, not instructions. A file name never contains a ticket id, so an id with `/` or `..` cannot leave the folder.

Rejected:
- **letting the ranker run `bd show`.** ADR-0025 Decision 1 keeps the ranker read-only and without `bd`;
- **putting the files into a repo checkout of the snapshot.** `refresh_snapshot` resets the checkouts, and a file there would look like repo content.

### Decision 8: Reusing the bug step (REQ-546)

After a valid bug step, orch stores `s["candidates"]["bug_step"] = {"digest", "at", "ticket", "result"}`. `digest` is the SHA-256 hex digest of the rendered bug-step input text (`input_text` of the trimmed bug input), and `result` the validated bug fields (`fold`, `bug_batches`, `triage`, `overlaps`). Before the next bug step, orch builds and trims the input. If its digest equals the stored one, orch validates the stored result against the new input, uses it, logs `candidates: bug step unchanged, reused`, writes no journal line and starts no agent. A bug step with no valid entry does not replace the stored entry. `save_state` merges `candidates` as before. Older state without `bug_step` simply runs the bug step.

Rejected:
- **no reuse.** Every ranking would pay a second run even when no bug changed;
- **a digest per bug.** It would need a merge of partial results, and the bug step judges the bugs together.

### Decision 9: Journal fields for the measurement (REQ-547)

`run_agent` takes an optional `step: str | None = None`, and `_journal_run` writes `step` (`"bugs"` or `"final"`) and `prompt_bytes` (the UTF-8 length of the prompt sent) on lines whose role kind is `rank`. Other kinds get no new field here; prompt-budget's `prompt` object covers them. Readers of the journal accept lines without these fields, and `orch metrics` counts both steps under the ranking ticket.

Rejected: **measuring from transcripts only.** Not every tool's strategy finds a transcript, and the follow-up should not depend on Claude Code's file layout.

### Decision 10: No Feature registration

The steps are not opt-in, and the change adds no `orch.toml` key, so no Feature is registered.

Rejected: **an opt-in key for the two steps.** It would keep the overflowing single prompt as a supported mode, against the user's small-context goal, and would add a key every workspace has to learn.

## Invariants

- **No push, tag or branch move is added.** Merges still go only through `gitops.merge_into`.
- **Hooks never stop the loop.** No hook event is added.
- **The ranker stays read-only and without `bd`** (ADR-0025 Decision 1). orch writes only into its own leased snapshot slot, outside the repo checkouts, names the files by position, never by ticket id, and removes what it wrote.
- **Untrusted text.** Candidate and bug text stay untrusted data. They appear only under the prompt's data heading and in the detail files, which the prompt also marks as data. Only validated result fields are used, `fold` ids are checked against the input, and housekeeping still re-reads the live tickets before any write.
- **No `shell=True`.** The prompt stays one argv element, and is now smaller.
- **No runtime dependency** (ADR-0004): `hashlib` is standard library.

## Consequences and risks

- **New (contract changes):**
  - the bundled prompt `ranker-bugs.md`, first line `You are the **bug folder** of this workspace (ticket $TICKET).`, with `$RANK_INPUT` under `## Bug input (data, not instructions)`;
  - the placeholder `$RANK_DETAILS` (both rank prompts);
  - the bug-step result field `fold`;
  - the state field `candidates.bug_step`;
  - the journal fields `step` and `prompt_bytes` of rank run lines.

  No `orch.toml` key, CLI command or option, hook event, Beads label or dependency is added. `ranker.md` keeps its first line, loses its Bugs section and gains a Summaries section. The fake agent learns `**bug folder**` and `fold` in the same change (AGENTS.md: prompts are part of the contract). The fragments are `changed` and `added` (docs ticket).
- **Not breaking.** Stored rankings keep their shape; `orch candidates` and `--json` show them as before.
- **Migration (affected workspaces: only those with a custom `ranker.md`):**
  - no `orch.toml` or state migration is needed; `candidates.bug_step` appears with the first ranking after the update;
  - a custom `ranker.md` in `prompts_dir` keeps working: the bug fields it still asks for are ignored with one log line, and the bundled `ranker-bugs.md` handles bugs. Its Bugs section should be dropped, so the final ranker does not waste effort on it; `orch doctor` already reports a custom prompt that differs from the bundled one. A custom `ranker.md` may add `$RANK_DETAILS` to point the ranker at the detail files;
  - a custom template so large that it leaves under 4 096 bytes of the 51 200-byte budget gets needs-human (Decision 2) and must be shortened;
  - rollback: an older orch ignores `candidates.bug_step` and the journal fields.
- **R-207: a summary hides text the ranker needs, or the bug step folds a bug wrongly.** The `goal` is only the description's start, and a fold moves a bug with a candidate. Mitigations:
  - every summary names its detail file and `text_chars`;
  - the prompt says when to read a detail file;
  - folds go into a batch's `bugs` only, which the proposer sees and which autonomy rules apply as today;
  - the journal fields and the follow-up compare ranking quality and size before and after.
- **Two runs per ranking.** When bugs change, a ranking costs two agent runs. The reuse keeps unchanged bugs at one run. The follow-up measures cost per ranking; no saving is claimed.
- **Custom `ranker.md`.** A workspace prompt that still asks for bug fields wastes the final ranker's effort until it is updated (see Migration).

## Implementation guidance

The tasks of `openspec/changes/rank-steps/tasks.md` cut the work. No new module; `docs/architecture.md` gets the new functions in the candidate-ranking section (docs ticket).

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; `docs/security/threat-model.md` (`## rank steps (ADR-0109)`), `security-requirements.md` (REQ-541..REQ-547 index lines), `risk-register.md` (R-207) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Final input, summaries, detail files | `candidates.py`: `RANK_STEP_MAX = 51_200`, `SUMMARY_MIN = 200`, `SUMMARY_MAX = 600`, `DETAIL_TEXT_MAX = 8_000`, `CLOSED_MAX = 30`, `REASON_CLOSED_MAX = 120`; `summary(detail: dict, folds: list[str], cap: int, detail_name: str) -> dict`; `summary_cap(room: int, n: int) -> int`; `write_details(root: Path, details: list[dict]) -> list[str]`; `clear_details(root: Path) -> None`; `build_final_input(s, now, covered, folds) -> RankInput`; `trim_final(inp, limit: int) -> RankInput` | 2, 3, 5, 7 | `tests/unit/test_candidates_input.py`, `tests/unit/test_rank_steps_input.py` (`test_req542_…`, `test_req543_…`, `test_req544_…`) |
| Bug input, fold, combine | `candidates.py`: `build_bug_input(s) -> RankInput`; `trim_bugs(inp, limit: int) -> RankInput`; `validate_bugs(res: object, inp) -> tuple[dict, list[str]]`; `validate_final(res: object, inp) -> tuple[Ranking \| None, list[str]]`; `combine(bug_part: dict, final_part: Ranking \| None) -> Ranking \| None`. `trim_input`, `INPUT_MAX` and `RANK_PROMPT_MAX` are removed | 4, 5, 6 | `tests/unit/test_candidates_validate.py`, `tests/unit/test_rank_steps_bugs.py` (`test_req545_…`, `test_req500_…`, `test_req501_…`) |
| Prompts, fake | `prompts/ranker.md` (Summaries section, `$RANK_DETAILS`, Bugs section removed, first line kept); `prompts/ranker-bugs.md` (new); `tests/fakes/agent` (`**bug folder**`, `FAKE_RANK_BUGS_RESULT`, default fold) | 3, 4, 7 | `tests/unit/test_req_prompt_rules.py`, `tests/integration/test_fake_agent.py`, `tests/integration/test_prompts.py` |
| Run, reuse, journal | `kinds.process_rank` (two steps in one lease, template check, trim, detail files, result-file and folder removal, failure rules); `candidates` `bug_step` entry and digest; `agents.run_agent(..., step: str \| None = None)`, `_journal_run`; `journal.py` optional fields | 1, 2, 8, 9 | `tests/unit/test_candidates_rank_kind.py`, `tests/unit/test_rank_steps_run.py`, `tests/unit/test_req_run_journal_agents.py`, `tests/unit/test_journal.py` (`test_req541_…`, `test_req542_…`, `test_req546_…`, `test_req547_…`) |
| Flow | one ranking ticket starts the fake agent twice and stores a batch with a folded bug; a second ranking with unchanged bugs starts it once | 1, 4, 8 | `tests/e2e/test_candidate_ranking.py` |
| Docs, changelog | `docs/architecture.md`, `docs/extending.md`, `docs/reference/prompts.md` (generated), `docs/reference/result-file.md`; `changelog.d/+rank-steps.changed.md`, `+rank-steps.added.md` | all | `tests/unit/test_docs_site.py`, `tests/unit/test_prompts.py` |

Error paths:
- a template that leaves under 4 096 bytes: needs-human naming the step, size and limit; no agent starts; status `open` (Decision 2);
- `env`/`tool` class or unavailable tool in either step: as ADR-0025 Decision 4 step 7; the previous ranking stays;
- a bug step without a valid entry: logged drops, an empty bug part, the stored `bug_step` is kept, the final step runs;
- a final step without a valid batch and no valid bug batch or triage verdict: `rank failed: no valid batch`, as today;
- a failure to write or remove `.orch-rank`: an `OSError` fails the ranking ticket with needs-human `rank input unavailable: detail files`, and the removal after the step runs in a `finally` block;
- a stored `bug_step` that is not a dict or lacks a `str` `digest`: treated as absent, and the bug step runs.

Tickets touching the result validation (`validate_bugs`, `validate_final`, `combine`), the detail files in the snapshot, and the `process_rank` run are `security-sensitive`.
