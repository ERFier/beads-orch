# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirement has the reserved id REQ-293 and the ADR the reserved number ADR-0056; keep both.

There is no new e2e test: the drop is a dict edit (unit), and the checks run in one step, one kind or one command with the fake `bd` (unit or integration). `tests/fakes/` does not change. No existing test changes its expectations, and none is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0056-pin-lifetime.md`.
  - Content: design Decisions 1–4, their rejected alternatives, the invariants and the risks, the observation of the proposal's Why (pins of `beads-orch-gjf0` and `beads-orch-hbro` kept after their close on 2026-10-27). It builds on ADR-0025 Decisions 4 (pins in the state) and 6 (pinned rows) and names the added requirement REQ-293 (`candidate-ranking`).
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style, and add REQ-293 with class `spec` to the Requirement index of `docs/security/threat-model.md`. No new `R-` id.
  - Files: `docs/adr/0056-pin-lifetime.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify: the ADR names the candidate `beads-orch-ctqw`, the log line `candidates: pin of <id> used up (<reason>)` with its four reasons, and says the change is not BREAKING for `orch.toml`, `state.json`, result files or the journal and adds no `orch.toml` key, state field, hook event or CLI option. The doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Used-up pins

- [ ] 2.1 In `candidates.py` (design Decisions 2 and 4):
  - the pure `pin_spent(cid, issues) -> str | None`: `None` when any issue in `issues` with id `cid` is open with the label `openspec-candidate` and without a `role:` label; else `not a candidate` when any of them is open; else `closed` when any is closed; else `not found`;
  - `drop_pins(s, spent) -> list[str]` as in Decision 4: removes the ids, keeps the order of the others, writes `v`, `pins` and `pinned = []` only when a pinned id was removed, and returns `candidates: pin of <id> used up (<reason>)` per removed id;
  - `RankInput` gains `spent: tuple[tuple[str, str], ...] = ()`; `build_input` computes it from the rows it already reads, in pin order, and leaves those ids out of `doc["pinned"]`.
  - Files: `src/beads_orch/candidates.py`, `tests/unit/test_candidates_state.py`, `tests/unit/test_candidates_input.py`.
  - Verify (unit):
    - `test_req293_pin_spent`, parametrized: open candidate → `None`; open candidate with `needs-human` → `None`; open epic with the label → `None`; closed → `closed`; open without the label → `not a candidate`; open with `role:worker` → `not a candidate`; no issue → `not found`; one closed and one open candidate with the same id in two repos → `None`.
    - `test_req293_drop_pins`: pins `[x-3, x-7, x-9]`, drop `[(x-7, "closed"), (x-5, "closed")]` → pins `[x-3, x-9]`, exactly one line `candidates: pin of x-7 used up (closed)`; dropping only unpinned ids leaves `s` byte-identical as JSON and returns `[]`; a legacy `pinned` list of batch names is converted as `_pins` does.
    - `test_req293_ranking_input_leaves_out_spent_pins` (`tests/unit/test_candidates_input.py`, with the existing fake rows): pins `[x-3, x-7]`, `x-3` closed → `doc["pinned"] == [{"id": "x-7", …}]`, `spent == (("x-3", "closed"),)`, and the number of `bd` calls equals that of the existing input test.
  - TEST: `python -m pytest -q tests/unit/test_candidates_state.py tests/unit/test_candidates_input.py`

- [ ] 2.2 Drop used-up pins in the ranking run and the pipeline (design Decision 3, points 1–3).
  - `kinds.py`: right after `candidates.build_input`, `candidates.drop_pins(s, inp.spent)`, log each line, save the state when a line was returned; then the run goes on as today.
  - `pipeline.py`: `_note_proposed` calls `drop_pins` for `p["candidates"]` with `proposed in <p["ticket"]>` and logs the lines; `_close_candidates` calls `drop_pins` with `closed` for each id after its successful `bd_close` and logs the lines. The step saves the state as today.
  - Files: `src/beads_orch/kinds.py`, `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_proposal.py`, `tests/unit/test_pipeline_candidates.py`, `tests/unit/test_candidates_rank_kind.py` (new).
  - Verify:
    - `test_req293_proposed_pin_dropped` (unit, `tests/unit/test_pipeline_proposal.py`): pins `[x-3, x-7]`, a merged proposal `x-20` for candidates `[x-3]` → after `propose` is done the pins are `[x-7]` and the log has `candidates: pin of x-3 used up (proposed in x-20)`; with the proposal still open the pins are unchanged.
    - `test_req293_closed_candidate_pin_dropped` (unit, `tests/unit/test_pipeline_candidates.py`, with that file's existing `issue`/`bd_close` stand-ins): `close-candidates` closes pinned `x-3` and skips pinned `x-5` (already closed) → pins hold `x-5` but not `x-3`, one used-up line for `x-3`.
    - `test_req293_ranking_run_drops_spent_pins` (unit, new `tests/unit/test_candidates_rank_kind.py`; `kinds.process_rank` in-process with `candidates.build_input` returning a `RankInput` whose `spent` is `(("x-3", "closed"),)` and `run_agent` replaced by a stand-in that records the state and fails the run): pins `[x-3, x-7]` → when the agent is called, the saved state has pins `[x-7]` and the log has the used-up line. The rank kind is otherwise covered only by `tests/e2e/test_candidate_ranking.py`, which stays unchanged.
  - TEST: `python -m pytest -q tests/unit/test_pipeline_proposal.py tests/unit/test_pipeline_candidates.py tests/unit/test_candidates_rank_kind.py`

- [ ] 2.3 Check pins outside the stored batches in `orch candidates` (design Decision 3, point 4).
  - `cli._candidates_show`: for each id of `candidates.missing_pinned(entry(s))`, `issue(db, id)` for every repo; if any call raises, keep the pin; else `pin_spent` on the issues found. `drop_pins` with the used-up ones, log the lines, recompute the entry, then show and save as today (also save when only pins changed and no ranking is stored).
  - Files: `src/beads_orch/cli.py`, `tests/integration/test_candidates_cli.py`.
  - Verify (integration, fake `bd`):
    - `test_req293_view_drops_spent_pin`, parametrized over the spec scenarios "Pin outside the ranking checked by the view" (label removed → `not a candidate`, no missing line in the table and not in `--json` `missing_pinned`) and "Candidate closed by its change" (closed → `closed`).
    - `test_req293_view_keeps_unranked_open_pin`: "New candidate not yet ranked" → pin kept, `pinned candidate x-11 is not in this ranking` shown.
    - `test_req293_view_keeps_pin_when_bd_fails`: "Beads unreadable" → pin kept, no used-up line, exit 0.
    - A pin inside a stored batch causes no `bd show` call for it (count the fake's calls).
  - TEST: `python -m pytest -q tests/integration/test_candidates_cli.py`

## 3. Docs

- [ ] 3.1 Update the user docs and add the fragment.
  - `docs/extending.md`, candidates section (`orch candidates pin`): a pin ends when its candidate is closed, stops being a candidate, is found in no repo, or the pipeline proposes its change; where orch checks it; the log line; a held candidate keeps its pin. The ranking input's `pinned` lists only open pins.
  - `docs/architecture.md`, state table row `candidates`: `pins` (candidate ids set by `orch candidates pin`, dropped when used up; a legacy `pinned` list of batch names is converted) instead of `pinned` (batch names).
  - `changelog.d/+pin-lifetime.fixed.md`: one `fixed` fragment ("A pin now ends when its candidate is closed, stops being a candidate or its change is proposed; `orch candidates` no longer reports closed pinned candidates as missing.").
  - Files: `docs/extending.md`, `docs/architecture.md`, `changelog.d/+pin-lifetime.fixed.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under fixed; the doc checks pass.
  - TEST: `python -m pytest -q tests/unit`
