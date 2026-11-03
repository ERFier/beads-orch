# Design

## Context

This design fits these code facts (develop at 20d2c3e9):
- `kinds.process_rank` (kind `rank`) picks the tool, claims the ranking ticket, calls `candidates.build_input`, and leases one snapshot slot (`gitops.snapshot_lease(all_dbs())`). Inside the lease it renders `ranker.md` with `$RANK_INPUT`, trims the input to `RANK_PROMPT_MAX - template` with `candidates.trim_input`, and calls `run_agent` once. It then validates the result with `candidates.validate`, stores it with `candidates.store`, and applies at autonomy 2 and 3.
- `candidates.build_input` reads every repo with one `bd list --all` and makes one `bd show` per candidate (`_detail`, up to `CANDIDATES_MAX` = 100), with description and notes cut at `TEXT_MAX` = 1 200 characters each and up to 10 links. Bug rows come from the list rows only (`_bug_row`, REQ-499), up to `BUGS_MAX` = 80. `closed_recently` holds up to 50 rows with reasons cut at 300 characters.
- `trim_input` moves bug rows to `omitted_bugs` first, then candidates to `omitted`, then shortens the omitted lists (ADR-0097 Decision 2).
- `candidates.validate(res, inp)` checks `batches` (with `bugs`, REQ-507), `housekeeping`, `bug_batches`, `triage` and `overlaps` against the input. `SIZES` is `S`, `M`, `L`, `XL`.
- Housekeeping is applied through `candidates.apply`, which re-reads every named id with `bd show` and skips a proposal whose candidate is no longer open (`_live`). This keeps working unchanged for candidates the final step saw only as summaries.
- `agents.result_path(snap)` puts the result file into the snapshot root. That root is orch's own leased slot, which holds one checkout per repo. orch resets it with `refresh_snapshot` at every lease.
- `config.prompt_text(name)` reads a prompt from the workspace's `prompts_dir` when it holds that file name, else the bundled one. The fake agent (`tests/fakes/agent`) picks the role by the prompt's first line.
- `agents._journal_run` writes one agent line per `run_agent` call, with `kind` taken from the role.

The proposal's Why uses the measurements of the 33 rank transcripts in the run journal.

Security contracts touched: the security model of `docs/architecture.md` (candidate and bug text is untrusted data, and only known result fields are used) and ADR-0025 Decision 1 (the ranker runs with a read-only tool in the snapshot and does not query `bd`).

## Goals / Non-Goals

Goals:
- No rank step prompt exceeds a fixed budget that does not grow with the candidate and bug texts.
- The final ranker sees every open candidate, up to 100, as a short summary, and no bug row.
- Bugs are handled in their own step, which is reused while its input is unchanged.
- The ranker can still read a candidate in full, from a file, when its summary is not enough.
- Housekeeping, autonomy, triggers and the human order work as before.

Non-goals:
- Summaries made by a model.
- A budget derived from prompt-budget's `context_tokens`.
- A change to how rankings are shown, accepted or applied.

## Decisions

### Decision 1: Two steps inside one ranking ticket

`process_rank` runs a bug step and a final step in one snapshot lease, with the tool chosen once for the ticket. Each step is one `run_agent` call with its own prompt and result. orch removes the result file between the steps. A step with no input starts no agent: no bug rows means no bug step, and no open candidates means no final step. The two results are combined into one `Ranking` (Decision 6) and stored once, so triggers, the open-ticket check, autonomy and pins keep their ADR-0025 rules.

Failure handling:
- An `env` or `tool` class, or an unavailable tool (`handle_unavailable`), in either step ends the ticket as today. The previous ranking stays.
- A bug step that returns no valid entry counts as an empty bug result: orch logs the drops and runs the final step.
- A final step without a valid batch fails the ranking as today, unless the combined ranking has a valid bug batch or triage verdict (the existing rule).

Rejected:
- Separate ranking tickets per step. They would need a second open-ticket check, a second trigger path and a hand-over through state between tickets, for no gain.
- A bug step after the final step. The final ranker needs the folds to see which bugs belong to a candidate.

### Decision 2: A fixed budget of 51 200 bytes per step prompt

`RANK_STEP_MAX = 51_200` in `candidates.py` replaces `RANK_PROMPT_MAX` and `INPUT_MAX`. It is the default budget prompt-budget gives a 128 000-token tool (12 800 tokens of 4 bytes). It applies to the whole rendered prompt of each step. orch renders the template with an empty input first. When that leaves under 4 096 bytes for the input (for example a custom template of 48 000 bytes), the ticket gets needs-human `rank <step> prompt is N bytes before any input, over the limit 51200: shorten prompts/<file>`, and no agent starts.

Rejected:
- Taking the budget from `[tools.<name>] context_tokens` and `[general] prompt_share_pct`. prompt-budget adds those keys, but they are not built yet. Depending on them would order the two changes. The constant equals their default, and the follow-up candidate links them.
- Keeping 120 000 bytes and only adding summaries. The goal is a small start context, and 120 000 bytes is more than twice the budget of every other kind.

### Decision 3: Summaries are made by orch, deterministically

A summary is built from the detail orch already reads:
- `id`, `db`, `title` (cut at 120), `priority`, `type`;
- `age_d`: whole days since `created_at`, or null;
- `batch`: the current `batch:` label value, or null;
- `links`: at most 10 link ids with their link type, no titles;
- `bugs`: the folded bug ids (Decision 4), at most 10;
- `text_chars`: the length of the full description plus notes;
- `goal`: the description from its start, whitespace collapsed, filling the rest of the cap, with ` [cut by orch]` when cut;
- `detail`: the detail file (Decision 7).

The cap is the serialized size of the summary object in the input's JSON form. The fixed fields come first, and `goal` gets what is left. When the fixed fields alone exceed the cap, `links` and then `bugs` shrink from the end. The ids stay countable, because `text_chars` and the detail file still name the full candidate.

Rejected:
- A summary per candidate made by a small agent run and cached by content hash. It costs one run per changed candidate, and it needs a new cache that can grow with the candidates. It also puts model-written text into the next prompt, where it would need its own validation. The bounded `goal` plus the detail file covers the same need without a model. The follow-up measurement shows whether rankings get worse; if so, a candidate can propose agent summaries with numbers.
- Storing summaries in ticket metadata or notes. A deterministic summary is cheap to rebuild, and writing it to Beads would add writes and a second source of truth.

### Decision 4: Bugs are folded in the bug step

The bug step input is `{"v": 1, "candidates": [index rows], "bugs": [...], "omitted_bugs": [...]}`. An index row is `id`, `db`, `title` cut at 80, `priority`, `detail`. The bug rows are unchanged from REQ-499. The input holds no time and no state, so the same tickets give the same text.

The result fields:
- `fold`: a list of `{"bug", "candidate", "reason"}`;
- `bug_batches`, `triage` and `overlaps`, as in REQ-501.

orch validates them with today's rules, plus these for `fold`:
- the bug is a bug row with a role;
- the candidate is in the index and in the same db;
- a bug is used once across folds and bug batches, in result order, `fold` first;
- a candidate gets at most 10 folded bugs.

The final step sees the folded ids in each summary's `bugs`. After the final step, orch sets each batch's `bugs` to the folded bugs of its candidates, in candidate and fold order, at most 10. The existing rules of REQ-507 then carry them into the proposal.

Rejected:
- Letting the final ranker put bugs into batches, as today. It needs every bug row in the final prompt, which is what overflowed.
- Folding by orch from `Files:` overlaps. File overlap is a weak signal, and the bug step already judges overlaps.

### Decision 5: Fixed trim order per step

Each step's input parts have fixed caps first. Then, while the rendered prompt exceeds `RANK_STEP_MAX`, orch trims in a fixed order:

Bug step:
1. Bug rows from the end into `omitted_bugs`.
2. Index rows from the end into nothing. They stay in the final step.
3. `omitted_bugs` from the end.

Final step:
1. `closed_recently`, capped at 30 rows with reasons cut at 120 characters, from the oldest.
2. `changes` (at most 30 rows), from the oldest.
3. Summaries at the computed cap (Decision 3). The cap is `floor(room / n)`, clamped to 200 to 600 bytes, where `room` is the budget minus the template and the other parts. Below the floor, summaries move from the end (lowest priority, highest id and database) into `omitted`.
4. `omitted` from the end.

`expedited`, `pinned` and `previous` are never trimmed. They are bounded by the expedite marks, the pins and the stored batches.

Rejected:
- A fixed summary cap without the room computation. At 100 candidates it would overflow, and at 10 it would waste room the ranker could use.
- Trimming summaries before `closed_recently`. Candidates are what the ranker ranks, while closed rows only help it propose `close`.

### Decision 6: Combining the two results

`candidates.combine(bug_part, final_part)` builds the `Ranking` that `store` takes:
- `batches` and `housekeeping` from the final step, with `bugs` filled from the folds;
- `bug_batches`, `triage` and `overlaps` from the bug step.

A bug batch whose name equals a change batch name is dropped with a log line, as the uniqueness rule of REQ-501 already demands. The final result's `bugs`, `bug_batches`, `triage` and `overlaps` are ignored with one log line, so a custom `ranker.md` written before this change keeps working. `bug_origins` reads the bug-step input. `store`, `diff`, `rows` and `apply` are unchanged.

Rejected:
- Rejecting a final result that has bug fields. That would break every workspace with a custom `ranker.md` until it is edited.

### Decision 7: Detail files in the leased snapshot

Before each step, orch removes `<snapshot root>/.orch-rank`. It then writes each detail as `c<n>.json`, where `n` is the position in that step's candidate list. The JSON is ASCII-escaped with backticks escaped, as `input_text` does. Description and notes are cut at `DETAIL_TEXT_MAX` = 8 000 characters each with the cut marker, and links are kept as today. After the step, whatever its outcome, orch removes the folder again. The prompt names `$RANK_DETAILS`, the folder's absolute path, and tells the ranker to read a file only when a summary is not enough. A file name never contains a ticket id, so an id with `/` or `..` cannot leave the folder.

Rejected:
- Letting the ranker run `bd show`. ADR-0025 Decision 1 keeps the ranker read-only and without `bd`.
- Putting the files into a repo checkout of the snapshot. `refresh_snapshot` resets the checkouts, and a file there would look like repo content.

### Decision 8: Reusing the bug step

After a valid bug step, orch stores `s["candidates"]["bug_step"] = {"digest", "at", "ticket", "result"}`. `digest` is the SHA-256 hex digest of the rendered bug-step input text, and `result` the validated bug fields. Before the next bug step, orch builds the input. If its digest equals the stored one, orch validates the stored result against the new input, uses it, logs `candidates: bug step unchanged, reused`, and starts no agent. A bug step with no valid entry does not replace the stored entry. `save_state` merges `candidates` as before. Older state without `bug_step` simply runs the bug step.

Rejected:
- No reuse. Every ranking would pay a second run even when no bug changed.
- A digest per bug. It would need a merge of partial results, and the bug step judges the bugs together.

### Decision 9: Journal fields for the measurement

`run_agent` takes an optional `step`, and `_journal_run` writes `step` and `prompt_bytes` on lines whose role kind is `rank`. Other kinds get no new field here. prompt-budget's `prompt` object covers them.

Rejected:
- Measuring from transcripts only. Not every tool's strategy finds a transcript, and the follow-up should not depend on Claude Code's file layout.

### Decision 10: No Feature registration

The steps are not opt-in, and the change adds no `orch.toml` key, so no Feature is registered.

## Invariants

- No push, tag or branch move is added. Merges still go only through `merge_into`.
- No hook event is added, so "hooks never stop the loop" is untouched.
- The ranker stays read-only and without `bd` (ADR-0025 Decision 1). orch writes only into its own leased snapshot slot, outside the repo checkouts, and removes what it wrote.
- Candidate and bug text stay untrusted data. They appear only under the prompt's data heading and in the detail files, which the prompt also marks as data. Only validated result fields are used, and housekeeping still re-reads the live tickets before any write.
- No `shell=True`. The prompt stays one argv element and is now smaller.

## Risks / Trade-offs

- **R-207: a summary hides text the ranker needs, or the bug step folds a bug wrongly.** The `goal` is only the description's start, and a fold moves a bug with a candidate. Mitigations:
  - every summary names its detail file and `text_chars`;
  - the prompt says when to read a detail file;
  - folds go into a batch's `bugs` only, which the proposer sees and which autonomy rules apply as today;
  - the journal fields and the follow-up compare ranking quality and size before and after.
- **Two runs per ranking.** When bugs change, a ranking costs two agent runs. The reuse keeps unchanged bugs at one run. The follow-up measures cost per ranking.
- **Custom `ranker.md`.** A workspace prompt still asking for bug fields wastes the final ranker's effort until it is updated. `orch doctor` reports custom prompts that differ from the bundled ones, and the `changed` fragment says what to update.

## Migration Plan

No `orch.toml` or state migration is needed. The state field `candidates.bug_step` appears with the first ranking after the update. Stored rankings keep their shape. Rollback: an older orch ignores `candidates.bug_step` and the journal fields.

## Open Questions

None.
