# ADR-0017: The result path in the prompt

Status: Accepted · Date: 2026-10-14 · Amends ADR-0015 Decision 5 (the result path is also a prompt placeholder and part of the two fixed rerun messages) · Builds on ADR-0007 (hand-written result files, agent confinement), ADR-0015 (failure classes, free rerun, `ORCH_RESULT_FILE`)

## Context

Every answer run with the bundled read-only tool has failed to record its result since about 2026-10-11. The template tool `claude-opus-readonly` allows `Read,Glob,Grep,Write` and no Bash, on purpose: the answerer only reads. Yet `answerer.md` tells it to finish with `$ORCH result <<'EOF' … EOF`, a shell command. The run logs of `beads-orch-ebi.27`, `4ie.41`, `4ie.62`, `4ie.66`, `79i.25` and `79i.28` show the same sequence (`openspec/changes/result-without-shell/proposal.md`, "Why"):

- the heredoc was refused ("brace with quote character" check);
- `orch-agent result < file` and piping from another command were refused with "This command requires approval";
- each run left a copy of its answer under `/tmp/orch-answer-*.json` that it could not delete, and ended without a result file.

Every question therefore went to the human. Since ADR-0015 such a run is `unfinished` and gets one free continuation (ADR-0015 Decision 3), but `CONTINUE_MSG` says "write the result with `$ORCH result`" again, so the continuation is blocked the same way: one wasted Opus run per question. The interim rule `Bash(orch-agent result:*)` on this repo's read-only tool gives the answerer a shell rule and is not confirmed to pass Claude Code's checks.

orch already accepts a result file the agent writes itself (ADR-0007; `agent-result`, "Hand-written result files stay accepted"). What is missing is the path:

- `agents.render(rc, db, refs=(), **kw)` fills `RESULT_FILE=RESULT_NAME`, the bare name `.orch-result.json`; file tools need an absolute path.
- `_run_once` passes `ORCH_RESULT_FILE=str(Path(cwd).resolve() / RESULT_NAME)` (ADR-0015 Decision 5), but an agent without a shell cannot read environment variables.
- The path is computed three times in `agents.py`: `run_agent` unlinks `Path(cwd, RESULT_NAME)`, `_run_once` unlinks and reads `Path(cwd) / RESULT_NAME` and builds `ORCH_RESULT_FILE` from the resolved `cwd`.
- `render` fills placeholders with `string.Template.safe_substitute`; the four call sites in `kinds.py` (`process_work`, `process_review`, `process_answer`, `_process_meta` for plan and replan) append the ticket context after `render`, so ticket text is never substituted.
- Claude Code's `Write` creates a file in the working directory under `--permission-mode acceptEdits` without asking, and refuses to overwrite an existing file it has not read in the same session.

This ADR records Decisions 1–5 of `openspec/changes/result-without-shell/design.md` (delta specs `agent-result` and `agent-failure-handling`) with its Risks and Migration Plan. The living specs `openspec/specs/agent-result/spec.md` and `openspec/specs/agent-failure-handling/spec.md` describe today's behaviour. The security requirements are checked by the security-architect ticket of the epic; this ADR states why there is no new trust boundary.

## Decision

### 1. One helper for the result path; `render` fills `$RESULT_PATH` from its caller

**Helper** in `src/beads_orch/agents.py`:

```python
def result_path(cwd: str | Path) -> Path:
    """The absolute result file of a run in cwd: Path(cwd).resolve() / RESULT_NAME."""
```

It is the only place that builds the path. `run_agent` and `_run_once` use it for the unlink before each run, for `ORCH_RESULT_FILE` (`str(result_path(cwd))`) and for reading after the run. What the prompt names, what `ORCH_RESULT_FILE` holds and what orch reads are the same string.

**Placeholder.** New prompt placeholder `$RESULT_PATH`: the absolute path of the run's result file. Each of the four `render` call sites passes `RESULT_PATH=str(result_path(cwd))` for the `cwd` it later hands to `run_agent`:

| Call site | `cwd` |
|---|---|
| `process_work` | the ticket worktree `path` |
| `process_review` | the implementation ticket's worktree `path` |
| `process_answer` | the snapshot root `C.snap` |
| `_process_meta` (plan, replan) | the snapshot root `C.snap` |

`render` has **no default** for `RESULT_PATH`: a prompt rendered without it keeps the literal `$RESULT_PATH` (`safe_substitute`), and a test renders every bundled prompt through every call site and asserts that no `$RESULT_PATH` is left. A default would hide a call site that forgot it, which then names a wrong path.

**Order.** The placeholder is filled during template substitution, before the ticket context (and, for answers, the question and blocked ticket) is appended. Ticket text that contains `$RESULT_PATH` stays as it is and never changes where orch reads.

**`$RESULT_FILE` keeps its meaning** (the bare file name in the working directory) for custom prompts. Bundled prompts still do not use it.

### 2. Prompt wording: one fallback sentence; the answerer leads with the file tool

**The 11 result-writing prompts other than the answerer** (`architect.md`, `planner.md`, `replanner.md`, `reviewer.md`, `security-architect.md`, `security-review.md`, `system-architect.md`, `system-planner.md`, `system-security-architect.md`, `tester.md`, `worker.md`) keep their `$ORCH result <<'EOF'` block and gain, right after it, verbatim:

> If you cannot run shell commands, write the same JSON object with your file-writing tool directly to `$RESULT_PATH` instead (no temporary copies elsewhere), and finish after the file is written.

**`answerer.md`** turns the order around, because its template tool has no shell. Its finish section begins:

> As the last step, write this JSON object with your file-writing tool to `$RESULT_PATH` (create the file; no temporary copies elsewhere):

followed by the JSON object as today, then:

> If you can run shell commands, `$ORCH result <<'EOF' … EOF` writes the same file and checks the JSON first.

with the existing `$ORCH result <<'EOF'` block (so the `orch-agent result <<'EOF'` test check still holds).

**Run rules.** In all 12 prompts the line "Finish only after `$ORCH result` succeeded" becomes:

> Finish only after your result was written (`$ORCH result` succeeded, or the file at `$RESULT_PATH` was written).

**Unchanged:** the first line of every prompt and the spec headings `## Spec Kit input`, `## OpenSpec input`, `## Changes since the last plan` (the fake agent's role and spec recognition, AGENTS.md "Prompts are part of the contract"); the `cd`-free result command; the foreground-tests rule; one `## Run rules` section placed before the result command.

### 3. Continuation and repair messages carry both ways and the path

The constants in `agents.py` become, verbatim:

```python
CONTINUE_MSG = (
    "Your previous run ended before writing its result. Do not start over. Finish the "
    "remaining work, run tests in the foreground, then write the result with `$ORCH result`, or, "
    "if shell commands are refused, write the JSON object with your file-writing tool to {path}, "
    "and end."
)
REPAIR_MSG = (
    "Your result file could not be read: {error}. Write the result again with "
    "`$ORCH result`, or replace the file {path} with your file-writing tool (read it first if "
    "your tool requires that); change nothing else."
)
```

`run_agent` formats them with `path=result_path(cwd)` (and `error=run["result_error"]` for the repair, which stays orch's own parser message and position, never file content), then replaces `$ORCH` with `C.orch_cmd` as today. Formatting happens before the `$ORCH` replacement, and neither message contains ticket or agent text. A strategy with `sessions = True` gets the message as the resume prompt; a strategy without resume gets today's fresh run with `prompt + "\n\n## Previous run\n\n" + message`, unchanged.

### 4. No detection of a refused command

orch does not decide whether to spend the continuation by reading the agent's output ("requires approval", "brace with quote character"). ADR-0015 Decision 2 limits output matching to anchored, observed messages of a CLI in fixed places (REQ-6); these texts are the agent's own prose, which it controls and which changes freely. With Decision 3 the continuation is useful in exactly this case, so there is nothing to skip. The classification order of ADR-0015 Decision 1 is unchanged.

### 5. Amendment to ADR-0015 Decision 5 and the hand-written file of ADR-0007

- ADR-0015 Decision 5 names `ORCH_RESULT_FILE` as the place orch reads. From this ADR the same path is also the prompt placeholder `$RESULT_PATH` and the `{path}` in `CONTINUE_MSG` and `REPAIR_MSG`, all from `agents.result_path(cwd)`. ADR-0015 Decision 5 carries a one-line amendment note pointing here.
- Bundled prompts now name the file-tool way. This is the hand-written result file ADR-0007 already accepts, now at an absolute path orch chose. `orch-agent result` and its `ORCH_RESULT_FILE` checks are unchanged.

## Rejected alternatives

- **Replacing `$RESULT_PATH` in the finished prompt inside `run_agent`.** One place instead of four, but it would also rewrite ticket text, questions and answers appended after `render`, breaking the rule that ticket text is never substituted (Decision 1).
- **Reusing `$RESULT_FILE` with the absolute path.** It changes the meaning of a documented placeholder; custom prompts that write `$RESULT_FILE` relative to a `cd` or join it with a directory would break (Decision 1).
- **Pointing the agent at `ORCH_RESULT_FILE`.** An agent without a shell cannot read environment variables, which is the failing case (Decision 1).
- **A read-only prompt variant per role.** It doubles the prompts and their tests, and the operator, not the prompt, decides which tool a role runs with (Decision 2).
- **Claude Code's `--output-format json` field `permission_denials`.** It would change the `claude-code` strategy's output handling and every log for one signal; a possible later strategy feature, out of scope (Decision 4).
- **Skipping the continuation for answer runs.** It would also drop the continuation in the background-task case it was built for (ADR-0015 Decision 3), and with Decision 3 the continuation can now succeed (Decision 4).

## Consequences and risks

- **Risk: unchecked JSON.** A file written by a file tool is not checked before orch reads it, so invalid JSON is more likely than with `orch-agent result`. It costs one `protocol` repair run without an attempt, and the repair message names the path again.
- **Risk: `Write` refuses to overwrite an unread file.** This matters in a repair run, where the invalid file exists; the repair message says to read it first. A continuation run starts without a file: orch deleted it before the first run and the first run wrote none.
- **Risk: an agent with a shell prefers the file tool and skips the JSON check.** Prompts keep `$ORCH result` first, except in the answerer. orch's reading is the trust boundary either way.
- **Trade-off: the absolute worktree or snapshot path appears in the prompt and the log.** It is not secret (TLP:CLEAR), and the agent already runs there.
- **Security: no new trust boundary.**
  - The path is chosen by orch from the run's `cwd` via `result_path`, never from ticket text, agent output or answers; the placeholder is substituted before any ticket text is appended.
  - The file is the same file at the same path and is parsed as before: untrusted JSON, only known fields used (REQ-18); an unreadable file is `protocol`.
  - A hand-written result file was already accepted (ADR-0007); the agent could always write any file the operator can.
  - The read-only tool gains no shell; `orch-agent result` and its `ORCH_RESULT_FILE` checks do not change.
  - No new output matching (Decision 4, REQ-6).
- **New contract surfaces (additive):**
  - the prompt placeholder `$RESULT_PATH` (documented in `docs/extending.md`);
  - the texts of `CONTINUE_MSG` and `REPAIR_MSG`;
  - in the fake agent (`tests/fakes/agent`): a direct-write marker (Implementation guidance).
- **Not BREAKING.** No `orch.toml` key, result-file field, event, kind or CLI option changes.
- **No new dependency** (ADR-0004).

## Implementation guidance

Work packages map to `openspec/changes/result-without-shell/tasks.md` 2.1, 2.2, 3.1, 3.2, 4.1 and 5.1. Packages 2.1 and 2.2 are `security-sensitive` (they change how the agent's result file is located and the messages sent to a resumed agent); 3.1 changes prompts (contract with the fake agent); 4.1 is docs-only. Loop behaviour is proved end to end in `tests/test_flow.py` with the fakes.

**Touch points:**

| File | Change |
|---|---|
| `src/beads_orch/agents.py` | `result_path(cwd)`; `run_agent` and `_run_once` use it for both unlinks, `ORCH_RESULT_FILE` and the read; new `CONTINUE_MSG`/`REPAIR_MSG` formatted with `path=` |
| `src/beads_orch/kinds.py` | `process_work`, `process_review`, `process_answer`, `_process_meta` pass `RESULT_PATH=str(result_path(<cwd>))` to `render` |
| `src/beads_orch/prompts/*.md` | the 12 result-writing prompts as in Decision 2; first lines and spec headings unchanged |
| `tests/fakes/agent` | direct-write marker |
| `tests/test_prompts.py` | placeholder and wording checks |
| `tests/test_flow.py` | answer, continuation and repair flows without `orch-agent` |
| `docs/extending.md` | placeholder table and agent-result section |

**Signatures and data:**

```python
# agents.py
def result_path(cwd: str | Path) -> Path: ...


def render(rc, db, refs=(), **kw) -> str:
    """Unchanged signature; callers pass RESULT_PATH=str(result_path(cwd)). No default."""


# in run_agent, for a protocol or unfinished first run
message = (
    CONTINUE_MSG.format(path=result_path(cwd))
    if kind == "unfinished"
    else REPAIR_MSG.format(error=run["result_error"], path=result_path(cwd))
).replace("$ORCH", C.orch_cmd)
```

Call sites (shape only; the existing keyword arguments stay):

```python
render(rc, db, refs, TICKET=tid, BRANCH=branch, RESULT_PATH=str(result_path(path)))  # process_work
render(
    rc,
    db,
    refs,
    TICKET=tid,
    REVIEW=rid,
    BRANCH=branch,
    GATE_RESULT=gate_result(st_impl),
    RESULT_PATH=str(result_path(path)),
)  # process_review
render(rc, db, RESULT_PATH=str(result_path(C.snap)))  # process_answer
render(rc, db, TICKET=tid, DB=db, RESULT_PATH=str(result_path(C.snap)))  # _process_meta
```

`kinds` already imports from `agents`; `result_path` joins that import. No new module, so `docs/architecture.md` needs no new row.

**Fake agent** (`tests/fakes/agent`). A new prompt marker `FAKE_RESULT_DIRECT`: when present, the fake writes its result JSON with plain file I/O to the absolute path it finds in the text it was given (the rendered `$RESULT_PATH` in a first-run prompt, or the `{path}` in a continuation or repair message received via `--resume`) instead of calling `orch-agent result`, and never reads `ORCH_RESULT_FILE`. The path is found by a fixed pattern on orch's own wording (for example the text after "directly to `" in the prompt sentence of Decision 2, after "file-writing tool to " in `CONTINUE_MSG`, after "replace the file " in `REPAIR_MSG`). Combined with the existing `FAKE_FAIL: unfinished|protocol` it covers the continuation and repair flows: the first run fails as scripted, the resumed run writes directly. Existing markers (`FAKE_SLEEP`, `FAKE_HOOK`, `FAKE_FAIL`, `FAKE_FAIL_ALWAYS`, the `FAKE_*` environment switches) are unchanged.

**Proving tests** (each ticket names its own):

- `tests/test_prompts.py`: every bundled prompt rendered through each of the four call sites leaves no `$RESULT_PATH`; every result-writing prompt contains the rendered absolute path, `orch-agent result <<'EOF'` and the file-tool sentence; `answerer.md` names the file tool before `orch-agent result`; the run-rules line has the new wording; the `cd`-free and single `## Run rules` checks stay; `$RESULT_FILE` stays absent from bundled prompts; the fake agent still recognises every role.
- `tests/test_flow.py`:
  - a work run's `$RESULT_PATH` is the worktree's `.orch-result.json`, a plan or answer run's is the snapshot root's, and both equal the run's `ORCH_RESULT_FILE` (fake agent dump);
  - "Placeholder text in a ticket": a description containing `$RESULT_PATH=/tmp/x` leaves the path unchanged and nothing is written to `/tmp/x`;
  - "Answer recorded with the Write tool": an answer run with `FAKE_RESULT_DIRECT` is answered without escalation;
  - "Result command refused, continuation writes the file": `FAKE_FAIL: unfinished` plus `FAKE_RESULT_DIRECT` on an answer run, answered, no attempt;
  - "Hand-written file repaired without a shell": `FAKE_FAIL: protocol` plus `FAKE_RESULT_DIRECT`, answered, no attempt;
  - the continuation and repair messages contain the run's absolute result path (also for a `generic` tool, in the `## Previous run` section).

**Error paths:** a call site without `RESULT_PATH` leaves the literal placeholder (caught by the render test, never by a runtime check); a file-tool result with invalid JSON is `protocol` and gets the repair run as today; a second unreadable file counts one attempt with `result file invalid: …` as today; a missing file after the continuation counts one attempt with "no result file" as today.

**Docs and files to update** (by the implementation): `docs/extending.md` (`$RESULT_PATH` in the placeholder table next to `$RESULT_FILE`; in the agent-result section the two ways, `$ORCH result` first for agents with a shell, the file tool for agents without one, and the new continuation and repair texts); changelog fragment `changelog.d/+result-without-shell.fixed.md` (answer runs with a read-only tool can record their answer, the new placeholder, the messages name the path). The template `orch.toml` needs no change: its read-only tool stays without Bash.

## Migration

1. Additive. No `orch.toml` key, result-file field, event, kind or CLI option changes; not BREAKING.
2. Custom prompts keep working: `$RESULT_FILE` keeps its meaning, `$ORCH result` is unchanged, and hand-written result files were already accepted. Users of `orch prompts --copy` may add the fallback sentence of Decision 2 and use `$RESULT_PATH`.
3. Rollback of the release: older versions leave `$RESULT_PATH` literal in prompts that use it (`safe_substitute`); bundled prompts roll back with the package.
4. **Manual step for the user after the release:** remove `Bash(orch-agent result:*)` from this repo's `claude-opus-readonly` tool in `orch.toml`, watch one real answer run record its result with the `Write` tool (AGENTS.md must-do 6), then close `beads-orch-u2x` and `beads-orch-4u2`.
