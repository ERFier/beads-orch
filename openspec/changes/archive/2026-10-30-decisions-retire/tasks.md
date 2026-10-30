# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-371 and REQ-372, REQ-365 is MODIFIED and keeps its id, and the ADR has the reserved number ADR-0076; keep them.

Test tiers: the registry field, the state and the refusal inside an agent run are in-process (unit, `tests/unit/test_decisions.py`, extending its parametrized tests). The command with its `bd` comments and links needs the fake `bd` and a CLI call (integration, `tests/integration/test_decisions_cli.py`, as `test_req365_list_accept` does today). No new e2e test. No test is weakened or removed.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0076-decisions-retire.md`.
  - Content:
    - design Decisions 1–4, their rejected alternatives, the invariants, the risks and the migration;
    - the observations of the proposal's Why: on 2026-10-30, `beads-orch-yt5b` and `beads-orch-tzat` were taken out of the prompt by removing their `decision` label, and `orch decisions list` showed them as `missing`. No saving is claimed;
    - amends ADR-0074 (Decision 2: the registry gains a writer and the field `retired`; Decision 8: a fourth command). Names the candidate `beads-orch-plld` and the requirements REQ-371 and REQ-372 (added) and REQ-365 (modified);
    - says the change is not BREAKING. It adds the command `orch decisions retire`, the optional registry field `retired` and the state `retired`. It adds no `orch.toml` key, result-file field, journal field, hook event, kind, placeholder, label, environment variable or dependency.
  - Add "Amended by ADR-0076 (decisions retire)" to the status line of ADR-0074.
  - Security docs:
    - `docs/security/threat-model.md`, section "Decision-records assessment (ADR-0074)": one paragraph and STRIDE rows for the flow "human `orch decisions retire` → registry entry, Beads comment and link". Cover elevation (an agent retires a rule: refused by `REFUSED_IN_AGENT_RUN`), tampering (an agent edits the comment: the registry keeps the reason) and the reason as an argument value behind fixed words. Take the row ids from `orch-agent ids`. It folds into the existing decision-records risks; no new `R-` id unless the assessment rates it outside the band;
    - `docs/security/security-requirements.md`: add the index lines REQ-371 and REQ-372 (class `spec`, `decision-records: <requirement name>`). Add a mapping paragraph (status **planned**) naming the tests of tasks 2.1 and 3.1, and that REQ-365 is MODIFIED and keeps its index line.
  - Report the decision in the result field `decision` (`adr` `ADR-0076`, areas `decision-records`).
  - Files: `docs/adr/0076-decisions-retire.md`, `docs/adr/0074-decision-records.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the doc checks and the requirement-index guard pass.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Registry field and state

- [ ] 2.1 Load `retired` and show the state `retired` (design Decision 2).
  - `src/beads_orch/decisions.py`:
    - `entry_ok` accepts a missing or null `retired`, or an object with a valid `YYYY-MM-DD` `date` and a `reason` string of 1 to 200 characters. Other keys of the object are ignored. Any other value returns None. The clean entry always has the key `retired` (null or `{"date", "reason"}`);
    - `state_of` returns `retired` after the `superseded by <id>` check and before `ok`. The order is `missing`, `changed`, `superseded by <id>`, `retired`, `ok`. `select` is unchanged.
  - Files: `src/beads_orch/decisions.py`, `tests/unit/test_decisions.py`.
  - Verify (unit):
    - `test_req358_entry_load`: new parametrized cases. A valid `retired` loads. A `retired` that is a string, has a bad date, or has an empty or 201-character reason drops the entry (scenario "Bad retired field"). An entry without `retired` loads with `retired` null;
    - `test_req358_state_of`: new parametrized cases `retired`, and `superseded by <id>` when both fields are set;
    - `test_req372_select_leaves_out_retired`: a retired entry with a matching row is not in `select`'s lines.
  - TEST: `python -m pytest -q tests/unit/test_decisions.py`

## 3. The command

- [ ] 3.1 Add `orch decisions retire` (design Decisions 1, 3 and 4).
  - `src/beads_orch/decisions.py`: `retire(s, db, ids, by, reason) -> int`.
    - The checks of Decision 3, all before any write, with `state.clean_reason` for the reason (imported lazily, as `decisions.py` does not import `state` at module level). On a failure it prints `decisions retire: <id>: <why>` or `decisions retire: --reason is empty` and returns 2.
    - Then `retired = {"date": today, "reason": reason}` on each entry. With `by`: `supersede(s, db, by, ids)`.
    - Then one `beads.comment_add` per record with the text of Decision 4. A raised error of a comment prints `decisions retire: <id>: comment not written: <Type>`. A refused or raised link prints `… link not written: …` (`supersede` gets an optional warning callback or returns the failed ids; it keeps its log lines for the merge path).
    - Prints each id; returns 0.
  - `src/beads_orch/cli.py`: the action `retire` in the `decisions` subparsers (`ids` with `nargs="+"`, `--by` with metavar `ID`, `--reason` required, help texts). `cmd_decisions` calls `decisions.retire` and saves the state in a `finally` after it, as for `import`.
  - Files: `src/beads_orch/decisions.py`, `src/beads_orch/cli.py`, `tests/unit/test_decisions.py`, `tests/integration/test_decisions_cli.py`, `docs/reference/cli.md` (regenerated if `tests/unit/test_docs_reference.py` requires it to be fresh).
  - Verify:
    - (unit) `test_req357_no_agent_command`: the parametrization gains `retire` with `["app-1", "--reason", "x"]` (scenario "Inside an agent run");
    - (integration) `test_req371_retire`, parametrized: scenarios "Retire without a replacement" (with `select` over the fresh registry, no line of `app-1a2`), "Retire by a later decision" (fake `bd` dependency of type `supersedes`), "Id not eligible" (each of the three cases; state file and fake `bd` calls unchanged), "Bad replacement" (each of the three cases), "Empty reason" and "Missing record";
    - (integration) `test_req372_recorded`, parametrized: scenarios "Reason recorded", "Closed record stays closed" (status, labels and digest unchanged), "Hostile reason" (stored reason, comment prefix, the reason only as the last argument of `comments add`), "Comment fails" (a `bd` stand-in that raises on `comments`) and "Replacement removed later" (`drop_change` on the change of the `--by` record);
    - (integration) `test_req365_list_accept`: the new case "List a retired record"; the existing cases pass unchanged;
    - the CLI help test (`tests/unit/test_cli_help.py`) and the CLI reference test pass with the new action.
  - TEST: `python -m pytest -q tests/unit/test_decisions.py tests/integration/test_decisions_cli.py tests/unit/test_cli_help.py tests/unit/test_docs_reference.py`

## 4. Docs

- [ ] 4.1 Update the user docs and the fragment.
  - `docs/extending.md`, "Decision records (ADR-0074)": a row for `orch decisions retire` in the command table. It covers both forms, the checks and exit 2, the comment, that the record's status, labels and text stay as they are, and that there is no undo yet. The `list` row gains the state `retired`. The supersession bullet names the command as the human path.
  - `docs/architecture.md`: the `decisions.py` module row (`retire`, the state `retired`), the state-map row (the field `retired`), and the security-model sentence on decision records (`orch decisions retire` as a human writer of the registry).
  - `changelog.d/+decisions-retire.added.md`: "`orch decisions retire --repo <db> <id>... [--by <id>] --reason <text>` takes registered decision records out of the prompt: retired, or superseded by a later record, with the reason kept in the state and as a Beads comment; `orch decisions list` shows them as `retired` or `superseded by <id>`."
  - Files: `docs/extending.md`, `docs/architecture.md`, `changelog.d/+decisions-retire.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment (after the repo's `gate_setup`). The doc tests pass (unit `tests/unit/test_docs_site.py`, `tests/unit/test_docs_reference.py`, integration `tests/integration/test_extending.py`).
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/integration/test_extending.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate decisions-retire --strict`. Check that every scenario of the delta spec has a test named in tasks 2.1 and 3.1.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate decisions-retire --strict`

## Workflow follow-up

- After the release that ships this change, and after `orch run` restarted on it: re-add the label `decision` to `beads-orch-yt5b` and `beads-orch-tzat` (`bd label add <id> decision`). Check that `orch decisions list --repo beads-orch` shows both as `ok` instead of `missing`.
- Run `orch decisions retire --repo beads-orch beads-orch-yt5b beads-orch-tzat --by beads-orch-ag7s --reason "Repeats the gate_setup decision beads-orch-ag7s"`. Check that `orch decisions list` shows both as `superseded by beads-orch-ag7s`. Check that `bd show` on each has the comment, a `supersedes` link from `beads-orch-ag7s` and the status `closed`.
- Check the next agent prompt with `orch prompts show --ticket <id>`: the part "project decisions" lists `beads-orch-ag7s` and neither `beads-orch-yt5b` nor `beads-orch-tzat`.
