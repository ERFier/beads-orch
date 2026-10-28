# Proposal

## Why

- **Pins outlive their candidates.** On 2026-10-27 the user pinned `beads-orch-gjf0` and `beads-orch-hbro` with `orch candidates pin`. The change `release-step-holds` (`beads-orch-ioye`) covered both, its `close-candidates` step closed them, and 0.34.2 was released at 18:31 UTC. At 21:15 UTC `state.json` still held `candidates.pins = [gjf0, hbro]`, and every `orch candidates` showed `pinned candidate beads-orch-gjf0 is not in this ranking` (the same for `hbro`, and both in `missing_pinned` of `--json`). Earlier pins (`awqn`, `dxl`) behaved the same way.
- **Why it matters.**
  1. Noise in every candidates view and in the JSON (`missing_pinned`).
  2. The ranking input (`pinned`) hands closed ids to the ranker, whose prompt says it "may not drop" a pinned candidate.
  3. A reopened or re-filed candidate with a stale pin jumps to the front without a fresh human decision.
  4. `orch candidates pin` replaces the whole list, so a human adding a pin restates it and carries stale ids along; a closed id is then refused (`is not an open candidate`, exit 1).
- **The code never removes a pin.** `cli._candidates_pin` accepts only open candidates (`_open_candidate`), but afterwards `candidates._pins` reads `state["candidates"]["pins"]` as it is, and `candidates.rows`, `_pin_index` and `missing_pinned` only compare pins with the stored batches. Neither the ranking run, the `propose` step nor the `close-candidates` step of the pipeline touches the pins.

This change takes the candidate `beads-orch-ctqw`.

Candidates: beads-orch-ctqw

## What Changes

- **A pin is used up and dropped** when
  - its candidate is no longer open: closed, without the `openspec-candidate` label, carrying a `role:` label, or found in no repo; or
  - the pipeline proposed a change from a batch holding it (the `propose` step's proposal is merged, or reviewed and waiting for `orch approve`).
- **Every drop is logged** as `candidates: pin of <id> used up (<reason>)`, with the reason `closed`, `not a candidate`, `not found` or `proposed in <ticket>`. The other pins keep their order.
- **Where pins are checked**, each from data orch already reads or with a bounded number of reads:
  - the ranking run checks every pin against the one `bd list --all` per repo it already reads, drops the used-up ones before the agent starts, and hands the ranker only open pins;
  - the `propose` step drops the pins of the proposal's candidates when it records the proposal as proposed;
  - the `close-candidates` step drops the pin of every candidate it closes;
  - `orch candidates` checks each pin that is in no stored batch against Beads and drops it when Beads shows it is no longer open; a `bd` failure keeps the pin.
- `orch candidates pin` and `pin --clear` are unchanged; a pin is still never written to Beads.
- Docs: ADR-0056 (builds on ADR-0025 Decisions 4 and 6), its line in `docs/decisions.md`, the candidates section of `docs/extending.md`, the `candidates` row of the state table in `docs/architecture.md`, and one `fixed` fragment.

No new `orch.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command or option, module or dependency. Not BREAKING for `orch.toml`, `state.json`, result files or the journal: `candidates.pins` keeps its shape and meaning; only ids that are used up leave it.

Out of scope:
- Storing pins in Beads as a `pinned` label (design Decision 1 rejects it; state in Beads is its own candidate, `beads-orch-1t6`).
- An `orch candidates pin --add` or `--remove` option.
- Dropping a pin because its candidate carries a hold label or became an epic.
- Changing the ranker prompt, the ranking result fields or the order of the shown rows.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `candidate-ranking`: a pin ends when its candidate is no longer open or its change is proposed (REQ-293, added).

## Impact

- **Code:** `candidates.py` (a helper that drops used-up pins and returns the log lines; a pure check of a pin against the issue rows; `build_input` leaves used-up pins out of `pinned` and names them in `RankInput`), `kinds.py` (the rank kind drops them before the agent runs), `pipeline.py` (`_note_proposed` and `_close_candidates` drop pins), `cli.py` (`_candidates_show` checks pins outside the stored batches).
- **Tests:** offline, with the fake `bd`; unit tests in `tests/unit/test_candidates_state.py`, `tests/unit/test_candidates_input.py`, `tests/unit/test_pipeline_proposal.py`, `tests/unit/test_pipeline_candidates.py` and a new `tests/unit/test_candidates_rank_kind.py`, integration tests in `tests/integration/test_candidates_cli.py`. No existing test changes its expectations; `tests/fakes/` unchanged; no new e2e test.
- **Docs:** ADR-0056, `docs/decisions.md`, `docs/extending.md`, `docs/architecture.md`, `changelog.d/+pin-lifetime.fixed.md`. The bundled ranker prompt is unchanged: it already says pinned candidates are open ones handed in the input.
- **Invariants:** no push, no tag, no merge, no shell; hooks never stopping the loop is not touched; a pin is still never written to Beads; ticket and candidate text never becomes an argument (only ids that passed `id_ok` are compared and logged).
