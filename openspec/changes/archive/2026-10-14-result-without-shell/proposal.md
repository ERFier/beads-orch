# Proposal

## Why

Every answer run with the bundled read-only tool has failed to record its result since about 2026-10-11. The template tool `claude-opus-readonly` allows `Read,Glob,Grep,Write`. It has no Bash, on purpose: the answerer only reads. Yet `answerer.md` tells it to finish with `$ORCH result <<'EOF' … EOF`, a shell command. The run logs of `ebi.27`, `4ie.41`, `4ie.62`, `4ie.66`, `79i.25` and `79i.28` show the same thing: the answerer works out its answer and then cannot record it.

- The agents report that the heredoc "tripped the 'brace with quote character' check".
- `orch-agent result < file` and piping from another command were refused with "This command requires approval".
- Each run then left a temporary copy of its answer under `/tmp/orch-answer-*.json` that it could not delete, and ended without a result file.

Every question therefore went to the human. Since 0.8.0 (ADR-0015) such a run is `unfinished` and gets one free continuation. The continuation message says "write the result with `$ORCH result`" again, so it is blocked the same way: one wasted Opus run per question. The interim workaround in this repo's `orch.toml`, `Bash(orch-agent result:*)` on the read-only tool, gives the answerer a shell rule and is not yet confirmed to pass Claude Code's checks.

orch already reads a result file the agent writes itself ("Hand-written result files stay accepted", `agent-result`). What is missing is the path. An agent without a shell cannot read `ORCH_RESULT_FILE`, and the prompt placeholder `$RESULT_FILE` holds only the file name, while file tools need an absolute path.

This is candidate `beads-orch-4u2`.

## What Changes

- **New prompt placeholder `$RESULT_PATH`:** the absolute path of the run's result file, the same value orch passes as `ORCH_RESULT_FILE`. Every call that renders an agent prompt fills it.
- **A second documented way to write the result:** every bundled prompt that asks for a result keeps `$ORCH result` as the first way, which checks the JSON before writing. It adds one fallback: an agent that cannot run shell commands writes the same JSON object with its file-writing tool to `$RESULT_PATH`, directly and without temporary copies. orch reads that file as it reads every result file today: as untrusted JSON, with only known fields used.
- **Continuation and repair messages name both ways.** A run that ended `unfinished` because its result command was refused can then finish in its free continuation, instead of the continuation being wasted. orch does not try to detect a refused command. That would mean matching the agent's prose, which ADR-0015 rules out (output is matched only in fixed places).
- **Answerer prompt:** the answerer runs with a tool that has no shell in the template, so for it the file-tool way is the main instruction, and `$ORCH result` the alternative.
- **The template's read-only tool stays without Bash.** The `Bash(orch-agent result:*)` rule in this repo's `orch.toml` can be dropped once the change is released (a human follow-up).
- **Docs:** `docs/extending.md` lists `$RESULT_PATH`. The agent-result section explains which way to use when.

No `orch.toml` key, result field or CLI option changes. Existing custom prompts keep working: `$RESULT_FILE` keeps its meaning, and hand-written result files were already accepted.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `agent-result`:
  - prompts name the absolute result path and the file-tool way next to `$ORCH result`;
  - the rule "Agent prompts end the run only after the result is written" accepts either way;
  - the repair message for an unreadable result file names both ways.
- `agent-failure-handling`: the fixed continuation message names both ways and the absolute path.

## Impact

- **Code:**
  - `src/beads_orch/agents.py`: `render` gets `RESULT_PATH`, and `CONTINUE_MSG`/`REPAIR_MSG` change.
  - `src/beads_orch/kinds.py`: the four `render` call sites pass the run's result path.
- **Bundled prompts:** all twelve result-writing prompts, with `answerer.md` the main one. Their first lines and spec headings stay unchanged (fake agent contract).
- **Tests:**
  - `tests/test_prompts.py` (result rules, new placeholder);
  - a flow test in which an answer run that cannot use `orch-agent` writes the file directly and the question is answered;
  - continuation and repair message tests.
- **Docs:** `docs/extending.md` (placeholders, agent result section). ADR-0015 Decision 5 gets a short amendment, or a new ADR if the planner prefers.
- **Security:** no new trust boundary. The result file is the same file at the same path and is parsed as before. The read-only tool gains no shell. The path in the prompt is chosen by orch, not taken from agent or ticket text.
