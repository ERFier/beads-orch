# Design

## Context

See proposal.md (Why) for the failure. The relevant current state:

- `agents.run_agent` deletes `<cwd>/.orch-result.json` before each run and passes `ORCH_RESULT_FILE=str(Path(cwd).resolve() / ".orch-result.json")` (ADR-0015 Decision 5). After the run it reads exactly that file, as untrusted JSON. A missing file is `unfinished`, and an unreadable one is `protocol`.
- `agents.render(rc, db, refs, **kw)` fills the role prompt with `string.Template.safe_substitute`. `$RESULT_FILE` is the bare name `.orch-result.json`. The ticket context is appended after `render`, so ticket text is never substituted.
- There are four `render` call sites in `kinds.py`: work and review runs in the ticket worktree, and plan/replan and answer runs in the snapshot root. Each one knows the `cwd` it later passes to `run_agent`.
- `CONTINUE_MSG` and `REPAIR_MSG` in `agents.py` are fixed texts. `$ORCH` is replaced by the wrapper name. They tell the agent to use `$ORCH result` only.
- `tests/test_prompts.py` requires every result-writing prompt (12) to contain `orch-agent result <<'EOF'` after a `## Run rules` section, and forbids `$RESULT_FILE` in bundled prompts.
- Claude Code's `Write` tool creates a file inside the working directory under `--permission-mode acceptEdits` without asking. It refuses to overwrite an existing file it has not read in the same session.

## Goals / Non-Goals

**Goals:**
- An agent without a shell can record its result, both in the first run and in a continuation or repair run.
- One source for the result path: what the prompt names, what `ORCH_RESULT_FILE` holds and what orch reads are the same string.

**Non-Goals:**
- Detecting that a command was refused, by any reading of agent output.
- Giving read-only tools any shell rule, and changing `orch-agent result`.
- Removing the interim `Bash(orch-agent result:*)` rule from this repo's `orch.toml`. That is a human follow-up after the release.

## Decisions

### 1. One helper for the result path; `render` fills `$RESULT_PATH` from its caller

`agents.result_path(cwd) -> Path` returns `Path(cwd).resolve() / RESULT_NAME`. `run_agent` uses it for `ORCH_RESULT_FILE`, for the unlink before the run and for reading after it. Each of the four `render` call sites passes `RESULT_PATH=str(result_path(cwd))` for the `cwd` it hands to `run_agent`. `render` has no default for it: a bundled prompt rendered without it would keep the literal `$RESULT_PATH`, and a test renders every prompt through every call site and asserts that no `$RESULT_PATH` is left.

The placeholder is filled during template substitution, before the ticket context is appended. So a ticket text that contains `$RESULT_PATH` stays as it is and never changes where orch reads.

**Alternatives:**
- **Replace `$RESULT_PATH` in the finished prompt inside `run_agent`.** It would also rewrite ticket text.
- **Reuse `$RESULT_FILE` with the absolute path.** That changes the meaning of a documented placeholder for custom prompts.
- **Point the agent at `ORCH_RESULT_FILE`.** An agent without a shell cannot read environment variables.

### 2. Prompt wording: one fallback sentence; the answerer leads with the file tool

In each of the 11 result-writing prompts other than the answerer, the finish section keeps the `$ORCH result <<'EOF'` block and gains, right after it:

> If you cannot run shell commands, write the same JSON object with your file-writing tool directly to `$RESULT_PATH` instead (no temporary copies elsewhere), and finish after the file is written.

`answerer.md` turns the order around, because its template tool has no shell:

> As the last step, write this JSON object with your file-writing tool to `$RESULT_PATH` (create the file; no temporary copies elsewhere): … If you can run shell commands, `$ORCH result <<'EOF' … EOF` writes the same file and checks the JSON first.

The run-rules line "Finish only after `$ORCH result` succeeded" becomes "Finish only after your result was written (`$ORCH result` succeeded, or the file at `$RESULT_PATH` was written)". First lines and spec headings stay unchanged, because the fake agent relies on them. The `cd`-free rule for the result command stays.

**Alternative:** a separate "read-only" prompt variant per role. That doubles the prompts, and the operator, not the prompt, decides which tool a role runs with.

### 3. Continuation and repair messages carry both ways and the path

```
CONTINUE_MSG = ("Your previous run ended before writing its result. Do not start over. Finish the "
    "remaining work, run tests in the foreground, then write the result with `$ORCH result`, or, "
    "if shell commands are refused, write the JSON object with your file-writing tool to {path}, "
    "and end.")
REPAIR_MSG = ("Your result file could not be read: {error}. Write the result again with "
    "`$ORCH result`, or replace the file {path} with your file-writing tool (read it first if "
    "your tool requires that); change nothing else.")
```

`run_agent` formats them with `path=result_path(cwd)`. `{error}` remains orch's own parser message. For the fresh-run fallback (strategies without resume), the message is appended under `## Previous run` as today.

### 4. No detection of a refused command

orch does not decide whether to spend the continuation by looking at the agent's text ("requires approval", "brace with quote character"). ADR-0015 Decision 2 limits output matching to fixed places of known messages, and these texts are the agent's own prose, which it controls and which changes freely. With Decision 3 the continuation is useful in exactly this case, so there is no need to skip it.

**Alternatives:**
- **Claude Code's `--output-format json` field `permission_denials`.** It would change the claude-code strategy's output handling and every log. It is a possible later strategy feature, out of scope here.
- **Skip the continuation for answer runs.** That would also drop it in the background-task case it was built for.

### 5. ADR

A short ADR-0017 "Result path in the prompt" amends ADR-0015 Decision 5 (the path is now also a prompt placeholder and part of the two fixed messages). It also records that bundled prompts name a file-tool way, which is the "hand-written result file" path ADR-0007 already accepts. It adds no new trust boundary: the path is chosen by orch, and the file is parsed as before.

## Risks / Trade-offs

- **[Risk]** JSON written by a file tool is not checked before orch reads it, so invalid JSON is more likely than with `orch-agent result`. → It costs one `protocol` repair run without an attempt, and the repair message names the path again.
- **[Risk]** Claude Code's `Write` refuses to overwrite a file not read in the same session, which matters in a repair run where the invalid file exists. → The repair message says to read it first. Continuation runs start without a file, because orch deleted it before the first run and the first run wrote none.
- **[Risk]** An agent with a shell prefers the file tool and skips the JSON check. → Prompts keep `$ORCH result` first, except in the answerer. orch's reading is the trust boundary either way.
- **[Trade-off]** The absolute worktree or snapshot path appears in the prompt. It is not secret (TLP:CLEAR), and the agent already runs there.

## Migration Plan

- Additive. Custom prompts keep `$RESULT_FILE` and `$ORCH result`, and `orch prompts --copy` users can add the fallback sentence.
- After the release, the human removes `Bash(orch-agent result:*)` from this repo's `claude-opus-readonly` tool and watches one answer run record its result with the `Write` tool. That also closes `beads-orch-u2x`.
