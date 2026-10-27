# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command.

Task 1.1 writes the numbers into the ADR. They are the next free numbers on every local branch at that time: ADR-0051, and REQ-288..REQ-291 after REQ-287, unless a change merged or reserved in between takes them. The requirement numbers go to the ADDED requirements in spec order:
- `n`: id-allocation "Ids are reserved across every local branch";
- `n+1`: id-allocation "A reservation holds until the base branch passes it";
- `n+2`: id-allocation "A reservation request is checked before anything is read";
- `n+3`: id-allocation "Prompts reserve ids before they write them".

The command does not exist until task 2.1, so task 1.1 checks every local branch by hand: `git grep -o -w -E` over `refs/heads/*` in `docs/adr`, `docs/security` and `docs/decisions.md`.

There is no new e2e test. Every behaviour is one command over temporary git repos, tested in integration, or pure arithmetic and prompt text, tested in unit. `tests/fakes/` does not change. No existing test is weakened. The agent-confinement subcommand test only gains `ids`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0051-id-allocation.md` (the next free number, checked on every local branch).
  - Content: design Decisions 1–7, their rejected alternatives, the invariants, the risks and the requirement numbers. It builds on ADR-0046 (parallel dispatch), ADR-0019 (integration branches) and ADR-0044 (ids are never reused).
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - In `docs/security/threat-model.md`:
    - add the four requirement ids to the "Requirement index", class `spec`, capability `id-allocation`;
    - add an "Id-allocation assessment (ADR-0051)" section in the style of the ADR-0049 and ADR-0050 assessments. It covers the new `orch-agent ids` → `state.json` write, the read of branch content, inflation by branch content and bulk reservation (gaps only; rate them and name the register status), and a forged `ids` entry. No new STRIDE rows unless the assessment finds a new DFD element or flow.
  - Files: `docs/adr/0051-id-allocation.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify:
    - the ADR names the candidate `beads-orch-zavs`, the commands `orch-agent ids` and `orch ids`, and the state section `ids`;
    - the ADR says the change is not BREAKING for `orch.toml`, `state.json`, result files or the journal;
    - the doc checks and the requirement-index guard pass (unit).
  - TEST: `python -m pytest -q tests/unit`

## 2. Reserving ids

- [ ] 2.1 Implement the scan and the reservation (design Decisions 2–5 and 7).
  - `gitops.py`: one function returns, for a repo and a prefix, the highest number per ref. It uses one `git grep -o -w -E -e '<prefix>[0-9]+'` call over all `refs/heads/*` in the configured paths and, for `ADR-`, one `git grep -l -e ''` call for the `adr_dir` file names. It keeps only `\d{1,6}`, keeps the padding of the highest number, and treats git exit status 1 (no match) as "none" and any other failure as an error.
  - `state.py`: add `ids` to `_DICT_SECTIONS`, and add a function that, in one `state_lock()` hold, reads the section from disk, prunes against the base branch's highest number, picks the next numbers above the scan result and the live reservations, records them and writes the file.
  - `cli.py`: `cmd_ids` and the `ids` parser, with help for `prefix`, `--count` and `--repo` and the checks of Decision 4.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/state.py`, `src/beads_orch/cli.py`, `tests/unit/test_ids.py`, `tests/integration/test_ids.py`.
  - Verify, unit (`tests/unit/test_ids.py`):
    - `test_req<n+2>_…` parametrized over bad prefixes (`req-`, `REQ-;x`, `ABCDEFGHI`, empty) and counts (0, 21, `x`);
    - the next number from scan maxima and reservations;
    - padding (`0050` → `0051`, `287` → `288`, nothing found → `1`, or `0001` for `ADR-`);
    - pruning, including that a malformed key is ignored and kept;
    - a seven-digit number is ignored ("Inflated number on a branch");
    - a `save_state` of an older copy keeps an entry another writer added ("Dispatcher save keeps reservations").
  - Verify, integration (`tests/integration/test_ids.py`, temporary repos with `develop` and two other branches):
    - `test_req<n>_…` "Id on another branch", "ADR padding and file names" and "Ids outside the configured paths";
    - "Concurrent calls": two `orch ids` processes started together print distinct ids;
    - `test_req<n+1>_…` "Proposal ids stay reserved" and "Pruned after the merge";
    - `test_req<n+2>_…` "Repo without id paths" and "Unreadable branches" (a configured repo path that is not a git repo);
    - `orch ids` with several repos and no `--repo` exits 2.
  - TEST: `python -m pytest -q tests/unit/test_ids.py tests/integration/test_ids.py`

- [ ] 2.2 Add `ids` to `orch-agent`.
  - `agentcli.SUBCOMMANDS` gains `ids`. The parser takes `prefix` and `--count`. `main` loads the config from `ORCH_AGENT_CONFIG` and calls `cli.cmd_ids` with the repo from `ORCH_DB` and the owner from `ORCH_TICKET`.
  - Files: `src/beads_orch/agentcli.py`, `tests/integration/test_agentcli.py`.
  - Verify, integration (`tests/integration/test_agentcli.py`):
    - "Agent reserves ids": run from a subdirectory with the run variables set; the reservation names the ticket;
    - `test_unknown_subcommand` lists `ids` through `SUBCOMMANDS`;
    - `test_outside_run_has_no_effects` gains an `ids` case.
  - TEST: `python -m pytest -q tests/integration/test_agentcli.py tests/integration/test_ids.py`

## 3. Prompts

- [ ] 3.1 Add the rule of design Decision 6.
  - Add the reserve rule to `proposer.md`, `architect.md`, `security-architect.md`, `system-architect.md`, `system-security-architect.md` and `worker.md`.
  - Add the renumber rule to `merge-resolver.md`.
  - Add the copy rule to `openspec-input.md`.
  - Keep every first line and every spec-input heading.
  - Files: the eight prompts under `src/beads_orch/prompts/`, `tests/unit/test_req_prompt_rules.py`.
  - Verify (unit, `tests/unit/test_req_prompt_rules.py`):
    - `test_req<n+3>_…` checks that each of the seven prompts contains `$ORCH ids`, that `openspec-input.md` contains the copy rule, and that `merge-resolver.md` contains the renumber rule;
    - `test_req25_b_first_lines_are_unchanged`, `test_req25_b_spec_headings_are_unchanged` and the bundled-content guard pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_req_prompt_rules.py tests/unit/test_prompts.py`

## 4. Docs

- [ ] 4.1 Update the docs and write the user-facing fragment:
  - `docs/extending.md`: the `ids` command (prefix rule, count, paths scanned, reservations and pruning, padding) and the prompt rule for workspaces with their own prompts;
  - `docs/architecture.md`: the `ids` section in the state description and the agent callback list;
  - `openspec/config.yaml`: the context line "one new ADR (next free number in docs/adr/)" becomes "one new ADR whose number, like the change's requirement ids, is reserved with `orch-agent ids`";
  - `changelog.d/+id-allocation.added.md`: `orch ids` and `orch-agent ids` reserve ADR, requirement, risk and other sequential ids across every local branch, and the bundled prompts use them, so parallel changes no longer pick the same number.
  - Files: `docs/extending.md`, `docs/architecture.md`, `openspec/config.yaml`, `changelog.d/+id-allocation.added.md`.
  - Verify (unit): the doc and extending tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - TEST: `python -m pytest -q tests/unit/test_extending.py && towncrier build --draft --version 0.0.0`

## 5. Integration

- [ ] 5.1 Run the merge gate command and `openspec validate id-allocation --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-zavs` with a reason naming the change, unless `close-candidates` already closed it through the `Candidates:` line.
- No `orch.toml` change for this repo: the command uses the existing `adr_dir`, `security_dir` and `decisions_file`.
- After the release and restart:
  - the next proposal's design names ids printed by `orch-agent ids`, and `state.json` holds them under `ids` until the change merges;
  - for two weeks before and after, count the resolution tickets (`Merge <base> into <name>`) whose resolution renumbered an ADR, `REQ-`, `R-`, DFD or STRIDE id. If such renumbering still happens, or if keep-both conflicts at table ends still cost a resolution ticket per pair of parallel changes, file a candidate (for example a `merge=union` attribute for `docs/decisions.md`, or the threat-model split `beads-orch-mynt`).
