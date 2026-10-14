# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0017-result-path-in-the-prompt.md` with design Decisions 1–5:
  - the `$RESULT_PATH` placeholder filled from the run's `cwd`, one helper for the path;
  - the file-tool way in prompts, and the answerer leading with it;
  - both ways in the continuation and repair messages;
  - no detection of refused commands, with the rejected alternatives (`permission_denials`, skipping continuations, a read-only prompt variant);
  - the amendment to ADR-0015 Decision 5.

  Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0015.

## 2. Result path

- [ ] 2.1 Add `agents.result_path(cwd)`, and use it in `run_agent` for `ORCH_RESULT_FILE`, the unlink before the run and the read after it. Pass `RESULT_PATH=str(result_path(cwd))` from all four `render` call sites in `kinds.py` (design Decision 1).
  - Verify with tests:
    - each call site renders a bundled prompt with no `$RESULT_PATH` left;
    - in a work run, the value is the worktree's `.orch-result.json`; in an answer or plan run, the snapshot root's;
    - the value equals the run's `ORCH_RESULT_FILE` (fake agent dump);
    - a ticket description containing `$RESULT_PATH=/tmp/x` leaves the path unchanged ("Placeholder text in a ticket").
- [ ] 2.2 Change `CONTINUE_MSG` and `REPAIR_MSG` to the texts of design Decision 3 and format them with the run's result path.
  - Verify with flow tests using the fake agent, covering the scenarios "Result command refused, continuation writes the file" and "Hand-written file repaired without a shell":
    - the first run writes nothing, and the resumed run writes the file directly at the path from the message: the question is answered, no attempt is counted;
    - the first run writes invalid JSON, and the repair run writes a valid object: same outcome.
  - The fake agent needs a way to write the result file directly instead of through `orch-agent`, for example a `FAKE_RESULT_DIRECT` marker that writes to the path found in the prompt. Keep its existing markers unchanged.

## 3. Prompts

- [ ] 3.1 Add the fallback sentence of design Decision 2 to the 11 result-writing prompts other than the answerer, and change their run-rules line to "Finish only after your result was written (…)". Rewrite the finish section of `answerer.md` to lead with the file tool. First lines and spec headings stay unchanged.
  - Verify by updating `tests/test_prompts.py`:
    - every result-writing prompt renders the absolute path and both ways;
    - `answerer.md` names the file tool before `orch-agent result`;
    - the `cd`-free and run-rules checks stay;
    - the fake agent still recognises every role.
- [ ] 3.2 Flow test for scenario "Answer recorded with the Write tool": an answer run whose fake agent may not call `orch-agent` writes the answer file directly, and the question is answered without escalation.

## 4. Docs and changelog

- [ ] 4.1 Document `$RESULT_PATH` in the placeholder table of `docs/extending.md`. In its agent-result section, explain the two ways and when each one applies. Add `changelog.d/+result-without-shell.fixed.md`: answer runs with a read-only tool can record their answer, the new placeholder exists, and the continuation and repair messages name the path.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 5. Integration

- [ ] 5.1 Run the full gate `ruff check . && ruff format --check . && python -m pytest -q` and `openspec validate result-without-shell --strict`.

## Workflow follow-up

- After the release, the human removes `Bash(orch-agent result:*)` from `claude-opus-readonly` in this repo's `orch.toml`, watches one real answer run record its result with the `Write` tool, and then closes `beads-orch-u2x` and `beads-orch-4u2`.
